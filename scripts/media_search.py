#!/usr/bin/env python3
"""Browser-backed media discovery with explicit metric-quality reporting."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

COUNT_RE = re.compile(r"(?P<number>\d+(?:\.\d+)?)\s*(?P<unit>[万千亿wkmb]?)", re.IGNORECASE)
NOTE_ID_RE = re.compile(r"/(?:explore|discovery/item|search_result)/([0-9a-f]{20,})", re.IGNORECASE)
LOGIN_TEXT = "登录后查看搜索结果"
CARD_SELECTOR = "section.note-item, .note-item"
VERIFICATION_REQUIRED = "Xiaohongshu risk control: CAPTCHA or browser verification required"


class MediaSearchError(RuntimeError):
    """A user-actionable media search failure."""


class SearchAuthenticationRequired(MediaSearchError):
    """The platform requires the user to authenticate in the browser."""


class SearchRiskControl(MediaSearchError):
    """The platform blocked the current browser or network environment."""


@dataclass
class SearchResult:
    platform: str
    note_id: str
    url: str
    title: str
    author: str
    content_type: str
    likes: int | None
    views: int | None
    data_sources: list[str] = field(default_factory=list)
    matched_keywords: list[str] = field(default_factory=list)
    matched: bool = False
    rejection_reasons: list[str] = field(default_factory=list)


@dataclass
class KeywordRun:
    keyword: str
    status: str
    result_count: int
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class SearchCollection:
    results: list[SearchResult]
    keyword_runs: list[KeywordRun]
    status: str
    error: str | None


def parse_compact_count(value: str | None) -> int | None:
    if not value:
        return None
    normalized = value.strip().lower().replace(",", "").replace("+", "")
    if normalized.startswith("-"):
        return None
    match = COUNT_RE.search(normalized)
    if not match:
        return None
    multipliers = {
        "": 1,
        "千": 1_000,
        "k": 1_000,
        "万": 10_000,
        "w": 10_000,
        "m": 1_000_000,
        "亿": 100_000_000,
        "b": 1_000_000_000,
    }
    number = float(match.group("number"))
    return int(number * multipliers[match.group("unit").lower()])


def _canonical_note_url(note_id: str) -> str:
    # Search URLs can contain short-lived access tokens; reports stay token-free.
    return f"https://www.xiaohongshu.com/explore/{note_id}"


def normalize_card(card: dict[str, Any], keyword: str) -> SearchResult | None:
    raw_url = str(card.get("url") or "")
    match = NOTE_ID_RE.search(raw_url)
    if not match:
        return None
    note_id = match.group(1)
    return SearchResult(
        platform="xiaohongshu",
        note_id=note_id,
        url=_canonical_note_url(note_id),
        title=str(card.get("title") or "").strip(),
        author=str(card.get("author") or "").strip(),
        content_type=str(card.get("content_type") or "unknown"),
        likes=parse_compact_count(str(card.get("likes") or "")),
        views=parse_compact_count(str(card.get("views") or "")),
        data_sources=["dom"],
        matched_keywords=[keyword],
    )


def parse_xiaohongshu_search_payload(payload: dict[str, Any], keyword: str) -> list[SearchResult]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    items = data.get("items") or data.get("feeds") or []
    if not isinstance(items, list):
        return []

    results: list[SearchResult] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        note_id = str(item.get("id") or item.get("noteId") or "")
        if not re.fullmatch(r"[0-9a-f]{20,}", note_id, re.IGNORECASE):
            continue
        note = item.get("noteCard") or item.get("note_card") or {}
        if not isinstance(note, dict):
            continue
        user = note.get("user") if isinstance(note.get("user"), dict) else {}
        interact = note.get("interactInfo") or note.get("interact_info") or {}
        if not isinstance(interact, dict):
            interact = {}
        note_type = str(note.get("type") or item.get("modelType") or "").lower()
        content_type = "video" if "video" in note_type else "images"
        likes = (
            interact.get("likedCount")
            or interact.get("liked_count")
            or note.get("likedCount")
            or note.get("liked_count")
        )
        views = next(
            (
                container.get(key)
                for container in (interact, note, item)
                for key in ("viewCount", "view_count", "playCount", "play_count")
                if container.get(key) not in (None, "")
            ),
            None,
        )
        results.append(SearchResult(
            platform="xiaohongshu",
            note_id=note_id,
            url=_canonical_note_url(note_id),
            title=str(note.get("displayTitle") or note.get("display_title") or "").strip(),
            author=str(user.get("nickname") or user.get("nickName") or "").strip(),
            content_type=content_type,
            likes=parse_compact_count(str(likes or "")),
            views=parse_compact_count(str(views or "")),
            data_sources=["page_json"],
            matched_keywords=[keyword],
        ))
    return results


def merge_results(results: list[SearchResult]) -> list[SearchResult]:
    merged: dict[str, SearchResult] = {}
    for result in results:
        existing = merged.get(result.note_id)
        if not existing:
            merged[result.note_id] = result
            continue
        existing.matched_keywords = sorted(set(existing.matched_keywords + result.matched_keywords))
        existing.data_sources = sorted(set(existing.data_sources + result.data_sources))
        structured = "page_json" in result.data_sources
        if result.title and (structured or not existing.title):
            existing.title = result.title
        if result.author and (structured or not existing.author):
            existing.author = result.author
        if structured and result.content_type in {"images", "video"}:
            existing.content_type = result.content_type
        if existing.likes is None or (result.likes is not None and result.likes > existing.likes):
            existing.likes = result.likes
        if existing.views is None or (result.views is not None and result.views > existing.views):
            existing.views = result.views
    return list(merged.values())


def apply_thresholds(
    results: list[SearchResult],
    *,
    min_views: int,
    min_likes: int,
    missing_metric_policy: str,
) -> None:
    for result in results:
        reasons: list[str] = []
        for name, value, minimum in (
            ("views", result.views, min_views),
            ("likes", result.likes, min_likes),
        ):
            if minimum <= 0:
                continue
            if value is None:
                if missing_metric_policy == "reject":
                    reasons.append(f"{name}_unavailable")
            elif value < minimum:
                reasons.append(f"{name}_below_{minimum}")
        result.rejection_reasons = reasons
        result.matched = not reasons


def _browser_channel(requested: str | None) -> str | None:
    if requested == "chromium":
        return None
    if requested:
        return requested
    if os.name == "nt":
        return "msedge"
    if shutil.which("google-chrome") or shutil.which("google-chrome-stable"):
        return "chrome"
    if shutil.which("microsoft-edge") or shutil.which("microsoft-edge-stable"):
        return "msedge"
    return None


def detect_blocked_page(url: str, title: str, body_text: str) -> str | None:
    candidates = [url]
    if title.startswith("Loading http"):
        candidates.append(title.removeprefix("Loading ").strip())
    for candidate in candidates:
        parsed = urlparse(candidate)
        if parsed.path.endswith("/website-login/error"):
            query = parse_qs(parsed.query)
            code = (query.get("error_code") or ["unknown"])[-1]
            message = unquote((query.get("error_msg") or ["platform risk control"])[-1])
            return f"Xiaohongshu risk control ({code}): {message}"
    lowered = body_text.lower()
    if "ip at risk" in lowered or "error_code=300012" in lowered:
        return "Xiaohongshu risk control (300012): IP at risk"
    challenge_markers = ("安全验证", "请完成验证", "图形验证码", "滑块验证", "captcha")
    parsed_url = urlparse(url)
    if (
        any(marker in lowered for marker in challenge_markers)
        or any(marker in parsed_url.path.lower() for marker in ("captcha", "verify", "challenge"))
    ):
        return VERIFICATION_REQUIRED
    return None


def _raise_if_blocked(page: Any) -> None:
    reason = detect_blocked_page(page.url, page.title(), page.locator("body").inner_text())
    if reason:
        raise SearchRiskControl(reason)


def _wait_for_login(page: Any, *, timeout_seconds: int, headless: bool) -> None:
    body = page.locator("body")
    body_text = body.inner_text()
    blocked_reason = detect_blocked_page(page.url, page.title(), body_text)
    verification_required = blocked_reason == VERIFICATION_REQUIRED
    if blocked_reason and not verification_required:
        raise SearchRiskControl(blocked_reason)
    login_required = LOGIN_TEXT in body_text or "新用户可直接登录" in body_text
    if not login_required and not verification_required:
        return
    if headless or timeout_seconds <= 0:
        if verification_required:
            raise SearchRiskControl(
                f"{VERIFICATION_REQUIRED}. Re-run headed and complete it manually."
            )
        raise SearchAuthenticationRequired(
            "Xiaohongshu search requires login. Re-run without --headless and "
            "authenticate in the opened or connected authorized browser."
        )
    prompt = "browser verification" if verification_required else "login"
    marker = "VERIFICATION_REQUIRED" if verification_required else "AUTH_REQUIRED"
    print(
        f"{marker}: Complete Xiaohongshu {prompt} in the opened browser "
        f"within {timeout_seconds} seconds.",
        flush=True,
    )
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        page.wait_for_timeout(1_000)
        current_text = body.inner_text()
        current_reason = detect_blocked_page(page.url, page.title(), current_text)
        if current_reason and current_reason != VERIFICATION_REQUIRED:
            raise SearchRiskControl(current_reason)
        login_still_required = LOGIN_TEXT in current_text or "新用户可直接登录" in current_text
        verification_still_required = current_reason == VERIFICATION_REQUIRED
        if not login_still_required and not verification_still_required:
            if login_required:
                page.reload(wait_until="domcontentloaded")
            return
    if verification_required:
        raise SearchRiskControl("Timed out waiting for manual Xiaohongshu browser verification")
    raise SearchAuthenticationRequired("Timed out waiting for Xiaohongshu browser login")


def _visible_locator(page: Any, selector: str, label: str) -> Any | None:
    direct = page.locator(selector)
    for index in range(direct.count()):
        candidate = direct.nth(index)
        if candidate.is_visible():
            return candidate
    by_text = page.get_by_text(label, exact=True)
    for index in range(by_text.count()):
        candidate = by_text.nth(index)
        if candidate.is_visible():
            return candidate
    return None


def _wait_for_search_shell(
    page: Any,
    *,
    content_type: str,
    login_timeout: int,
    headless: bool,
    timeout_seconds: int = 15,
) -> None:
    label = {"images": "图文", "video": "视频"}.get(content_type, "全部")
    selector = {"images": "#image, #note", "video": "#video"}.get(content_type, "#all")
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        _wait_for_login(page, timeout_seconds=login_timeout, headless=headless)
        if page.locator(CARD_SELECTOR).count() or _visible_locator(page, selector, label):
            return
        page.wait_for_timeout(500)
    _raise_if_blocked(page)
    raise MediaSearchError(
        f"Xiaohongshu search page did not become ready within {timeout_seconds} seconds"
    )


def _select_content_type(page: Any, content_type: str) -> None:
    selector = {"images": "#image, #note", "video": "#video"}.get(content_type)
    if not selector:
        return
    label = {"images": "图文", "video": "视频"}[content_type]
    locator = _visible_locator(page, selector, label)
    if locator is None:
        _raise_if_blocked(page)
        raise MediaSearchError(f"Xiaohongshu {content_type} filter was not found")
    locator.click()


def _content_filter_active(page: Any, content_type: str) -> bool:
    selector = {"images": "#image, #note", "video": "#video"}.get(content_type)
    if not selector:
        return True
    label = {"images": "图文", "video": "视频"}[content_type]
    locator = _visible_locator(page, selector, label)
    if locator is None:
        return False
    return bool(locator.evaluate(
        """element => {
          const classes = element.className?.toString().toLowerCase() || '';
          return element.getAttribute('aria-selected') === 'true'
            || element.getAttribute('data-state') === 'active'
            || /(^|\\s)(active|selected)($|\\s)/.test(classes);
        }"""
    ))


def _wait_for_result_cards(
    page: Any,
    *,
    content_type: str,
    page_json_results: list[SearchResult],
    login_timeout: int,
    headless: bool,
    timeout_seconds: int = 15,
) -> bool:
    deadline = time.monotonic() + timeout_seconds
    locally_filterable = False
    while time.monotonic() < deadline:
        _wait_for_login(page, timeout_seconds=login_timeout, headless=headless)
        cards = _extract_visible_cards(page)
        eligible = (
            cards
            if content_type == "all"
            else [card for card in cards if card.get("content_type") == content_type]
        )
        json_eligible = (
            page_json_results
            if content_type == "all"
            else [result for result in page_json_results if result.content_type == content_type]
        )
        if eligible or json_eligible:
            if _content_filter_active(page, content_type):
                return True
            locally_filterable = True
        page.wait_for_timeout(500)
    _raise_if_blocked(page)
    if locally_filterable:
        return False
    raise MediaSearchError(
        f"No Xiaohongshu result cards appeared within {timeout_seconds} seconds"
    )


def _extract_visible_cards(page: Any) -> list[dict[str, Any]]:
    return page.evaluate(
        """() => {
          const noteId = /\\/(?:explore|discovery\\/item|search_result)\\/([0-9a-f]{20,})/i;
          const anchors = [...document.querySelectorAll('a[href]')].filter(a => noteId.test(a.href));
          const seen = new Set();
          return anchors.flatMap(anchor => {
            const id = anchor.href.match(noteId)?.[1];
            if (!id || seen.has(id)) return [];
            const card = anchor.closest('section.note-item, .note-item, [data-note-id]') || anchor.parentElement;
            if (!card) return [];
            seen.add(id);
            const pick = selector => card.querySelector(selector)?.textContent?.trim() || '';
            const title = pick('.title span, .title, [class*="title"]');
            const author = pick('.author-wrapper .name, .author .name, [class*="author"] [class*="name"]');
            const likes = pick('.like-wrapper .count, [class*="like"] [class*="count"]');
            const views = pick(
              '.view-wrapper .count, [class*="view"] [class*="count"], '
              + '.play-count, [class*="play-count"], [data-metric="views"]'
            );
            const isVideo = Boolean(card.querySelector('video, .play-icon, [class*="play-icon"]'));
            return [{
              url: anchor.href,
              title,
              author,
              likes,
              views,
              text: card.innerText || '',
              content_type: isVideo ? 'video' : 'images',
            }];
          });
        }"""
    )


def _collect_keyword(
    page: Any,
    keyword: str,
    *,
    content_type: str,
    max_results: int,
    scrolls: int,
    login_timeout: int,
    headless: bool,
) -> tuple[list[SearchResult], list[str]]:
    try:
        from playwright.sync_api import Error as PlaywrightError
    except ImportError as error:
        raise MediaSearchError("Playwright is missing; install requirements.txt") from error

    page_json_results: list[SearchResult] = []
    capture_warnings: list[str] = []

    def capture_search_response(response: Any) -> None:
        response_url = response.url.lower()
        content_type_header = response.headers.get("content-type", "").lower()
        if (
            response.request.resource_type not in {"xhr", "fetch"}
            or "/api/sns/web/" not in response_url
            or "search" not in response_url
            or "json" not in content_type_header
        ):
            return
        try:
            payload = response.json()
        except PlaywrightError as error:
            capture_warnings.append(f"Could not read page search JSON: {error}")
            return
        if isinstance(payload, dict):
            page_json_results.extend(parse_xiaohongshu_search_payload(payload, keyword))

    page.on("response", capture_search_response)
    url = (
        "https://www.xiaohongshu.com/search_result/"
        f"?keyword={quote(keyword)}&source=web_search_result_notes"
    )
    try:
        page.goto(url, wait_until="domcontentloaded")
        _wait_for_search_shell(
            page,
            content_type=content_type,
            login_timeout=login_timeout,
            headless=headless,
        )
        _select_content_type(page, content_type)
        filter_confirmed = _wait_for_result_cards(
            page,
            content_type=content_type,
            page_json_results=page_json_results,
            login_timeout=login_timeout,
            headless=headless,
        )
        if not filter_confirmed:
            capture_warnings.append(
                "Xiaohongshu content-filter activation could not be confirmed; "
                f"{content_type} results were filtered locally from page JSON and DOM cards."
            )

        collected: list[SearchResult] = []
        for scroll_index in range(scrolls + 1):
            collected.extend(
                result
                for card in _extract_visible_cards(page)
                if (result := normalize_card(card, keyword))
                and (content_type == "all" or result.content_type == content_type)
            )
            if scroll_index < scrolls:
                page.mouse.wheel(0, 2_000)
                page.wait_for_timeout(1_200)
        page.wait_for_timeout(500)
        collected.extend(
            result
            for result in page_json_results
            if content_type == "all" or result.content_type == content_type
        )
        merged = merge_results(collected)[:max_results]
        if not merged:
            _raise_if_blocked(page)
            body_text = page.locator("body").inner_text()
            if LOGIN_TEXT in body_text or "新用户可直接登录" in body_text:
                raise SearchAuthenticationRequired("Xiaohongshu login expired while collecting results")
            raise MediaSearchError(
                "No Xiaohongshu results were found in page JSON or visible cards. The page layout "
                "may have changed, the keyword may have no results, or platform risk control may be active."
            )
        return merged, capture_warnings
    finally:
        page.remove_listener("response", capture_search_response)


def collect_xiaohongshu(
    keywords: list[str],
    *,
    browser_profile: Path,
    browser_channel: str | None,
    headless: bool,
    login_timeout: int,
    content_type: str,
    max_results: int,
    scrolls: int,
    cdp_url: str | None,
) -> SearchCollection:
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise MediaSearchError("Playwright is missing; install requirements.txt") from error

    if not cdp_url:
        browser_profile.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright:
            cdp_browser = None
            created_page = False
            if cdp_url:
                cdp_browser = playwright.chromium.connect_over_cdp(cdp_url)
                if not cdp_browser.contexts:
                    raise MediaSearchError(f"No browser context is available at {cdp_url}")
                context = cdp_browser.contexts[0]
            else:
                context = playwright.chromium.launch_persistent_context(
                    str(browser_profile),
                    channel=_browser_channel(browser_channel),
                    headless=headless,
                    viewport={"width": 1440, "height": 1000},
                )
            try:
                if cdp_url:
                    page = context.new_page()
                    created_page = True
                else:
                    page = context.pages[0] if context.pages else context.new_page()
                found: list[SearchResult] = []
                keyword_runs: list[KeywordRun] = []
                stopping_error: MediaSearchError | None = None
                stopping_status = ""
                for index, keyword in enumerate(keywords):
                    print(f"SEARCH_KEYWORD={keyword}", flush=True)
                    try:
                        keyword_results, warnings = _collect_keyword(
                            page,
                            keyword,
                            content_type=content_type,
                            max_results=max_results,
                            scrolls=scrolls,
                            login_timeout=login_timeout,
                            headless=headless,
                        )
                    except SearchAuthenticationRequired as error:
                        stopping_error = error
                        stopping_status = "authentication_required"
                    except SearchRiskControl as error:
                        stopping_error = error
                        stopping_status = "risk_control"
                    except MediaSearchError as error:
                        keyword_runs.append(KeywordRun(keyword, "failed", 0, str(error)))
                        continue
                    if stopping_error:
                        keyword_runs.append(KeywordRun(keyword, stopping_status, 0, str(stopping_error)))
                        keyword_runs.extend(
                            KeywordRun(skipped, "not_attempted", 0, f"Stopped after {stopping_status}")
                            for skipped in keywords[index + 1:]
                        )
                        break
                    found.extend(keyword_results)
                    keyword_runs.append(
                        KeywordRun(keyword, "complete", len(keyword_results), warnings=warnings)
                    )

                completed = sum(run.status == "complete" for run in keyword_runs)
                errors = [run for run in keyword_runs if run.status not in {"complete", "not_attempted"}]
                if completed and errors:
                    status = "partial"
                elif errors:
                    status = errors[0].status
                else:
                    status = "complete"
                return SearchCollection(
                    results=merge_results(found),
                    keyword_runs=keyword_runs,
                    status=status,
                    error=errors[0].error if errors else None,
                )
            finally:
                if created_page:
                    page.close()
                elif not cdp_url:
                    context.close()
    except PlaywrightError as error:
        raise MediaSearchError(f"Browser automation failed: {error}") from error


def build_report(
    *,
    platform: str,
    keywords: list[str],
    content_type: str,
    min_views: int,
    min_likes: int,
    missing_metric_policy: str,
    results: list[SearchResult],
    keyword_runs: list[KeywordRun] | None = None,
    status: str = "complete",
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "platform": platform,
        "status": status,
        "error": error,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "query": {
            "keywords": keywords,
            "content_type": content_type,
            "min_views": min_views,
            "min_likes": min_likes,
            "missing_metric_policy": missing_metric_policy,
        },
        "keyword_runs": [asdict(run) for run in keyword_runs or []],
        "metric_availability": {
            "views": any(result.views is not None for result in results),
            "likes": any(result.likes is not None for result in results),
        },
        "summary": {
            "unique_results": len(results),
            "matched_results": sum(result.matched for result in results),
            "missing_views": sum(result.views is None for result in results),
            "missing_likes": sum(result.likes is None for result in results),
            "keywords_completed": sum(run.status == "complete" for run in keyword_runs or []),
            "keywords_total": len(keywords),
        },
        "results": [asdict(result) for result in results],
    }


def write_report(report: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = output_dir / f"search-results-{stamp}.json"
    csv_path = output_dir / f"search-results-{stamp}.csv"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as output:
        fields = (
            "platform", "note_id", "title", "author", "content_type", "likes", "views",
            "data_sources", "matched_keywords", "matched", "rejection_reasons", "url",
        )
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for result in report["results"]:
            row = {field: result.get(field) for field in fields}
            row["data_sources"] = "|".join(result["data_sources"])
            row["matched_keywords"] = "|".join(result["matched_keywords"])
            row["rejection_reasons"] = "|".join(result["rejection_reasons"])
            row = {key: _csv_safe(value) for key, value in row.items()}
            writer.writerow(row)
    return json_path, csv_path


def _csv_safe(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def run_search(args: Any) -> int:
    keywords = list(dict.fromkeys(keyword.strip() for keyword in args.keywords if keyword.strip()))
    if not keywords:
        raise SystemExit("At least one non-empty keyword is required")
    results: list[SearchResult] = []
    keyword_runs: list[KeywordRun] = []
    status = "complete"
    error_message = None
    try:
        if args.platform != "xiaohongshu":
            raise MediaSearchError(f"Unsupported search platform: {args.platform}")
        collection = collect_xiaohongshu(
            keywords,
            browser_profile=args.browser_profile.expanduser().resolve(),
            browser_channel=args.browser_channel,
            headless=args.headless,
            login_timeout=args.login_timeout,
            content_type=args.content_type,
            max_results=args.max_results,
            scrolls=args.scrolls,
            cdp_url=args.cdp_url,
        )
        results = collection.results
        keyword_runs = collection.keyword_runs
        status = collection.status
        error_message = collection.error
        apply_thresholds(
            results,
            min_views=args.min_views,
            min_likes=args.min_likes,
            missing_metric_policy=args.missing_metric_policy,
        )
    except SearchAuthenticationRequired as error:
        status = "authentication_required"
        error_message = str(error)
    except SearchRiskControl as error:
        status = "risk_control"
        error_message = str(error)
    except MediaSearchError as error:
        status = "failed"
        error_message = str(error)

    if status != "complete" and not keyword_runs:
        keyword_runs = [KeywordRun(keywords[0], status, 0, error_message)]
        keyword_runs.extend(
            KeywordRun(keyword, "not_attempted", 0, f"Stopped after {status}")
            for keyword in keywords[1:]
        )

    report = build_report(
        platform=args.platform,
        keywords=keywords,
        content_type=args.content_type,
        min_views=args.min_views,
        min_likes=args.min_likes,
        missing_metric_policy=args.missing_metric_policy,
        results=results,
        keyword_runs=keyword_runs,
        status=status,
        error=error_message,
    )
    json_path, csv_path = write_report(report, args.output_dir.expanduser().resolve())
    print(f"SEARCH_STATUS={status}")
    print(f"SEARCH_RESULTS={json_path}")
    print(f"SEARCH_RESULTS_CSV={csv_path}")
    print(f"RESULT_COUNT={len(results)}")
    print(f"MATCHED_COUNT={report['summary']['matched_results']}")
    if error_message:
        print(f"ERROR: {error_message}")
    return 0 if status == "complete" else 3
