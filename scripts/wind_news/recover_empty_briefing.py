"""Reprocess a verified empty wind or solar edition from its frozen batches."""
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import uuid

import requests

from news.pipeline import DAILY_CALL_LIMIT, RETRY_HELD_REASON, WIND_ADDENDUM_REASON, empty_held_issue
from news.profiles import profile_for


REASON = "검증 보류로 비어 있던 호의 원래 수집분을 재검증하여 기사 보완"


def safe_code(value):
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_]{1,100}", value):
        return value
    return "UNKNOWN"


def wind_addendum_payload(job, issue, day, notice_id, common_ids):
    from news.official_wind import KNREC_SOURCE_ID, notice_event_date
    from news.public_sources import PublicCollector, parse_article
    from news.service import load_config

    if (not re.fullmatch(r"[0-9]{1,10}", notice_id) or not 1 <= len(common_ids) <= 10
            or len(set(common_ids)) != len(common_ids)
            or not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in common_ids)):
        raise ValueError("INVALID_WIND_ADDENDUM_INPUTS")
    if issue["state"] != "WEB_VERIFIED" or not issue["batch_ids"] or not issue["issue"]["items"]:
        raise ValueError("NO_VERIFIED_WIND_EDITION")
    pending = {c["item"]["representative_article_id"] for c in issue["candidates"]
               if c["reason"] == "SUMMARY_BUDGET_EXHAUSTED" and c["item"]["wind_type"] == "공통"}
    if not set(common_ids) <= pending:
        raise ValueError("COMMON_ARTICLES_NOT_IN_FROZEN_EDITION")
    profile = profile_for("wind")
    config = load_config(profile.env("CONFIG"))
    source = next(s for s in config["collection"]["sources"] if s["source_id"] == KNREC_SOURCE_ID)
    policy = config["policy"]
    offshore = sum("해상" in item["wind_type"] for item in issue["issue"]["items"])
    if int(policy.get("max_offshore_items", 5)) != 5 or offshore > 5:
        raise ValueError("WIND_OFFSHORE_LIMIT_MISMATCH")
    url = "https://www.knrec.or.kr/biz/pds/notice/view.do?no=" + notice_id
    content, final = PublicCollector(config["collection"]).fetch(url, source)
    notice = parse_article(content, source, final)
    if (not notice or notice["url"] != url
            or notice_event_date(notice["title"], notice["text"]) != date.fromisoformat(day)):
        raise ValueError("OFFICIAL_NOTICE_DATE_MISMATCH")

    backup = job("/v1/backup", {}, 1250)
    path = Path(profile.env("RUNTIME_DIR")) / "backups" / backup["filename"]
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != backup["sha256"]:
            raise ValueError("ADDENDUM_BACKUP_HASH_MISMATCH")
    collected = job("/v1/ingest", {"articles": [notice],
        "source_results": [{"source_id": KNREC_SOURCE_ID, "status": "success", "count": 1}]}, 120)
    if collected["ingested"] != 1:
        raise ValueError("OFFICIAL_NOTICE_INGEST_FAILED")
    print("WIND_ADDENDUM_INPUT=" + json.dumps({"base_revision": issue["revision"],
        "common_candidates": len(common_ids), "offshore_limit": 5, "official_notice": notice_id}), flush=True)
    return {"issue_date": day, "wind_addendum": True, "base_revision": issue["revision"],
            "batch_ids": [*issue["batch_ids"], collected["batch_id"]],
            "article_ids": [notice["article_id"], *common_ids], "correction_reason": WIND_ADDENDUM_REASON}


def recover(industry, day, *, retry_quota=False, addendum=None):
    profile = profile_for(industry)
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("INVALID_ISSUE_DATE")
    base = "http://127.0.0.1:" + ("8090" if industry == "wind" else "8091")
    path = "/v1/issues/" + profile.issue_id(day)

    with requests.Session() as session:
        session.trust_env = False
        session.headers["Authorization"] = "Bearer " + profile.env("API_TOKEN")

        def request(path, body=None):
            headers = {"Idempotency-Key": "recover-empty-" + uuid.uuid4().hex} if body is not None else {}
            response = session.request("GET" if body is None else "POST", base + path,
                                       json=body, headers=headers, timeout=60, allow_redirects=False)
            if not response.ok:
                raise ValueError(safe_code(response.json().get("error_code")))
            return response.json()

        def job(path, body, seconds):
            job_id = request(path, body)["job_id"]
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                record = request("/v1/jobs/" + job_id)
                if record["status"] == "SUCCEEDED":
                    return record["result"]
                if record["status"] == "FAILED":
                    raise ValueError(safe_code(record.get("error_code")))
                time.sleep(5)
            raise ValueError("RECOVERY_JOB_TIMEOUT")

        health = request("/health/ready")
        if health["industry"] != industry or health["status"] != "ready":
            raise ValueError("NEWS_SERVICE_NOT_READY")
        issue = request(path)
        reason = WIND_ADDENDUM_REASON if addendum else RETRY_HELD_REASON if retry_quota else REASON
        if (issue["state"] == "WEB_VERIFIED" and issue["issue"]["items"]
                and (not (retry_quota or addendum) or issue["issue"].get("correction_reason") == reason)):
            return issue
        if issue["issue"].get("correction_reason") != reason:
            reasons = Counter(safe_code(c.get("reason")) for c in issue["candidates"] if c["held"])
            if issue["state"] != "WEB_VERIFIED" or not issue["batch_ids"]:
                raise ValueError("NO_VERIFIED_BRIEFING")
            if addendum:
                if industry != "wind":
                    raise ValueError("WIND_ADDENDUM_REQUIRES_WIND")
                prepare = wind_addendum_payload(job, issue, day, *addendum)
            elif retry_quota:
                if industry != "solar" or not issue["issue"]["items"] or not reasons[DAILY_CALL_LIMIT]:
                    raise ValueError("NO_SOLAR_QUOTA_HELD_CANDIDATES")
                prepare = {"issue_date": day, "retry_daily_call_limit": True}
            else:
                if not empty_held_issue(issue["issue"]):
                    raise ValueError("NO_VERIFIED_EMPTY_BRIEFING")
                prepare = {"issue_date": day, "batch_ids": issue["batch_ids"], "correction_reason": reason}
            print(json.dumps({"industry": industry, "original_counts": issue["issue"]["counts"],
                              "hold_reasons": reasons}), flush=True)
            issue = job("/v1/issues/prepare", prepare, 1250)
        if issue["state"] not in {"READY", "COMMITTED"} or not issue["issue"]["items"]:
            raise ValueError("CORRECTED_BRIEFING_NOT_READY")
        payload = {"revision": issue["revision"], "approval_hash": issue["approval_hash"]}
        for _ in range(3):
            issue = job(path + "/publish", payload, 390)
            if issue["state"] == "WEB_VERIFIED":
                return issue
            if issue["state"] != "COMMITTED":
                break
            time.sleep(15)
        raise ValueError("CORRECTED_BRIEFING_WEB_VERIFICATION_PENDING")


if __name__ == "__main__":
    try:
        industry, day, *options = sys.argv[1:]
        addendum = None
        if len(options) == 3 and options[0] == "add-wind":
            addendum = options[1], options[2].split(",")
        elif options not in ([], ["retry-solar-quota"]):
            raise ValueError("INVALID_RECOVERY_MODE")
        result = recover(industry, day, retry_quota=options == ["retry-solar-quota"], addendum=addendum)
        remaining = Counter(safe_code(c.get("reason")) for c in result["candidates"]
                            if c["held"] and c.get("reason") != "SUMMARY_BUDGET_EXHAUSTED")
        print(json.dumps({"issue_id": result["issue_id"], "revision": result["revision"],
                          "state": result["state"], "counts": result["issue"]["counts"],
                          "remaining_hold_reasons": remaining}), flush=True)
    except Exception as error:
        code = safe_code(str(error)) if isinstance(error, ValueError) else type(error).__name__
        print("BRIEFING_RECOVERY_FAILED=" + code, flush=True)
        raise SystemExit(1)
