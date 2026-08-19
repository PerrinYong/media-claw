#!/usr/bin/env python3
"""Download Xiaohongshu image posts from their public source assets."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

XIAOHONGSHU_HOSTS = ("xiaohongshu.com", "xhslink.com")
XIAOHONGSHU_CDN_HOST = "xhscdn.com"
NOTE_ID_RE = re.compile(r"/(?:explore|discovery/item)/([0-9a-zA-Z]{20,})")
INITIAL_STATE_RE = re.compile(r"window\.__INITIAL_STATE__\s*=")
INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BROWSER_NOTE_STATE_SCRIPT = """id => {
  const n = window.__INITIAL_STATE__?.note?.noteDetailMap?.[id]?.note || {};
  const clean = {};
  clean[id] = {note: {
    noteId: n.noteId || id,
    title: n.title || '',
    desc: n.desc || '',
    user: {nickname: n.user?.nickname || '', userId: n.user?.userId || ''},
    tagList: (n.tagList || []).map(tag => ({name: tag?.name || ''})),
    imageList: (n.imageList || []).map(image => ({
      width: image?.width,
      height: image?.height,
      urlDefault: String(image?.urlDefault || ''),
      infoList: (image?.infoList || []).map(info => ({
        imageScene: String(info?.imageScene || ''),
        url: String(info?.url || ''),
      })),
    })),
  }};
  return JSON.stringify({note: {noteDetailMap: clean}});
}"""


class XiaohongshuError(RuntimeError):
    """A user-actionable Xiaohongshu extraction or download failure."""


@dataclass(frozen=True)
class XiaohongshuImage:
    url: str
    width: int | None
    height: int | None


@dataclass(frozen=True)
class XiaohongshuPost:
    note_id: str
    canonical_url: str
    title: str
    description: str
    author: str
    author_id: str
    tags: list[str]
    images: list[XiaohongshuImage]


@dataclass(frozen=True)
class XiaohongshuDownload:
    directory: Path
    images: list[Path]
    metadata: Path
    description: Path


def is_xiaohongshu_host(host: str | None) -> bool:
    normalized = (host or "").lower().rstrip(".")
    return any(normalized == suffix or normalized.endswith(f".{suffix}") for suffix in XIAOHONGSHU_HOSTS)


def _is_xiaohongshu_cdn(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "https"
        and (host == XIAOHONGSHU_CDN_HOST or host.endswith(f".{XIAOHONGSHU_CDN_HOST}"))
    )


def _normalized_xiaohongshu_cdn_url(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and (host == XIAOHONGSHU_CDN_HOST or host.endswith(f".{XIAOHONGSHU_CDN_HOST}")):
        url = parsed._replace(scheme="https").geturl()
    return url if _is_xiaohongshu_cdn(url) else None


def _canonical_note_url(note_id: str) -> str:
    return f"https://www.xiaohongshu.com/explore/{note_id}"


def _extract_braced_object(source: str, start: int) -> str:
    opening = source.find("{", start)
    if opening < 0:
        raise XiaohongshuError("Xiaohongshu page did not contain an initial-state object")

    depth = 0
    quote = ""
    escaped = False
    for index in range(opening, len(source)):
        char = source[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in {'"', "'", "`"}:
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening:index + 1]
    raise XiaohongshuError("Xiaohongshu initial-state object was incomplete")


def extract_initial_state(webpage: str) -> dict[str, Any]:
    marker = INITIAL_STATE_RE.search(webpage)
    if not marker:
        raise XiaohongshuError(
            "Xiaohongshu page data was unavailable; log in with authorized browser cookies "
            "or resolve any risk-control prompt in the browser"
        )

    from yt_dlp.utils import js_to_json

    source = _extract_braced_object(webpage, marker.end())
    try:
        state = json.loads(js_to_json(source))
    except json.JSONDecodeError as error:
        raise XiaohongshuError(f"Could not parse Xiaohongshu page data: {error}") from error
    if not isinstance(state, dict):
        raise XiaohongshuError("Xiaohongshu page data had an unexpected shape")
    return state


def _source_image_url(image: dict[str, Any]) -> str | None:
    # urlDefault is the note's source image asset; urlPre is only the preview rendition.
    for key in ("urlDefault", "url_default"):
        candidate = image.get(key)
        if isinstance(candidate, str) and (normalized := _normalized_xiaohongshu_cdn_url(candidate)):
            return normalized

    info_list = image.get("infoList") or image.get("info_list") or []
    if not isinstance(info_list, list):
        return None
    for item in info_list:
        if not isinstance(item, dict):
            continue
        scene = item.get("imageScene") or item.get("image_scene")
        if scene != "WB_DFT":
            continue
        candidate = item.get("url")
        if isinstance(candidate, str) and (normalized := _normalized_xiaohongshu_cdn_url(candidate)):
            return normalized
    return None


def extract_post(webpage: str, canonical_url: str) -> XiaohongshuPost:
    state = extract_initial_state(webpage)
    note_map = (state.get("note") or {}).get("noteDetailMap") or {}
    if not isinstance(note_map, dict) or not note_map:
        raise XiaohongshuError("No public note was found; it may be private, deleted, or unavailable")

    url_match = NOTE_ID_RE.search(canonical_url)
    note_id = url_match.group(1) if url_match else ""
    entry = note_map.get(note_id) if note_id else None
    if not isinstance(entry, dict):
        entry = next((value for value in note_map.values() if isinstance(value, dict)), None)
    note = entry.get("note") if entry else None
    if not isinstance(note, dict):
        raise XiaohongshuError("Xiaohongshu note metadata had an unexpected shape")

    note_id = str(note.get("noteId") or note.get("note_id") or note_id)
    if not note_id:
        raise XiaohongshuError("Could not determine the Xiaohongshu note ID")

    images: list[XiaohongshuImage] = []
    seen_urls: set[str] = set()
    image_list = note.get("imageList") or note.get("image_list") or []
    if isinstance(image_list, list):
        for image in image_list:
            if not isinstance(image, dict):
                continue
            url = _source_image_url(image)
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            images.append(XiaohongshuImage(
                url=url,
                width=image.get("width") if isinstance(image.get("width"), int) else None,
                height=image.get("height") if isinstance(image.get("height"), int) else None,
            ))
    if not images:
        raise XiaohongshuError("This note did not expose any downloadable source images")

    user = note.get("user") if isinstance(note.get("user"), dict) else {}
    tag_list = note.get("tagList") or note.get("tag_list") or []
    tags = [
        str(tag.get("name"))
        for tag in tag_list
        if isinstance(tag, dict) and tag.get("name")
    ] if isinstance(tag_list, list) else []
    description = str(note.get("desc") or "").strip()
    title = str(note.get("title") or "").strip() or description.splitlines()[0][:80] or note_id
    return XiaohongshuPost(
        note_id=note_id,
        canonical_url=_canonical_note_url(note_id),
        title=title,
        description=description,
        author=str(user.get("nickname") or "").strip(),
        author_id=str(user.get("userId") or user.get("user_id") or "").strip(),
        tags=tags,
        images=images,
    )


def _safe_name(value: str, limit: int = 120) -> str:
    value = INVALID_FILENAME_RE.sub("_", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    return value[:limit].rstrip(" .") or "xiaohongshu"


def _image_extension(content_type: str, first_chunk: bytes, url: str) -> str:
    content_type = content_type.partition(";")[0].strip().lower()
    known_types = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/avif": ".avif",
        "image/heic": ".heic",
    }
    if content_type in known_types:
        return known_types[content_type]
    if first_chunk.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if first_chunk.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if first_chunk.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if first_chunk.startswith(b"RIFF") and first_chunk[8:12] == b"WEBP":
        return ".webp"
    if first_chunk[4:12] in {b"ftypavif", b"ftypavis"}:
        return ".avif"
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".heic"} else ".jpg"


def _download_image(ydl: Any, image: XiaohongshuImage, directory: Path, index: int, overwrite: bool) -> Path:
    existing = sorted(path for path in directory.glob(f"{index:02d}.*") if path.suffix != ".part")
    if existing and not overwrite:
        return existing[0]

    from yt_dlp.networking import Request

    part_path = directory / f"{index:02d}.part"
    complete = False
    try:
        request = Request(image.url, headers={"Referer": "https://www.xiaohongshu.com/", "User-Agent": USER_AGENT})
        with ydl.urlopen(request) as response, part_path.open("wb") as output:
            first_chunk = response.read(64 * 1024)
            if not first_chunk:
                raise XiaohongshuError(f"Image {index} returned an empty response")
            content_type = response.headers.get("Content-Type", "")
            if content_type.partition(";")[0].strip().lower() in {"text/html", "application/json"}:
                raise XiaohongshuError(f"Image {index} returned a non-image response ({content_type})")
            output.write(first_chunk)
            while chunk := response.read(64 * 1024):
                output.write(chunk)
        extension = _image_extension(content_type, first_chunk, image.url)
        final_path = directory / f"{index:02d}{extension}"
        if overwrite:
            for old_path in existing:
                old_path.unlink()
        part_path.replace(final_path)
        complete = True
        return final_path
    finally:
        if not complete:
            part_path.unlink(missing_ok=True)


def _save_image_post(ydl: Any, post: XiaohongshuPost, output_dir: Path, overwrite: bool) -> XiaohongshuDownload:
    directory = output_dir / f"{_safe_name(post.title)} [{post.note_id}]"
    directory.mkdir(parents=True, exist_ok=True)
    paths = [
        _download_image(ydl, image, directory, index, overwrite)
        for index, image in enumerate(post.images, start=1)
    ]

    description_path = directory / "description.txt"
    description_path.write_text(post.description, encoding="utf-8")
    metadata_path = directory / "note.json"
    metadata = {
        "schema_version": 1,
        "platform": "xiaohongshu",
        "id": post.note_id,
        "source_url": post.canonical_url,
        "canonical_url": post.canonical_url,
        "title": post.title,
        "description": post.description,
        "author": post.author,
        "author_id": post.author_id,
        "tags": post.tags,
        "content_type": "image_post",
        "image_count": len(paths),
        "watermark_free": True,
        "asset_selection": "urlDefault source assets from public note metadata",
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
        "images": [
            {
                "index": index,
                "file": path.name,
                "source_url": image.url,
                "width": image.width,
                "height": image.height,
            }
            for index, (path, image) in enumerate(zip(paths, post.images), start=1)
        ],
    }
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return XiaohongshuDownload(directory, paths, metadata_path, description_path)


def download_image_post_from_webpage(
    webpage: str,
    canonical_url: str,
    output_dir: Path,
    *,
    overwrite: bool = False,
) -> XiaohongshuDownload:
    """Save a note already loaded by an authorized browser without importing its cookies."""
    from yt_dlp import YoutubeDL

    post = extract_post(webpage, canonical_url)
    with YoutubeDL({"quiet": True, "noprogress": True}) as ydl:
        return _save_image_post(ydl, post, output_dir, overwrite)


def download_image_post_from_browser_page(
    page: Any,
    output_dir: Path,
    *,
    overwrite: bool = False,
) -> XiaohongshuDownload:
    """Project a loaded authorized detail page to public note fields and save it."""
    url_match = NOTE_ID_RE.search(page.url)
    if not url_match:
        raise XiaohongshuError("The browser is not showing a Xiaohongshu note detail page")
    note_id = url_match.group(1)
    state_json = page.evaluate(BROWSER_NOTE_STATE_SCRIPT, note_id)
    if not isinstance(state_json, str) or not state_json.startswith("{"):
        raise XiaohongshuError("The browser detail page did not expose serializable note metadata")
    return download_image_post_from_webpage(
        f"window.__INITIAL_STATE__ = {state_json};",
        page.url,
        output_dir,
        overwrite=overwrite,
    )


def download_image_post(
    url: str,
    output_dir: Path,
    *,
    cookies_from_browser: str | None = None,
    cookies_file: Path | None = None,
    overwrite: bool = False,
) -> XiaohongshuDownload:
    from yt_dlp import YoutubeDL
    from yt_dlp.networking import Request
    from yt_dlp.networking.exceptions import RequestError
    from yt_dlp.utils import DownloadError

    options: dict[str, Any] = {"quiet": True, "noprogress": True}
    if cookies_from_browser:
        options["cookiesfrombrowser"] = (cookies_from_browser,)
    if cookies_file:
        options["cookiefile"] = str(cookies_file)

    try:
        with YoutubeDL(options) as ydl:
            request = Request(url, headers={"User-Agent": USER_AGENT})
            with ydl.urlopen(request) as response:
                canonical_url = response.url
                webpage = response.read().decode("utf-8", errors="replace")
            if not is_xiaohongshu_host(urlparse(canonical_url).hostname):
                raise XiaohongshuError(f"Share link redirected outside Xiaohongshu: {canonical_url}")
            post = extract_post(webpage, canonical_url)
            return _save_image_post(ydl, post, output_dir, overwrite)
    except (RequestError, DownloadError) as error:
        raise XiaohongshuError(f"Xiaohongshu request failed: {error}") from error
