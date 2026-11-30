"""Resume the missing 2026-11-30 solar web edition through its production API."""
from datetime import datetime
import json
import sys
import time

import requests

from news.pipeline import KST
from news.profiles import profile_for


DAY = "2026-11-30"
PROFILE = profile_for("solar")
ISSUE_ID = PROFILE.issue_id(DAY)
BASE = "http://127.0.0.1:8091"
DEADLINE = time.monotonic() + 190


class RecoveryStop(Exception):
    pass


def http(session, path, *, body=None, key=None, allow_missing=False):
    headers = {"Idempotency-Key": key} if key else {}
    response = session.request(
        "GET" if body is None else "POST", BASE + path, json=body, headers=headers,
        timeout=12, allow_redirects=False,
    )
    if allow_missing and response.status_code == 404:
        return None
    if response.status_code >= 300:
        try:
            code = response.json().get("error_code")
        except ValueError:
            code = None
        safe_code = code if isinstance(code, str) and code.replace("_", "").isalnum() else "UNKNOWN"
        raise RecoveryStop(f"HTTP_{response.status_code}_{safe_code}")
    return response.json()


def job(session, stage, path, body):
    key = f"incident-{DAY}-solar-{stage}"
    item = http(session, path, body=body, key=key)
    job_id = item["job_id"]
    while time.monotonic() < DEADLINE:
        item = http(session, f"/v1/jobs/{job_id}")
        if item["status"] == "SUCCEEDED":
            print(f"SOLAR_RECOVERY_JOB stage={stage} result=SUCCEEDED", flush=True)
            return item["result"]
        if item["status"] == "FAILED":
            code = item["error_code"]
            raise RecoveryStop(f"{stage} FAILED {code}")
        time.sleep(4)
    print(f"SOLAR_RECOVERY_PENDING stage={stage} state={item.get('status')}", flush=True)
    sys.exit(0)


def main():
    if datetime.now(KST).date().isoformat() != DAY:
        raise RecoveryStop("INCIDENT_DATE_EXPIRED")
    token = PROFILE.env("API_TOKEN")
    if not token or len(token) < 32:
        raise RecoveryStop("SOLAR_TOKEN_MISSING")
    with requests.Session() as session:
        session.trust_env = False
        session.headers["Authorization"] = "Bearer " + token
        if http(session, "/health/ready").get("industry") != "solar":
            raise RecoveryStop("WRONG_INDUSTRY")
        delivery = http(session, f"/v1/deliveries/status?issue_date={DAY}")
        print("SOLAR_RECOVERY_DELIVERY=" + json.dumps({
            key: delivery[key] for key in ("issue_date", "publication_state", "delivery_status", "teams_configured")
        }), flush=True)
        if delivery["publication_state"] == "WEB_VERIFIED":
            print("SOLAR_WEB_VERIFIED_ALREADY", flush=True)
            return
        if delivery["briefing_stopped"]:
            raise RecoveryStop("DELIVERY_LEDGER_ALREADY_TERMINAL")
        path = f"/v1/issues/{ISSUE_ID}"
        issue = http(session, path, allow_missing=True)
        if not issue or issue["state"] == "BLOCKED":
            job(session, "collect", "/v1/collect", {})
            issue = job(session, "prepare", "/v1/issues/prepare", {"issue_date": DAY, "retry_blocked": True})
        print("SOLAR_RECOVERY_EDITION=" + json.dumps(
            {"state": issue["state"], "counts": issue["issue"]["counts"], "revision": issue["revision"]}
        ), flush=True)
        if issue["state"] == "WEB_VERIFIED":
            return
        if issue["state"] not in {"READY", "COMMITTED"}:
            raise RecoveryStop(f"EDITION_{issue['state']}")
        payload = {"revision": issue["revision"], "approval_hash": issue["approval_hash"]}
        for attempt in range(1, 4):
            issue = job(session, f"verify-after-pages-{attempt}", path + "/publish", payload)
            if issue["state"] == "WEB_VERIFIED":
                print("SOLAR_WEB_VERIFIED", flush=True)
                return
            if issue["state"] != "COMMITTED":
                break
        raise RecoveryStop(f"EDITION_{issue['state']}")


if __name__ == "__main__":
    try:
        main()
    except RecoveryStop as exc:
        print(f"SOLAR_RECOVERY_STOP {exc}", flush=True)
        sys.exit(1)
    except (KeyError, TypeError, ValueError, requests.RequestException) as exc:
        print(f"SOLAR_RECOVERY_ERROR {type(exc).__name__}", flush=True)
        sys.exit(1)
