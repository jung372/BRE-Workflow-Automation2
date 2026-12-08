import copy
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

if not all(importlib.util.find_spec(x) for x in ("duckdb", "polars")):
    raise unittest.SkipTest("wind-news isolated dependencies are not installed")

from news.official_wind import KNREC_SOURCE_ID
from news.pipeline import Pipeline, automatic_allowed, classify, normalize_url
from news.store import Conflict, Store, canonical

COLLECTION = {"sources": [{"source_id": "fixture", "name": "시험매체", "hosts": ["example.kr"], "enabled": True, "required": True, "domestic": True, "language": "ko", "rights_reviewed": True}]}
POLICY = {"automatic_publication": False, "require_rights_review": True, "max_items": 15}


def summary(article, config):
    return {"summary": "검증된 시험 요약: " + article["title"], "valid": True, "review_required": False}


class PipelineTests(unittest.TestCase):
    def test_search_discovered_publisher_survives_db_normalization(self):
        self.pipeline.collection['sources'][0].update(discovery='naver_news_search',allow_body=True)
        payload = copy.deepcopy(self.fixture)
        payload['articles'] = [dict(payload['articles'][0],url='https://new-paper.kr/story/1',
            source_name='새로운 매체', title='모노파일 공급 확대',text='국내 해상 단지에 공급한다.')]
        result = self.pipeline.ingest(payload,'new-publisher')
        self.assertEqual(result['ingested'],1)
        self.assertEqual(result['publisher_counts'],{'새로운 매체':1})
        record = self.pipeline.prepare({'issue_date':'2026-09-30','batch_ids':['new-publisher']})
        self.assertEqual(record['candidates'][0]['item']['source_name'],'새로운 매체')

    def test_summary_limit_is_separate_from_verification_failure(self):
        self.pipeline.policy['max_summary_candidates'] = 1
        result = self.prepare()
        self.assertEqual(result['payload']['counts']['deferred'],1)
        self.assertEqual(result['payload']['counts']['held'],1)  # one manual-review candidate

    def test_contract_cancellation_requires_contract_context(self):
        self.assertEqual(classify({'title':'풍력 투자를 앞둔 발전사', 'text':'재무 체력이 약해지는 셈이다.'})['contract_stage'], '미확인')
        self.assertEqual(classify({'title':'풍력 공급계약을 해지했다'})['contract_stage'], '해지·변경')
        self.assertEqual(classify({'title':'풍력 공급계약 변경'})['contract_stage'], '해지·변경')

    def test_headline_subject_wins_over_incidental_safety_reference(self):
        for title, expected in [
            ('전력망 더 짓기 전에 있는 망부터 사용', '인허가·정책'),
            ('해상풍력, 어민 보상 넘어 함께 돈 버는 바다', '민원·수용성'),
            ('해상풍력 작업 중 안전사고 발생', '사고·안전')]:
            self.assertEqual(classify({'title': title, 'text': '풍력 설비의 안전사고 가능성도 검토했다.'})['primary_category'], expected)

    def test_deep_body_mention_does_not_turn_project_into_accident(self):
        article = {'title':'풍력 발전 사업의 변화', 'text':'새로운 산업 동향을 소개한다. ' * 40 + '과거 안전사고에 대해서도 언급했다.'}
        self.assertEqual(classify(article)['primary_category'], '기타 주요 동향')

    def test_wind_type_uses_the_headline_and_lead(self):
        cases = [
            ("태백시, 육상 풍력 발전단지 착공", "해상풍력 투자도 검토하고 있다.", "육상"),
            ("전남 해상풍력 허가", "육상풍력 투자도 검토하고 있다.", "고정식 해상"),
            ("동해 부유식 풍력 착공", "", "부유식 해상"),
            ("정부, 육·해상풍력 입찰 계획 발표", "해상풍력 입찰을 확대한다.", "공통"),
            ("정부, 재생에너지 입찰 계획 발표", "육상풍력과 해상풍력 일정을 공개했다.", "공통"),
            ("재생에너지 계통 접속 기준 개편", "정부는 해상풍력 사업에도 새 기준을 적용한다.", "공통"),
            ("태백 발전단지 착공", "새 onshore wind 단지가 착공했다.", "육상"),
            ("태백 가덕산풍력 증설 준공", "발전단지가 준공됐다.", "육상"),
        ]
        for title, text, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(classify({"title": title, "text": text})["wind_type"], expected)

    def test_onshore_article_uses_summary_budget_before_newer_offshore_deal(self):
        self.pipeline.policy.update(max_summary_candidates=1)
        self.pipeline.collection["sources"][0]["allow_body"] = True
        calls = []
        self.pipeline.summarizer = lambda article, config: (calls.append(article["title"]) or summary(article, config))
        onshore = "태백시 육상 풍력 발전단지 착공"
        reports = [
            (onshore, "시가 발전단지 공사를 시작했다. 사업자는 과거 해상풍력도 건설했다.", "10:00"),
            ("태백시 해상풍력 개발사 지분 매각", "해상풍력 개발사의 지분 매각을 결정했다.", "12:00"),
        ]
        self.prepare(payload=self.wind_reports(reports))
        self.assertEqual(calls, [onshore])

    def test_onshore_leads_daily_issue_and_both_offshore_types_share_limit(self):
        self.pipeline.policy.update(automatic_publication=True, review_mode="codex_oauth")
        self.pipeline.summarizer = lambda article, config: {**summary(article, config), "validation_status": "CODEX_VERIFIED"}
        onshore = "태백 육상풍력 발전단지 준공"
        shared = "정부, 육·해상풍력 경쟁입찰 계획 공개"
        offshore_titles = [
            "동해 부유식 풍력 착공", "태안 해상풍력 발전단지 사고", "서해 해상풍력 PF 체결",
            "영광 해상풍력 발전사업 허가", "신안 안좌 해상풍력 사업 상업운전", "고흥 해상풍력 계통 접속 전력망 개통",
            "군산 해상풍력 터빈 공급계약",
        ]
        reports = [(title, title, "11:00") for title in [*offshore_titles, onshore, shared]]
        record = self.prepare(payload=self.wind_reports(reports))
        for result in (record, self.approve(record)):
            items = result["payload"]["items"]
            self.assertEqual([item["headline"] for item in items[:2]], [onshore, shared])
            self.assertEqual(len(items), 7)
            self.assertIn("부유식 해상", {item["wind_type"] for item in items})
            self.assertEqual(sum(c.get("publication_exclusion", {}).get("reason") == "offshore_daily_limit"
                                 for c in result["candidates"]), 2)

    def test_daily_issue_can_publish_over_twelve_with_onshore_and_renewable_common_stories(self):
        self.pipeline.policy.update(automatic_publication=True, review_mode="codex_oauth",
                                    max_summary_candidates=13)
        self.pipeline.summarizer = lambda article, config: {**summary(article, config), "validation_status": "CODEX_VERIFIED"}
        onshore = ["태백 가덕산풍력 증설 준공", "홍천 산지 풍력발전단지 착공", "군위 육상 풍력 터빈 공급계약",
                   "정선군 육상풍력 환경영향평가서 공개"]
        common = ["재생에너지 계통 접속 기준 개편", "재생에너지 입찰시장 운영계획 공개",
                  "한전, 재생에너지 출력제어 기준 발표", "재생에너지 직접 전력구매계약 체결 지원",
                  "재생에너지 주민 참여 수익 배분 확대", "재생에너지 보급 목표 상향",
                  "재생에너지 설비 전력망 보강", "재생에너지 이익공유 조례 공포"]
        offshore = ["동해 부유식 풍력 착공", "태안 해상풍력 발전단지 사고", "서해 해상풍력 PF 체결",
                    "영광 해상풍력 발전사업 허가", "신안 해상풍력 상업운전", "고흥 해상풍력 공급계약"]
        reports = [(title, title + " 결정이 발표됐다.", "11:00") for title in [*offshore, *onshore, *common]]
        reports.extend([
            ("정선군 육상풍력 주민 설명회", "주민을 대상으로 설명회를 개최했다.", "10:00"),
            ("태양광 발전소 준공", "태양광 발전소가 준공됐다. 회사는 풍력 사업도 운영한다.", "12:00"),
        ])
        record = self.prepare(payload=self.wind_reports(reports))
        items = record["payload"]["items"]
        self.assertEqual(len(items), 13)
        self.assertEqual(sum(item["wind_type"] == "육상" for item in items), 4)
        selected_common = {item["headline"] for item in items if item["wind_type"] == "공통"}
        self.assertEqual(len(selected_common), 4)
        self.assertLessEqual(selected_common, set(common))
        self.assertEqual(sum(item["wind_type"].endswith("해상") for item in items), 5)

    def test_event_day_official_notice_and_relevant_common_story_get_summary_slots(self):
        self.pipeline.policy.update(automatic_publication=True, review_mode="codex_oauth",
                                    max_summary_candidates=2)
        self.pipeline.collection["sources"][0]["allow_body"] = True
        self.pipeline.collection["sources"].append({
            **self.pipeline.collection["sources"][0], "source_id": KNREC_SOURCE_ID, "required": False})
        self.pipeline.summarizer = lambda article, config: {**summary(article, config), "validation_status": "CODEX_VERIFIED"}
        notice = "육상풍력 고정가격계약 경쟁입찰 종합설명회 안내"
        common = "전기사업 설비용량 10% 이하 변경 신고제 추진"
        incidental = "전기차 세액공제 개정안 의결"
        offshore = "해상풍력 신규 프로젝트 착공"
        payload = self.wind_reports([
            (notice, "설명회를 개최합니다. 일시: 2026. 9. 30. 10:30", "09:00"),
            (common, "전기사업법 개정을 추진한다. 신고 기준을 마련한다. 풍력 발전사업에도 적용한다.", "10:00"),
            (incidental, "전기차 생산 세액공제를 신설한다. 국산 차량에만 적용한다. 과거 풍력 법안을 처리했다.", "11:00"),
            (offshore, "해상풍력 신규 프로젝트에 착공했다.", "12:00"),
        ])
        payload["articles"][0].update(source_id=KNREC_SOURCE_ID, source_published_at="2026-09-23T00:00:00+09:00")
        payload["source_results"].append({"source_id": KNREC_SOURCE_ID, "status": "success", "count": 1})
        record = self.prepare(payload=payload)
        self.assertEqual([item["headline"] for item in record["payload"]["items"]], [notice, common])
        self.assertFalse(record["payload"]["items"][0]["late_arrival"])
        self.assertEqual(record["payload"]["counts"]["eligible_articles"], 3)
        self.assertEqual(record["payload"]["counts"]["deferred"], 1)

    def wind_reports(self, reports):
        return {"articles": [dict(source_id="fixture", title=title, description="", text=body,
                                  url=f"https://example.kr/priority/{index}",
                                  source_published_at=f"2026-09-29T{clock}:00+09:00")
                             for index, (title, body, clock) in enumerate(reports)],
                "source_results": [{"source_id": "fixture", "status": "success", "count": len(reports)}]}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "news.duckdb")
        self.pipeline = Pipeline(self.store, copy.deepcopy(COLLECTION), copy.deepcopy(POLICY), summary)
        self.fixture = json.loads((Path(__file__).parent / "fixtures" / "wind_news" / "articles.json").read_text(encoding="utf-8"))

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def prepare(self, batch="batch-1", payload=None):
        self.pipeline.ingest(payload or self.fixture, batch)
        return self.pipeline.prepare({"issue_date": "2026-09-30", "batch_ids": [batch]})

    def approve(self, record, **extras):
        return self.pipeline.review(record["issue_id"], {"revision": record["revision"], "approval_hash": record["content_hash"], "action": "approve", "reason": "fixture evidence checked", **extras})

    def test_url_tracking_removed_article_query_preserved(self):
        self.assertEqual(normalize_url("https://example.kr/news?id=001&utm_campaign=a#fragment", ["example.kr"]), "https://example.kr/news?id=001")
        for url in ("http://example.kr/", "https://example.kr.evil/", "https://user:secret@example.kr/"):
            with self.assertRaises(ValueError):
                normalize_url(url, ["example.kr"])

    def test_paid_and_unverified_articles_are_excluded_before_storage_and_summary(self):
        self.pipeline.policy["require_free_access"] = True
        payload = copy.deepcopy(self.fixture)
        sample = payload["articles"][0]
        payload["articles"] = [dict(sample, url=f"https://example.kr/{number}", **flags)
            for number, flags in enumerate([{"access_status": "free"}, {"access_status": "paid"},
                {}, {"access_status": "free", "is_paywalled": True}, {"access_status": "free", "is_paywalled": "false"}])]
        calls = []
        self.pipeline.summarizer = lambda article, cfg: (calls.append(article) or summary(article, cfg))
        ingested = self.pipeline.ingest(payload, "access-filter")
        self.assertEqual((ingested["ingested"], ingested["excluded"]), (1, 4))
        self.assertEqual(self.store.call(lambda db: db.execute("SELECT count(*) FROM articles").fetchone()[0]), 1)
        self.pipeline.prepare({"issue_date": "2026-09-30", "batch_ids": ["access-filter"]})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["access_status"], "free")

    def test_enabling_free_only_also_filters_existing_unverified_batches(self):
        self.pipeline.ingest(self.fixture, "legacy")
        self.pipeline.policy["require_free_access"] = True
        self.pipeline.summarizer = lambda *args: self.fail("Unverified article reached LLM")
        record = self.pipeline.prepare({"issue_date": "2026-09-30", "batch_ids": ["legacy"]})
        self.assertEqual(record["candidates"], [])

    def test_scope_excludes_overseas_markets_and_rnd_prioritizes_developer_sales(self):
        for industry, sector in (("wind", "풍력"), ("solar", "태양광")):
            with (self.subTest(industry=industry), tempfile.TemporaryDirectory() as directory,
                  closing(Store(Path(directory) / "news.duckdb")) as store):
                collection = copy.deepcopy(COLLECTION)
                collection["sources"][0]["allow_body"] = True
                policy = {**POLICY, "industry": industry, "automatic_publication": True,
                          "review_mode": "codex_oauth", "max_summary_candidates": 2, "max_items": 1}
                calls = []

                def verified(article, config):
                    calls.append(article["title"])
                    return {**summary(article, config), "validation_status": "CODEX_VERIFIED"}

                pipeline = Pipeline(store, collection, policy, verified)
                sale = f"영국 {sector} 개발사 지분 매각 계약 체결"
                local = f"울산시 {sector} 발전소 준공"
                stories = [
                    (f"미국 {sector} 시장 올해 성장 전망", f"미국의 {sector} 신규 설비가 늘었다."),
                    (f"글로벌 {sector} 시장 동향과 개발사 M&A 전망", f"해외 {sector} 업계의 동향을 정리했다."),
                    (f"국내 {sector} 기업의 미국 시장 진출", "미국에 발전소를 건설한다."),
                    (f"국내 {sector} 핵심기술 연구개발 착수", f"{sector} 실증 시험을 한다."),
                    (f"국내 {sector} 개발사, 신기술 특허 인수", "연구개발에 사용할 특허를 인수했다."),
                    (f"{sector} 산업의 새 움직임", "덴마크 시장의 신규 발전 프로젝트가 늘었다."),
                    (local, "국내 발전소가 상업운전을 시작했다. 앞서 독일 연구진과 기술 개발도 진행했다."),
                    (sale, f"영국 {sector} 디벨로퍼의 경영권을 매각하는 계약을 체결했다."),
                ]
                sample = self.fixture["articles"][0]
                payload = {**self.fixture, "articles": [
                    dict(sample, url=f"https://example.kr/scope/{index}", title=title, description="", text=body,
                         companies=[], region=None, project_name=None, event_date=None)
                    for index, (title, body) in enumerate(stories)
                ]}
                self.assertEqual(pipeline.ingest(payload, "scope-batch")["ingested"], len(stories))
                record = pipeline.prepare({"issue_date": "2026-09-30", "batch_ids": ["scope-batch"]})
                self.assertEqual(calls, [sale, local])
                self.assertEqual(record["payload"]["counts"]["eligible_articles"], 2)
                self.assertEqual([item["headline"] for item in record["payload"]["items"]], [sale])

    def test_mou_epc_and_finance_stages_never_merge(self):
        result = self.prepare()
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual({c["item"]["contract_stage"] for c in result["candidates"]}, {"MOU", "본계약"})
        for title, stage in (("풍력 금융약정", "금융약정"), ("풍력 금융종결", "금융종결"), ("풍력 대출 실행", "실행")):
            self.assertEqual(classify({"title": title})["contract_stage"], stage)
        with self.assertRaises(ValueError):
            self.pipeline.review(result["issue_id"], {"revision": 1, "approval_hash": result["content_hash"], "action": "merge", "item_ids": [c["item"]["event_id"] for c in result["candidates"]], "reason": "cannot merge stages"})

    def test_default_draft_approval_and_edit_invalidates_old_hash(self):
        result = self.prepare()
        self.assertEqual(result["state"], "REVIEW_REQUIRED")
        self.assertEqual(result["payload"]["items"], [])
        approved = self.approve(result)
        self.assertEqual(approved["state"], "READY")
        self.assertEqual(len(approved["payload"]["items"]), 2)
        edited = self.pipeline.review(result["issue_id"], {"revision": 1, "approval_hash": approved["content_hash"], "action": "edit", "item_ids": [approved["candidates"][0]["item"]["event_id"]], "changes": {"summary": "편집자가 수정한 요약"}, "reason": "clarity"})
        self.assertIsNone(edited["approval_hash"])
        with self.assertRaises(Conflict):
            self.approve(approved)

    def test_coverage_failure_cannot_be_overridden_empty_success_is_reviewable(self):
        failed = self.prepare(payload={"articles": [], "source_results": [{"source_id": "fixture", "status": "parse_error", "count": 0}]})
        self.assertEqual(failed["state"], "BLOCKED")
        with self.assertRaises(Conflict):
            self.approve(failed)
        self.pipeline.ingest({"articles": [], "source_results": [{"source_id": "fixture", "status": "success_zero", "count": 0}]}, "healthy")
        recovered = self.pipeline.prepare({"issue_date": "2026-09-30", "batch_ids": ["healthy"], "retry_blocked": True})
        self.assertEqual(recovered["revision"], 2)
        self.assertEqual(self.approve(recovered)["payload"]["content_status"], "no_news")

    def test_optional_failure_partial_required_saturation_blocks(self):
        self.pipeline.collection["sources"].append({**COLLECTION["sources"][0], "source_id": "optional", "required": False})
        payload = copy.deepcopy(self.fixture)
        payload["source_results"].append({"source_id": "optional", "status": "request_error", "count": 0})
        result = self.prepare(payload=payload)
        self.assertEqual(result["payload"]["content_status"], "partial")
        self.assertNotEqual(result["state"], "BLOCKED")

    def test_non_wind_result_is_excluded_without_downgrading_healthy_source(self):
        payload = copy.deepcopy(self.fixture)
        payload["articles"][0]["title"] = "태양광 소식"
        payload["articles"][0]["description"] = "태양광 사업 소식"
        payload["articles"][0].update(project_name=None, region=None, companies=[], event_date=None)
        result = self.prepare(payload=payload)
        self.assertNotEqual(result["state"], "BLOCKED")
        self.assertEqual(len(result["candidates"]), 1)

    def test_frozen_batch_does_not_take_later_article_content(self):
        self.pipeline.ingest(self.fixture, "frozen")
        changed = copy.deepcopy(self.fixture)
        changed["articles"][0]["title"] = "전남 새바람 해상풍력 MOU 체결 수정"
        self.pipeline.ingest(changed, "later")
        result = self.pipeline.prepare({"issue_date": "2026-09-30", "batch_ids": ["frozen"]})
        self.assertTrue(any("EPC 본계약" in c["item"]["headline"] for c in result["candidates"]))
        self.assertEqual(result["batch_ids"], ["frozen"])

    def test_exact_syndication_merges_and_can_split_and_change_representative(self):
        payload = copy.deepcopy(self.fixture)
        second = copy.deepcopy(payload["articles"][0])
        second.update(url="https://example.kr/news?id=003")
        payload["articles"] = [payload["articles"][0], second]
        result = self.prepare(payload=payload)
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(len(candidate["member_article_ids"]), 2)
        changed = self.pipeline.review(result["issue_id"], {"revision": 1, "approval_hash": result["content_hash"], "action": "representative", "item_ids": [candidate["item"]["event_id"]], "article_id": candidate["member_article_ids"][-1], "reason": "source correction"})
        split = self.pipeline.review(result["issue_id"], {"revision": 1, "approval_hash": changed["content_hash"], "action": "split", "item_ids": [candidate["item"]["event_id"]], "reason": "different events confirmed"})
        self.assertEqual(len(split["candidates"]), 2)
        self.assertEqual(split["payload"]["items"], [])

    def test_cutoff_excludes_future_and_late_arrival_is_explicit(self):
        payload = copy.deepcopy(self.fixture)
        payload["articles"][0]["source_published_at"] = "2026-09-30T07:30:00+09:00"
        payload["articles"][1]["source_published_at"] = "2026-09-28T10:00:00+09:00"
        result = self.prepare(payload=payload)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertTrue(result["candidates"][0]["item"]["late_arrival"])

    def test_automatic_requires_measured_gate_not_boolean(self):
        self.assertFalse(automatic_allowed({"automatic_publication": True, "quality_gate": {"approved": True}}))
        self.assertTrue(automatic_allowed({"automatic_publication": True, "quality_gate": {"approved": True, "private_days": 7, "evaluated_article_pairs": 200, "evaluated_events": 50, "verified_representatives": 50, "merge_precision": .95, "merge_recall": .90, "stage_merge_errors": 0, "fact_match_rate": 1}}))

    def test_oauth_verified_sensitive_article_is_ready_without_manual_review(self):
        self.pipeline.policy.update(automatic_publication=True, review_mode="codex_oauth")
        self.pipeline.summarizer = lambda a, c: {"summary": "풍력 사고를 확인한 자체 요약", "valid": True, "validation_status": "CODEX_VERIFIED", "review_required": False, "metadata": {"companies": ["바람건설"], "project_name": "새바람", "region": "전남"}}
        payload = copy.deepcopy(self.fixture)
        payload["articles"][0]["title"] = "전남 새바람 해상풍력 사고 조사"
        result = self.prepare(payload=payload)
        self.assertEqual(result["state"], "READY")
        self.assertEqual(len(result["payload"]["items"]), 2)
        self.assertTrue(any(item["companies"] == ["바람건설"] for item in result["payload"]["items"]))

    def test_oauth_failure_is_held_partial_and_cannot_fabricate_no_news(self):
        self.pipeline.policy.update(automatic_publication=True, review_mode="codex_oauth")
        self.pipeline.summarizer = lambda a, c: {"summary": "", "valid": False, "review_required": True}
        result = self.prepare()
        self.assertEqual(result["state"], "READY")
        self.assertEqual(result["payload"]["content_status"], "partial")
        self.assertEqual(result["payload"]["counts"]["held"], 2)
        self.assertEqual(result["payload"]["items"], [])

    def test_oauth_hold_preserves_safe_operator_diagnostic(self):
        self.pipeline.policy.update(automatic_publication=True, review_mode="codex_oauth")
        self.pipeline.summarizer = lambda a, c: {"summary": "", "valid": False, "review_required": True, "fallback_reason": "CODEX_CHATGPT_LOGIN_REQUIRED"}
        result = self.prepare()
        self.assertEqual({c["reason"] for c in result["candidates"]}, {"CODEX_CHATGPT_LOGIN_REQUIRED"})
        self.assertNotIn("CODEX_CHATGPT_LOGIN_REQUIRED", canonical(result["payload"]))

    def test_oauth_never_accepts_valid_extractive_fallback_as_review(self):
        self.pipeline.policy.update(automatic_publication=True, review_mode="codex_oauth")
        self.pipeline.summarizer = lambda a, c: {"summary": a["title"], "valid": True, "review_required": False, "validation_status": "EXTRACTIVE_FALLBACK"}
        result = self.prepare()
        self.assertEqual(result["payload"]["items"], [])
        self.assertEqual(result["payload"]["counts"]["held"], 2)
        self.assertEqual(result["payload"]["content_status"], "partial")

    def test_old_published_metadata_kept_when_raw_evidence_purged(self):
        record = self.approve(self.prepare())
        self.pipeline.ingest(self.fixture, "repeat-batch")
        self.store.call(lambda db: db.execute("UPDATE articles SET updated_at='2020-01-01T00:00:00+00:00'").fetchall(), write=True)
        # Legacy rows may already have compacted article evidence but still
        # retain raw fields in the snapshots of the same article.
        self.store.call(lambda db: db.execute("UPDATE articles SET evidence='{}' WHERE article_id=(SELECT min(article_id) FROM articles)"), write=True)
        self.assertEqual(self.pipeline.purge_expired_evidence(), 2)
        after = self.store.issue(record["issue_id"])
        self.assertEqual(after["payload"], record["payload"])
        for row in self.store.call(lambda db: db.execute("SELECT evidence FROM articles").fetchall()):
            self.assertNotIn("description", json.loads(row[0]))
        snapshots = self.store.call(lambda db: db.execute("SELECT article_snapshot FROM batch_articles ORDER BY batch_id,article_id").fetchall())
        self.assertEqual(len(snapshots), 4)
        for (raw,) in snapshots:
            snapshot = json.loads(raw)
            self.assertNotIn("text", snapshot)
            self.assertNotIn("description", snapshot)
            self.assertTrue(snapshot["title"])
        self.pipeline.purge_expired_evidence()
        self.assertEqual(self.store.call(lambda db: db.execute("SELECT article_snapshot FROM batch_articles ORDER BY batch_id,article_id").fetchall()), snapshots)

    def test_correction_can_freeze_only_original_published_members(self):
        self.pipeline.policy["max_summary_candidates"] = 1
        original = self.prepare()
        candidate = next(c for c in original["candidates"] if c["reason"] != "SUMMARY_BUDGET_EXHAUSTED")
        approved = self.approve(original, item_ids=[candidate["item"]["event_id"]])
        self.store.call(lambda db: db.execute("UPDATE issues SET state='COMMITTED'").fetchall(), write=True)
        self.pipeline.policy["max_summary_candidates"] = 20
        corrected = self.pipeline.prepare({"issue_date": original["payload"]["issue_date"], "correction_reason": "동일 사건 통합", "batch_ids": approved["batch_ids"], "article_ids": candidate["member_article_ids"]})
        self.assertEqual(corrected["revision"], 2)
        self.assertEqual(len(corrected["candidates"]), 1)
        self.assertEqual(corrected["candidates"][0]["member_article_ids"], candidate["member_article_ids"])
        self.assertEqual(corrected["batch_ids"], approved["batch_ids"])

    def test_correction_selection_rejects_missing_and_duplicate_frozen_members(self):
        original = self.approve(self.prepare())
        self.store.call(lambda db: db.execute("UPDATE issues SET state='COMMITTED'").fetchall(), write=True)
        article_id = original["candidates"][0]["member_article_ids"][0]
        for ids in (["missing"], [article_id, article_id], [], "bad"):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.pipeline.prepare({"issue_date": original["payload"]["issue_date"], "correction_reason": "duplicate correction", "batch_ids": original["batch_ids"], "article_ids": ids})
        self.assertEqual(self.store.issue(original["issue_id"])["revision"], 1)

    def test_article_selection_is_restricted_to_correction_requests(self):
        self.pipeline.ingest(self.fixture, "frozen")
        with self.assertRaisesRegex(ValueError, "invalid_correction_article_ids"):
            self.pipeline.prepare({"issue_date": "2026-09-30", "batch_ids": ["frozen"], "article_ids": ["arbitrary"]})


if __name__ == "__main__":
    unittest.main()
