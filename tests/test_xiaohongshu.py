from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "xiaohongshu.py"
SPEC = importlib.util.spec_from_file_location("xiaohongshu", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class XiaohongshuTests(unittest.TestCase):
    def test_extracts_source_images_and_text_from_initial_state(self):
        html = """
        <script>
        window.__INITIAL_STATE__ = {
          "note": {
            "noteDetailMap": {
              "1234567890abcdef12345678": {
                "note": {
                  "noteId": "1234567890abcdef12345678",
                  "title": "采蜜测试",
                  "desc": "正文内容",
                  "user": {"nickname": "作者", "userId": "author-1"},
                  "tagList": [{"name": "素材"}],
                  "imageList": [
                    {
                      "width": 1080,
                      "height": 1440,
                      "urlDefault": "https://sns-webpic-qc.xhscdn.com/source/first",
                      "urlPre": "https://sns-webpic-qc.xhscdn.com/preview/first"
                    },
                    {
                      "width": 1200,
                      "height": 900,
                      "infoList": [
                        {"imageScene": "WB_PRV", "url": "https://sns-webpic-qc.xhscdn.com/preview/second"},
                        {"imageScene": "WB_DFT", "url": "https://sns-webpic-qc.xhscdn.com/source/second"}
                      ]
                    }
                  ],
                  "optionalField": undefined
                }
              }
            }
          }
        };
        </script>
        """
        post = MODULE.extract_post(
            html,
            "https://www.xiaohongshu.com/explore/1234567890abcdef12345678?xsec_token=keep",
        )
        self.assertEqual(post.note_id, "1234567890abcdef12345678")
        self.assertEqual(post.title, "采蜜测试")
        self.assertEqual(post.description, "正文内容")
        self.assertEqual(post.author, "作者")
        self.assertEqual(post.tags, ["素材"])
        self.assertEqual(
            post.canonical_url,
            "https://www.xiaohongshu.com/explore/1234567890abcdef12345678",
        )
        self.assertNotIn("xsec_token", post.canonical_url)
        self.assertEqual(
            [image.url for image in post.images],
            [
                "https://sns-webpic-qc.xhscdn.com/source/first",
                "https://sns-webpic-qc.xhscdn.com/source/second",
            ],
        )

    def test_rejects_assets_outside_xiaohongshu_cdn(self):
        self.assertFalse(MODULE._is_xiaohongshu_cdn("https://example.com/image.jpg"))
        self.assertFalse(MODULE._is_xiaohongshu_cdn("http://sns-webpic-qc.xhscdn.com/image.jpg"))
        self.assertTrue(MODULE._is_xiaohongshu_cdn("https://sns-webpic-qc.xhscdn.com/image.jpg"))

    def test_source_image_upgrades_xiaohongshu_cdn_to_https(self):
        image = {"urlDefault": "http://sns-webpic-qc.xhscdn.com/source/image.jpg"}
        self.assertEqual(
            MODULE._source_image_url(image),
            "https://sns-webpic-qc.xhscdn.com/source/image.jpg",
        )

    def test_browser_page_bridge_projects_note_without_persisting_access_url(self):
        state = {
            "note": {"noteDetailMap": {"1234567890abcdef12345678": {"note": {
                "noteId": "1234567890abcdef12345678",
                "title": "浏览器详情",
                "desc": "正文",
                "user": {"nickname": "作者", "userId": "author-1"},
                "tagList": [],
                "imageList": [{
                    "width": 1080,
                    "height": 1440,
                    "urlDefault": "https://sns-webpic-qc.xhscdn.com/source/one",
                    "infoList": [],
                }],
            }}}},
        }
        page = SimpleNamespace(
            url=(
                "https://www.xiaohongshu.com/explore/1234567890abcdef12345678"
                "?xsec_token=temporary"
            ),
            evaluate=lambda _script, _note_id: json.dumps(state),
        )
        expected = MODULE.XiaohongshuDownload(
            Path("out/post"), [Path("out/post/01.webp")],
            Path("out/post/note.json"), Path("out/post/description.txt"),
        )
        with patch.object(MODULE, "download_image_post_from_webpage", return_value=expected) as save:
            result = MODULE.download_image_post_from_browser_page(page, Path("out"))
        self.assertEqual(result, expected)
        saved_url = save.call_args.args[1]
        self.assertIn("xsec_token", saved_url)
        projected = MODULE.extract_post(save.call_args.args[0], saved_url)
        self.assertNotIn("xsec_token", projected.canonical_url)

    def test_fails_clearly_when_page_has_no_state(self):
        with self.assertRaisesRegex(MODULE.XiaohongshuError, "risk-control"):
            MODULE.extract_initial_state("<html></html>")


if __name__ == "__main__":
    unittest.main()
