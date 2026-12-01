"""Exercise wind-news selection inside the container using its mounted policy."""
import os

from news.pipeline import classify, select_public_items
from news.relevance import OFFSHORE_WIND_TYPES, editorial_order
from news.service import load_config


def main():
    policy = load_config(os.environ["WIND_NEWS_CONFIG"])["policy"]
    max_items = min(15, max(0, int(policy.get("max_items", 15))))
    limit = min(max_items, max(0, int(policy.get("max_offshore_items", 5))))
    titles = [f"해상풍력 발전단지 착공 {i}" for i in range(limit)]
    titles = ["부유식 해상풍력 발전단지 준공", *titles, "육상 풍력 발전단지 착공"]
    groups, candidates = {}, []
    for index, title in enumerate(titles):
        event_id = str(index)
        article = {"title": title, "url": f"https://example.invalid/{index}", "source_name": "fixture",
                   "source_published_at": "2026-01-01T00:00:00Z", "developer_deal": index == 0}
        wind_type = classify(article)["wind_type"]
        groups[event_id] = [dict(article, wind_type=wind_type)]
        candidates.append({"approved": True, "developer_deal": article["developer_deal"],
                           "item": {"event_id": event_id, "headline": title, "wind_type": wind_type}})

    assert editorial_order(groups, "wind")[0][1][0]["wind_type"] == "육상", "ONSHORE_SUMMARY_PRIORITY_FAILED"
    selected = select_public_items(candidates, policy, industry="wind")
    if max_items:
        assert selected[0]["wind_type"] == "육상", "ONSHORE_PUBLICATION_PRIORITY_FAILED"
    offshore = select_public_items(candidates[:-1], policy, industry="wind")
    assert len(offshore) == limit and all(i["wind_type"] in OFFSHORE_WIND_TYPES for i in offshore), "OFFSHORE_LIMIT_FAILED"
    if limit >= 2:
        assert {i["wind_type"] for i in offshore} == set(OFFSHORE_WIND_TYPES), "OFFSHORE_TYPES_NOT_EXERCISED"
    print(f"WIND_EDITORIAL_VERIFIED onshore_summary_first=true onshore_issue_first={str(bool(max_items)).lower()} "
          f"offshore_candidates={len(candidates) - 1} offshore_selected={len(offshore)} offshore_limit={limit}")


if __name__ == "__main__":
    main()
