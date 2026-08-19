from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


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

    def test_youtube_remote_component_is_opt_in(self):
        default = MODULE.runtime_args("https://www.youtube.com/watch?v=abc", False)
        opted_in = MODULE.runtime_args("https://www.youtube.com/watch?v=abc", True)
        self.assertNotIn("--remote-components", default)
        self.assertIn("--remote-components", opted_in)


if __name__ == "__main__":
    unittest.main()
