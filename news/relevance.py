"""Shared industry scope for discovery, ingestion and editorial priority."""
import re
import unicodedata

from .municipalities import headline_municipalities


_DEAL_ACTION = re.compile(
    r"매각|인수(?!량|인계)|양수(?:도)?|양도|M\s*&\s*A|경영권\s*(?:거래|이전)|지분\s*(?:거래|이전|취득|매입)",
    re.I,
)
_DEAL_TARGET = re.compile(
    r"디벨로퍼|개발사|개발업체|개발기업|개발사업자|발전\s*사업자|"
    r"개발\s*(?:사업|권|부문|포트폴리오)|(?:발전|풍력|태양광).{0,24}사업권|"
    r"\bdeveloper\b|development\s+(?:rights|portfolio|business)",
    re.I,
)
_DEAL_OVERVIEW = re.compile(r"(?:시장|업계|산업).{0,15}(?:동향|전망|규모)|(?:인수합병|M&A)\s*(?:동향|전망|트렌드)", re.I)
_NON_DEVELOPER_TRANSFER = re.compile(r"(?:특허|시제품|기술|터빈|모듈|장비)(?:을|를)?\s*(?:인수|매각|양수|양도)")
_ABROAD = re.compile(
    r"(?<![가-힣])(?:해외|국외)\s*(?:주요\s*)?(?:시장|산업|업계|발전|프로젝트|사업|풍력|태양광|수주|진출|현장)|"
    r"(?<![가-힣])(?:글로벌|세계)\s*(?:(?:해상\s*풍력|풍력|태양광|재생에너지)\s*)?(?:시장|산업|업계|수요|공급망|설치량)|"
    r"(?<![가-힣])(?:미국|중국|일본|영국|독일|프랑스|스페인|덴마크|네덜란드|노르웨이|"
    r"스웨덴|폴란드|이탈리아|포르투갈|벨기에|핀란드|아일랜드|캐나다|멕시코|"
    r"브라질|칠레|호주|뉴질랜드|인도(?!네시아)|인도네시아|베트남|대만|필리핀|스위스|"
    r"말레이시아|태국|튀르키예|사우디(?:아라비아)?|아랍에미리트|남아공|"
    r"유럽(?:연합)?|북해|북미|남미|동남아|중동|아프리카)|"
    r"(?<![가-힣])(?:美|中|日|英|獨|澳)(?=[\s가-힣,]|$)|"
    r"\b(?:EU|US|UK)\b|(?<![A-Za-z])U\.S\.(?![A-Za-z])",
    re.I,
)
_KOREAN_SUBJECT = re.compile(
    r"(?<![가-힣])(?:국내|한국|대한민국|韓)(?:(?:의|에서)\s*|\s+)(?:해상\s*풍력|육상\s*풍력|풍력|태양광|"
    r"재생에너지|시장|전력|경쟁입찰|공급망|발전\s*사업)(?!\s*(?:기업|업체|개발사|제조사|디벨로퍼))|"
    r"(?<![가-힣])(?:산업부|기후부|기후에너지환경부|새만금|전남|전북|충남|충북|"
    r"경남|경북|제주|울산|인천|부산|신안|태안|군산|영광|당진|평창)(?=\s|[의에서·,]|$)|"
    r"(?<![가-힣])(?:안마|낙월|신안우이|태안|영광|야월|완도금일|태백가덕산)\s*(?:해상\s*)?(?:풍력|발전)"
)
_RND = re.compile(
    r"R\s*&\s*D|연구\s*(?:개발|과제|성과|협력|착수)|공동\s*연구|기술\s*(?:개발|연구|실증)|"
    r"신기술|시제품|실증\s*(?:사업|단지|과제|시험|설비|터빈)|논문|특허|"
    r"(?:터빈|부유체|블레이드|모듈|인버터|태양전지|소재)\s*개발|"
    r"(?:셀|전지|모듈)\s*(?:효율|변환효율).{0,12}(?:기록|달성|경신)|"
    r"prototype|research\s+and\s+development",
    re.I,
)
_COMMERCIAL = re.compile(r"착공|준공|상업\s*(?:운전|가동)|인허가|입찰|수주|"
                         r"양산|공급\s*계약|금융\s*종결|정책\s*(?:발표|개편)")
_ONSHORE_WIND = re.compile(r"육상\s*풍력|\b(?:onshore|land[- ]based)\s+wind\b", re.I)
_LAND_WIND = re.compile(
    r"(?:산지|산림|임야|능선|산간|고원)(?:에|의| 내)?\s*(?:설치하는\s*|조성하는\s*)?풍력|"
    r"풍력.{0,24}(?:산지\s*전용|산림\s*훼손|임도\s*개설)|"
    r"(?:태백\s*가덕산|영양\s*풍력|대관령\s*풍력|제주\s*가시리\s*풍력)"
)
_OFFSHORE_WIND = re.compile(r"해상\s*(?:풍력|변전소)|모노파일|\boffshore\s+wind\b", re.I)
_FLOATING_WIND = re.compile(r"부유식\s*(?:해상\s*)?풍력|\bfloating\s+(?:offshore\s+)?wind\b", re.I)
_COMBINED_WIND = re.compile(r"(?:육(?:상)?\s*(?:[·ㆍ・/,&]|및|과|와)\s*해상|"
                            r"해상\s*(?:[·ㆍ・/,&]|및|과|와)\s*육상)\s*풍력")
_WIND_COMMON_POLICY = re.compile(
    r"\b(?:RPS|PPA)\b|고정\s*가격\s*계약|전력\s*구매\s*계약|"
    r"재생(?:에너지|\s*[eE]).{0,20}(?:허가|입찰|계약\s*시장|계통\s*접속)|"
    r"전기\s*사업.{0,25}(?:설비\s*용량|인허가)", re.I
)
_RENEWABLE_ENERGY = re.compile(r"(?:신\s*[·ㆍ・-]?\s*)?재생\s*에너지|재생\s*전력|\brenewable\s+(?:energy|power)\b", re.I)
_RENEWABLE_COMMON_TOPIC = re.compile(
    r"\b(?:RPS|PPA|RE100)\b|공급\s*의무|직접\s*전력\s*거래|전력\s*구매\s*계약|고정\s*가격\s*계약|"
    r"입찰|인허가|전력망|계통|출력\s*제어|전력\s*시장|분산\s*에너지|가상\s*발전소|"
    r"보급\s*(?:목표|계획)|전력\s*수급\s*기본\s*계획|전기\s*사업법|지원\s*(?:제도|정책)|"
    r"주민\s*참여|이익\s*공유|에너지\s*전환", re.I
)
_SOLAR = re.compile(r"태양광|photovoltaic|solar\s*(?:power|panel|cell|farm|module)", re.I)
OFFSHORE_WIND_TYPES = ("고정식 해상", "부유식 해상")


def article_lead(description="", text="", *, sentences=1):
    value = (description or text)[:450]
    return " ".join(re.split(r"(?<=[다요])\.\s+|[!?]\s+", value, maxsplit=sentences)[:sentences])


def classify_wind_type(title, description="", text=""):
    sections = ((title, article_lead(description, text, sentences=2)),
                (article_lead(description), ""), (article_lead(text=text), ""))
    for section, context in sections:
        section = unicodedata.normalize("NFKC", section)
        onshore = _ONSHORE_WIND.search(section)
        floating = _FLOATING_WIND.search(section)
        offshore = floating or _OFFSHORE_WIND.search(section)
        if _COMBINED_WIND.search(section) or (onshore and offshore):
            return "공통"
        if onshore:
            return "육상"
        if offshore:
            return "부유식 해상" if floating else "고정식 해상"
        if _LAND_WIND.search(section):
            return "육상"
        if renewable_common_subject(section, context):
            return "공통"
    return "공통"


def renewable_common_subject(title, lead=""):
    """Require a shared renewables topic in the headline or opening context."""
    if _solar_only_headline(title):
        return False
    return bool((_RENEWABLE_ENERGY.search(title) and _RENEWABLE_COMMON_TOPIC.search(title + " " + lead))
                or (_RENEWABLE_COMMON_TOPIC.search(title) and _RENEWABLE_ENERGY.search(lead)))


def common_wind_subject(title, description="", text=""):
    lead = article_lead(description, text, sentences=2)
    if _solar_only_headline(title):
        return False
    return (_wind_story(title + " " + lead) or renewable_common_subject(title, lead)
            or bool(_WIND_COMMON_POLICY.search(title) and _wind_story(description + " " + text)))


def editorial_priority(wind_type, is_developer_deal, *, prefer_common=False):
    return wind_type == "육상", bool(is_developer_deal), prefer_common and wind_type == "공통"


def representative_order(article):
    loan = (article.get("news_anchor") or {}).get("loan")
    headline = re.sub(r"\s+", "", article["title"])
    return (not article.get("developer_deal"), -article.get("trust_score", 0),
            bool(loan and loan["target"] not in headline),
            -len(article.get("text", "")), -len(article.get("description", "")),
            article["source_published_at"], article["url"])


def developer_deal(title, lead="", industry="wind"):
    subject = title + " " + lead
    if (_DEAL_OVERVIEW.search(title) or _NON_DEVELOPER_TRANSFER.search(title)
            or not _DEAL_TARGET.search(subject)
            or not industry_relevant(title, lead, industry)):
        return False
    if _DEAL_ACTION.search(title):
        return True
    # A deal mentioned only in the introduction can identify a vague headline,
    # but should not override a clearly different headline subject.
    return bool(not (_RND.search(title) or _COMMERCIAL.search(title))
                and _DEAL_ACTION.search(lead) and _DEAL_TARGET.search(lead)
                and not _NON_DEVELOPER_TRANSFER.search(lead))


def editorial_scope(title, description="", text="", industry="wind"):
    title = unicodedata.normalize("NFKC", title)
    lead = unicodedata.normalize("NFKC", article_lead(description, text))
    if developer_deal(title, lead, industry):
        return "developer_deal"
    research = _RND.search(title)
    commercial = _COMMERCIAL.search(title)
    if ((research and (not commercial or research.start() < commercial.start()))
            or (not commercial and _RND.search(lead))):
        return "technology_rnd"
    for section in (title, lead):
        if _KOREAN_SUBJECT.search(section) or headline_municipalities(section):
            return "eligible"
        if _ABROAD.search(section):
            return "foreign_market"
    return "eligible"


def industry_relevant(title, text="", industry="wind"):
    from .profiles import profile_for
    profile_for(industry)
    value = title + " " + text
    if industry == "solar":
        if (re.search(r"주가|급등|급락|상한가|하한가|목표가|특징주", title)
                and not re.search(r"계약|수주|착공|준공|인허가|증설|공장|발전소|입찰|인수|매각", value)):
            return False
        return bool(_SOLAR.search(value)
                    or (re.search(r"폴리실리콘|웨이퍼|인버터|페로브스카이트|탠덤\s*셀", value)
                        and re.search(r"발전|모듈|전지|재생에너지", value)))
    return not _solar_only_headline(title) and (
        _wind_story(value) or renewable_common_subject(title, article_lead(text=text, sentences=2)))


def _solar_only_headline(title):
    return bool(_SOLAR.search(title) and not (_RENEWABLE_ENERGY.search(title) or _wind_story(title)))


def _wind_story(value):
    if re.search(r"풍력|풍황|wind\s*(power|farm|turbine)", value, re.I) or any(
            pattern.search(value) for pattern in (_ONSHORE_WIND, _OFFSHORE_WIND, _FLOATING_WIND)):
        return True
    # Supply-chain news need not literally contain the word 'wind'. A company
    # name alone is insufficient (for example, its unrelated stock-price news).
    return bool(re.search(r"해저케이블|하부구조물|설치선|블레이드|터빈|해상송전", value)
                and re.search(r"재생에너지|해상발전|해상\s*에너지|신재생|해상단지", value))


def editorial_order(groups, industry="wind"):
    """Prioritize direct industry subjects and spread a finite LLM budget.

    Evidence grouping happens before this ordering. Remaining similar titles
    are deferred: similarity alone cannot merge contracts or project stages.
    """
    remaining = list(groups.items())
    selected, used, titles = [], {}, []
    def grams(title):
        value = re.sub(r"[^가-힣a-z0-9]", "", title.lower())
        return {value[i:i+3] for i in range(max(0, len(value)-2))}
    representatives = {key: min(members, key=representative_order) if industry == "wind" else members[0]
                       for key, members in remaining}
    title_grams = {key: grams(article["title"]) for key, article in representatives.items()}
    # The summarizer accepts at most 30 candidates. Avoid cubic diversity work
    # over thousands of archived candidates that will not enter this issue.
    while remaining and len(selected) < 30:
        def score(pair):
            article = representatives[pair[0]]
            title = title_grams[pair[0]]
            similarity = max((len(title & other) / max(1, min(len(title), len(other))) for other in titles), default=0)
            priority = 4 * industry_relevant(article["title"], industry=industry) - 5 * similarity
            priority -= min(3, used.get(article["source_name"], 0)) * .6
            return (*editorial_priority(article.get("wind_type"), any(member.get("developer_deal") for member in pair[1]),
                                        prefer_common=True), priority,
                    article["source_published_at"], article["url"])
        pair = max(remaining, key=score)
        remaining.remove(pair); selected.append(pair)
        article = representatives[pair[0]]
        titles.append(title_grams[pair[0]])
        used[article["source_name"]] = used.get(article["source_name"], 0) + 1
    return selected + remaining
