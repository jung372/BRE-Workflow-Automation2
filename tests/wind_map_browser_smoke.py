"""Exercise the public atlas in Chromium with isolated, synthetic responses."""

from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://atlas.test"
ATLAS = f"{ORIGIN}/atlas/"
ASSETS = {
    "index.html": "text/html",
    "assets/app.js": "text/javascript",
    "assets/navigation.js": "text/javascript",
    "assets/styles.css": "text/css",
    "assets/wind-map-korea.svg": "image/svg+xml",
    "assets/wind-map.css": "text/css",
    "assets/wind-map.js": "text/javascript",
    "assets/wind-news-search.js": "text/javascript",
    "assets/wind-news.js": "text/javascript",
}


def fixture_snapshot():
    snapshot_id = "a" * 24
    envelope = {"schema_version": 1, "snapshot_id": snapshot_id}
    version = f"data/wind-map/versions/{snapshot_id}/"
    project = {
        "project_id": "fixture-wind", "name": "검증 풍력", "aliases": ["이전 이름"],
        "coordinate": {"latitude": 36.3, "longitude": 128.4},
        "permits": [{"permit_id": "permit", "status": "valid", "allocations": []}],
    }
    regions = {
        "as_of": "2026-11-12", "preview": False, "quarters": [],
        "known_at": "2026-11-12", "pending_count": 0,
        "regions": [{"id": "KR", "parent_id": None, "name": "전국"}],
        "totals": {scope: [] for scope in ("valid", "review", "approved_pending", "cancelled", "all")},
    }
    detail = {**project, "permits": [], "sources": [], "milestones": []}

    def encoded(value):
        return json.dumps(value, ensure_ascii=False).encode("utf-8")

    parts = {name: encoded({**envelope, **value}) for name, value in {
        "regions.json": regions, "index.json": {"projects": [project]},
        "projects/fixture-wind.json": detail,
    }.items()}
    manifest = encoded({**envelope, "as_of": regions["as_of"], "preview": False,
                        "files": {name: hashlib.sha256(raw).hexdigest() for name, raw in parts.items()}})
    pointer = encoded({"schema_version": 1, "current": {
        "snapshot_id": snapshot_id, "manifest": version + "manifest.json",
        "sha256": hashlib.sha256(manifest).hexdigest(),
    }})
    return {"data/wind-map/current.json": pointer, version + "manifest.json": manifest,
            **{version + name: raw for name, raw in parts.items()}}


def open_atlas(browser, width, height, snapshot=None, fail_news_asset=False, pending_news=None):
    page = browser.new_page(viewport={"width": width, "height": height}, has_touch=width < 1000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def respond(route):
        url = urlsplit(route.request.url)
        path = url.path.removeprefix("/atlas/") or "index.html"
        if url.netloc != "atlas.test":
            route.abort()
        elif path == "assets/wind-news.js" and fail_news_asset:
            route.fulfill(status=503, body="")
        elif path == "assets/wind-news.js" and pending_news is not None:
            pending_news.append(route)
        elif path in ASSETS:
            content_type = ASSETS[path]
            route.fulfill(path=ROOT / path, content_type=content_type + "; charset=utf-8")
        elif snapshot and path in snapshot:
            route.fulfill(body=snapshot[path], content_type="application/json")
        else:
            route.fulfill(status=404, body="")

    page.route("**/*", respond)
    if pending_news is None:
        page.goto(ATLAS + "#/wind-map", wait_until="domcontentloaded")
    else:
        page.goto(ATLAS + "#/wind-map?view=large", wait_until="commit")
    return page, errors


def viewbox(svg):
    return tuple(round(float(value), 4) for value in svg.get_attribute("viewBox").split())


def verify_boundary_map(browser, width, height):
    page, errors = open_atlas(browser, width, height)
    try:
        expect(page.get_by_role("status").filter(has_text="발행 전")).to_be_visible()
        toggle = page.get_by_role("button", name="지도 크게 보기")
        toggle.click()
        expanded = page.locator(".wm-map-expanded")
        box = expanded.bounding_box()
        assert box == {"x": 0, "y": 0, "width": width, "height": height}, box
        svg = expanded.locator(".wm-province-map")
        expect(svg.locator("path[data-province]")).to_have_count(17)
        page.get_by_label("시·도로 이동").select_option("경북")
        region = viewbox(svg)
        page.get_by_role("button", name="확대", exact=True).click()
        assert viewbox(svg)[2] < region[2]
        # Keyboard moves the map while the province remains selected.
        svg.press("ArrowRight")
        # Dispatch on the actual province element because its center may be clipped after zooming.
        svg.locator('[data-province="경북"]').dispatch_event("click")
        assert viewbox(svg) == region, "Clicking the selected province should return to its extent"
        page.reload(wait_until="domcontentloaded")
        close = page.get_by_role("button", name="지도 닫기")
        expect(close).to_have_attribute("aria-pressed", "true")
        restored = page.locator(".wm-province-map")
        assert viewbox(restored) == region
        close.click()
        expect(toggle).to_have_attribute("aria-pressed", "false")
        assert viewbox(restored) == region
        expect(page.locator('a[href="http://127.0.0.1:8974/#map-view"]')).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def verify_public_snapshot(browser):
    page, errors = open_atlas(browser, 1280, 800, fixture_snapshot())
    try:
        search = page.get_by_role("searchbox", name="전국 사업 검색")
        search.fill("이전 이름")
        expect(page.locator(".wm-search").get_by_role("link", name="검증 풍력")).to_be_visible()
        page.get_by_role("button", name="검증 풍력 지도에서 보기").click()
        expect(page.locator(".wm-map-expanded .wm-province-map circle")).to_have_count(1)
        page.locator(".wm-province-map a").click()
        expect(page.get_by_role("dialog").get_by_role("heading", name="검증 풍력")).to_be_visible()
        page.get_by_role("link", name="상세 닫기 ×").click()
        expect(page.get_by_role("button", name="지도 닫기")).to_have_attribute("aria-pressed", "true")
        assert not errors, errors
    finally:
        page.close()


def verify_map_when_news_fails(browser):
    page, errors = open_atlas(browser, 320, 568, fail_news_asset=True)
    try:
        expect(page.get_by_role("status").filter(has_text="서버가 실행 중인 PC")).to_be_visible()
        link = page.get_by_role("link", name="운영 PC에서 발전소 검색")
        expect(link).to_have_attribute("href", "http://127.0.0.1:8974/#map-view")
        page.get_by_role("button", name="지도 크게 보기").tap()
        svg = page.locator(".wm-map-expanded .wm-province-map")
        expect(svg.locator("path[data-province]")).to_have_count(17)
        before = viewbox(svg)
        page.get_by_role("button", name="확대", exact=True).tap()
        assert viewbox(svg)[2] < before[2]
        assert not errors, errors
    finally:
        page.close()


def verify_map_while_news_waits(browser):
    pending_news = []
    page, errors = open_atlas(browser, 390, 844, pending_news=pending_news)
    try:
        svg = page.locator(".wm-map-expanded .wm-province-map")
        expect(svg.locator("path[data-province]")).to_have_count(17)
        assert pending_news, "Expected the news request to still be held"
        initial_view = viewbox(svg)
        page.get_by_role("button", name="확대", exact=True).tap()
        assert viewbox(svg)[2] < initial_view[2]
        page.evaluate("location.hash = '#/daily/archive'")
        expect(page.locator("#dailyPage")).to_be_visible()
        pending_news.pop().fulfill(path=ROOT / "assets/wind-news.js", content_type="text/javascript; charset=utf-8")
        expect(page.locator("#dailyContent").get_by_role("searchbox", name="제목·요약 키워드")).to_be_visible()
        assert not errors, errors
    finally:
        for route in pending_news:
            route.abort()
        page.close()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--channel", help="Use an installed Chromium channel, such as msedge")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel)
        for viewport in ((1440, 900), (390, 844), (844, 390)):
            verify_boundary_map(browser, *viewport)
            print(f"Public boundary map {viewport}: passed")
        verify_public_snapshot(browser)
        print("Public snapshot search, pin, and detail: passed")
        verify_map_when_news_fails(browser)
        print("Public map controls when news code fails to download: passed")
        verify_map_while_news_waits(browser)
        print("Public map controls while news code is pending and archive startup after it loads: passed")
