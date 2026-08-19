from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "xiaohongshu_batch.py"
SPEC = importlib.util.spec_from_file_location("xiaohongshu_batch", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class XiaohongshuBatchTests(unittest.TestCase):
    def test_load_targets_keeps_only_unique_matched_image_posts(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "report.json"
            report.write_text(json.dumps({"results": [
                {"note_id": "a" * 24, "matched": True, "content_type": "images"},
                {"note_id": "a" * 24, "matched": True, "content_type": "images"},
                {"note_id": "b" * 24, "matched": False, "content_type": "images"},
                {"note_id": "c" * 24, "matched": True, "content_type": "video"},
                {"note_id": "d" * 24, "matched": True, "content_type": "images", "platform": "other"},
            ]}), encoding="utf-8")
            targets = MODULE.load_targets(report)
        self.assertEqual([item["note_id"] for item in targets], ["a" * 24])

    def test_recovery_queries_remove_rendered_date_from_author(self):
        queries = MODULE.recovery_queries({
            "title": "长期主义的悦己清单",
            "author": "作者2026-08-19",
            "matched_keywords": ["七夕礼物"],
        })
        self.assertIn(("作者 七夕礼物", "author_keyword"), queries)
        self.assertNotIn("2026-08-19", " ".join(query for query, _ in queries))

    def test_sanitized_error_removes_signed_values(self):
        cleaned = MODULE.sanitized_error(
            "failed https://www.xiaohongshu.com/explore/abc?xsec_token=secret Cookie: value"
        )
        self.assertNotIn("secret", cleaned)
        self.assertNotIn("value", cleaned)
        self.assertIn("<redacted>", cleaned)

    def test_progress_is_atomic_and_counts_only_targets(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            targets = [{"note_id": "a" * 24}, {"note_id": "b" * 24}]
            store = MODULE.ProgressStore(root / "progress.json", root / "events.jsonl", targets)
            store.statuses["a" * 24] = {"status": "success"}
            store.statuses["outside"] = {"status": "success"}
            store.write()
            payload = json.loads((root / "progress.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["success_count"], 1)
        self.assertEqual(payload["pending_count"], 1)
        self.assertNotIn("outside", payload["statuses"])

    def test_existing_output_must_pass_full_offline_verification(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            note_id = "a" * 24
            post = output / f"标题 [{note_id}]"
            post.mkdir()
            (post / "description.txt").write_text("正文", encoding="utf-8")
            (post / "note.json").write_text(json.dumps({
                "id": note_id,
                "canonical_url": f"https://www.xiaohongshu.com/explore/{note_id}",
                "image_count": 1,
                "images": [{
                    "index": 1, "file": "missing.webp",
                    "source_url": "https://sns-webpic-qc.xhscdn.com/source/one",
                    "width": 1080, "height": 1440,
                }],
            }), encoding="utf-8")
            found = MODULE._verified_output_ids(output)
        self.assertEqual(found, set())


if __name__ == "__main__":
    unittest.main()
