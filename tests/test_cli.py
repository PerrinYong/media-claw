from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "media_claw.py"
SPEC = importlib.util.spec_from_file_location("media_claw", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class MediaClawTests(unittest.TestCase):
    def test_platform_detection(self):
        cases = {
            "https://www.bilibili.com/video/BV123": "bilibili",
            "https://b23.tv/example": "bilibili",
            "https://youtu.be/example": "youtube",
            "https://www.youtube.com/watch?v=example": "youtube",
            "https://www.xiaohongshu.com/explore/abc": "xiaohongshu",
            "https://xhslink.com/a/example": "xiaohongshu",
            "https://example.com/media": "generic",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(MODULE.detect_platform(url), expected)

    def test_invalid_url_is_rejected(self):
        with self.assertRaises(SystemExit):
            MODULE.validate_url("not-a-url")

    def test_parser_requires_subcommand(self):
        parser = MODULE.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args([])

    def test_search_parser_accepts_keyword_thresholds(self):
        parser = MODULE.build_parser()
        args = parser.parse_args([
            "search", "七夕礼物", "抽象礼物",
            "--output-dir", "out",
            "--content-type", "images",
            "--min-views", "300",
            "--min-likes", "20",
        ])
        self.assertEqual(args.keywords, ["七夕礼物", "抽象礼物"])
        self.assertEqual(args.content_type, "images")
        self.assertEqual(args.min_views, 300)
        self.assertEqual(args.min_likes, 20)

    def test_search_parser_rejects_out_of_range_threshold_without_large_choices(self):
        parser = MODULE.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args([
                "search", "礼物", "--output-dir", "out", "--min-views", "-1",
            ])

    def test_batch_download_parser_accepts_resume_controls(self):
        parser = MODULE.build_parser()
        args = parser.parse_args([
            "batch-download", "--report", "qualified.json",
            "--output-dir", "outputs", "--cdp-url", "http://127.0.0.1:9222",
            "--target-count", "100", "--delay", "0.5",
        ])
        self.assertEqual(args.target_count, 100)
        self.assertEqual(args.delay, 0.5)

    def test_verify_outputs_parser_accepts_multiple_audit_files(self):
        parser = MODULE.build_parser()
        args = parser.parse_args([
            "verify-outputs", "--output-dir", "outputs",
            "--audit-json", "progress.json", "--audit-json", "events.jsonl",
        ])
        self.assertEqual(args.audit_json, [Path("progress.json"), Path("events.jsonl")])

    def test_xiaohongshu_images_command_ignores_missing_video_formats(self):
        parser = MODULE.build_parser()
        args = parser.parse_args([
            "download", "https://www.xiaohongshu.com/explore/abc",
            "--output-dir", "out", "--kind", "images",
        ])
        command, kind = MODULE.build_download_command(args, Path("out").resolve())
        self.assertEqual(kind, "images")
        self.assertIn("--ignore-no-formats-error", command)
        self.assertIn("--write-all-thumbnails", command)

    def test_video_sample_builds_bounded_download(self):
        parser = MODULE.build_parser()
        args = parser.parse_args([
            "download", "https://www.bilibili.com/video/BV123",
            "--output-dir", "out", "--sample-seconds", "5",
        ])
        command, kind = MODULE.build_download_command(args, Path("out").resolve())
        self.assertEqual(kind, "video")
        self.assertIn("--download-sections", command)
        self.assertIn("*0-5", command)

    def test_xiaohongshu_image_posts_use_source_asset_adapter(self):
        parser = MODULE.build_parser()
        args = parser.parse_args([
            "download", "https://www.xiaohongshu.com/explore/1234567890abcdef12345678",
            "--output-dir", "out", "--kind", "images",
        ])
        expected_paths = [Path("out/post/01.jpg")]
        result = SimpleNamespace(
            directory=Path("out/post"),
            images=expected_paths,
            metadata=Path("out/post/note.json"),
            description=Path("out/post/description.txt"),
        )
        with patch.object(MODULE, "download_image_post", return_value=result) as download:
            code, paths, kind = MODULE.run_download(args)
        self.assertEqual((code, paths, kind), (0, expected_paths, "images"))
        download.assert_called_once()

    def test_youtube_remote_component_is_opt_in(self):
        default = MODULE.runtime_args("https://www.youtube.com/watch?v=abc", False)
        opted_in = MODULE.runtime_args("https://www.youtube.com/watch?v=abc", True)
        self.assertNotIn("--remote-components", default)
        self.assertIn("--remote-components", opted_in)


if __name__ == "__main__":
    unittest.main()
