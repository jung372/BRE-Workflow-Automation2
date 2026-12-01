#!/usr/bin/env bash
set -euo pipefail
[[ "${2:-}" == diagnose && "${3:-}" == 2026-12-01 ]] || exit 2
docker exec -i bre-solar-news-solar-news-service-1 python - <<'PY'
from collections import Counter
import json
import os
from pathlib import Path
import requests

with requests.Session() as s:
    s.trust_env = False
    s.headers["Authorization"] = "Bearer " + os.environ["SOLAR_NEWS_API_TOKEN"]
    response = s.get("http://127.0.0.1:8091/v1/issues/solar-2026-12-01",
                     params={"revision": 3}, allow_redirects=False, timeout=60)
    assert response.status_code == 200, "ISSUE_LOOKUP_FAILED"
    issue = response.json()
assert issue["issue_id"] == "solar-2026-12-01" and issue["revision"] == 3
reasons = Counter(c["reason"] for c in issue["candidates"] if not c["approved"])
policy = json.loads(Path(os.environ["SOLAR_NEWS_CONFIG"]).read_text())["policy"]
ledger = Path(os.environ["SOLAR_NEWS_RUNTIME_DIR"]) / "codex-usage.json"
usage = json.loads(ledger.read_text()) if ledger.is_file() else {}
print("SOLAR_HELD_DIAGNOSTICS=" + json.dumps({
    "state": issue["state"], "counts": issue["issue"]["counts"],
    "reasons": {k:v for k,v in reasons.items() if k.isascii() and k.replace("_","").isalnum()},
    "daily_limit": policy["summarizer"]["max_calls_per_day"],
    "usage_day": usage.get("day"), "reserved_calls": usage.get("calls")
}))
PY
