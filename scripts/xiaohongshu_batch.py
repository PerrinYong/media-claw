#!/usr/bin/env python3
"""Batch-download authorized Xiaohongshu image posts from a search report."""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

if __package__:
    from . import media_search, verify_outputs, xiaohongshu
else:
    import media_search
    import verify_outputs
    import xiaohongshu


NOTE_DIR_RE = re.compile(r"\[([0-9a-f]{20,})\]$")
DATE_SUFFIX_RE = re.compile(
    r"(?:20\d{2}-\d{2}-\d{2}|\d{2}-\d{2}|昨天.*|\d+天前|\d+小时前|\d{2}:\d{2})$"
)
URL_QUERY_RE = re.compile(r"(https?://[^\s?#]+)[?#][^\s]*", re.IGNORECASE)
SECRET_RE = re.compile(
    r"(?i)(xsec_token|verifyUuid|cookie|authorization)(\s*[=:]\s*)([^\s,;&]+)"
)


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitized_error(error: object) -> str:
    """Remove signed query strings and credential-like values from diagnostics."""
    value = URL_QUERY_RE.sub(r"\1?<redacted>", str(error))
    return SECRET_RE.sub(r"<redacted>\2<redacted>", value)[:500]


def clean_author(value: str) -> str:
    return DATE_SUFFIX_RE.sub("", value).strip()


def recovery_queries(item: dict[str, Any]) -> list[tuple[str, str]]:
    """Return deterministic fallback queries without weakening strict ID matching."""
    title = str(item.get("title") or "").strip()
    author = clean_author(str(item.get("author") or ""))
    matched = [str(value).strip() for value in item.get("matched_keywords") or [] if str(value).strip()]
    queries: list[tuple[str, str]] = []
    if title:
        queries.append((title[:80], "exact_title"))
    if author and matched:
        queries.append((f"{author} {matched[0]}"[:80], "author_keyword"))
    if title and author:
        queries.append((f"{title[:24]} {author}"[:80], "title_author"))
    return list(dict.fromkeys(queries))


def load_targets(report_path: Path) -> list[dict[str, Any]]:
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    results = payload.get("results")
    if not isinstance(results, list):
        raise ValueError("Search report must contain a results array")
    targets: dict[str, dict[str, Any]] = {}
    for item in results:
        if not isinstance(item, dict) or item.get("matched") is False:
            continue
        if item.get("platform") not in (None, "xiaohongshu"):
            continue
        note_id = str(item.get("note_id") or "")
        if not re.fullmatch(r"[0-9a-f]{20,}", note_id, re.IGNORECASE):
            continue
        if item.get("content_type") not in (None, "images"):
            continue
        targets.setdefault(note_id, item)
    if not targets:
        raise ValueError("Search report contains no matched Xiaohongshu image posts")
    return list(targets.values())


def _verified_output_ids(output_dir: Path) -> set[str]:
    found: set[str] = set()
    if not output_dir.exists():
        return found
    for metadata_path in output_dir.rglob("note.json"):
        try:
            data = json.loads(metadata_path.read_text(encoding="utf-8"))
            note_id = str(data.get("id") or "")
            directory_match = NOTE_DIR_RE.search(metadata_path.parent.name)
            verification = verify_outputs.verify_outputs(metadata_path.parent)
            if directory_match and directory_match.group(1) == note_id and verification["status"] == "passed":
                found.add(note_id)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return found


class ProgressStore:
    def __init__(self, path: Path, events_path: Path, targets: list[dict[str, Any]]) -> None:
        self.path = path
        self.events_path = events_path
        self.targets = targets
        self.statuses: dict[str, dict[str, Any]] = {}
        if path.is_file():
            previous = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(previous.get("statuses"), dict):
                self.statuses.update(previous["statuses"])

    def event(self, **values: Any) -> None:
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        safe = {key: sanitized_error(value) if key == "reason" else value for key, value in values.items()}
        with self.events_path.open("a", encoding="utf-8") as output:
            output.write(json.dumps({"at": timestamp(), **safe}, ensure_ascii=False) + "\n")

    def write(self) -> None:
        target_ids = {str(item["note_id"]) for item in self.targets}
        grouped = {
            status: sorted(note_id for note_id in target_ids if self.statuses.get(note_id, {}).get("status") == status)
            for status in ("success", "failed", "not_visible")
        }
        completed = set().union(*map(set, grouped.values()))
        payload = {
            "updated_at": timestamp(),
            "target_count": len(target_ids),
            "success_count": len(grouped["success"]),
            "failed_count": len(grouped["failed"]),
            "not_visible_count": len(grouped["not_visible"]),
            "pending_count": len(target_ids - completed),
            "success_ids": grouped["success"],
            "failed_ids": grouped["failed"],
            "not_visible_ids": grouped["not_visible"],
            "statuses": {note_id: self.statuses[note_id] for note_id in target_ids if note_id in self.statuses},
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def success_count(self) -> int:
        target_ids = {str(item["note_id"]) for item in self.targets}
        return sum(
            self.statuses.get(note_id, {}).get("status") == "success" for note_id in target_ids
        )


def visible_anchor(page: Any, note_id: str, *, scrolls: int) -> Any | None:
    page.mouse.wheel(0, -100_000)
    page.wait_for_timeout(400)
    for index in range(scrolls + 1):
        anchors = page.locator(f'a[href*="{note_id}"]')
        for anchor_index in range(anchors.count()):
            candidate = anchors.nth(anchor_index)
            if candidate.is_visible():
                return candidate
        if index < scrolls:
            page.mouse.wheel(0, 2_200)
            page.wait_for_timeout(500)
    return None


def collect_visible_ids(page: Any, *, scrolls: int) -> set[str]:
    found: set[str] = set()
    for index in range(scrolls + 1):
        for card in media_search._extract_visible_cards(page):
            result = media_search.normalize_card(card, "")
            if result:
                found.add(result.note_id)
        if index < scrolls:
            page.mouse.wheel(0, 2_200)
            page.wait_for_timeout(900)
    page.mouse.wheel(0, -100_000)
    page.wait_for_timeout(400)
    return found


def _search_url(query: str) -> str:
    return (
        "https://www.xiaohongshu.com/search_result/"
        f"?keyword={quote(query)}&source=web_search_result_notes"
    )


def _close_detail(search: Any, detail: Any | None) -> None:
    if detail is not None and detail is not search:
        detail.close()
        return
    if detail is search and search.locator(".note-detail-mask").count():
        search.keyboard.press("Escape")
        search.wait_for_timeout(750)
        if search.locator(".note-detail-mask").count():
            raise RuntimeError("Xiaohongshu detail modal did not close")
    elif detail is search:
        search.go_back(wait_until="domcontentloaded")
        search.wait_for_timeout(750)


def _download_visible(
    context: Any,
    search: Any,
    note_id: str,
    output_dir: Path,
    *,
    scrolls: int,
    login_timeout: int,
) -> Any | None:
    target = visible_anchor(search, note_id, scrolls=scrolls)
    if target is None:
        return None
    before = set(context.pages)
    target.click(timeout=10_000)
    search.wait_for_timeout(3_000)
    created = [page for page in context.pages if page not in before]
    detail = created[-1] if created else search
    try:
        media_search._wait_for_login(
            detail, timeout_seconds=login_timeout, headless=False
        )
        match = xiaohongshu.NOTE_ID_RE.search(detail.url)
        if not match or match.group(1).lower() != note_id.lower():
            raise RuntimeError("Opened detail did not match the requested note ID")
        result = xiaohongshu.download_image_post_from_browser_page(detail, output_dir)
        if not result.images or any(not path.is_file() or path.stat().st_size <= 0 for path in result.images):
            raise RuntimeError("Downloaded image set was empty or incomplete")
        return result
    finally:
        _close_detail(search, detail)


def run_batch(args: Any) -> int:
    report_path = args.report.resolve()
    output_dir = args.output_dir.resolve()
    progress_path = (args.progress or output_dir.parent / "docs" / "batch-progress.json").resolve()
    events_path = (args.events or output_dir.parent / "docs" / "batch-events.jsonl").resolve()
    try:
        targets = load_targets(report_path)
    except (OSError, ValueError) as error:
        print(f"ERROR: Invalid search report: {sanitized_error(error)}", file=sys.stderr)
        return 2
    by_id = {str(item["note_id"]): item for item in targets}
    progress = ProgressStore(progress_path, events_path, targets)
    for note_id in _verified_output_ids(output_dir):
        if note_id in by_id:
            progress.statuses[note_id] = {"status": "success", "reason": "existing verified output"}
    progress.write()

    target_count = args.target_count or len(targets)
    target_count = min(target_count, len(targets))
    print(
        f"BATCH_TARGETS={len(targets)} required_success={target_count} "
        f"existing_success={progress.success_count()}",
        flush=True,
    )
    if progress.success_count() >= target_count:
        print(f"BATCH_DONE={progress.success_count()}/{len(targets)}", flush=True)
        return 0

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(args.cdp_url)
            if not browser.contexts:
                raise RuntimeError("No authorized browser context is available")
            context = browser.contexts[0]

            keywords = list(dict.fromkeys(
                keyword
                for item in targets
                for keyword in item.get("matched_keywords") or []
                if isinstance(keyword, str) and keyword.strip()
            ))
            for keyword in keywords:
                if progress.success_count() >= target_count:
                    break
                wanted = {
                    note_id for note_id, item in by_id.items()
                    if keyword in (item.get("matched_keywords") or [])
                    and progress.statuses.get(note_id, {}).get("status") != "success"
                }
                if not wanted:
                    continue
                search = context.new_page()
                try:
                    search.goto(_search_url(keyword), wait_until="domcontentloaded", timeout=30_000)
                    media_search._wait_for_search_shell(
                        search, content_type="images", login_timeout=args.login_timeout,
                        headless=False, timeout_seconds=20,
                    )
                    visible = collect_visible_ids(search, scrolls=args.scrolls)
                    available = sorted(wanted & visible)
                    print(f"BATCH_KEYWORD={keyword} wanted={len(wanted)} visible={len(available)}", flush=True)
                    for note_id in available:
                        if progress.success_count() >= target_count:
                            break
                        _attempt_download(
                            context, search, note_id, by_id[note_id], output_dir,
                            progress, keyword, "matched_keyword", args,
                        )
                    for note_id in wanted - visible:
                        if progress.statuses.get(note_id, {}).get("status") != "success":
                            progress.statuses[note_id] = {
                                "status": "not_visible", "keyword": keyword,
                                "reason": "not present in the current dynamic search window",
                            }
                    progress.write()
                except (media_search.SearchRiskControl, media_search.SearchAuthenticationRequired):
                    raise
                except (PlaywrightError, media_search.MediaSearchError, RuntimeError) as error:
                    reason = sanitized_error(error)
                    progress.event(status="keyword_failed", keyword=keyword, reason=reason)
                    print(f"BATCH_KEYWORD_FAIL={keyword} reason={reason}", flush=True)
                finally:
                    search.close()

            remaining = [
                (note_id, item) for note_id, item in by_id.items()
                if progress.statuses.get(note_id, {}).get("status") != "success"
            ]
            remaining.sort(key=lambda pair: int(pair[1].get("likes") or 0), reverse=True)
            for note_id, item in remaining:
                if progress.success_count() >= target_count:
                    break
                last_reason = "no usable recovery query"
                for query, discovery in recovery_queries(item):
                    search = context.new_page()
                    try:
                        search.goto(_search_url(query), wait_until="domcontentloaded", timeout=30_000)
                        media_search._wait_for_search_shell(
                            search, content_type="all", login_timeout=args.login_timeout,
                            headless=False, timeout_seconds=20,
                        )
                        result = _attempt_download(
                            context, search, note_id, item, output_dir,
                            progress, query, discovery, args, missing_is_failure=False,
                        )
                        if result:
                            break
                        last_reason = f"note ID not returned by {discovery} search"
                    except (media_search.SearchRiskControl, media_search.SearchAuthenticationRequired):
                        raise
                    except (PlaywrightError, media_search.MediaSearchError, xiaohongshu.XiaohongshuError, RuntimeError) as error:
                        last_reason = sanitized_error(error)
                    finally:
                        search.close()
                        progress.write()
                        time.sleep(args.delay)
                else:
                    progress.statuses[note_id] = {
                        "status": "not_visible", "reason": last_reason,
                    }
                    progress.event(status="not_visible", note_id=note_id, reason=last_reason)
                    progress.write()
    except (media_search.SearchRiskControl, media_search.SearchAuthenticationRequired) as error:
        reason = sanitized_error(error)
        progress.event(status="blocked", reason=reason)
        progress.write()
        print(f"BATCH_STOP={reason}", flush=True)
        return 3
    except (PlaywrightError, RuntimeError) as error:
        reason = sanitized_error(error)
        progress.event(status="failed", reason=reason)
        progress.write()
        print(f"ERROR: {reason}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        progress.event(status="interrupted", reason="user interrupted")
        progress.write()
        print(f"BATCH_INTERRUPTED={progress.success_count()}/{len(targets)}", flush=True)
        return 130

    progress.write()
    success = progress.success_count()
    print(f"BATCH_DONE={success}/{len(targets)}", flush=True)
    return 0 if success >= target_count else 2


def _attempt_download(
    context: Any,
    search: Any,
    note_id: str,
    item: dict[str, Any],
    output_dir: Path,
    progress: ProgressStore,
    query: str,
    discovery: str,
    args: Any,
    *,
    missing_is_failure: bool = True,
) -> bool:
    try:
        result = _download_visible(
            context, search, note_id, output_dir,
            scrolls=args.scrolls, login_timeout=args.login_timeout,
        )
        if result is None:
            if missing_is_failure:
                reason = "card unloaded before it could be opened"
                progress.statuses[note_id] = {
                    "status": "not_visible", "query": query, "reason": reason,
                }
                progress.event(status="not_visible", note_id=note_id, reason=reason)
                progress.write()
            return False
        progress.statuses[note_id] = {
            "status": "success",
            "query": query,
            "discovery": discovery,
            "title": item.get("title"),
            "likes": item.get("likes"),
            "image_count": len(result.images),
            "directory": str(result.directory),
        }
        progress.event(
            status="success", note_id=note_id, discovery=discovery,
            image_count=len(result.images),
        )
        progress.write()
        print(
            f"BATCH_OK={progress.success_count()}/{len(progress.targets)} "
            f"id={note_id} images={len(result.images)} discovery={discovery}",
            flush=True,
        )
        search.wait_for_timeout(int(args.delay * 1_000))
        return True
    except (media_search.SearchRiskControl, media_search.SearchAuthenticationRequired):
        raise
    except (PlaywrightError, media_search.MediaSearchError, xiaohongshu.XiaohongshuError, RuntimeError) as error:
        reason = sanitized_error(error)
        if missing_is_failure:
            progress.statuses[note_id] = {
                "status": "failed", "query": query, "reason": reason,
            }
            progress.event(status="failed", note_id=note_id, reason=reason)
            progress.write()
            print(f"BATCH_FAIL=id={note_id} reason={reason}", flush=True)
        return False
