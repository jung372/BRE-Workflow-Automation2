"""Single test of the two public December 1 newsletters."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import uuid

import requests

from news.delivery import _webhook_allowed, build_card, send_card
from news.pipeline import approval_digest
from news.profiles import profile_for
from news.publisher import _public_issue


DAY = "2026-12-01"
PAGES = "https://jung372.github.io/BRE-Workflow-Automation2/"
EDITIONS = {"wind": (8090, 2, 15), "solar": (8091, 3, 14)}


def require(condition, code):
    if not condition:
        raise ValueError(code)


def main(industry, mode):
    require(mode in {"check", "send"}, "INVALID_MODE")
    port, revision, count = EDITIONS[industry]
    profile = profile_for(industry)
    issue_id = profile.issue_id(DAY)
    local = f"http://127.0.0.1:{port}/"
    auth = {"Authorization": "Bearer " + profile.env("API_TOKEN")}
    with requests.Session() as client:
        client.trust_env = False
        health = client.get(local + "health/ready", headers=auth, timeout=20, allow_redirects=False)
        require(health.status_code == 200 and health.json()["industry"] == industry, "SERVICE_NOT_READY")
        response = client.get(local + "v1/issues/" + issue_id, params={"revision": revision},
                              headers=auth, timeout=30, allow_redirects=False)
        require(response.status_code == 200, "ISSUE_NOT_FOUND")
        record = response.json()
        payload = record["issue"]
        require(record["issue_id"] == issue_id and record["revision"] == revision
                and record["state"] in {"COMMITTED", "WEB_VERIFIED"}
                and record["content_hash"] == record["approval_hash"]
                == approval_digest(payload, record["candidates"], record["batch_ids"]), "APPROVAL_MISMATCH")
        descriptor = record["publish_result"]["descriptor"]
        public_path = f"data/{industry}-news/issues/2026/12/{DAY}.r{revision}.json"
        require(descriptor["path"] == public_path and descriptor["issue_date"] == DAY, "PUBLICATION_MISMATCH")
        web = client.get(PAGES + public_path, timeout=20, allow_redirects=False)
        require(web.status_code == 200 and sha256(web.content).hexdigest() == descriptor["sha256"],
                "PUBLIC_HASH_MISMATCH")
        public = web.json()
        expected = _public_issue({**payload, "approved": True, "state": record["state"]})
        require(public == expected and len(public["items"]) == count, "PUBLIC_ITEMS_MISMATCH")
        webhook = profile.env("TEAMS_WEBHOOK_URL")
        card_format = profile.env("TEAMS_CARD_FORMAT", "adaptive")
        require(_webhook_allowed(webhook), "WEBHOOK_NOT_CONFIGURED")
        build_card(public, PAGES, card_format, industry=industry, connection_test=True)
        if mode == "check":
            print(f"TEST_READY industry={industry} revision={revision} articles={count}", flush=True)
            return
        if record["state"] == "WEB_VERIFIED":
            sent = client.post(local + "v1/deliveries/send",
                               json={"issue_id": issue_id, "revision": revision, "message_type": "connection_test"},
                               headers={**auth, "Idempotency-Key": "newsletter-test-" + uuid.uuid4().hex},
                               timeout=45, allow_redirects=False)
            require(sent.status_code == 200, "CONNECTION_TEST_API_FAILED")
            outcome = sent.json()
        else:
            # This exact published, approved revision was checked byte-for-byte.
            # A private claim blocks second attempts even if the receipt is lost.
            require(industry == "solar", "WIND_ISSUE_NOT_WEB_VERIFIED")
            flag = Path(profile.env("RUNTIME_DIR")) / f"newsletter-test-{issue_id}-r{revision}.claim"
            with flag.open("x", encoding="utf-8") as claim:
                claim.write("CLAIMED\n")
            outcome = send_card(public, webhook, PAGES, session=client, card_format=card_format,
                                industry=industry, connection_test=True)
        safe = {key: outcome[key] for key in ("status", "http_status", "claimed", "error_code") if key in outcome}
        print("NEWSLETTER_TEST_RESULT=" + json.dumps({
            "industry": industry, "revision": revision, "articles": count, **safe
        }), flush=True)
        require(outcome["status"] == "ACCEPTED" and outcome.get("claimed") is not False, "TEST_NOT_NEWLY_ACCEPTED")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except Exception as error:
        kind = str(error) if type(error) is ValueError and str(error).isascii() and str(error).replace("_", "").isalnum() else type(error).__name__
        print("NEWSLETTER_TEST_FAILED=" + kind, flush=True)
        raise SystemExit(1)
