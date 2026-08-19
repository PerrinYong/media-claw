from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_outputs.py"
SPEC = importlib.util.spec_from_file_location("verify_outputs", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def metadata(note_id: str) -> dict[str, object]:
    return {
        "id": note_id,
        "canonical_url": f"https://www.xiaohongshu.com/explore/{note_id}",
        "image_count": 1,
        "images": [{
            "index": 1,
            "file": "01.webp",
            "source_url": "https://sns-webpic-qc.xhscdn.com/source/one",
            "width": 1080,
            "height": 1440,
        }],
    }


class VerifyOutputsTests(unittest.TestCase):
    def test_valid_image_post_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "outputs"
            post = output / f"标题 [{'a' * 24}]"
            post.mkdir(parents=True)
            (post / "01.webp").write_bytes(b"image")
            (post / "description.txt").write_text("正文", encoding="utf-8")
            (post / "note.json").write_text(
                json.dumps(metadata("a" * 24)), encoding="utf-8"
            )
            result = MODULE.verify_outputs(output)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["note_count"], 1)
        self.assertEqual(result["image_count"], 1)

    def test_detects_sensitive_audit_value_and_missing_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "outputs"
            post = output / f"标题 [{'a' * 24}]"
            post.mkdir(parents=True)
            (post / "description.txt").write_text("正文", encoding="utf-8")
            (post / "note.json").write_text(
                json.dumps(metadata("a" * 24)), encoding="utf-8"
            )
            audit = root / "events.jsonl"
            audit.write_text(json.dumps({"url": "https://example/x?xsec_token=secret"}) + "\n", encoding="utf-8")
            result = MODULE.verify_outputs(output, [audit])
        self.assertEqual(result["status"], "failed")
        self.assertTrue(any("missing_or_empty_image" in error for error in result["errors"]))
        self.assertTrue(any("sensitive_value" in error for error in result["errors"]))

    def test_sanitize_audit_file_redacts_legacy_signed_urls(self):
        with tempfile.TemporaryDirectory() as temporary:
            audit = Path(temporary) / "events.jsonl"
            audit.write_text(json.dumps({
                "reason": "failed https://example/x?xsec_token=secret Cookie: value",
            }) + "\n", encoding="utf-8")
            MODULE.sanitize_audit_file(audit)
            value = json.loads(audit.read_text(encoding="utf-8"))
        self.assertNotIn("secret", value["reason"])
        self.assertNotIn("value", value["reason"])
        self.assertEqual(MODULE._sensitive_paths(value), [])


if __name__ == "__main__":
    unittest.main()
