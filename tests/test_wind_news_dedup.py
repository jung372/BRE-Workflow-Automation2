import copy
import importlib.util
import itertools
import json
from pathlib import Path
import tempfile
import unittest

if not all(importlib.util.find_spec(x) for x in ("duckdb", "polars")):
    raise unittest.SkipTest("wind-news isolated dependencies are not installed")

from news.dedup import agreement_anchor, group_events, same_event
from news.pipeline import EVENT_RECOUNT_REASON, Pipeline, classify, event_key, select_public_items
from news.store import Store


def fixture():
    return json.loads((Path(__file__).parent / "fixtures/wind_news/same_agreement_20261006.json").read_text(encoding="utf-8"))["articles"]


def classified(articles):
    for article in articles:
        article.update(classify(article))
        article["event_key"] = event_key(article, article)
        article["event_id"] = "evt-" + article["event_key"][:24]
    return articles


class AgreementDedupTests(unittest.TestCase):
    def test_four_reported_articles_have_one_event_in_every_input_order(self):
        articles = fixture()
        self.assertEqual(len({event_key(a, classify(a)) for a in articles}), 4)
        identities = set()
        for ordered in itertools.permutations(articles):
            groups = group_events(classified(copy.deepcopy(ordered)))
            self.assertEqual(len(groups), 1)
            event_id, members = next(iter(groups.items()))
            identities.add(event_id)
            self.assertEqual(len(members), 4)
            self.assertEqual({m["contract_stage"] for m in members}, {"MOU"})
            self.assertEqual({m["agreement_anchor"]["date"] for m in members}, {"2026-10-02"})
        self.assertEqual(len(identities), 1)

    def test_similar_topics_different_event_date_parties_scope_or_stage_stay_separate(self):
        original = fixture()[0]
        for before, after in [
            ("지난 2일", "지난 3일"),
            ("전남개발공사", "강원개발공사"),
            ("광주·전남지역", "강원지역"),
            ("업무협약", "EPC 본계약"),
            ("체결했다", "체결할 예정이다"),
            ("체결했다", "체결하지 않았다"),
            ("체결했다", "체결했다고 알려졌으나 취소했다"),
            ("육상풍력", "해상풍력"),
        ]:
            with self.subTest(after=after):
                other = {**original, "url": "https://example.kr/other",
                         "title": original["title"].replace(before, after),
                         "text": original["text"].replace(before, after)}
                self.assertEqual(len(group_events(classified([copy.deepcopy(original), other]))), 2)

    def test_missing_date_or_body_does_not_fall_back_to_title_similarity(self):
        for text in ("", "서부발전은 전남개발공사와 ‘육상풍력 활성화 및 상호협력을 위한 업무협약’을 체결했다."):
            self.assertIsNone(agreement_anchor({**fixture()[0], "text": text}))

    def test_main_stage_cannot_be_replaced_by_historical_agreement(self):
        for title in ("서부발전 전남개발공사 EPC 본계약 체결", "서부발전 전남개발공사 EPC 체결", "서부발전 전남개발공사 금융종결", "서부발전 전남개발공사 금융 종결", "서부발전 전남개발공사 협약 해지", "서부발전 전남개발공사 풍력 안전사고"):
            self.assertIsNone(agreement_anchor({**fixture()[0], "title": title}))

    def test_date_resolution_handles_year_rollover_and_rejects_invalid_or_future_date(self):
        article = {**fixture()[0], "source_published_at": "2027-01-02T09:00:00+09:00"}
        article["text"] = article["text"].replace("지난 2일", "지난 31일")
        self.assertEqual(agreement_anchor(article)["date"], "2026-12-31")
        for value in ("2026년 2월 30일", "2027년 1월 3일"):
            self.assertIsNone(agreement_anchor({**article, "text": article["text"].replace("지난 31일", value)}))

    def test_known_project_conflict_and_multiple_signings_do_not_merge(self):
        left, right = fixture()[:2]
        left["project_name"], right["project_name"] = "사업A", "사업B"
        self.assertEqual(len(group_events(classified([left, right]))), 2)
        article = fixture()[0]
        article["text"] += " " + article["text"].replace("지난 2일", "지난 3일")
        self.assertIsNone(agreement_anchor(article))

    def test_sparse_scope_does_not_transitively_bridge_different_regions(self):
        left, _, sparse, right = fixture()
        right["text"] = right["text"].replace("광주·전남지역", "강원지역")
        groups = group_events(classified([left, sparse, right]))
        self.assertEqual(sorted(len(m) for m in groups.values()), [1, 2])

    def test_pipeline_merges_before_summary_and_preserves_every_article_in_db(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp) / "news.duckdb")
            try:
                collection = {"sources": [{"source_id": "fixture", "name": "시험매체", "discovery": "naver_news_search", "allow_body": True, "domestic": True, "language": "ko", "required": True}]}
                calls = []
                def summarize(article, cfg):
                    calls.append(article["article_id"])
                    return {"summary": article["title"], "valid": True, "review_required": False, "validation_status": "CODEX_VERIFIED"}
                pipeline = Pipeline(store, collection, {"automatic_publication": True, "review_mode": "codex_oauth", "require_rights_review": False, "max_summary_candidates": 1}, summarize)
                articles = [{**a, "source_id": "fixture"} for a in fixture()]
                pipeline.ingest({"articles": articles, "source_results": [{"source_id": "fixture", "status": "success", "count": 4}]}, "reported")
                result = pipeline.prepare({"issue_date": "2026-10-06", "batch_ids": ["reported"]})
                self.assertEqual(result["state"], "READY")
                self.assertEqual(len(calls), 1)
                counts = result["payload"]["counts"]
                self.assertEqual((counts["published_topics"], counts["merged_duplicates"], counts["deferred"]), (1, 3, 0))
                candidate = result["candidates"][0]
                self.assertEqual(len(candidate["member_article_ids"]), 4)
                self.assertEqual(store.call(lambda db: db.execute("SELECT count(*) FROM articles").fetchone()[0]), 4)
                self.assertEqual(store.call(lambda db: db.execute("SELECT count(*) FROM event_articles WHERE decision='dated_agreement_evidence'").fetchone()[0]), 4)
                replaced = pipeline.review(result["issue_id"], {"revision": result["revision"], "approval_hash": result["content_hash"], "action": "representative", "item_ids": [candidate["item"]["event_id"]], "article_id": candidate["member_article_ids"][1], "reason": "fixture representative review"})
                self.assertEqual(replaced["candidates"][0]["item"]["contract_stage"], "MOU")
                self.assertEqual(replaced["candidates"][0]["item"]["tags"], ["MOU"])
                self.assertTrue(replaced["candidates"][0]["held"])
                pipeline.review(result["issue_id"], {"revision": replaced["revision"], "approval_hash": replaced["content_hash"], "action": "approve", "reason": "fixture checked"})
                # Subsequent late re-discovery of the members does not republish.
                store.call(lambda db: db.execute("UPDATE issues SET state='COMMITTED'").fetchall(), write=True)
                following = pipeline.prepare({"issue_date": "2026-10-07", "batch_ids": ["reported"]})
                self.assertEqual(following["candidates"], [])
            finally:
                store.close()


class TransactionDedupTests(unittest.TestCase):
    def report(self, title, text, slug):
        return {"title": title, "text": text, "url": f"https://example.kr/{slug}",
                "source_published_at": "2026-12-10T14:00:00+09:00"}

    def test_daily_wind_recount_regression(self):
        issue_path = Path(__file__).resolve().parents[1] / "data/wind-news/issues/2026/12/2026-12-11.r1.json"
        published = json.loads(issue_path.read_text(encoding="utf-8"))["items"]
        articles = [{**item, "title": item["headline"], "description": item["summary"], "url": item["source_url"]}
                    for item in published]
        self.assertEqual([len(group) for group in group_events(classified(articles)).values()], [15])

    def test_first_transition_loan_survives_headline_variants_in_both_industries(self):
        for industry, technology in (("wind", "육상풍력"), ("solar", "태양광")):
            with self.subTest(industry=industry):
                loan = f"NH투자증권은 {technology} 발전단지를 개발하는 플랫폼 기업에 운전자금을 대출했다고 10일 밝혔다."
                reports = [
                    self.report(f"NH證, 증권업계 첫 전환금융 실행…{technology} 개발기업에 대출", loan, "wire"),
                    self.report("NH투자증권, 증권업계 첫 전환 금융 성과…저탄소 산업 지원 시동",
                                loan.replace("운전자금을 대출", "운전자금 대출을 실행"), "economy"),
                    self.report(f"NH투자증권, {technology} 개발기업에 운전자금 대출…전환금융 확대",
                                "NH투자증권이 전환금융 사업 기반을 마련했다. " + loan, "trade"),
                    {**self.report(f"NH증권, 증권사 최초 전환금융…{technology} 개발기업에 자금 지원",
                                   loan + " NH농협금융그룹은 관련 전략을 추진했다.", "alias"),
                     "companies": ["NH투자증권", "NH농협금융그룹"]},
                    self.report(f"NH투자증권, 증권업계 첫 전환금융…{technology} 개발사에 자금 공급",
                                loan.replace("플랫폼 기업", "기업"), "plain"),
                ]
                self.assertEqual([len(group) for group in group_events(classified(reports), industry).values()], [5])

    def test_checked_summaries_prevent_duplicate_named_meetings_with_different_event_ids(self):
        day = "2026-12-09T14:00:00+09:00"
        candidates = [
            {"approved": True, "item": {"event_id": "a", "headline": "풍력산업협회, 보급체계 전환 앞두고 성장 해법 모색",
             "summary": "한국풍력산업협회는 12월 9일 ‘제2회 KWEIA 인사이트 조찬 세미나’를 개최했다.",
             "source_published_at": day, "wind_type": "공통"}},
            {"approved": True, "item": {"event_id": "b", "headline": "한국풍력산업협회, 풍력산업 경쟁력 강화 방안 모색",
             "summary": "한국풍력산업협회는 9일 제2회 ‘KWEIA 인사이트 조찬 세미나’를 개최했다고 밝혔다.",
             "source_published_at": day, "wind_type": "육상"}},
        ]
        self.assertEqual(len(select_public_items(candidates, {}, industry="wind")), 1)
        self.assertEqual(sum(c.get("publication_exclusion", {}).get("reason") == "duplicate_event"
                             for c in candidates), 1)
        candidates[1]["item"]["summary"] = candidates[1]["item"]["summary"].replace("제2회", "제3회")
        self.assertEqual(len(select_public_items(candidates, {}, industry="wind")), 2)

    def test_rebid_plan_matches_reworded_coverage_but_keeps_the_formal_notice_separate(self):
        report = self.report("제주도가 밝힌 해상풍력 보급 현황",
                             "제주도는 추자해상풍력 사업자 공모를 연내 다시 내겠다고 밝혔다.", "report")
        interview = self.report("추자 해상풍력, 조건 손질해 연내 재공모",
                                "올해 말 변경 공모 공고를 목표로 준비하고 있다.", "interview")
        notice = self.report("추자 해상풍력 재공모 공고했다",
                             "추자 해상풍력 재공모의 참가 신청을 연내 받는다.", "notice")
        self.assertTrue(same_event(report, interview))
        self.assertFalse(same_event(report, notice))
        self.assertFalse(same_event(report, {**interview, "title": interview["title"].replace("추자", "한림")}))

    def test_separate_loan_facts_and_follow_up_approval_remain_distinct(self):
        title = "NH투자증권 증권업계 첫 전환금융, 육상풍력 개발기업에 대출"
        loan = "NH투자증권은 전남 육상풍력 발전단지 개발 플랫폼 기업에 운전자금 50억 원을 대출했다고 10일 밝혔다."
        original = self.report(title, loan, "first")
        for edited in (loan.replace("50억", "70억"), loan.replace("전남", "경북"), loan.replace("10일", "9일"),
                       loan.replace("NH투자증권", "한국투자증권")):
            other_title = title.replace("NH투자증권", "한국투자증권") if "한국투자증권" in edited else title
            self.assertFalse(same_event(original, self.report(other_title, edited, "other")))
        self.assertFalse(same_event(original, {**original, "title": "NH투자증권 지원 육상풍력단지 인허가 승인"}))
        self.assertFalse(same_event({**original, "project_name": "사업 A"}, {**original, "project_name": "사업 B"}))
        self.assertFalse(same_event({**original, "text": loan.replace("전남", "전남 해남군")},
                                    {**original, "text": loan.replace("전남", "전남 장흥군")}))
        self.assertFalse(same_event({**original, "text": loan.replace("발전단지", "‘바람골’ 발전단지")},
                                    {**original, "text": loan.replace("발전단지", "‘해오름’ 발전단지")}))

    def test_recount_reuses_full_cutoff_and_releases_slots_for_other_events(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp) / "news.duckdb")
            self.addCleanup(store.close)
            source = {"source_id": "fixture", "name": "시험매체", "discovery": "naver_news_search",
                      "allow_body": True, "domestic": True, "language": "ko", "required": True}
            policy = {"automatic_publication": True, "review_mode": "codex_oauth", "max_summary_candidates": 2,
                      "require_rights_review": False}
            def summarize(article, _):
                return {"summary": article["title"], "valid": True, "review_required": False,
                        "validation_status": "CODEX_VERIFIED"}
            pipeline = Pipeline(store, {"sources": [source]}, policy, summarize)
            title = "NH투자증권, 증권업계 첫 전환금융…육상풍력 개발기업에 대출"
            loan = "NH투자증권은 육상풍력 발전단지 개발 플랫폼 기업에 운전자금을 대출했다고 10일 밝혔다."
            reports = [
                self.report(title, loan, "first"),
                self.report("NH證, 육상풍력 개발기업에 운전자금 대출…전환금융 확대", loan, "second"),
                self.report("강원도 대관령 육상풍력 발전단지 착공", "강원도에서 대관령 육상풍력 발전단지를 착공했다.", "third"),
                {**self.report("전남 육상풍력 발전단지 준공", "전남 육상풍력 발전단지가 준공됐다.", "future"),
                 "source_published_at": "2026-12-11T07:30:00+09:00"},
            ]
            pipeline.ingest({"articles": [{**a, "source_id": "fixture", "source_name": "시험매체",
                                           "evidence_scope": "full_text", "published_at_basis": "publisher_article_meta"}
                                          for a in reports],
                             "source_results": [{"source_id": "fixture", "status": "success", "count": 4}]}, "cutoff")
            payload = {"issue_date": "2026-12-11", "batch_ids": ["cutoff"]}
            initial = pipeline.prepare(payload)
            store.call(lambda db: db.execute("UPDATE issues SET state='WEB_VERIFIED'").fetchall(), write=True)
            correction = {**payload, "correction_reason": EVENT_RECOUNT_REASON}
            with self.assertRaisesRegex(ValueError, "recount_requires_all_frozen_articles"):
                pipeline.prepare({**correction, "article_ids": [initial["payload"]["items"][0]["representative_article_id"]]})
            result = pipeline.prepare(correction)
            counts = result["payload"]["counts"]
            self.assertEqual((counts["fetched"], counts["published_topics"], counts["merged_duplicates"]), (4, 2, 1))
            self.assertEqual(sorted(len(c["member_article_ids"]) for c in result["candidates"]), [1, 2])


if __name__ == "__main__":
    unittest.main()
