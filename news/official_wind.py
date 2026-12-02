"""Read public wind announcements from the Korea Energy Agency's KNREC boards."""
from datetime import date, timedelta, timezone
import re
from urllib.parse import urljoin, urlsplit

from .collector import clean_text
from .relevance import industry_relevant

KNREC_SOURCE_ID = "knrec_wind"
NOTICE_TZ = timezone(timedelta(hours=9))
NOTICE_LOOKBACK = timedelta(days=14)

_DATE = re.compile(r"20\d{2}-\d{2}-\d{2}")
_EVENT_DATE = re.compile(
    r"(?<![가-힣])(?:일\s*시|개최\s*일(?:시|자)|행사\s*일(?:시|자))\s*[:：]\s*"
    r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?!\d)"
)


def notice_links(soup, base_url, earliest, latest):
    board = soup.select_one(".table_list tbody")
    if board is None:
        return None
    links = {}
    board_url = urlsplit(base_url)
    detail_path = board_url.path.removesuffix("list.do") + "view.do"
    for row in board.select("tr"):
        anchor = row.select_one("td.left a[href]")
        if anchor is None or not industry_relevant(anchor.get_text(" ", strip=True)):
            continue
        published = next((value for cell in row.select("td")
                          if _DATE.fullmatch(value := cell.get_text(strip=True))), "")
        if not earliest.isoformat() <= published <= latest.isoformat():
            continue
        link = urljoin(base_url, anchor["href"])
        parts = urlsplit(link)
        if (parts.netloc == board_url.netloc and parts.path == detail_path
                and re.fullmatch(r"no=[0-9]+", parts.query)):
            links[link] = None
    return list(links)


def notice_metadata(soup):
    title = soup.select_one(".notice_view_tit")
    published = next((value for cell in soup.select(".notice_view_info li")
                      if _DATE.fullmatch(value := cell.get_text(strip=True))), None)
    if title is None or published is None:
        return None
    return clean_text(title.get_text(" ", strip=True)), date.fromisoformat(published)


def notice_event_date(title, body):
    if not re.search(r"설명회|공청회", title) or re.search(r"취소|연기|변경|발표자료|개최\s*결과", title):
        return None
    dates = set(_EVENT_DATE.findall(body))
    if len(dates) == 1:
        try:
            return date(*map(int, dates.pop()))
        except ValueError:
            pass
    return None
