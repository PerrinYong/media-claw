#!/usr/bin/env python3
"""Collect authorized media posts locally with yt-dlp and optional transcription."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

if __package__:
    from .media_search import run_search
    from .verify_outputs import run_verify
    from .xiaohongshu import XiaohongshuError, download_image_post, is_xiaohongshu_host
    from .xiaohongshu_batch import run_batch
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from media_search import run_search
    from verify_outputs import run_verify
    from xiaohongshu import XiaohongshuError, download_image_post, is_xiaohongshu_host
    from xiaohongshu_batch import run_batch

MEDIA_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".m4a", ".mp3", ".opus", ".ogg", ".wav", ".flac"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}


def metric_threshold(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if not 0 <= parsed <= 1_000_000_000:
        raise argparse.ArgumentTypeError("must be between 0 and 1000000000")
    return parsed


def nonnegative_seconds(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number") from error
    if not 0 <= parsed <= 60:
        raise argparse.ArgumentTypeError("must be between 0 and 60")
    return parsed


def validate_url(url: str) -> None:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SystemExit("URL must be an absolute http(s) URL")


def detect_platform(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host == "b23.tv" or host.endswith(".bilibili.com"):
        return "bilibili"
    if host == "youtu.be" or host.endswith(".youtube.com"):
        return "youtube"
    if is_xiaohongshu_host(host):
        return "xiaohongshu"
    return "generic"


def yt_dlp_command() -> list[str]:
    executable = shutil.which("yt-dlp")
    if executable:
        return [executable]
    check = subprocess.run([sys.executable, "-c", "import yt_dlp"], capture_output=True, text=True)
    if check.returncode == 0:
        return [sys.executable, "-m", "yt_dlp"]
    raise SystemExit("yt-dlp is missing; install requirements.txt")


def runtime_args(url: str, youtube_ejs: bool = False) -> list[str]:
    result: list[str] = []
    if detect_platform(url) == "youtube" and shutil.which("node"):
        result += ["--js-runtimes", "node"]
    if detect_platform(url) == "youtube" and youtube_ejs:
        result += ["--remote-components", "ejs:github"]
    return result


def safe_command(command: list[str], cookies_file: Path | None) -> str:
    secret = str(cookies_file.resolve()) if cookies_file else None
    printable = ["<cookies-file>" if secret and item == secret else item for item in command]
    return subprocess.list2cmdline(printable)


def authentication_args(args: argparse.Namespace) -> list[str]:
    result: list[str] = []
    if args.cookies_from_browser:
        result += ["--cookies-from-browser", args.cookies_from_browser]
    if args.cookies_file:
        cookies = args.cookies_file.resolve()
        if not cookies.is_file():
            raise SystemExit(f"Cookies file not found: {cookies}")
        result += ["--cookies", str(cookies)]
    return result


def resolved_cookies_file(args: argparse.Namespace) -> Path | None:
    if not args.cookies_file:
        return None
    cookies = args.cookies_file.resolve()
    if not cookies.is_file():
        raise SystemExit(f"Cookies file not found: {cookies}")
    return cookies


def inspect(url: str, args: argparse.Namespace) -> int:
    command = yt_dlp_command() + [
        "--simulate", "--no-playlist", "--ignore-no-formats-error",
        "--print", "PLATFORM=%(extractor_key)s",
        "--print", "TITLE=%(title)s", "--print", "ID=%(id)s",
        "--print", "DURATION=%(duration_string)s", "--print", "UPLOADER=%(uploader|)s",
        "--print", "SELECTED_FORMAT=%(format_id)s %(resolution)s %(vcodec)s/%(acodec)s",
        *runtime_args(url, args.youtube_ejs), *authentication_args(args), url,
    ]
    print("COMMAND:", safe_command(command, args.cookies_file), flush=True)
    return subprocess.run(command).returncode


def ffprobe(path: Path) -> dict[str, object]:
    executable = shutil.which("ffprobe")
    if not executable:
        raise RuntimeError("ffprobe is missing")
    command = [
        executable, "-v", "error", "-show_entries",
        "format=duration,size,format_name:stream=index,codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json", str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "ffprobe failed")
    return json.loads(result.stdout)


def resolve_download_kind(args: argparse.Namespace) -> str:
    platform = detect_platform(args.url)
    kind = args.kind
    if kind == "auto":
        kind = "images" if platform == "xiaohongshu" and args.images_only else "video"
    return kind


def build_download_command(args: argparse.Namespace, output_dir: Path) -> tuple[list[str], str]:
    kind = resolve_download_kind(args)
    command = yt_dlp_command() + [
        "--newline", "--windows-filenames", "--trim-filenames", "180",
        "--force-overwrites" if args.overwrite else "--no-overwrites",
        "--paths", str(output_dir),
        "--output", "%(title).160B [%(id)s].%(ext)s",
        "--print", "after_move:MEDIA_CLAW_FILE=%(filepath)s",
        "--yes-playlist" if args.playlist else "--no-playlist",
    ]
    if kind == "images":
        command += ["--skip-download", "--ignore-no-formats-error", "--write-all-thumbnails", "--convert-thumbnails", "jpg", "--write-info-json", "--write-description"]
    else:
        selector = f"bv*[height<={args.max_height}]+ba/b[height<={args.max_height}]/bv*+ba/b" if args.max_height else "bv*+ba/b"
        command += ["--format", selector, "--merge-output-format", "mp4", "--remux-video", "mp4"]
        if args.thumbnail:
            command += ["--write-thumbnail", "--convert-thumbnails", "jpg"]
        if args.subtitles:
            command += ["--write-subs", "--write-auto-subs", "--sub-langs", "all,-live_chat", "--convert-subs", "srt"]
        if args.metadata:
            command.append("--write-info-json")
        if args.description:
            command.append("--write-description")
        if args.sample_seconds:
            command += ["--download-sections", f"*0-{args.sample_seconds}", "--force-keyframes-at-cuts"]
    command += runtime_args(args.url, args.youtube_ejs)
    command += authentication_args(args)
    command.append(args.url)
    return command, kind


def run_and_tee(command: list[str]) -> tuple[int, list[Path]]:
    paths: list[Path] = []
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    assert process.stdout is not None
    for line in process.stdout:
        print(line, end="", flush=True)
        if line.startswith("MEDIA_CLAW_FILE="):
            paths.append(Path(line.split("=", 1)[1].strip()))
    return process.wait(), paths


def run_download(args: argparse.Namespace) -> tuple[int, list[Path], str]:
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    kind = resolve_download_kind(args)
    if detect_platform(args.url) == "xiaohongshu" and kind == "images" and not args.dry_run:
        print("XIAOHONGSHU_ASSET_MODE=source-images", flush=True)
        try:
            result = download_image_post(
                args.url,
                output_dir,
                cookies_from_browser=args.cookies_from_browser,
                cookies_file=resolved_cookies_file(args),
                overwrite=args.overwrite,
            )
        except XiaohongshuError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2, [], kind
        for path in result.images:
            print(f"IMAGE={path}")
        print(f"IMAGE_COUNT={len(result.images)}")
        print(f"METADATA={result.metadata}")
        print(f"DESCRIPTION={result.description}")
        return 0, result.images, kind

    started = time.time()
    command, kind = build_download_command(args, output_dir)
    print("COMMAND:", safe_command(command, args.cookies_file), flush=True)
    if args.dry_run:
        return inspect(args.url, args), [], kind
    code, reported = run_and_tee(command)
    if code:
        return code, reported, kind

    if kind == "images":
        files = sorted(path for path in output_dir.rglob("*") if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS and path.stat().st_mtime >= started - 2)
        for path in files:
            if not path.stat().st_size:
                raise RuntimeError(f"Empty image: {path}")
            print(f"IMAGE={path}")
        print(f"IMAGE_COUNT={len(files)}")
        return 0 if files else 2, files, kind

    media = [path for path in reported if path.is_file() and path.suffix.lower() in MEDIA_EXTENSIONS]
    if not media:
        media = sorted(path for path in output_dir.rglob("*") if path.is_file() and path.suffix.lower() in MEDIA_EXTENSIONS and path.stat().st_mtime >= started - 2)
    for path in media:
        details = ffprobe(path)
        print(f"OUTPUT={path}")
        print("FFPROBE=" + json.dumps(details, ensure_ascii=False, separators=(",", ":")))
    return (0 if media else 2), media, kind


def transcribe(paths: list[Path], args: argparse.Namespace) -> int:
    if not paths:
        raise RuntimeError("No downloaded media available for transcription")
    transcript_dir = args.transcript_dir.resolve()
    script = Path(__file__).with_name("transcribe_media.py")
    result = 0
    for path in paths:
        command = [
            sys.executable, str(script), str(path), "--output-dir", str(transcript_dir),
            "--model", args.model, "--language", args.language, "--device", args.device,
            "--compute-type", args.compute_type, "--beam-size", str(args.beam_size),
        ]
        result = subprocess.run(command).returncode
        if result:
            return result
    return result


def add_auth(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cookies-from-browser", choices=("edge", "chrome", "firefox", "brave", "opera", "vivaldi"))
    parser.add_argument("--cookies-file", type=Path)
    parser.add_argument("--youtube-ejs", action="store_true", help="Allow yt-dlp to fetch its official EJS challenge component from GitHub")


def add_download_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("url")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--kind", choices=("auto", "video", "images"), default="auto")
    parser.add_argument("--images-only", action="store_true", help="Treat Xiaohongshu auto mode as an image post")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--single", action="store_true")
    scope.add_argument("--playlist", action="store_true")
    parser.add_argument("--max-height", type=int, choices=(360, 480, 720, 1080, 1440, 2160))
    parser.add_argument("--subtitles", action="store_true")
    parser.add_argument("--thumbnail", action="store_true")
    parser.add_argument("--metadata", action="store_true")
    parser.add_argument("--description", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--sample-seconds", type=int, choices=range(1, 301), metavar="1..300", help="Download only the first N seconds for diagnostics")
    add_auth(parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect_parser = sub.add_parser("inspect", help="Inspect metadata without downloading")
    inspect_parser.add_argument("url")
    add_auth(inspect_parser)
    search_parser = sub.add_parser("search", help="Discover and filter media by keyword")
    search_parser.add_argument("keywords", nargs="+")
    search_parser.add_argument("--platform", choices=("xiaohongshu",), default="xiaohongshu")
    search_parser.add_argument("--output-dir", type=Path, required=True)
    search_parser.add_argument("--content-type", choices=("all", "images", "video"), default="all")
    search_parser.add_argument("--min-views", type=metric_threshold, default=0, metavar="N")
    search_parser.add_argument("--min-likes", type=metric_threshold, default=0, metavar="N")
    search_parser.add_argument("--missing-metric-policy", choices=("reject", "ignore"), default="reject")
    search_parser.add_argument("--max-results", type=int, choices=range(1, 501), default=50, metavar="1..500")
    search_parser.add_argument("--scrolls", type=int, choices=range(0, 101), default=8, metavar="0..100")
    search_parser.add_argument(
        "--browser-profile",
        type=Path,
        default=Path.home() / ".media-claw" / "browser" / "xiaohongshu",
    )
    search_parser.add_argument("--browser-channel", choices=("msedge", "chrome", "chromium"))
    search_parser.add_argument(
        "--cdp-url",
        help="Connect to an already running, authorized Chrome/Edge debugging endpoint",
    )
    search_parser.add_argument("--headless", action="store_true")
    search_parser.add_argument("--login-timeout", type=int, choices=range(0, 601), default=120, metavar="0..600")
    batch_parser = sub.add_parser(
        "batch-download",
        help="Resume-download matched Xiaohongshu image posts from a search report",
    )
    batch_parser.add_argument("--report", type=Path, required=True)
    batch_parser.add_argument("--output-dir", type=Path, required=True)
    batch_parser.add_argument("--cdp-url", required=True)
    batch_parser.add_argument("--progress", type=Path)
    batch_parser.add_argument("--events", type=Path)
    batch_parser.add_argument(
        "--target-count", type=int, choices=range(1, 501), metavar="1..500",
        help="Stop after this many verified posts; default is every matched result",
    )
    batch_parser.add_argument("--scrolls", type=int, choices=range(1, 101), default=16, metavar="1..100")
    batch_parser.add_argument("--login-timeout", type=int, choices=range(0, 601), default=300, metavar="0..600")
    batch_parser.add_argument("--delay", type=nonnegative_seconds, default=1.5, metavar="0..60")
    verify_parser = sub.add_parser(
        "verify-outputs", help="Offline-verify normalized image-post outputs and audit JSON logs",
    )
    verify_parser.add_argument("--output-dir", type=Path, required=True)
    verify_parser.add_argument("--audit-json", type=Path, action="append")
    verify_parser.add_argument(
        "--sanitize-audit", action="store_true",
        help="Atomically redact sensitive values in supplied audit JSON/JSONL before verification",
    )
    verify_parser.add_argument("--report", type=Path)
    download_parser = sub.add_parser("download", help="Download video or image-post content")
    add_download_options(download_parser)
    capture_parser = sub.add_parser("capture", help="Download and optionally transcribe content")
    add_download_options(capture_parser)
    capture_parser.add_argument("--transcribe", action="store_true")
    capture_parser.add_argument("--transcript-dir", type=Path)
    capture_parser.add_argument("--model", default="small")
    capture_parser.add_argument("--language", default="zh")
    capture_parser.add_argument("--device", default="cpu")
    capture_parser.add_argument("--compute-type", default="int8")
    capture_parser.add_argument("--beam-size", type=int, default=5)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "search":
        return run_search(args)
    if args.command == "batch-download":
        return run_batch(args)
    if args.command == "verify-outputs":
        return run_verify(args)
    validate_url(args.url)
    if args.command == "inspect":
        return inspect(args.url, args)
    if args.command == "capture" and args.transcribe and not args.transcript_dir:
        raise SystemExit("--transcript-dir is required with --transcribe")
    if args.command == "capture" and args.transcribe and (args.kind == "images" or args.images_only):
        raise SystemExit("Image posts cannot be speech-transcribed; use metadata/description text")
    code, paths, kind = run_download(args)
    if code:
        return code
    if args.command == "capture" and args.transcribe:
        return transcribe(paths, args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
