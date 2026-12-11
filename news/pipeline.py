"""Deterministic normalization, evidence boundaries, frozen issue revisions."""
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import html
import json
import re
import time as monotonic_time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import polars as pl

from .municipalities import headline_municipalities
from .official_wind import KNREC_SOURCE_ID, notice_event_date
from .profiles import profile_for
from .store import Conflict, canonical, digest, utcnow
from .relevance import (OFFSHORE_WIND_TYPES, classify_wind_type, common_wind_subject, editorial_order,
                        editorial_priority, editorial_scope, industry_relevant, representative_order)
from .dedup import (RULE_VERSION, agreement_anchor, agreement_classification, event_anchor, group_events,
                    publication_evidence, same_event)

KST = timezone(timedelta(hours=9))
SUCCESS = {"success", "success_zero"}
DAILY_CALL_LIMIT = "CODEX_DAILY_CALL_LIMIT"
RETRY_HELD_REASON = "일일 호출 한도로 보류된 태양광 기사를 재검증하여 추가 게시"
WIND_ADDENDUM_REASON = "육상풍력 공식 설명회와 풍력 공통 정책 기사를 추가 게시"
WIND_DAILY_TARGET = 13
PUBLIC_ITEM_FIELDS = {"event_id", "representative_article_id", "headline", "summary", "primary_category", "tags", "source_name", "source_url", "source_published_at", "timestamp_basis", "evidence_scope", "project_name", "companies", "region", "wind_type", "solar_type", "contract_stage", "late_arrival", "amount", "currency", "capacity", "capacity_unit", "event_date"}
EDITABLE_FIELDS = {"headline", "summary", "primary_category", "tags", "project_name", "companies", "region", "wind_type", "solar_type", "contract_stage"}


def instant(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timezone_required")
    return parsed.astimezone(timezone.utc)


def empty_held_issue(payload):
    return not payload["items"] and payload["counts"].get("held", 0) > 0


EVENT_RECOUNT_REASON = "07:30 마감 수집분 전체를 다시 집계하고 기업 약칭·행사명·사업 일정을 대조해 사건별 대표 기사 1개를 선정"


def window(issue_date, cutoff=None):
    day = date.fromisoformat(issue_date)
    end = datetime.combine(day, time(7, 30), tzinfo=KST)
    if cutoff is not None and instant(cutoff) != end.astimezone(timezone.utc):
        raise ValueError("cutoff_must_be_issue_date_0730_kst")
    return end - timedelta(days=1), end


def normalize_url(value, hosts):
    parts = urlsplit(str(value))
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443) or host not in hosts or "\\" in str(value) or any(ord(c) < 32 for c in str(value)):
        raise ValueError("unsafe_source_url")
    return article_url_key(parts)


def article_url_key(parts):
    # Article query identifiers are preserved; only known tracking keys disappear.
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid", "ref", "wlog_tag3"}]
    return urlunsplit((parts.scheme, (parts.hostname or "").lower().rstrip("."), parts.path or "/", urlencode(params), ""))


def clean(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", "", str(value or "")))).strip()


def free_access(article):
    """A missing paywall flag is not evidence that an article is free to read."""
    return article.get("access_status") == "free" and article.get("is_paywalled", False) is False


def classify(article, industry="wind"):
    profile = profile_for(industry)
    text = article["title"] + " " + article.get("description", "") + " " + article.get("text", "")
    stages = [("해지·변경", r"계약(?:을|이|의)?\s*(?:해지|변경)|(?:해지|변경)\s*(?:된|한)?\s*계약"), ("조건부 계약", r"조건부.{0,8}계약"), ("금융종결", r"금융종결|금융 종결|PF\s*종결|financial close"), ("실행", r"대출.{0,6}실행|자금.{0,6}집행"), ("금융약정", r"금융약정|금융 약정|대출 약정|대출약정"), ("MOU", r"MOU|양해각서|업무협약"), ("우선협상", r"우선협상"), ("본계약", r"본계약|EPC.{0,10}(체결|계약)|공급계약.{0,5}체결"), ("검토", r"검토|추진 예정")]
    matches = [name for name, pattern in stages if re.search(pattern, text, re.I)]
    # Multiple explicit stages can mean a historical comparison. Human review resolves it.
    stage = matches[0] if len(matches) == 1 else "미확인"
    categories = [("사고·안전", r"사고|사망|부상|화재|안전사고"), ("민원·수용성", r"민원|주민 반대|분쟁|소송|갈등"), ("금융·PF", r"금융|PF|대출|자금조달"), ("EPC·시공", r"EPC|시공"), ("MOU·협약", r"MOU|양해각서|업무협약"), ("터빈·공급계약", r"터빈|공급계약"), ("인허가·정책", r"인허가|허가|정책|법안|입찰"), ("착공·준공·상업운전", r"착공|준공|상업운전"), ("산업·공급망", r"공급망|해저케이블|하부구조|설치선|O&M")]
    if industry == "solar":
        categories = [(name.replace("터빈·공급계약", "모듈·공급계약"), pattern.replace("터빈", "모듈|인버터|셀 공장|폴리실리콘")) for name, pattern in categories]
        categories += [("전력시장·계약", r"SMP|REC|PPA|RE100|고정가격"), ("계통·운영", r"출력제어|계통|접속|유지보수|O&M")]
    # Full public articles contain historical/incidental accident or complaint
    # references. Classify the subject from the headline first, then the lead.
    headline_categories = [("민원·수용성", r"어민|상생|공존|수용성|보상"),
                           ("인허가·정책", r"전력망|계통|예측|풍황|RPS|입찰")]
    category = next((name for name, pattern in categories + headline_categories
                     if re.search(pattern, article["title"], re.I)), None)
    if category is None:
        lead = article.get("description") or article.get("text", "")[:400]
        category = next((name for name, pattern in categories if re.search(pattern, lead, re.I)), "기타 주요 동향")
    if industry == "solar":
        project_type = next((value for value in ("영농형", "수상형", "지붕형", "건물일체형", "지상형") if value.removesuffix("형") in text), "공통")
    else:
        project_type = classify_wind_type(article["title"], article.get("description", ""), article.get("text", ""))
    return {"contract_stage": stage, "primary_category": category, profile.type_field: project_type, "review_required": len(matches) > 1 or category in {"사고·안전", "민원·수용성"}, "stage_conflict": len(matches) > 1}


def event_key(article, classification):
    # Missing identity never causes fuzzy/transitive merging. Supplied project/entity
    # metadata is trusted only after its text occurrence has been checked at ingest.
    identity = (article.get("project_name"), article.get("region"), tuple(sorted(article.get("companies", []))), article.get("event_date"))
    if not all(identity) or classification["contract_stage"] == "미확인":
        # Only exact normalized syndicated content can merge without identity.
        # Distinct stages remain different even when a project is the same.
        return digest({"headline": article["title"], "evidence": article.get("description", "") or article.get("text", ""), "stage": classification["contract_stage"], "category": classification["primary_category"]})
    return digest({"identity": identity, "stage": classification["contract_stage"], "category": classification["primary_category"]})


def automatic_allowed(policy):
    if policy.get("review_mode") == "codex_oauth":
        return bool(policy.get("automatic_publication"))
    gate = policy.get("quality_gate", {})
    return bool(policy.get("automatic_publication") and gate.get("approved") and gate.get("private_days", 0) >= 7 and gate.get("evaluated_article_pairs", 0) >= 200 and gate.get("evaluated_events", 0) >= 50 and gate.get("verified_representatives", 0) >= 50 and gate.get("merge_precision", 0) >= .95 and gate.get("merge_recall", 0) >= .90 and gate.get("stage_merge_errors", 1) == 0 and gate.get("fact_match_rate", 0) == 1)


def publication_limits(policy, industry):
    max_items = min(15, max(0, int(policy.get("max_items", 15))))
    offshore_limit = min(max_items, max(0, int(policy.get("max_offshore_items", 5)))) if industry == "wind" else max_items
    return max_items, offshore_limit


def wind_daily_order(ordered, wind_type, max_items, offshore_limit):
    """Keep onshore priority while leaving room for offshore coverage in a full issue."""
    if max_items < WIND_DAILY_TARGET or len(ordered) <= WIND_DAILY_TARGET:
        return ordered
    non_offshore_first = WIND_DAILY_TARGET - offshore_limit
    if non_offshore_first <= 0 or not offshore_limit:
        return ordered
    onshore, common, offshore = [], [], []
    for entry in ordered:
        kind = wind_type(entry)
        if kind == "육상":
            onshore.append(entry)
        elif kind in OFFSHORE_WIND_TYPES:
            offshore.append(entry)
        else:
            common.append(entry)
    first_common = max(0, non_offshore_first - len(onshore))
    return onshore + common[:first_common] + offshore[:offshore_limit] + common[first_common:] + offshore[offshore_limit:]


def select_public_items(candidates, policy, *, industry, retained=()):
    """Apply editorial priority and daily limits to a single edition."""
    max_items, max_offshore_items = publication_limits(policy, industry)
    selected = list(retained)
    selected_ids = {item["event_id"] for item in retained}
    selected_evidence = [evidence for item in retained if (evidence := publication_evidence(item, industry))]
    municipalities = {name: item["event_id"] for item in retained for name in headline_municipalities(item["headline"])}
    offshore_count = sum(item.get("wind_type") in OFFSHORE_WIND_TYPES for item in retained)

    def priority(candidate):
        wind_type = candidate["item"].get("wind_type")
        return (*editorial_priority(wind_type, candidate.get("developer_deal")), wind_type not in OFFSHORE_WIND_TYPES)

    for candidate in candidates:
        candidate.pop("publication_exclusion", None)
    ordered = sorted((c for c in candidates if c["approved"]), key=priority, reverse=True)
    if industry == "wind":
        ordered = wind_daily_order(ordered, lambda c: c["item"]["wind_type"], max_items, max_offshore_items)
    for candidate in ordered:
        item = candidate["item"]
        if item["event_id"] in selected_ids:
            continue
        names = headline_municipalities(item["headline"])
        overlap = names & municipalities.keys()
        if overlap:
            candidate["publication_exclusion"] = {
                "reason": "municipality_daily_limit",
                "retained_events": {name: municipalities[name] for name in sorted(overlap)},
            }
            continue
        if len(selected) < max_items:
            offshore = item.get("wind_type") in OFFSHORE_WIND_TYPES
            if offshore and offshore_count >= max_offshore_items:
                candidate["publication_exclusion"] = {"reason": "offshore_daily_limit"}
                continue
            evidence = publication_evidence(item, industry)
            if evidence and (duplicate := next((other for other in selected_evidence
                                                if same_event(evidence, other, industry)), None)):
                candidate["publication_exclusion"] = {"reason": "duplicate_event",
                                                      "retained_event_id": duplicate["event_id"]}
                continue
            selected.append(item)
            selected_ids.add(item["event_id"])
            if evidence:
                selected_evidence.append(evidence)
            municipalities.update(dict.fromkeys(names, item["event_id"]))
            offshore_count += offshore
    return selected


def approval_digest(public, candidates, batch_ids):
    # The transport publication time is assigned after approval. All editorial
    # content, evidence/member decisions and frozen batches remain hash-bound.
    return digest({"issue": {k: v for k, v in public.items() if k != "published_at"}, "candidates": candidates, "batch_ids": batch_ids})


class Pipeline:
    def __init__(self, store, collection, policy, summarizer=None):
        self.store, self.collection, self.policy = store, collection, policy
        self.profile = profile_for(policy.get("industry", collection.get("industry", "wind")))
        if collection.get("industry", self.profile.industry) != self.profile.industry:
            raise ValueError("news_profile_mismatch")
        store.bind_industry(self.profile.industry)
        if summarizer is None:
            from .summarizer import summarize
            summarizer = summarize
        self.summarizer = summarizer

    def ingest(self, payload, batch_id):
        raw = payload.get("articles", [])
        results = payload.get("source_results", [])
        if not isinstance(raw, list) or len(raw) > 10000 or not isinstance(results, list):
            raise ValueError("invalid_batch")
        sources = {s["source_id"]: s for s in self.collection.get("sources", [])}
        if len({r.get("source_id") for r in results}) != len(results):
            raise ValueError("duplicate_source_result")
        allowed_status = SUCCESS | {"disabled", "auth_error", "request_error", "http_error", "parse_error", "partial", "saturated"}
        if any(r.get("source_id") not in sources or r.get("status") not in allowed_status or not isinstance(r.get("count"), int) or r["count"] < 0 for r in results):
            raise ValueError("invalid_source_result")
        normalized, rejected, excluded = [], [], 0
        for entry in raw:
            try:
                source = sources[entry["source_id"]]
                if not source.get("enabled", True) or not source.get("domestic") or source.get("language") != "ko":
                    raise ValueError("ineligible_source")
                if self.policy.get("require_free_access", False) and not free_access(entry):
                    excluded += 1
                    continue
                if source.get("discovery") == "naver_news_search":
                    from .search_sources import publisher_url
                    url = publisher_url(entry["url"])
                else:
                    url = normalize_url(entry["url"], source.get("hosts", source.get("allowed_hosts", [])))
                title, description = clean(entry["title"]), clean(entry.get("description"))
                text = clean(entry.get("text")) if source.get("allow_body", False) else ""
                if not title:
                    raise ValueError("missing_title")
                if not re.search(r"[가-힣]", title) or not industry_relevant(title, description + " " + text, self.profile.industry):
                    excluded += 1
                    continue
                published = instant(entry["source_published_at"])
                combined = title + " " + description + " " + text
                companies = entry.get("companies", [])
                if not isinstance(companies, list) or any(not isinstance(c, str) or not c.strip() or c not in combined for c in companies):
                    raise ValueError("unsupported_entity")
                project = entry.get("project_name")
                region = entry.get("region")
                event_date = entry.get("event_date")
                if project and project not in combined or region and region not in combined:
                    raise ValueError("unsupported_entity")
                if event_date and event_date not in combined:
                    event_date = None
                article_id = hashlib.sha256(url.encode()).hexdigest()
                normalized.append({"article_id": article_id, "url": url, "title": title, "description": description, "text": text, "source_id": source["source_id"], "source_name": source.get("name", source["source_id"]), "source_published_at": published.isoformat(), "timestamp_basis": entry.get("timestamp_basis", entry.get("published_at_basis", "source")), "evidence_scope": "full_text" if text else "description" if description else "title", "project_name": project, "companies": companies, "region": region, "event_date": event_date, "trust_score": source.get("trust_score", 0)})
                normalized[-1]["access_status"] = "free" if free_access(entry) else "paid" if entry.get("access_status") == "paid" else "unknown"
                if source.get("discovery") == "naver_news_search":
                    normalized[-1]["source_name"] = clean(entry.get("source_name"))[:100] or urlsplit(url).hostname
                normalized[-1]["access_basis"] = clean(entry.get("access_basis", ""))[:80]
                normalized[-1]["access_checked_at"] = instant(entry["access_checked_at"]).isoformat() if entry.get("access_checked_at") else None
            except (KeyError, ValueError, TypeError, OverflowError):
                rejected.append(entry.get("source_id") if isinstance(entry, dict) else None)
        # Polars performs vectorized whitespace cleanup and exact content dedup.
        if normalized:
            frame = pl.DataFrame(normalized, strict=False).with_columns(pl.col("title").str.replace_all(r"\s+", " ").str.strip_chars(), pl.col("description").str.replace_all(r"\s+", " ").str.strip_chars())
            normalized = frame.unique(subset=["url"], keep="last", maintain_order=True).to_dicts()
        safe_results = []
        for result in results:
            safe = {"source_id": result["source_id"], "status": result["status"], "count": result["count"]}
            if result.get("error_code"):
                safe["error_code"] = re.sub(r"[^A-Z0-9_]", "", str(result["error_code"]).upper())[:80]
            for field in ("discovered", "attempted", "excluded_restricted"):
                if isinstance(result.get(field), int) and 0 <= result[field] <= 10000:
                    safe[field] = result[field]
            # Structured counts only; never save search snippets or raw errors.
            for field in ("query_results", "publisher_results", "outcomes"):
                if isinstance(result.get(field), dict):
                    value = result[field]
                    if len(canonical(value)) <= 50000: safe[field] = value
            if result["source_id"] in rejected and result["status"] in SUCCESS:
                safe.update(status="parse_error", error_code="NORMALIZATION_FAILED")
            safe_results.append(safe)
        now = utcnow()
        def work(db):
            if db.execute("SELECT 1 FROM batches WHERE batch_id=?", [batch_id]).fetchone():
                return {"batch_id": batch_id, "ingested": len(normalized), "rejected": len(rejected)}
            db.execute("INSERT INTO batches VALUES (?,?,?)", [batch_id, now, canonical(safe_results)])
            for article in normalized:
                content_hash = digest({"title": article["title"], "description": article["description"], "text": article["text"]})
                metadata = {k: v for k, v in article.items() if k not in {"description", "text"}}
                evidence = {"description": article["description"], "text": article["text"], "captured_at": now, "content_hash": content_hash}
                db.execute("INSERT INTO articles VALUES (?,?,?,?,?,?,?) ON CONFLICT(article_id) DO UPDATE SET content_hash=excluded.content_hash,metadata=excluded.metadata,evidence=excluded.evidence,updated_at=excluded.updated_at", [article["article_id"], article["url"], content_hash, canonical(metadata), canonical(evidence), now, now])
                db.execute("INSERT INTO batch_articles VALUES (?,?,?) ON CONFLICT DO NOTHING", [batch_id, article["article_id"], canonical({**article, "content_hash": content_hash, "discovered_at": now})])
            return {"batch_id": batch_id, "ingested": len(normalized), "rejected": len(rejected), "excluded": excluded,
                    "source_results": safe_results, "publisher_counts": dict(pl.DataFrame(normalized).group_by("source_name").len().iter_rows()) if normalized else {}}
        return self.store.call(work, write=True)

    def prepare(self, payload):
        day = payload["issue_date"]
        start, end = window(day, payload.get("cutoff"))
        issue_id = self.profile.issue_id(day)
        previous = self.store.issue(issue_id)
        if payload.get("retry_daily_call_limit") is True:
            return self.retry_daily_call_limit(previous)
        addendum = payload.get("wind_addendum") is True
        reason = clean(payload.get("correction_reason"))
        if addendum:
            if (self.profile.industry != "wind" or not previous or previous["state"] != "WEB_VERIFIED"
                    or previous["revision"] != payload.get("base_revision") or not previous["payload"]["items"]
                    or not previous["batch_ids"] or reason != WIND_ADDENDUM_REASON
                    or self.policy.get("review_mode") != "codex_oauth" or not automatic_allowed(self.policy)
                    or not payload.get("batch_ids") or not payload.get("article_ids")):
                raise ValueError("WIND_ADDENDUM_REQUIRES_VERIFIED_EDITION")
        elif reason in {RETRY_HELD_REASON, WIND_ADDENDUM_REASON}:
            raise ValueError("RESERVED_QUOTA_CORRECTION_REASON" if reason == RETRY_HELD_REASON else "RESERVED_WIND_ADDENDUM_REASON")
        correction = bool(payload.get("correction_reason"))
        if previous and not correction:
            if previous["state"] != "BLOCKED" or not payload.get("retry_blocked"):
                return previous
        if correction and (not previous or previous["state"] not in {"COMMITTED", "WEB_VERIFIED"}):
            raise Conflict("correction_requires_published_issue")
        if reason == EVENT_RECOUNT_REASON and (not previous["batch_ids"]
                or payload.get("batch_ids") != previous["batch_ids"]
                or payload.get("article_ids") is not None):
            raise ValueError("recount_requires_all_frozen_articles")
        revision = previous["revision"] + 1 if previous else 1
        def read(db):
            batches = db.execute("SELECT batch_id,created_at,source_results FROM batches ORDER BY created_at,batch_id").fetchall()
            selected = payload.get("batch_ids")
            if selected is not None:
                if not isinstance(selected, list) or not selected or len(set(selected)) != len(selected):
                    raise ValueError("invalid_batch_ids")
                available = {b[0] for b in batches}
                if any(b not in available for b in selected):
                    raise ValueError("batch_not_found")
                batches = [b for b in batches if b[0] in selected]
            else:
                # A stale previous-day healthy batch cannot mask a failed cutoff run.
                next_midnight = datetime.combine(date.fromisoformat(day) + timedelta(days=1), time(), tzinfo=KST)
                batches = [b for b in batches if start.astimezone(timezone.utc) <= instant(b[1]) < next_midnight.astimezone(timezone.utc)]
            frozen_ids = [b[0] for b in batches]
            articles = []
            if frozen_ids:
                placeholders = ",".join("?" for _ in frozen_ids)
                by_article = {}
                for row in db.execute("SELECT a.article_id,a.metadata,a.evidence,a.discovered_at,a.content_hash,b.article_snapshot FROM articles a JOIN batch_articles b ON a.article_id=b.article_id JOIN batches z ON b.batch_id=z.batch_id WHERE b.batch_id IN (" + placeholders + ") ORDER BY z.created_at,z.batch_id", frozen_ids).fetchall():
                    article = json.loads(row[5]) if row[5] else {**json.loads(row[1]), **json.loads(row[2]), "discovered_at": row[3], "content_hash": row[4]}
                    by_article[row[0]] = article
                articles = list(by_article.values())
            published_articles, published_events, published_urls, recent_articles = set(), set(), set(), []
            seen_issues = set()
            for row in db.execute("SELECT payload,candidates,batch_ids FROM issues WHERE state IN ('COMMITTED','WEB_VERIFIED') AND (issue_id<>? OR ?) ORDER BY issue_date DESC,revision DESC", [issue_id, addendum]).fetchall():
                prior = json.loads(row[0])
                for item in prior["items"]:
                    published_articles.add(item["representative_article_id"])
                    published_events.add(item["event_id"])
                    published_urls.add(article_url_key(urlsplit(item["source_url"])))
                selected_events = {item["event_id"] for item in prior["items"]}
                selected_members = {item["representative_article_id"] for item in prior["items"]}
                for candidate in json.loads(row[1]):
                    if candidate["item"]["event_id"] in selected_events:
                        published_articles.update(candidate["member_article_ids"])
                        selected_members.update(candidate["member_article_ids"])
                # Compare the latest published edition on each of the preceding
                # two KST issue dates, including late arrivals and legacy IDs.
                latest = prior["issue_id"] not in seen_issues
                seen_issues.add(prior["issue_id"])
                last_day = end.date() if addendum else start.date()
                if not latest or not end.date() - timedelta(days=2) <= date.fromisoformat(prior["issue_date"]) <= last_day:
                    continue
                evidence = {item["representative_article_id"]: {
                    **item, "title": item["headline"], "url": item["source_url"],
                    "description": item["summary"]} for item in prior["items"]}
                prior_batches = json.loads(row[2])
                if prior_batches and selected_members:
                    batch_slots = ",".join("?" for _ in prior_batches)
                    member_slots = ",".join("?" for _ in selected_members)
                    snapshots = db.execute("SELECT a.article_id,a.article_snapshot FROM batch_articles a JOIN batches b ON a.batch_id=b.batch_id WHERE a.batch_id IN (" + batch_slots + ") AND a.article_id IN (" + member_slots + ") ORDER BY b.created_at,b.batch_id", [*prior_batches, *sorted(selected_members)]).fetchall()
                    for article_id, snapshot in snapshots:
                        if snapshot:
                            evidence[article_id] = json.loads(snapshot)
                recent_articles.extend(evidence.values())
            extra_ids = set()
            if addendum and frozen_ids[:-1] == previous["batch_ids"]:
                extra_ids = {row[0] for row in db.execute(
                    "SELECT article_id FROM batch_articles WHERE batch_id=?", [frozen_ids[-1]]).fetchall()}
            return batches, frozen_ids, articles, published_articles, published_events, published_urls, recent_articles, extra_ids
        batches, frozen_ids, articles, prior_articles, prior_events, prior_urls, recent_articles, extra_ids = self.store.call(read)
        selected_ids = payload.get("article_ids")
        if selected_ids is not None:
            if not correction or not isinstance(selected_ids, list) or not selected_ids or len(selected_ids) > 10000 or any(not isinstance(x, str) for x in selected_ids) or len(set(selected_ids)) != len(selected_ids):
                raise ValueError("invalid_correction_article_ids")
            selected_ids = set(selected_ids)
            if not selected_ids <= {a["article_id"] for a in articles}:
                raise ValueError("correction_article_not_in_frozen_batches")
        if addendum:
            deferred_ids = {c["item"]["representative_article_id"] for c in previous["candidates"]
                            if c["reason"] == "SUMMARY_BUDGET_EXHAUSTED"
                            and c["item"]["wind_type"] not in OFFSHORE_WIND_TYPES}
            if (len(extra_ids) != 1 or not extra_ids < selected_ids or not selected_ids - extra_ids <= deferred_ids
                    or extra_ids & deferred_ids):
                raise ValueError("INVALID_WIND_ADDENDUM_MEMBERS")
        source_status = {}
        for batch in batches:
            for result in json.loads(batch[2]):
                source_status[result["source_id"]] = result
        active = [s for s in self.collection.get("sources", []) if s.get("enabled", True)]
        successes = sum(source_status.get(s["source_id"], {}).get("status") in SUCCESS for s in active)
        required_failed = not active or not any(s.get("required") for s in active) or any(source_status.get(s["source_id"], {}).get("status") not in SUCCESS for s in active if s.get("required"))
        # Date-only prepare requires a completed cutoff collection. Explicit
        # batch selection supports reviewed backfills without fabricating times.
        if payload.get("batch_ids") is None and not any(instant(b[1]) >= end.astimezone(timezone.utc) for b in batches):
            required_failed = True
        coverage = {"expected_sources": len(active), "successful_sources": successes, "partial": successes < len(active), "source_results": list(source_status.values())}
        candidates, eligible_articles, eligible = [], [], 0
        for article in articles:
            if selected_ids is not None and article["article_id"] not in selected_ids:
                continue
            if self.policy.get("require_free_access", False) and not free_access(article):
                continue
            published = instant(article["source_published_at"])
            recent = end - timedelta(hours=72) <= published < end
            scheduled_today = (article["source_id"] == KNREC_SOURCE_ID and published < end
                               and notice_event_date(article["title"], article.get("text", "")) == end.date())
            if addendum and article["article_id"] in extra_ids and not scheduled_today:
                continue
            if (not (recent or scheduled_today)
                    or article["article_id"] in prior_articles or article_url_key(urlsplit(article["url"])) in prior_urls):
                continue
            scope = editorial_scope(article["title"], article.get("description", ""),
                                    article.get("text", ""), self.profile.industry)
            if scope in {"foreign_market", "technology_rnd"}:
                continue
            article["developer_deal"] = scope == "developer_deal"
            classification = classify(article, self.profile.industry)
            if addendum and classification["wind_type"] in OFFSHORE_WIND_TYPES:
                continue
            if (self.profile.industry == "wind" and classification["wind_type"] == "공통"
                    and not article["developer_deal"]
                    and not common_wind_subject(article["title"], article.get("description", ""), article.get("text", ""))):
                continue
            eligible += 1
            key = event_key(article, classification)
            event_id = "evt-" + key[:24]
            if event_id in prior_events:
                continue
            article.update(classification, event_id=event_id, event_key=key,
                           late_arrival=published < start and not scheduled_today)
            eligible_articles.append(article)
        groups = group_events(eligible_articles, self.profile.industry)
        for article in recent_articles:
            anchor = agreement_anchor(article, self.profile.industry)
            if anchor:
                article["agreement_anchor"] = anchor
            article["news_anchor"] = event_anchor(article, self.profile.industry)
        groups = {event_id: members for event_id, members in groups.items()
                  if not any(same_event(member, prior, self.profile.industry)
                             for member in members for prior in recent_articles)}
        summary_start = monotonic_time.monotonic()
        max_summaries = min(30, max(1, int(self.policy.get("max_summary_candidates", 20))))
        summary_deadline = min(900, max(1, int(self.policy.get("summary_deadline_seconds", 900))))
        ordered = editorial_order(groups, self.profile.industry)
        first_pass, later_pass, seen_municipalities = [], [], set()
        for pair in ordered:
            members = pair[1]
            members.sort(key=representative_order)
            names = headline_municipalities(members[0]["title"])
            if not members[0]["developer_deal"] and names & seen_municipalities:
                later_pass.append(pair)
            else:
                first_pass.append(pair)
                seen_municipalities.update(names)
        if self.profile.industry == "wind":
            max_items, offshore_limit = publication_limits(self.policy, self.profile.industry)
            first_pass = wind_daily_order(first_pass, lambda pair: pair[1][0]["wind_type"],
                                          min(max_items, max_summaries), offshore_limit)
        summary_order = first_pass + later_pass
        for candidate_number, (event_id, members) in enumerate(summary_order):
            article = members[0]
            if candidate_number >= max_summaries or monotonic_time.monotonic() - summary_start >= summary_deadline:
                summary = {"summary": "", "valid": False, "review_required": True, "validation_status": "SUMMARY_BUDGET_EXHAUSTED"}
            else:
                summary = self.summarizer(article, self.policy.get("summarizer", {}))
            item = {"event_id": event_id, "representative_article_id": article["article_id"], "headline": article["title"], "summary": summary.get("summary", ""), "primary_category": article["primary_category"], "tags": [article["contract_stage"]] if article["contract_stage"] != "미확인" else [], "source_name": article["source_name"], "source_url": article["url"], "source_published_at": article["source_published_at"], "timestamp_basis": article["timestamp_basis"], "evidence_scope": article["evidence_scope"], "project_name": article.get("project_name"), "companies": article.get("companies", []), "region": article.get("region"), self.profile.type_field: article[self.profile.type_field], "contract_stage": article["contract_stage"], "late_arrival": article["late_arrival"], "amount": None, "currency": None, "capacity": None, "capacity_unit": None}
            candidate = {"item": item, "member_article_ids": [a["article_id"] for a in members],
                         "evidence_hash": article["content_hash"]}
            self.evaluate_summary(candidate, article, summary, active)
            candidates.append(candidate)
            if article["developer_deal"]:
                candidates[-1]["developer_deal"] = True
        candidates.sort(key=lambda c: (c["item"]["primary_category"], c["item"]["source_published_at"], c["item"]["source_url"]))
        retained = previous["payload"]["items"] if addendum else ()
        selected = select_public_items(candidates, self.policy, industry=self.profile.industry, retained=retained)
        if addendum:
            added = selected[len(retained):]
            if (required_failed or not any(i["representative_article_id"] in extra_ids and i["wind_type"] == "육상" for i in added)
                    or not any(i["wind_type"] == "공통" for i in added)):
                raise ValueError("WIND_ADDENDUM_NOT_VERIFIED")
            rechecked = {c["item"]["representative_article_id"] for c in candidates}
            candidates = [c for c in previous["candidates"] if c["item"]["representative_article_id"] not in rechecked] + candidates
            eligible = previous["payload"]["counts"]["eligible_articles"] + 1
        if correction and empty_held_issue(previous["payload"]) and (required_failed or not selected):
            raise ValueError("EMPTY_BRIEFING_STILL_UNVERIFIED")
        deferred_count = sum(not c["approved"] and c["reason"] == "SUMMARY_BUDGET_EXHAUSTED" for c in candidates)
        held_count = sum(not c["approved"] and c["reason"] != "SUMMARY_BUDGET_EXHAUSTED" for c in candidates)
        public = {"schema_version": 1, "issue_id": issue_id, "issue_date": day, "revision": revision, "timezone": "Asia/Seoul", "window_start": start.isoformat(), "window_end": end.isoformat(), "published_at": None, "content_status": "partial" if coverage["partial"] or held_count else "normal" if selected else "no_news", "coverage": coverage, "counts": {"fetched": len(articles), "eligible_articles": eligible, "merged_duplicates": sum(len(m) - 1 for m in groups.values()), "published_topics": len(selected), "held": held_count}, "headline_summary": [item["headline"] for item in selected[:3]], "items": selected}
        public['counts']['deferred'] = deferred_count
        if addendum:
            public["counts"]["merged_duplicates"] += previous["payload"]["counts"]["merged_duplicates"]
        if correction:
            public.update(correction_reason=clean(payload["correction_reason"]), corrected_at=utcnow())
        state = "BLOCKED" if required_failed else "READY" if automatic_allowed(self.policy) else "REVIEW_REQUIRED" if candidates else "DRAFT"
        content_hash = approval_digest(public, candidates, frozen_ids)
        approval_hash = content_hash if state == "READY" else None
        def write(db):
            now = utcnow()
            db.execute("INSERT INTO issues VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [issue_id, revision, day, state, content_hash, approval_hash, canonical(public), canonical(candidates), canonical(frozen_ids), None, now, now])
            for event_id, members in groups.items():
                db.execute("INSERT INTO events VALUES (?,?,?) ON CONFLICT DO NOTHING", [event_id, members[0]["event_key"], canonical({"rule_version": RULE_VERSION, "stage": members[0]["contract_stage"], "representative_article_id": members[0]["article_id"]})])
                for member in members:
                    decision = "dated_agreement_evidence" if member.get("agreement_anchor") else "corroborated_event_evidence" if len(members) > 1 else "exact_identity_and_stage"
                    db.execute("INSERT INTO event_articles VALUES (?,?,?) ON CONFLICT DO NOTHING", [event_id, member["article_id"], decision])
        self.store.call(write, write=True)
        return self.store.issue(issue_id)

    def retry_daily_call_limit(self, previous):
        """Revalidate the original quota-held candidates and keep earlier approvals."""
        if (self.profile.industry != "solar" or not previous or previous["state"] != "WEB_VERIFIED"
                or not previous["payload"]["items"] or not previous["batch_ids"]
                or self.policy.get("review_mode") != "codex_oauth" or not automatic_allowed(self.policy)):
            raise ValueError("QUOTA_RETRY_REQUIRES_VERIFIED_SOLAR_EDITION")
        candidates = deepcopy(previous["candidates"])
        held = [c for c in candidates if c["held"] and not c["approved"] and c["reason"] == DAILY_CALL_LIMIT]
        if not held:
            raise ValueError("NO_QUOTA_HELD_CANDIDATES")
        batch_ids = previous["batch_ids"]
        ids = [c["item"]["representative_article_id"] for c in held]
        batch_slots = ",".join("?" for _ in batch_ids)
        article_slots = ",".join("?" for _ in ids)
        snapshots = self.store.call(lambda db: db.execute(
            f"""SELECT a.article_id,a.article_snapshot FROM batch_articles a
                JOIN batches b USING(batch_id) WHERE a.batch_id IN ({batch_slots})
                AND a.article_id IN ({article_slots}) ORDER BY b.created_at,b.batch_id""",
            [*batch_ids, *ids]).fetchall())
        articles = {article_id: json.loads(snapshot) if snapshot else None for article_id, snapshot in snapshots}
        active = [s for s in self.collection.get("sources", []) if s.get("enabled", True)]
        cfg = self.policy.get("summarizer", {})
        deadline = monotonic_time.monotonic() + min(900, max(1, int(self.policy.get("summary_deadline_seconds", 900))))
        for candidate in held:
            if monotonic_time.monotonic() >= deadline:
                break
            article = articles.get(candidate["item"]["representative_article_id"])
            if not article or digest({key: article.get(key) for key in ("title", "description", "text")}) != candidate["evidence_hash"]:
                candidate["reason"] = "FROZEN_EVIDENCE_MISSING"
                continue
            if self.policy.get("require_free_access", False) and not free_access(article):
                candidate["reason"] = "SOURCE_ACCESS_RESTRICTED"
                continue
            article["review_required"] = candidate["review_required"]
            self.evaluate_summary(candidate, article, self.summarizer(article, cfg), active)
        public = deepcopy(previous["payload"])
        retained = public["items"]
        selected = select_public_items(candidates, self.policy, industry=self.profile.industry, retained=retained)
        if len(selected) <= len(retained):
            raise ValueError("NO_ADDITIONAL_VERIFIED_TOPICS")
        hold_count = sum(not c["approved"] and c["reason"] != "SUMMARY_BUDGET_EXHAUSTED" for c in candidates)
        public["counts"].update(published_topics=len(selected), held=hold_count)
        public.update(items=selected, headline_summary=[i["headline"] for i in selected[:3]],
                      revision=previous["revision"] + 1, published_at=None, corrected_at=utcnow(),
                      correction_reason=RETRY_HELD_REASON,
                      content_status="partial" if public["coverage"]["partial"] or hold_count else "normal")
        content_hash = approval_digest(public, candidates, batch_ids)

        def write(db):
            now = utcnow()
            db.execute("INSERT INTO issues VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       [previous["issue_id"], public["revision"], previous["issue_date"], "READY",
                        content_hash, content_hash, canonical(public), canonical(candidates),
                        canonical(batch_ids), None, now, now])

        self.store.call(write, write=True)
        return self.store.issue(previous["issue_id"], public["revision"])

    def evaluate_summary(self, candidate, article, summary, active):
        item = candidate["item"]
        item["summary"] = summary.get("summary", "")
        validated = summary.get("valid") is True and isinstance(summary.get("summary"), str) and bool(summary["summary"].strip())
        if validated and summary.get("validation_status") == "CODEX_VERIFIED":
            metadata = summary.get("metadata", {})
            combined = article["title"] + " " + article.get("description", "") + " " + article.get("text", "")
            if isinstance(metadata.get("companies"), list) and all(isinstance(c, str) and c and c in combined for c in metadata["companies"]):
                item["companies"] = metadata["companies"]
            for field in ("project_name", "region"):
                value = metadata.get(field)
                if value is None or isinstance(value, str) and value and value in combined:
                    item[field] = value
        oauth_reviewed = self.policy.get("review_mode") == "codex_oauth" and validated and summary.get("validation_status") == "CODEX_VERIFIED" and summary.get("review_required") is False
        sensitive = (article["review_required"] or summary.get("review_required", True)) and not oauth_reviewed
        rights = next((s.get("rights_reviewed", False) for s in active if s["source_id"] == article["source_id"]), False)
        held = not validated or not item["summary"] or (self.policy.get("require_rights_review", True) and not rights) or (self.policy.get("review_mode") == "codex_oauth" and not oauth_reviewed)
        diagnostic = str(summary.get("fallback_reason") or summary.get("validation_status") or "SUMMARY_VALIDATION_FAILED")
        if not re.fullmatch(r"[A-Za-z0-9_]{1,100}", diagnostic):
            diagnostic = "SUMMARY_VALIDATION_FAILED"
        reason = diagnostic if not validated or (self.policy.get("review_mode") == "codex_oauth" and not oauth_reviewed) else "SOURCE_RIGHTS_UNREVIEWED" if held else "editorial_review" if sensitive else "draft_mode"
        candidate.update(review_required=sensitive, held=held, reason=reason,
                         approved=automatic_allowed(self.policy) and not sensitive and not held)

    def review(self, issue_id, request):
        def work(db):
            record = self.store._issue(db.execute("SELECT * FROM issues WHERE issue_id=? ORDER BY revision DESC LIMIT 1", [issue_id]).fetchone())
            if not record:
                raise ValueError("issue_not_found")
            if request.get("revision") != record["revision"] or request.get("approval_hash") != record["content_hash"]:
                raise Conflict("stale_approval_hash")
            if record["state"] in {"PUBLISHING", "COMMITTED", "WEB_VERIFIED", "BLOCKED"} or record["payload"].get("published_at") is not None:
                raise Conflict("issue_not_reviewable")
            candidates, public = record["candidates"], record["payload"]
            action = request.get("action")
            item_ids = request.get("item_ids")
            if item_ids is not None and (not isinstance(item_ids, list) or any(i not in {c["item"]["event_id"] for c in candidates} for i in item_ids)):
                raise ValueError("unknown_item_id")
            targets = [c for c in candidates if item_ids is None or c["item"]["event_id"] in item_ids]
            if action in {"approve", "hold", "exclude"}:
                for candidate in targets:
                    if action == "approve" and candidate["held"] and not request.get("reason"):
                        raise ValueError("held_override_requires_reason")
                    candidate.update(approved=action == "approve", reason=clean(request.get("reason", action)))
            elif action in {"merge", "split", "representative"}:
                if not request.get("reason"):
                    raise ValueError("editorial_reason_required")
                if action == "merge":
                    if len(targets) < 2:
                        raise ValueError("merge_requires_multiple_events")
                    for field in ("contract_stage", "primary_category", "project_name", "region"):
                        values = {c["item"].get(field) for c in targets if c["item"].get(field)}
                        if len(values) > 1:
                            raise ValueError("merge_identity_or_stage_conflict")
                    if targets[0]["item"]["contract_stage"] == "미확인":
                        raise ValueError("merge_stage_must_be_verified")
                    primary = targets[0]
                    primary["member_article_ids"] = sorted({a for c in targets for a in c["member_article_ids"]})
                    primary.update(approved=False, reason=clean(request["reason"]))
                    candidates = [c for c in candidates if c not in targets[1:]]
                    # One representative's facts are retained, never mixed.
                elif action == "representative":
                    if len(targets) != 1 or request.get("article_id") not in targets[0]["member_article_ids"]:
                        raise ValueError("representative_must_be_event_member")
                    self._replace_representative(db, targets[0], request["article_id"])
                    targets[0]["reason"] = clean(request["reason"])
                else:
                    if len(targets) != 1 or len(targets[0]["member_article_ids"]) < 2:
                        raise ValueError("split_requires_merged_event")
                    old = targets[0]
                    candidates.remove(old)
                    for article_id in old["member_article_ids"]:
                        candidate = json.loads(canonical(old))
                        candidate["member_article_ids"] = [article_id]
                        candidate["item"]["event_id"] = "evt-manual-" + digest({"issue": issue_id, "article": article_id})[:20]
                        self._replace_representative(db, candidate, article_id)
                        candidate["reason"] = clean(request["reason"])
                        candidates.append(candidate)
            elif action == "edit":
                if len(targets) != 1 or not request.get("reason"):
                    raise ValueError("edit_requires_one_item_and_reason")
                changes = request.get("changes", {})
                allowed_fields = EDITABLE_FIELDS - ({"wind_type"} if self.profile.industry == "solar" else {"solar_type"})
                if not changes or not set(changes) <= allowed_fields:
                    raise ValueError("invalid_edit_fields")
                if "summary" in changes and (not isinstance(changes["summary"], str) or not changes["summary"].strip()):
                    raise ValueError("summary_string_required")
                if "companies" in changes and (not isinstance(changes["companies"], list) or any(not isinstance(c, str) for c in changes["companies"])):
                    raise ValueError("companies_array_required")
                targets[0]["item"].update(changes)
                targets[0].update(approved=False, reason=clean(request["reason"]))
            else:
                raise ValueError("invalid_review_action")
            selected = select_public_items(candidates, self.policy, industry=self.profile.industry)
            public["items"] = selected
            public["counts"].update(published_topics=len(selected),
                held=sum(not c["approved"] and c["reason"] != "SUMMARY_BUDGET_EXHAUSTED" for c in candidates),
                deferred=sum(not c["approved"] and c["reason"] == "SUMMARY_BUDGET_EXHAUSTED" for c in candidates))
            public["headline_summary"] = [i["headline"] for i in selected[:3]]
            public["content_status"] = "partial" if public["coverage"]["partial"] or public["counts"]["held"] else "normal" if selected else "no_news"
            new_hash = approval_digest(public, candidates, record["batch_ids"])
            ready = action == "approve"
            db.execute("UPDATE issues SET state=?,content_hash=?,approval_hash=?,payload=?,candidates=?,updated_at=? WHERE issue_id=? AND revision=?", ["READY" if ready else "REVIEW_REQUIRED", new_hash, new_hash if ready else None, canonical(public), canonical(candidates), utcnow(), issue_id, record["revision"]])
            db.execute("INSERT INTO editorial_actions VALUES (?,?,?,?,?,?,?,?,?)", [digest({"issue": issue_id, "old": record["content_hash"], "new": new_hash, "at": utcnow()}), issue_id, record["revision"], action, clean(request.get("actor", "authenticated_editor"))[:100], clean(request.get("reason", ""))[:1000], record["content_hash"], new_hash, utcnow()])
            return self.store._issue(db.execute("SELECT * FROM issues WHERE issue_id=? AND revision=?", [issue_id, record["revision"]]).fetchone())
        return self.store.call(work, write=True)

    def _replace_representative(self, db, candidate, article_id):
        row = db.execute("SELECT metadata,evidence,content_hash FROM articles WHERE article_id=?", [article_id]).fetchone()
        if not row:
            raise ValueError("article_not_found")
        article, evidence = json.loads(row[0]), json.loads(row[1])
        facts = classify({**article, **evidence}, self.profile.industry)
        anchor = agreement_anchor({**article, **evidence}, self.profile.industry)
        if anchor:
            facts.update(agreement_classification(anchor))
        candidate["item"].update(representative_article_id=article_id, headline=article["title"], summary=clean(evidence.get("text") or evidence.get("description") or article["title"])[:280], source_name=article["source_name"], source_url=article["url"], source_published_at=article["source_published_at"], timestamp_basis=article["timestamp_basis"], evidence_scope=article["evidence_scope"], project_name=article.get("project_name"), companies=article.get("companies", []), region=article.get("region"), contract_stage=facts["contract_stage"], primary_category=facts["primary_category"], **{self.profile.type_field: facts[self.profile.type_field]})
        candidate.update(evidence_hash=row[2], approved=False, held=True, review_required=True)
        candidate["item"]["tags"] = [facts["contract_stage"]] if facts["contract_stage"] != "미확인" else []

    def purge_expired_evidence(self, *, batch_size=1000, continue_work=lambda: True):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=min(30, self.policy.get("raw_text_retention_days", 30)))).isoformat()
        remove_fields = '{"text":null,"description":null}'

        def work(db):
            articles = db.execute("""UPDATE articles SET evidence=json_merge_patch(evidence, ?)
                WHERE article_id IN (SELECT article_id FROM articles WHERE updated_at<?
                    AND (json_exists(evidence, '$.text') OR json_exists(evidence, '$.description')) LIMIT ?)
                RETURNING article_id""", [remove_fields, cutoff, batch_size]).fetchall()
            snapshots = db.execute("""UPDATE batch_articles SET article_snapshot=json_merge_patch(article_snapshot, $remove)
                FROM (SELECT b.batch_id,b.article_id FROM batch_articles b JOIN articles a USING (article_id)
                    WHERE a.updated_at<$cutoff AND (json_exists(b.article_snapshot, '$.text') OR json_exists(b.article_snapshot, '$.description'))
                    LIMIT $batch_size) AS pending
                WHERE batch_articles.batch_id=pending.batch_id AND batch_articles.article_id=pending.article_id
                RETURNING batch_articles.article_id""", {'remove': remove_fields, 'cutoff': cutoff, 'batch_size': batch_size}).fetchall()
            jobs = db.execute("""UPDATE jobs SET payload='{}',
                status=CASE WHEN status IN ('QUEUED','RUNNING') THEN 'FAILED' ELSE status END,
                error_code=CASE WHEN status IN ('QUEUED','RUNNING') THEN 'RAW_EVIDENCE_EXPIRED' ELSE error_code END
                WHERE job_id IN (SELECT job_id FROM jobs WHERE operation='ingest' AND created_at<?
                    AND (payload<>'{}' OR status IN ('QUEUED','RUNNING')) LIMIT ?) RETURNING job_id""", [cutoff, batch_size]).fetchall()
            return articles, snapshots, len(jobs)

        updated = set()
        while continue_work():
            articles, snapshots, jobs = self.store.call(work, write=True, timeout=None)
            updated.update(article_id for (article_id,) in articles + snapshots)
            if max(len(articles), len(snapshots), jobs) < batch_size:
                break
        return len(updated)
