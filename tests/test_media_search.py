from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "media_search.py"
SPEC = importlib.util.spec_from_file_location("media_search", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class MediaSearchTests(unittest.TestCase):
    def test_parses_compact_counts(self):
        cases = {
            "20": 20,
            "1,234": 1234,
            "1.2万": 12000,
            "3.5k": 3500,
            "2亿": 200000000,
            "赞": None,
            "": None,
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(MODULE.parse_compact_count(value), expected)

    def test_normalizes_card_without_persisting_access_token(self):
        result = MODULE.normalize_card(
            {
                "url": (
                    "https://www.xiaohongshu.com/search_result/1234567890abcdef12345678"
                    "?xsec_token=public-token&xsec_source=pc_search&tracking=drop"
                ),
                "title": "七夕抽象礼物",
                "author": "采蜜人",
                "likes": "1.2万",
                "views": "560",
                "text": "视频简介",
                "content_type": "video",
            },
            "七夕礼物",
        )
        assert result
        self.assertEqual(result.likes, 12000)
        self.assertEqual(result.views, 560)
        self.assertEqual(result.content_type, "video")
        self.assertNotIn("xsec_token", result.url)
        self.assertNotIn("tracking", result.url)

    def test_title_numbers_are_not_inferred_as_view_metrics(self):
        result = MODULE.normalize_card(
            {
                "url": "https://www.xiaohongshu.com/explore/1234567890abcdef12345678",
                "title": "播放 560 次也学不会的礼物攻略",
                "likes": "100",
                "text": "播放 560 次也学不会的礼物攻略",
                "content_type": "images",
            },
            "礼物",
        )
        assert result
        self.assertIsNone(result.views)

    def test_missing_required_views_are_not_treated_as_zero_or_match(self):
        result = MODULE.SearchResult(
            platform="xiaohongshu",
            note_id="123",
            url="https://www.xiaohongshu.com/explore/123",
            title="礼物",
            author="作者",
            content_type="images",
            likes=100,
            views=None,
        )
        MODULE.apply_thresholds(
            [result],
            min_views=300,
            min_likes=20,
            missing_metric_policy="reject",
        )
        self.assertFalse(result.matched)
        self.assertEqual(result.rejection_reasons, ["views_unavailable"])

    def test_parses_results_from_page_generated_search_json(self):
        results = MODULE.parse_xiaohongshu_search_payload(
            {
                "data": {
                    "items": [{
                        "id": "1234567890abcdef12345678",
                        "modelType": "note",
                        "xsecToken": "must-not-persist",
                        "noteCard": {
                            "type": "normal",
                            "displayTitle": "抽象七夕礼物",
                            "user": {"nickname": "作者"},
                            "interactInfo": {"likedCount": "2.3万"},
                        },
                    }],
                },
            },
            "抽象礼物",
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].likes, 23000)
        self.assertIsNone(results[0].views)
        self.assertEqual(results[0].data_sources, ["page_json"])
        self.assertNotIn("xsec", results[0].url)

    def test_missing_metrics_can_be_explicitly_ignored(self):
        result = MODULE.SearchResult(
            platform="xiaohongshu",
            note_id="123",
            url="https://www.xiaohongshu.com/explore/123",
            title="礼物",
            author="作者",
            content_type="images",
            likes=100,
            views=None,
        )
        MODULE.apply_thresholds(
            [result],
            min_views=300,
            min_likes=20,
            missing_metric_policy="ignore",
        )
        self.assertTrue(result.matched)

    def test_merges_duplicate_results_across_keywords(self):
        first = MODULE.SearchResult(
            platform="xiaohongshu",
            note_id="same",
            url="https://example.test/one",
            title="礼物",
            author="作者",
            content_type="images",
            likes=20,
            views=None,
            matched_keywords=["七夕礼物"],
        )
        second = MODULE.SearchResult(
            platform="xiaohongshu",
            note_id="same",
            url="https://example.test/two",
            title="礼物",
            author="作者",
            content_type="images",
            likes=30,
            views=None,
            matched_keywords=["抽象礼物"],
        )
        merged = MODULE.merge_results([first, second])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].likes, 30)
        self.assertEqual(merged[0].matched_keywords, ["七夕礼物", "抽象礼物"])

    def test_page_json_metadata_wins_over_rendered_card_text(self):
        rendered = MODULE.SearchResult(
            platform="xiaohongshu",
            note_id="same",
            url="https://example.test/one",
            title="",
            author="作者2026-08-19",
            content_type="images",
            likes=20,
            views=None,
            data_sources=["dom"],
        )
        structured = MODULE.SearchResult(
            platform="xiaohongshu",
            note_id="same",
            url="https://example.test/one",
            title="结构化标题",
            author="作者",
            content_type="images",
            likes=20,
            views=None,
            data_sources=["page_json"],
        )
        merged = MODULE.merge_results([rendered, structured])
        self.assertEqual(merged[0].title, "结构化标题")
        self.assertEqual(merged[0].author, "作者")

    def test_result_wait_falls_back_to_local_content_type_filtering(self):
        page = SimpleNamespace(wait_for_timeout=lambda _milliseconds: None)
        cards = [{"content_type": "images"}]
        with (
            patch.object(MODULE, "_wait_for_login"),
            patch.object(MODULE, "_extract_visible_cards", return_value=cards),
            patch.object(MODULE, "_content_filter_active", return_value=False),
            patch.object(MODULE, "_raise_if_blocked"),
            patch.object(MODULE.time, "monotonic", side_effect=[0, 0, 2]),
        ):
            confirmed = MODULE._wait_for_result_cards(
                page,
                content_type="images",
                page_json_results=[],
                login_timeout=0,
                headless=True,
                timeout_seconds=1,
            )
        self.assertFalse(confirmed)

    def test_detects_risk_control_redirect_from_loading_title(self):
        title = (
            "Loading http://www.xiaohongshu.com/website-login/error"
            "?error_code=300012&error_msg=IP%20at%20risk.%20Retry."
        )
        reason = MODULE.detect_blocked_page(
            "http://www.xiaohongshu.com/search_result?keyword=test",
            title,
            "",
        )
        self.assertEqual(
            reason,
            "Xiaohongshu risk control (300012): IP at risk. Retry.",
        )

    def test_detects_captcha_as_risk_control(self):
        reason = MODULE.detect_blocked_page(
            "https://www.xiaohongshu.com/verify",
            "安全验证",
            "请完成验证码",
        )
        self.assertEqual(
            reason,
            "Xiaohongshu risk control: CAPTCHA or browser verification required",
        )

    def test_sms_login_form_is_not_misclassified_as_captcha(self):
        reason = MODULE.detect_blocked_page(
            "https://www.xiaohongshu.com/search_result/?keyword=test",
            "test - 小红书搜索",
            "登录后查看搜索结果 手机号登录 获取验证码 新用户可直接登录",
        )
        self.assertIsNone(reason)

    def test_csv_cells_are_safe_for_spreadsheet_opening(self):
        self.assertEqual(MODULE._csv_safe("=HYPERLINK(\"bad\")"), "'=HYPERLINK(\"bad\")")
        self.assertEqual(MODULE._csv_safe("normal title"), "normal title")

    def test_report_tracks_each_keyword_run(self):
        runs = [
            MODULE.KeywordRun("七夕礼物", "risk_control", 0, "IP at risk"),
            MODULE.KeywordRun("抽象礼物", "not_attempted", 0, "Stopped after risk_control"),
        ]
        report = MODULE.build_report(
            platform="xiaohongshu",
            keywords=["七夕礼物", "抽象礼物"],
            content_type="images",
            min_views=300,
            min_likes=20,
            missing_metric_policy="reject",
            results=[],
            keyword_runs=runs,
            status="risk_control",
            error="IP at risk",
        )
        self.assertEqual(report["summary"]["keywords_completed"], 0)
        self.assertEqual(report["summary"]["keywords_total"], 2)
        self.assertEqual(report["keyword_runs"][1]["status"], "not_attempted")

    def test_report_counts_requested_keywords_when_collection_fails_before_runs(self):
        report = MODULE.build_report(
            platform="xiaohongshu",
            keywords=["七夕礼物", "抽象礼物", "礼物选择"],
            content_type="images",
            min_views=300,
            min_likes=20,
            missing_metric_policy="reject",
            results=[],
            keyword_runs=[],
            status="failed",
            error="navigation failed",
        )
        self.assertEqual(report["summary"]["keywords_total"], 3)


if __name__ == "__main__":
    unittest.main()
