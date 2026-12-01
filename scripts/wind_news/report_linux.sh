#!/usr/bin/env bash
set -euo pipefail
file="$1/scripts/wind_news/newsletter_test.py"
wind=bre-wind-news-news-service-1
solar=bre-solar-news-solar-news-service-1
docker exec -i "$wind" python - wind check < "$file"
docker exec -i "$solar" python - solar check < "$file"
result=0
docker exec -i "$wind" python - wind send < "$file" || result=1
docker exec -i "$solar" python - solar send < "$file" || result=1
exit "$result"
