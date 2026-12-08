"""Bounded discovery and article extraction from public publisher pages.

No API account, paid-content identifiers, authentication or paywall bypass.
Accessibility is established from an ordinary successful article-page response.
"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import re
import time
from urllib.parse import parse_qs, urljoin, urlsplit
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

from .collector import _instant, clean_text, safe_public_url
from .official_wind import NOTICE_LOOKBACK, NOTICE_TZ, notice_event_date, notice_links, notice_metadata
from .relevance import industry_relevant


WIND_SEARCH_QUERIES = (
    "육상풍력", "육상풍력 인허가", "육상풍력 입찰", "육상풍력 착공",
    "육상풍력 고정가격계약", "육상풍력 설명회", "육상풍력 준공", "육상풍력 상업운전",
    "풍력단지 산지", "풍력단지 주민설명회", "풍력단지 환경영향평가",
    "태백 가덕산풍력", "해파랑 육상풍력", "영양 풍력발전", "대관령 풍력발전",
    "재생에너지 입찰시장", "재생에너지 계통 접속", "재생에너지 출력제어",
    "재생에너지 PPA", "재생에너지 전력망", "재생에너지 주민참여",
    "풍력 PPA", "풍력 전력구매계약",
)


class SourceError(Exception):
    pass


BODY_SELECTORS = ["#article-view-content-div", "#articleBody", "#article-body-content",
    "#articleContents", "#newsct_article", "#dic_area", "#newsEndContents", "#newsct_body",
    "#articleBodyContents", "#newsView", ".story-news.article", ".news-article-body",
    '[itemprop="articleBody"]', ".article_body", ".article-body", ".article_content",
    ".article-content", ".article_txt", ".article-text", ".news_body", ".news-body",
    ".view-article", ".view_cont", ".view_con", ".view_txt", ".news_view", "article"]


def publisher_metadata(soup):
    metadata = {}
    for key, selectors in {
        "title": ['meta[property="og:title"]', 'meta[name="title"]'],
        "name": ['meta[property="og:site_name"]', 'meta[name="application-name"]'],
        "published": ['meta[property="article:published_time"]', 'meta[name="article:published_time"]',
                      'meta[name="pubDate"]', 'meta[name="date"]', 'meta[name="datePublished"]',
                      'meta[property="dd:published_time"]', 'meta[name="DC.date.issued"]'],
    }.items():
        for selector in selectors:
            tag = soup.select_one(selector)
            if tag and tag.get("content"):
                metadata[key] = tag["content"]; break
    def walk(value):
        if isinstance(value, list):
            for item in value: yield from walk(item)
        elif isinstance(value, dict):
            if value.get("@type") in ("NewsArticle", "Article", "ReportageNewsArticle"):
                yield value
            if "@graph" in value: yield from walk(value["@graph"])
    for tag in soup.select('script[type="application/ld+json"]'):
        try:
            for obj in walk(json.loads(tag.string or tag.get_text())):
                if obj.get("isAccessibleForFree") in (False, "False", "false"):
                    raise SourceError("ARTICLE_ACCESS_RESTRICTED")
                if obj.get("datePublished"): metadata.setdefault("published",obj["datePublished"])
                if obj.get("headline"): metadata.setdefault("title",obj["headline"])
                publisher = obj.get("publisher")
                if isinstance(publisher,dict) and publisher.get("name"):
                    metadata.setdefault("name",publisher["name"])
        except (ValueError, TypeError):
            continue
    if not metadata.get("published"):
        tag = soup.select_one('time[datetime], [itemprop="datePublished"]')
        if tag:
            metadata["published"] = tag.get("datetime") or tag.get("content") or tag.get_text()
        else:
            # Only an explicitly labelled article header timestamp is eligible;
            # dates mentioned in the article body are never publication dates.
            header = soup.select_one('.article-view-header, .article_header, .view-info, .news-info')
            if header:
                match = re.search(r'(?:입력|승인|등록)\s*(\d{4}[.\-/]\d{2}[.\-/]\d{2}\s+\d{2}:\d{2}(?::\d{2})?)',header.get_text(' ',strip=True))
                if match: metadata["published"] = match[1]
    return metadata


def publisher_timestamp(value):
    value = str(value).strip()
    try: return _instant(value)
    except ValueError:
        match = re.fullmatch(r'(\d{4})[.\-/](\d{2})[.\-/](\d{2})\s*\[?(\d{2}):(\d{2})(?::(\d{2}))?\]?', value)
        if not match: raise SourceError("ARTICLE_DATE_MISSING")
        return datetime(*[int(v or 0) for v in match.groups()], tzinfo=timezone(timedelta(hours=9)))


def parse_article(content, source, url):
    soup = BeautifulSoup(content, "html.parser")
    official_notice = source.get("discovery") == "knrec_notice"
    if official_notice:
        notice = notice_metadata(soup)
        if notice is None:
            raise SourceError("ARTICLE_PARSE_FAILED")
        title, posted = notice
        metadata = {"title": title}
    else:
        metadata = publisher_metadata(soup)
    selectors = [source["body_selector"]] if source.get("body_selector") else BODY_SELECTORS
    body = next((node for selector in selectors if (node := soup.select_one(selector)) is not None
                 and len(node.get_text(' ',strip=True)) >= 100), None)
    if not body or not metadata.get("title"):
        raise SourceError("ARTICLE_PARSE_FAILED")
    headline = clean_text(metadata["title"])
    if re.match(r"[\[(]?(인사|부고|동정)[\])]?", headline):
        return None
    # Check the article area, not a navigation bar advertising subscriptions.
    if body.select('form[action*="login"], .paywall, .premium-lock, .article-paywall'):
        raise SourceError("ARTICLE_ACCESS_RESTRICTED")
    for node in body.select("script, style, iframe, figure, nav, aside, .ad, .article-copyright, .reporter-area, .related-news"):
        node.decompose()
    text = clean_text(body.get_text(" ", strip=True))
    if re.search(r"(로그인|구독|결제|유료회원).{0,30}(후.{0,10}(기사|본문)|전용|읽을 수|이용할 수)|유료.{0,8}기사입니다", text):
        raise SourceError("ARTICLE_ACCESS_RESTRICTED")
    if len(text) < 100:
        raise SourceError("ARTICLE_BODY_INCOMPLETE")
    if not headline:
        raise SourceError("ARTICLE_PARSE_FAILED")
    if not industry_relevant(headline, text, source.get("industry", "wind")):
        return None
    # Personnel notices mentioning a wind division are not industry news.
    if re.match(r"[\[(]?(인사|부고|동정)[\])]?", headline):
        return None
    published_at = (datetime(posted.year, posted.month, posted.day, tzinfo=NOTICE_TZ)
                    if official_notice else publisher_timestamp(metadata.get("published", "")))
    name = (clean_text(metadata.get("name")) or urlsplit(url).hostname) if source.get("discovery") == "naver_news_search" else source["name"]
    return {"article_id": hashlib.sha256(url.encode()).hexdigest(), "url": url,
        "title": headline.removesuffix(" | 연합뉴스"), "description": "", "text": text,
        "source_id": source["source_id"], "source_name": name,
        "source_published_at": published_at.isoformat(),
        "published_at_basis": "publisher_notice_date" if official_notice else "publisher_article_meta",
        "evidence_scope": "full_text", "access_status": "free", "is_paywalled": False,
        "access_basis": "public_article_body", "access_checked_at": datetime.now(timezone.utc).isoformat()}


class PublicCollector:
    def __init__(self, config, transport=None, clock=None, sleeper=None):
        self.config = config
        self.resolve = transport is None
        if transport is None:
            import requests
            transport = requests.Session()
            transport.trust_env = False
        self.transport = transport
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.sleep = sleeper or time.sleep

    def fetch(self, url, source):
        for _ in range(4):
            try:
                url = safe_public_url(url, source["hosts"], resolve=self.resolve)
            except ValueError as exc:
                raise SourceError("SOURCE_URL_REJECTED") from exc
            self.sleep(max(0, min(2, self.config.get("request_interval_seconds", .4))))
            response = self.transport.get(url, timeout=min(30, self.config.get("timeout_seconds", 15)),
                headers={"User-Agent": "BRE-Wind-Briefing/1.0 (public news reader)"},
                allow_redirects=False, stream=True)
            try:
                if response.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.headers.get("Location", ""))
                    continue
                if response.status_code != 200:
                    raise SourceError("SOURCE_ACCESS_DENIED" if response.status_code in (401, 403, 402) else "SOURCE_HTTP_ERROR")
                chunks, size = [], 0
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > 2_000_000:
                        raise SourceError("SOURCE_RESPONSE_TOO_LARGE")
                    chunks.append(chunk)
                return b"".join(chunks), url
            finally:
                response.close()
        raise SourceError("SOURCE_REDIRECT_LIMIT")

    @staticmethod
    def discovery_match(text, source):
        industry = source.get("industry", "wind")
        if industry == "solar" or source["discovery"] == "rss":
            return industry_relevant(text, industry=industry)
        return (industry_relevant(text, industry=industry)
                or bool(re.search(r"풍력|재생에너지|해상|터빈|해저케이블", text)))

    def discover(self, source, start, end):
        links, seen, saturated = [], set(), False
        if source["discovery"] == "rss":
            for url in source["feed_urls"]:
                content, _ = self.fetch(url, source)
                root = ET.fromstring(content)
                if root.tag != "rss" or root.find("channel") is None:
                    raise SourceError("FEED_PARSE_FAILED")
                for item in root.findall("./channel/item"):
                    if not all(item.findtext(field) for field in ('title', 'link', 'pubDate')):
                        raise SourceError("FEED_ITEM_PARSE_FAILED")
                    if not self.discovery_match(clean_text(" ".join(item.itertext())), source):
                        continue
                    published = parsedate_to_datetime(item.findtext("pubDate", ""))
                    if published.tzinfo is None:
                        raise SourceError("FEED_DATE_INVALID")
                    if not start <= published <= end:
                        continue
                    link = item.findtext("link", "")
                    if link not in seen:
                        seen.add(link); links.append(link)
        elif source["discovery"] == "ndsoft_list":
            pages = min(10, max(1, self.config.get("max_pages", 5)))
            url = source["list_url"]
            page_fingerprints = set()
            for page in range(1, pages + 1):
                content, final = self.fetch(url, source)
                soup = BeautifulSoup(content, "html.parser")
                section = soup.select_one("#section-list")
                if section is None:
                    raise SourceError("LIST_PARSE_FAILED")
                anchors = section.select('a[href*="articleView.html?"]')
                if not anchors:
                    if re.search(r"검색결과가 없습니다|기사가 없습니다", section.get_text()):
                        break
                    raise SourceError("LIST_PARSE_FAILED")
                fingerprint = tuple(sorted({a['href'] for a in anchors}))
                if fingerprint in page_fingerprints:
                    saturated = True
                    break
                page_fingerprints.add(fingerprint)
                for anchor in anchors:
                    if not self.discovery_match(anchor.get_text(), source):
                        continue
                    link = urljoin(final, anchor["href"])
                    if link not in seen:
                        seen.add(link); links.append(link)
                # List pages have only abbreviated dates. The article timestamp
                # is authoritative; reaching this finite limit means partial coverage.
                if page == pages:
                    saturated = True
                next_page = next((a['href'] for a in soup.select('a[href]')
                    if 'articleList.html' in a['href'] and
                    parse_qs(urlsplit(a['href']).query).get('page') == [str(page + 1)]), None)
                if not next_page:
                    break
                url = urljoin(final, next_page)
        elif source["discovery"] == "knrec_notice":
            today = end.astimezone(NOTICE_TZ).date()
            for url in source["list_urls"]:
                content, final = self.fetch(url, source)
                board_links = notice_links(BeautifulSoup(content, "html.parser"), final,
                                           today - NOTICE_LOOKBACK, today)
                if board_links is None:
                    raise SourceError("LIST_PARSE_FAILED")
                links.extend(link for link in board_links if link not in links)
        else:
            raise SourceError("DISCOVERY_UNSUPPORTED")
        limit = min(100, max(1, self.config.get("max_articles_per_source", 30)))
        return links[:limit], saturated or len(links) > limit

    def collect(self, since=None, until=None):
        end = _instant(until or self.clock())
        start = _instant(since) if since else end - timedelta(hours=72)
        collection_day = end.astimezone(NOTICE_TZ).date()
        articles, results = [], []
        for source in self.config.get("sources", []):
            source = {**source, "industry": self.config.get("industry", "wind")}
            if not source.get("enabled", True):
                continue
            if source.get("discovery") == "naver_news_search":
                from .search_sources import SearchCollector
                sector = "태양광" if source["industry"] == "solar" else "풍력"
                deal_queries = (f"{sector} 개발사 매각", f"{sector} 개발권 인수")
                priority_queries = WIND_SEARCH_QUERIES if source["industry"] == "wind" else ()
                queries = list(dict.fromkeys((*priority_queries, *deal_queries, *self.config.get("queries", []))))
                searched = SearchCollector({**self.config, "queries": queries}, self.transport, self.clock, self.sleep)
                searched.resolve = self.resolve
                batch = searched.collect_source(source, start, end)
                articles.extend(batch["articles"]); results.extend(batch["source_results"])
                continue
            accepted, errors, excluded, saturated = [], [], 0, False
            try:
                links, saturated = self.discover(source, start, end)
                for url in links:
                    try:
                        content, final = self.fetch(url, source)
                        article = parse_article(content, source, final)
                        if not article:
                            continue
                        published = _instant(article["source_published_at"])
                        scheduled = (notice_event_date(article["title"], article["text"])
                                     if source["discovery"] == "knrec_notice" else None)
                        if published <= end and (start <= published or scheduled == collection_day):
                            accepted.append(article)
                    except SourceError as exc:
                        if str(exc) == "ARTICLE_ACCESS_RESTRICTED":
                            excluded += 1
                        else:
                            errors.append(str(exc))
                    except (ValueError, KeyError, TypeError):
                        errors.append("ARTICLE_PARSE_FAILED")
                    except Exception:
                        errors.append("ARTICLE_REQUEST_OR_PARSE_FAILED")
            except SourceError as exc:
                errors.append(str(exc))
            except (ValueError, KeyError, TypeError, ET.ParseError):
                errors.append("SOURCE_PARSE_FAILED")
            except Exception:
                errors.append("SOURCE_REQUEST_OR_PARSE_FAILED")
            failure = "parse_error" if errors and any("PARSE" in e or "INCOMPLETE" in e for e in errors) else "request_error"
            status = ("partial" if accepted else failure) if errors else "saturated" if saturated else "success" if accepted else "success_zero"
            results.append({"source_id": source["source_id"], "status": status, "count": len(accepted),
                "excluded_restricted": excluded, **({"error_code": errors[0]} if errors else {})})
            articles.extend(accepted)
        return {"articles": list({a["url"]: a for a in articles}.values()), "source_results": results}
