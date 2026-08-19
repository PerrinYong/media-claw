#!/usr/bin/env python3
"""Verify normalized Xiaohongshu image-post outputs without network access."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


SENSITIVE_KEYS = {"cookie", "cookies", "authorization", "xsec_token", "verifyuuid"}
SENSITIVE_VALUE_MARKERS = ("xsec_token=", "verifyuuid=", "cookie:", "authorization:")
URL_QUERY_RE = re.compile(r"(https?://[^\s?#]+)[?#][^\s]*", re.IGNORECASE)
SECRET_RE = re.compile(
    r"(?i)(xsec_token|verifyUuid|cookie|authorization)(\s*[=:]\s*)([^\s,;&]+)"
)


def _sensitive_paths(value: Any, path: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if str(key).lower() in SENSITIVE_KEYS:
                hits.append(child_path)
            hits.extend(_sensitive_paths(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            hits.extend(_sensitive_paths(child, f"{path}[{index}]"))
    elif isinstance(value, str):
        lowered = value.lower()
        if any(marker in lowered for marker in SENSITIVE_VALUE_MARKERS):
            hits.append(path)
    return hits


def _sanitized_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "<redacted>" if str(key).lower() in SENSITIVE_KEYS else _sanitized_value(child)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [_sanitized_value(child) for child in value]
    if isinstance(value, str):
        value = URL_QUERY_RE.sub(r"\1?<redacted>", value)
        return SECRET_RE.sub(r"<redacted>\2<redacted>", value)
    return value


def sanitize_audit_file(path: Path) -> None:
    """Atomically redact sensitive values in a JSON or JSONL audit artifact."""
    if path.suffix.lower() == ".jsonl":
        values = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        rendered = "".join(
            json.dumps(_sanitized_value(value), ensure_ascii=False) + "\n" for value in values
        )
    else:
        value = json.loads(path.read_text(encoding="utf-8"))
        rendered = json.dumps(_sanitized_value(value), ensure_ascii=False, indent=2) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(rendered, encoding="utf-8")
    temporary.replace(path)


def verify_outputs(output_dir: Path, extra_json: list[Path] | None = None) -> dict[str, Any]:
    errors: list[str] = []
    ids: set[str] = set()
    image_paths: list[Path] = []
    metadata_paths = sorted(output_dir.rglob("note.json")) if output_dir.exists() else []
    for metadata_path in metadata_paths:
        try:
            data = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            errors.append(f"invalid_json:{metadata_path}:{error}")
            continue
        for hit in _sensitive_paths(data):
            errors.append(f"sensitive_value:{metadata_path}:{hit}")
        note_id = str(data.get("id") or "")
        if not note_id:
            errors.append(f"missing_id:{metadata_path}")
        elif note_id in ids:
            errors.append(f"duplicate_id:{note_id}:{metadata_path}")
        ids.add(note_id)
        canonical = urlparse(str(data.get("canonical_url") or ""))
        if canonical.scheme != "https" or canonical.query or canonical.fragment:
            errors.append(f"noncanonical_url:{metadata_path}")
        images = data.get("images") or []
        if not isinstance(images, list) or data.get("image_count") != len(images):
            errors.append(f"image_count_mismatch:{metadata_path}")
            continue
        if not images:
            errors.append(f"empty_image_set:{metadata_path}")
        for image in images:
            image_path = metadata_path.parent / str(image.get("file") or "")
            if not image_path.is_file() or image_path.stat().st_size <= 0:
                errors.append(f"missing_or_empty_image:{image_path}")
            else:
                image_paths.append(image_path)
            source = urlparse(str(image.get("source_url") or ""))
            host = (source.hostname or "").lower()
            if source.scheme != "https" or not (host == "xhscdn.com" or host.endswith(".xhscdn.com")):
                errors.append(f"unsafe_source_url:{metadata_path}:{image.get('index')}")
            if not isinstance(image.get("width"), int) or image["width"] <= 0:
                errors.append(f"bad_width:{metadata_path}:{image.get('index')}")
            if not isinstance(image.get("height"), int) or image["height"] <= 0:
                errors.append(f"bad_height:{metadata_path}:{image.get('index')}")
        if not (metadata_path.parent / "description.txt").is_file():
            errors.append(f"missing_description:{metadata_path.parent}")

    for path in extra_json or []:
        if not path.is_file():
            continue
        try:
            if path.suffix.lower() == ".jsonl":
                values = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            else:
                values = [json.loads(path.read_text(encoding="utf-8"))]
            for index, value in enumerate(values):
                for hit in _sensitive_paths(value):
                    errors.append(f"sensitive_value:{path}:{index}:{hit}")
        except (OSError, ValueError) as error:
            errors.append(f"invalid_json:{path}:{error}")

    return {
        "status": "passed" if not errors else "failed",
        "note_count": len(metadata_paths),
        "unique_note_ids": len(ids),
        "image_count": len(image_paths),
        "image_bytes": sum(path.stat().st_size for path in image_paths),
        "errors": errors,
    }


def run_verify(args: Any) -> int:
    extras = [path.resolve() for path in (args.audit_json or [])]
    if args.sanitize_audit:
        for path in extras:
            sanitize_audit_file(path)
            print(f"SANITIZED_AUDIT={path}")
    result = verify_outputs(args.output_dir.resolve(), extras)
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        report = args.report.resolve()
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(rendered, encoding="utf-8")
        print(f"VERIFICATION_REPORT={report}")
    print(rendered, end="")
    return 0 if result["status"] == "passed" else 2
