"""Recount a published wind edition from all its frozen collection batches.

Run inside the news container. All writes use the service API.
"""
from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import time

import duckdb
import requests

from news.dedup import RULE_VERSION, group_events, publication_evidence, same_event
from news.pipeline import EVENT_RECOUNT_REASON, KST, classify, event_key


def check(condition, code):
    if not condition:
        raise ValueError(code)


def published_members(record):
    selected = {x["event_id"] for x in record["issue"]["items"]}
    members = set()
    for candidate in record["candidates"]:
        if candidate["item"]["event_id"] in selected:
            check(candidate["approved"] and not candidate["held"], "ORIGINAL_SELECTION_NOT_APPROVED")
            members.update(candidate["member_article_ids"])
    check(members and selected, "ORIGINAL_SELECTION_EMPTY")
    check(all(x["representative_article_id"] in members for x in record["issue"]["items"]), "ORIGINAL_MEMBERS_MISSING")
    return sorted(members)


def verify_recount(original, issue):
    check(issue["batch_ids"] == original["batch_ids"], "RECOUNT_BATCHES_CHANGED")
    check(issue["issue"]["window_end"] == original["issue"]["window_end"], "RECOUNT_CUTOFF_CHANGED")
    counts = issue["issue"]["counts"]
    check(counts["fetched"] >= original["issue"]["counts"]["fetched"], "RECOUNT_FROZEN_ARTICLES_MISSING")
    selected = {item["event_id"]: item for item in issue["issue"]["items"]}
    check(len(selected) == counts["published_topics"] == len(issue["issue"]["items"]), "RECOUNT_EVENT_COUNT_MISMATCH")
    covered = set(published_members(issue))
    published_members(original)
    evidence = [article for item in selected.values() if (article := publication_evidence(item, "wind"))]
    for item in original["issue"]["items"]:
        if item["representative_article_id"] in covered:
            continue
        prior = publication_evidence(item, "wind")
        check(prior and any(same_event(prior, article) for article in evidence), "RECOUNT_PREVIOUS_EVENT_NOT_COVERED")
    candidates = {c["item"]["event_id"]: c for c in issue["candidates"] if c["approved"] and not c["held"]}
    check(all(candidates.get(key, {}).get("item") == item for key, item in selected.items()), "RECOUNT_SELECTION_NOT_VERIFIED")


def replay_recent_groups(backup, issue_day):
    start = date.fromisoformat(issue_day) - timedelta(days=6)
    with duckdb.connect(str(backup), read_only=True) as db:
        issues = db.execute("""
            SELECT issue_date, candidates, batch_ids FROM issues
            WHERE issue_date BETWEEN ? AND ? AND state IN ('COMMITTED', 'WEB_VERIFIED')
            QUALIFY row_number() OVER (PARTITION BY issue_id ORDER BY revision DESC) = 1
            ORDER BY issue_date
            """, [start.isoformat(), issue_day]).fetchall()
        for day, candidates, batch_ids in issues:
            candidates, batch_ids = json.loads(candidates), json.loads(batch_ids)
            members = {article_id for c in candidates for article_id in c["member_article_ids"]}
            snapshots = db.execute("""
                SELECT a.article_id, a.article_snapshot FROM batch_articles a JOIN batches b USING (batch_id)
                WHERE a.batch_id IN (SELECT unnest(?::VARCHAR[]))
                ORDER BY b.created_at, b.batch_id
                """, [batch_ids]).fetchall()
            articles = {key: json.loads(value) for key, value in snapshots if value and key in members}
            for article in articles.values():
                article.update(classify(article))
                article["event_key"] = event_key(article, article)
                article["event_id"] = "evt-" + article["event_key"][:24]
            groups = group_events(articles.values())
            print("DEDUP_REPLAY=" + json.dumps({"issue_date": day, "covered_articles": len(articles),
                "missing_snapshots": len(members - articles.keys()), "old_groups": len(candidates),
                "new_groups": len(groups)}), flush=True)


def main():
    session = requests.Session()
    session.trust_env = False
    session.headers["Authorization"] = "Bearer " + os.environ["WIND_NEWS_API_TOKEN"]
    base = "http://127.0.0.1:8090"
    def get(path):
        # The backup owns the serialized DB connection while copying. Polling
        # may wait behind that transaction even though the HTTP worker is healthy.
        response = session.get(base + path, timeout=60)
        response.raise_for_status()
        return response.json()
    def job(path, payload, key):
        response = session.post(base + path, json=payload, headers={"Idempotency-Key": key}, timeout=20)
        response.raise_for_status()
        job_id = response.json()["job_id"]
        deadline = time.monotonic() + 1200
        while time.monotonic() < deadline:
            record = get("/v1/jobs/" + job_id)
            if record["status"] == "SUCCEEDED":
                return record["result"]
            check(record["status"] != "FAILED", record.get("error_code") or "CORRECTION_JOB_FAILED")
            time.sleep(5)
        raise ValueError("CORRECTION_JOB_TIMEOUT")

    check(get("/health/ready")["status"] == "ready", "NEWS_NOT_READY")
    issue_id = "wind-" + datetime.now(KST).date().isoformat()
    latest = get("/v1/issues/" + issue_id)
    resume = latest["issue"].get("correction_reason") == EVENT_RECOUNT_REASON
    original = get(f"/v1/issues/{issue_id}?revision={latest['revision'] - 1}") if resume else latest
    check(original["state"] in {"COMMITTED", "WEB_VERIFIED"}, "ORIGINAL_ISSUE_NOT_PUBLISHED")
    check(original["batch_ids"], "FROZEN_BATCHES_MISSING")
    published_members(original)
    key = f"dedup-{issue_id}-r{original['revision']}-{RULE_VERSION}"
    backup_result = job("/v1/backup", {}, key + "-backup")
    backup = Path(os.environ["WIND_NEWS_RUNTIME_DIR"]) / "backups" / backup_result["filename"]
    check(hashlib.sha256(backup.read_bytes()).hexdigest() == backup_result["sha256"], "BACKUP_HASH_MISMATCH")
    print("DEDUP_BACKUP_HASH=" + backup_result["sha256"], flush=True)
    if not resume:
        replay_recent_groups(backup, original["issue"]["issue_date"])
    issue = latest if resume else job("/v1/issues/prepare", {"issue_date": original["issue"]["issue_date"],
        "cutoff": original["issue"]["window_end"], "batch_ids": original["batch_ids"],
        "correction_reason": EVENT_RECOUNT_REASON}, key + "-prepare")
    check(issue["state"] in {"READY", "COMMITTED", "WEB_VERIFIED"}, "CORRECTION_NOT_READY")
    verify_recount(original, issue)
    print("DEDUP_PREFLIGHT=" + json.dumps({"issue_id": issue_id, "revision": original["revision"],
        "old_counts": original["issue"]["counts"], "new_counts": issue["issue"]["counts"]}), flush=True)
    published = issue
    for attempt in range(4):
        if published["state"] == "WEB_VERIFIED":
            break
        published = job("/v1/issues/" + issue_id + "/publish", {"revision": issue["revision"],
            "approval_hash": issue["approval_hash"]}, f"dedup-publish-{issue_id}-r{issue['revision']}-{attempt}")
        if published["state"] == "COMMITTED":
            time.sleep(20)
    check(published["state"] == "WEB_VERIFIED", "CORRECTION_WEB_VERIFICATION_PENDING")
    print("DEDUP_CORRECTION_RESULT=" + json.dumps({"issue_id": issue_id, "revision": published["revision"], "state": published["state"], "counts": published["issue"]["counts"], "content_hash": published["content_hash"]}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        code = str(error) if isinstance(error, ValueError) and re.fullmatch(r"[A-Z0-9_]{1,100}", str(error)) else "CORRECTION_OPERATOR_FAILED"
        print("DEDUP_CORRECTION_ERROR=" + code, flush=True)
        raise SystemExit(1)
