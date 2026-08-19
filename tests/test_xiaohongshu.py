from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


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

    def test_fails_clearly_when_page_has_no_state(self):
        with self.assertRaisesRegex(MODULE.XiaohongshuError, "risk-control"):
            MODULE.extract_initial_state("<html></html>")


if __name__ == "__main__":
    unittest.main()
