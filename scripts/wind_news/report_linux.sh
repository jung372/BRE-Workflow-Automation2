#!/usr/bin/env bash
# n8n owns scheduling; Actions uses the same service and delivery ledger.
set -euo pipefail
source_root=$(realpath "$1")
mode=${2:-preview}
day=${3:-}
if [[ "$mode" == add-wind ]]; then
    [[ "$day" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || exit 2
    [[ "${4:-}" =~ ^[0-9]{1,10}$ && "${5:-}" =~ ^[a-f0-9]{64}(,[a-f0-9]{64}){0,9}$ ]] || exit 2
    docker exec -i bre-wind-news-news-service-1 python - wind "$day" "$mode" "$4" "$5" < "$source_root/scripts/wind_news/recover_empty_briefing.py"
    exit
fi
if [[ "$mode" == retry-solar-quota ]]; then
    [[ "$day" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || exit 2
    docker exec -i bre-solar-news-solar-news-service-1 python - solar "$day" "$mode" < "$source_root/scripts/wind_news/recover_empty_briefing.py"
    exit
fi
if [[ "$mode" == recover-web ]]; then
    [[ "$day" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || exit 2
    client="$source_root/scripts/wind_news/recover_empty_briefing.py"
    result=0
    docker exec -i bre-wind-news-news-service-1 python - wind "$day" < "$client" || result=1
    docker exec -i bre-solar-news-solar-news-service-1 python - solar "$day" < "$client" || result=1
    exit "$result"
fi
[[ "$mode" == preview || "$mode" == send || "$mode" == scheduled || "$mode" == diagnose ]] || exit 2
[[ -z "$day" || "$day" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || exit 2
client=report_briefing.py
[[ "$mode" != diagnose ]] || client=diagnose_briefing.py
docker exec -i -e NEWS_REPORT_MODE="$mode" -e NEWS_REPORT_DATE="$day" \
    bre-wind-news-news-service-1 python - < "$source_root/scripts/wind_news/$client"
