"""Feed, page and discovery adapters."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

import feedparser
from bs4 import BeautifulSoup

from ..extract import PHD, extract_deadlines, find_dates, is_phd
from ..util import canonical_url, clean_text, get_path, host_of, iso, sha1
from . import AdapterResult, Context

CAREER_WORDS = re.compile(
    r"(vacanc|jobs?\b|careers?|work(?:ing)? (?:at|with|for) us|join us|open positions|job opportunities|vacatures|werken bij|"
    r"stellenangebote|stellen|karriere|lediga (?:jobb|tjänster)|ledige stillinger|ledige stillinger|job og karriere|"
    r"avoimet työpaikat|työpaikat|emplois?|offres d'emploi|empleo|trabaja con nosotros|lavora con noi|carreiras|"
    r"phd positions|doctoral positions)",
    re.I,
)
CANDIDATE_PATHS = ("/vacancies", "/en/vacancies", "/jobs", "/en/jobs", "/careers", "/en/careers", "/work-with-us",
                   "/en/about/vacancies", "/about/jobs", "/en/working-at", "/en/work-with-us")
DROP_TAGS = ("script", "style", "nav", "footer", "header", "noscript", "form", "svg", "aside")


def _soup(text: str) -> BeautifulSoup:
    return BeautifulSoup(text, "lxml")


def main_text(html: str, limit: int = 30000) -> str:
    soup = _soup(html)
    for tag in soup(DROP_TAGS):
        tag.decompose()
    node = soup.find("main") or soup.find("article") or soup.find(attrs={"role": "main"}) or soup.body or soup
    return clean_text(node.get_text(" "), limit)


# A link counts as the employer's own advert only when its address looks like one: not a brochure, staff list or homepage.
ADVERT_URL = re.compile(r"job|vacan|vacatur|position|career|recruit|stelle|phd|doctora|studentship|scholarship|opening|apply|tender|\d{4,}", re.I)
NOT_ADVERT_URL = re.compile(r"brochure|faculty$|/about|/contact|/people|/staff|/news/|privacy|cookie|\.pdf$|/media/", re.I)

SHORT_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
CARD_CLOSES = re.compile(r"\bcloses?\s*:?\s*(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*\b(?:\s+(20\d\d))?", re.I)
INSTITUTION_LINE = re.compile(r"\b(?:Universit|College|Institut|School of|UCL|LSE|SOAS|Academy|Museum|Partnership|DTP)", re.I)


def jobs_ac_uk_card(anchor, pattern, base: str, today) -> dict:
    """jobs.ac.uk prints 'Location', 'Salary' and 'Closes 11 Jan' (no year) in one result box."""
    box = anchor
    for _ in range(8):
        up = box.parent
        if up is None or len({canonical_url(urljoin(base, x["href"])) for x in up.find_all("a", href=True) if pattern.search(urljoin(base, x["href"]))}) > 1:
            break
        box = up
    lines = [clean_text(x, 200) for x in box.get_text("\n", strip=True).split("\n")]
    text = " ".join(x for x in lines if x)
    title = clean_text(anchor.get_text(" "), 300)
    above = []
    for line in lines:
        if line.lower().startswith("location"):
            break
        if line and line not in title:
            above.append(line)
    named = [x for x in above if INSTITUTION_LINE.search(x)]
    out = {"summary": clean_text(text, 900), "institution": (named or above or [None])[-1]}
    place = re.search(r"Location\s*:?\s*(.*?)\s*(?:Salary|Date Placed|Closes)", text)
    if place and place.group(1):
        out["location"] = place.group(1)
    m = CARD_CLOSES.search(text)
    if m and m.group(2).lower() in SHORT_MONTHS:
        try:
            day = today.replace(month=SHORT_MONTHS.index(m.group(2).lower()) + 1, day=1).replace(day=int(m.group(1)))
            if m.group(3):
                day = day.replace(year=int(m.group(3)))
            elif (today - day).days > 14:
                day = day.replace(year=today.year + 1)
            out["deadline"] = day.isoformat()
        except ValueError:
            pass
    return out


def outbound_official_link(html: str, base: str) -> str | None:
    """On aggregator pages, find the employer's own advert or apply link."""
    soup = _soup(html)
    base_host = host_of(base)
    best = None
    for a in soup.find_all("a", href=True):
        href = urljoin(base, a["href"])
        host = host_of(href)
        if not host or host == base_host or not href.startswith("https://"):
            continue
        path = urlsplit(href).path + "?" + urlsplit(href).query
        if not ADVERT_URL.search(path) or NOT_ADVERT_URL.search(urlsplit(href).path):
            continue
        label = clean_text(a.get_text(" "), 120).lower()
        if re.search(r"apply|application|more information|full (?:advert|details)|vacancy|job description|official|further details", label):
            return href
        if best is None and re.search(r"\.(?:ac\.uk|edu|nl|de|se|dk|no|fi|ch|at|be|ie|fr|es|pt|it|ee|cz)/", href + "/"):
            best = href
    return best


def _harvest_links(html: str, base: str, link_pattern: str | None, scope_css: str | None = None, today=None) -> list[dict]:
    soup = _soup(html)
    root = soup.select_one(scope_css) if scope_css else soup
    root = root or soup
    pattern = re.compile(link_pattern, re.I) if link_pattern else None
    found: dict[str, dict] = {}
    for a in root.find_all("a", href=True):
        href = urljoin(base, a["href"].strip())
        if not href.startswith("http"):
            continue
        label = clean_text(a.get_text(" "), 300)
        heading = a.find(["h1", "h2", "h3", "h4", "h5", "strong"])
        if heading is not None and len(clean_text(heading.get_text(" "), 300)) >= 10:
            label = clean_text(heading.get_text(" "), 300)  # cards often wrap a title and a teaser in one link
        if pattern:
            if not pattern.search(href):
                continue
        elif not (PHD.search(label) or PHD.search(href)):
            continue
        if len(label) < 6:
            parent_label = clean_text(a.parent.get_text(" ") if a.parent else "", 300)
            label = parent_label or label
        container = a.find_parent(["li", "tr", "article", "div"])
        summary = clean_text(container.get_text(" "), 600) if container else label
        key = canonical_url(href)
        if key not in found:
            found[key] = {"title": label, "url": href, "summary": summary}
            if today and pattern and host_of(base).endswith("jobs.ac.uk"):
                found[key].update({k: v for k, v in jobs_ac_uk_card(a, pattern, base, today).items() if v})
    return list(found.values())


def _follow(items: list[dict], source: dict, ctx: Context, result: AdapterResult) -> None:
    """Fetch detail pages for new links only (incremental), politely capped per run."""
    if not source.get("follow_details"):
        return
    limit = int(source.get("max_follow") or ctx.max_follow_default)
    fetched = 0
    for item in items:
        if fetched >= limit:
            break
        key = canonical_url(item["url"])
        if key in ctx.seen_urls:
            item["already_known"] = True
            continue
        try:
            page = ctx.fetcher.get(item["url"])
        except Exception as exc:  # one bad detail page must not sink the source
            result.notes.append(f"detail page failed: {type(exc).__name__}")
            continue
        fetched += 1
        result.pages += 1
        text = main_text(page.text)
        item["text"] = text
        soup_title = _soup(page.text).find("h1")
        if soup_title and len(clean_text(soup_title.get_text(" "))) > 8:
            item["title"] = clean_text(soup_title.get_text(" "), 300)
        if any(a in host_of(item["url"]) for a in ("jobs.ac.uk", "euraxess", "academictransfer", "ecrea", "nordmedianetwork", "wildapricot")):
            official = outbound_official_link(page.text, page.final_url)
            if official:
                item["official_url"] = official


def rss(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult()
    for url in source.get("urls") or [source["url"]]:
        page = ctx.fetcher.get(url, headers={"Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5"},
                               max_bytes=source.get("max_bytes"), timeout=source.get("timeout"))
        result.pages += 1
        feed = feedparser.parse(page.text)
        if feed.bozo and not feed.entries:
            raise ValueError("the feed is not valid RSS or Atom")
        for entry in feed.entries:
            title = clean_text(entry.get("title"), 300)
            link = entry.get("link")
            if not title or not link:
                continue
            org = None
            if source.get("title_org_prefix") and (m := re.match(r"([^:]{3,90}):\s+(.{8,})$", title)):   # "AALTO UNIVERSITY: Doctoral Researcher"
                org, title = m.group(1).strip(), m.group(2).strip()
                if org.isupper():
                    org = " ".join(w if i and w in ("of", "and", "the", "for", "in", "at") else w.capitalize() for i, w in enumerate(org.lower().split()))
            result.items.append({
                "title": title, "url": link, "summary": clean_text(entry.get("summary") or entry.get("description"), 3000),
                "published": entry.get("published") or entry.get("updated"),
                "institution": org or source.get("institution"), "country": source.get("country"),
            })
    _follow([i for i in result.items if is_phd(i["title"], i.get("summary", ""))], source, ctx, result)
    return result


def html_links(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult()
    queries = source.get("queries") or [None]
    for query in queries:
        params = {source.get("query_param", "q"): query} if query else None
        page = ctx.fetcher.get(source["url"], params=params)
        result.pages += 1
        for item in _harvest_links(page.text, page.final_url, source.get("link_pattern"), source.get("scope_css"), ctx.now.date()):
            item.setdefault("institution", source.get("institution"))
            item.setdefault("country", source.get("country"))
            result.items.append(item)
    unique: dict[str, dict] = {}
    for item in result.items:
        unique.setdefault(canonical_url(item["url"]), item)
    result.items = list(unique.values())
    _follow(result.items, source, ctx, result)
    return result


def json_api(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult()
    page = ctx.fetcher.get(source["url"], headers={"Accept": "application/json"})
    result.pages += 1
    data = page.json()
    rows = get_path(data, source.get("items_path", "")) if source.get("items_path") else data
    if not isinstance(rows, list):
        raise ValueError("JSON response did not contain a list of items")
    fields = source.get("fields") or {}
    html_fields = set(source.get("html_fields") or [])
    for row in rows:
        item = {}
        for key, path in fields.items():
            value = get_path(row, path)
            item[key] = clean_text(value, 3000) if key in html_fields else value
        if item.get("title") and item.get("url"):
            item.setdefault("institution", source.get("institution"))
            item.setdefault("country", source.get("country"))
            result.items.append(item)
    return result


def jobbnorge(source: dict, ctx: Context) -> AdapterResult:
    """Jobbnorge public API: Norwegian universities and research institutes."""
    result = AdapterResult()
    site = "https://www.jobbnorge.no"
    completed = 0
    seen: set[str] = set()
    for term in source.get("queries") or ["phd"]:
        page = ctx.fetcher.get(source["url"], params={"term": term, "results": 25}, headers={"Accept": "application/json"})
        result.pages += 1
        data = page.json()
        if not isinstance(data, list):
            raise ValueError("Jobbnorge returned an unexpected result")
        completed += 1
        for entry in data:
            if entry.get("isInternal"):
                continue
            link = urljoin(site, entry.get("link") or "")
            match = re.search(r"/(?:stilling|job)/(\d+)", urlsplit(link).path)
            if match:
                link = f"{site}/en/available-jobs/job/{match.group(1)}"
            if link in seen:
                continue
            seen.add(link)
            result.items.append({"title": entry.get("title") or "", "url": link, "institution": entry.get("employer"),
                                 "city": entry.get("location"), "country": "NO",
                                 "summary": clean_text(entry.get("summary"), 3000), "deadline": (entry.get("deadline") or "")[:10] or None})
    if not completed:
        raise ValueError("no Jobbnorge search could be read")
    return result


def page_watch(source: dict, ctx: Context) -> AdapterResult:
    """Watch a funder or programme page: record a text fingerprint and any dates, flag changes."""
    result = AdapterResult(record_type="watch")
    page = ctx.fetcher.get(source["url"])
    result.pages += 1
    text = main_text(page.text, 60000)
    fingerprint = sha1(re.sub(r"\d{1,2}:\d{2}|\b\d+ (?:views|comments)\b", "", text), 16)
    previous = ctx.watch.get(source["id"]) or {}
    dates = sorted({d.isoformat() for d, _, _ in find_dates(text) if d.year >= ctx.now.year})
    deadlines = extract_deadlines(text)
    changed = bool(previous) and previous.get("fingerprint") != fingerprint
    new_dates = sorted(set(dates) - set(previous.get("dates") or []))
    result.items.append({
        "source_id": source["id"], "name": source["name"], "url": source["url"], "fingerprint": fingerprint,
        "dates": dates[-30:], "new_dates": new_dates[:10] if previous else [], "changed": changed,
        "first_check": not previous, "checked_at": iso(ctx.now),
        "deadline": (deadlines.get("academic_deadline") or deadlines.get("funding_deadline") or {}).get("local"),
        "competition_id": source.get("competition_id"),
        "excerpt": clean_text(text[:400], 400),
        "opening_words": bool(re.search(r"applications? (?:are )?(?:now )?open|call (?:is )?(?:now )?open|now accepting applications|apply now", text, re.I)),
    })
    return result


def _find_vacancy_page(home_html: str, home_url: str) -> str | None:
    soup = _soup(home_html)
    candidates = []
    for a in soup.find_all("a", href=True):
        label = clean_text(a.get_text(" "), 80)
        href = urljoin(home_url, a["href"])
        if CAREER_WORDS.search(label) or CAREER_WORDS.search(urlsplit(href).path):
            score = 2 if re.search(r"phd|doctoral|vacanc|jobs?", label, re.I) else 1
            candidates.append((score, href))
    candidates.sort(key=lambda c: -c[0])
    return candidates[0][1] if candidates else None


def auto_discover(source: dict, ctx: Context) -> AdapterResult:
    """Find an institution's vacancy page (homepage from the registry or the ROR API), then harvest PhD links."""
    from .research_apis import ror_homepage

    result = AdapterResult()
    cache = ctx.discovery.get(source["id"]) or {}
    vacancy_url = cache.get("vacancy_url")
    if not vacancy_url:
        homepage = source.get("url") or cache.get("homepage")
        if not homepage:
            homepage = ror_homepage(source["name"], source.get("country"), ctx)
            if not homepage:
                raise ValueError("could not resolve the institution's website through ROR")
        home = ctx.fetcher.get(homepage)
        result.pages += 1
        vacancy_url = _find_vacancy_page(home.text, home.final_url)
        if not vacancy_url:
            for path in CANDIDATE_PATHS:
                probe = urljoin(home.final_url, path)
                try:
                    ctx.fetcher.get(probe)
                    vacancy_url = probe
                    break
                except Exception:
                    continue
        if not vacancy_url:
            raise ValueError("no vacancy page found from the homepage (it may be built with JavaScript)")
        ctx.discovery[source["id"]] = {"homepage": homepage, "vacancy_url": vacancy_url, "found_at": iso(ctx.now)}
    result.discovered_url = vacancy_url
    page = ctx.fetcher.get(vacancy_url)
    result.pages += 1
    items = _harvest_links(page.text, page.final_url, source.get("link_pattern"))
    if not items and not re.search(r"vacanc|job|position|career", page.text[:20000], re.I):
        ctx.discovery.pop(source["id"], None)
        raise ValueError("the discovered page does not look like a vacancy list; will retry discovery")
    for item in items:
        item.setdefault("institution", source.get("institution") or source["name"])
        item.setdefault("country", source.get("country"))
    result.items = items
    follow_source = {**source, "follow_details": True, "max_follow": min(int(source.get("max_follow") or 4), 6)}
    _follow(result.items, follow_source, ctx, result)
    return result
