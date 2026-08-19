#!/usr/bin/env python3
"""Batch-transcribe local media with faster-whisper."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

MEDIA_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".wmv", ".m4v", ".flv", ".webm", ".ts",
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus",
}


def timestamp(seconds: float, decimal: str = ",") -> str:
    millis = round(seconds * 1000)
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{decimal}{millis:03d}"


def discover(path: Path) -> list[Path]:
    if path.is_file():
        if path.suffix.lower() not in MEDIA_EXTENSIONS:
            raise SystemExit(f"Unsupported media extension: {path.suffix}")
        return [path]
    if not path.is_dir():
        raise SystemExit(f"Input path does not exist: {path}")
    return sorted(item for item in path.rglob("*") if item.is_file() and item.suffix.lower() in MEDIA_EXTENSIONS)


def output_paths(media: Path, output_dir: Path) -> list[Path]:
    return [output_dir / f"{media.stem}.{ext}" for ext in ("txt", "srt", "vtt", "tsv", "json")]


def write_outputs(media: Path, output_dir: Path, model, language: str | None, beam_size: int) -> None:
    segments_iter, info = model.transcribe(
        str(media), language=language, beam_size=beam_size, vad_filter=True,
    )
    segments = [
        {"id": index, "start": segment.start, "end": segment.end, "text": segment.text.strip()}
        for index, segment in enumerate(segments_iter)
    ]
    if not segments:
        raise RuntimeError(f"No speech segments detected: {media}")

    final_paths = output_paths(media, output_dir)
    temporary = [path.with_suffix(path.suffix + ".tmp") for path in final_paths]
    text = "\n".join(item["text"] for item in segments) + "\n"
    temporary[0].write_text(text, encoding="utf-8")

    srt: list[str] = []
    vtt = ["WEBVTT", ""]
    tsv = ["start\tend\ttext"]
    for index, item in enumerate(segments, 1):
        srt += [str(index), f"{timestamp(item['start'])} --> {timestamp(item['end'])}", item["text"], ""]
        vtt += [f"{timestamp(item['start'], '.')} --> {timestamp(item['end'], '.')}", item["text"], ""]
        tsv.append(f"{round(item['start'] * 1000)}\t{round(item['end'] * 1000)}\t{item['text']}")
    temporary[1].write_text("\n".join(srt), encoding="utf-8")
    temporary[2].write_text("\n".join(vtt), encoding="utf-8")
    temporary[3].write_text("\n".join(tsv) + "\n", encoding="utf-8")
    payload = {
        "text": text.strip(),
        "language": info.language,
        "language_probability": info.language_probability,
        "segments": segments,
    }
    temporary[4].write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for temp, final in zip(temporary, final_paths):
        temp.replace(final)
    print(
        f"TRANSCRIPT={final_paths[0]} chars={len(text)} segments={len(segments)} "
        f"language={info.language} last={timestamp(segments[-1]['end'])}",
        flush=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Media file or directory")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--model", default="small")
    parser.add_argument("--language", default="zh", help="Language code or 'auto'")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--beam-size", type=int, default=5)
    parser.add_argument("--skip-existing", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise SystemExit("faster-whisper is missing; install requirements.txt") from exc

    files = discover(args.input.resolve())
    if not files:
        raise SystemExit("No supported media files found")
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(args.model, device=args.device, compute_type=args.compute_type)
    for media in files:
        expected = output_paths(media, output_dir)
        if args.skip_existing and all(path.is_file() and path.stat().st_size for path in expected):
            print(f"[skip] {media}")
            continue
        print(f"[transcribe] {media}", flush=True)
        write_outputs(media, output_dir, model, None if args.language == "auto" else args.language, args.beam_size)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
