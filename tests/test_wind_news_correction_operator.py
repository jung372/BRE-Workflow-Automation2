import copy
import importlib.util
import unittest

if not all(importlib.util.find_spec(x) for x in ("duckdb", "polars")):
    raise unittest.SkipTest("wind-news isolated dependencies are not installed")

from scripts.wind_news.correct_duplicates import published_members, verify_recount


class CorrectionSelectionTests(unittest.TestCase):
    def setUp(self):
        self.issue = {"issue": {"items": [{"event_id": "selected", "representative_article_id": "a"}]},
                      "candidates": [{"item": {"event_id": "selected"}, "approved": True, "held": False, "member_article_ids": ["a", "b"]},
                                     {"item": {"event_id": "beyond-cap"}, "approved": True, "held": False, "member_article_ids": ["c"]},
                                     {"item": {"event_id": "held"}, "approved": False, "held": True, "member_article_ids": ["d"]}]}

    def test_only_displayed_approved_events_are_selected(self):
        self.assertEqual(published_members(self.issue), ["a", "b"])

    def test_held_unapproved_or_missing_selected_member_refuses_correction(self):
        for field, value in (("held", True), ("approved", False), ("member_article_ids", ["b"])):
            issue = copy.deepcopy(self.issue)
            issue["candidates"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                published_members(issue)

    def test_recount_can_replace_an_old_selection_after_reranking(self):
        def edition(event_id, article_id):
            item = {"event_id": event_id, "representative_article_id": article_id,
                    "headline": event_id, "summary": "검증된 기사 요약",
                    "source_published_at": "2026-12-10T15:00:00+09:00"}
            return {"batch_ids": ["frozen"], "issue": {"items": [item],
                    "window_end": "2026-12-11T07:30:00+09:00", "counts": {"fetched": 5, "published_topics": 1}},
                    "candidates": [{"item": item, "approved": True, "held": False,
                                    "member_article_ids": [article_id]}]}

        verify_recount(edition("풍력 공모 계획", "a"), edition("풍력 공급계약", "b"))


if __name__ == "__main__":
    unittest.main()
