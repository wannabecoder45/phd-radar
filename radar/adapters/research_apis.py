"""Open research APIs: UKRI Gateway to Research, OpenAIRE Graph, OpenAlex and ROR.

All are free and need no key. Response formats follow each API's public documentation; parsing is
defensive so a field that is missing or renamed degrades one record, not the whole source.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from ..extract import relevance
from ..util import clean_text, sha1
from . import AdapterResult, Context

GTR_ACCEPT = "application/vnd.rcuk.gtr.json-v7"
COUNTRY_NAMES = {"GB": "United Kingdom", "NL": "Netherlands", "DE": "Germany", "BE": "Belgium", "SE": "Sweden",
                 "DK": "Denmark", "NO": "Norway", "FI": "Finland", "CH": "Switzerland", "AT": "Austria", "IE": "Ireland",
                 "FR": "France", "LU": "Luxembourg", "ES": "Spain", "PT": "Portugal", "IT": "Italy", "EE": "Estonia",
                 "CZ": "Czechia", "PL": "Poland", "AU": "Australia", "NZ": "New Zealand", "SG": "Singapore", "IS": "Iceland",
                 "SI": "Slovenia", "GR": "Greece", "LT": "Lithuania", "LV": "Latvia", "RO": "Romania", "HR": "Croatia",
                 "HU": "Hungary", "MT": "Malta", "CY": "Cyprus", "SK": "Slovakia"}


def _v(x):
    """Unwrap OpenAIRE-style {'$': value} nodes."""
    if isinstance(x, dict):
        if "$" in x:
            return x["$"]
        if "content" in x:
            return x["content"]
    return x


def _as_list(x) -> list:
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def _epoch_to_date(value) -> str | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError, OSError):
        return None


# --------------------------------------------------------------------------- UKRI Gateway to Research
def gtr(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult(record_type="grant")
    headers = {"Accept": GTR_ACCEPT}
    candidates: dict[str, dict] = {}
    for term in source.get("queries") or ["journalism"]:
        page = ctx.fetcher.get(source["url"], params={"q": term, "s": 25, "p": 1, "sf": "pro.sd", "so": "D"}, headers=headers,
                               timeout=source.get("timeout"))
        result.pages += 1
        for proj in _as_list(page.json().get("project")):
            if proj.get("grantCategory") in ("Studentship",):
                continue
            title = clean_text(proj.get("title"), 400)
            abstract = clean_text(proj.get("abstractText"), 4000)
            rel = relevance(title, abstract, ctx.topics)
            if rel["score"] < 8:
                continue
            candidates.setdefault(proj.get("id") or sha1(title), {"proj": proj, "title": title, "abstract": abstract, "rel": rel})
    ranked = sorted(candidates.values(), key=lambda c: -c["rel"]["score"])[: int(source.get("max_detail") or 30)]
    for cand in ranked:
        proj = cand["proj"]
        links = {}
        for link in _as_list((proj.get("links") or {}).get("link")):
            links.setdefault(link.get("rel"), link)
        pi_name = org_name = None
        amount = start = end = None
        fund = links.get("FUND")
        if fund:
            start, end = _epoch_to_date(fund.get("start")), _epoch_to_date(fund.get("end"))
        try:
            if links.get("PI_PER", {}).get("href"):
                person = ctx.fetcher.get(links["PI_PER"]["href"], headers=headers, timeout=source.get("timeout")).json()
                pi_name = " ".join(p for p in (person.get("firstName"), person.get("surname")) if p)
                result.pages += 1
            if links.get("LEAD_ORG", {}).get("href"):
                org_name = ctx.fetcher.get(links["LEAD_ORG"]["href"], headers=headers, timeout=source.get("timeout")).json().get("name")
                result.pages += 1
            if fund and fund.get("href"):
                fund_doc = ctx.fetcher.get(fund["href"], headers=headers, timeout=source.get("timeout")).json()
                amount = (fund_doc.get("valuePounds") or {}).get("amount")
                start = start or _epoch_to_date(fund_doc.get("start"))
                end = end or _epoch_to_date(fund_doc.get("end"))
                result.pages += 1
        except Exception as exc:  # detail lookups are optional
            result.notes.append(f"detail lookup failed: {type(exc).__name__}")
        ref = next((i.get("value") for i in _as_list((proj.get("identifiers") or {}).get("identifier")) if i.get("value")), None)
        result.items.append({
            "id": "grant-gtr-" + sha1(proj.get("id") or cand["title"], 12),
            "title": cand["title"], "acronym": None, "pi": pi_name, "institution": org_name, "country": "GB",
            "funder": proj.get("leadFunder") or "UKRI", "scheme": proj.get("grantCategory"), "code": ref,
            "amount": amount, "currency": "GBP", "start": start, "end": end, "award_date": start,
            "summary": cand["abstract"][:1500], "topics": sorted({h["label"] for h in cand["rel"]["hits"]}),
            "relevance": cand["rel"]["score"], "status_text": proj.get("status"),
            "source_url": f"https://gtr.ukri.org/projects?ref={ref}" if ref else "https://gtr.ukri.org/",
            "recruitment": {"status": "predicted", "evidence": None},
        })
    return result


# --------------------------------------------------------------------------- OpenAIRE Graph (projects)
def openaire(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult(record_type="grant")
    seen: set[str] = set()
    start_year = int(source.get("start_year_from") or ctx.now.year - 1)
    for funder in source.get("funders") or ["EC"]:
        for term in source.get("queries") or ["journalism"]:
            page = ctx.fetcher.get(source["url"], params={"keywords": term, "format": "json", "size": 50, "page": 1,
                                                          "funder": funder, "startYear": start_year})
            result.pages += 1
            data = page.json()
            results = _as_list((((data.get("response") or {}).get("results") or {}) or {}).get("result"))
            for row in results:
                proj = (((row.get("metadata") or {}).get("oaf:entity") or {}).get("oaf:project")) or {}
                code = str(_v(proj.get("code")) or "")
                title = clean_text(_v(proj.get("title")), 400)
                if not title or (funder + code) in seen:
                    continue
                seen.add(funder + code)
                summary = clean_text(_v(proj.get("summary")), 3000)
                rel = relevance(title, summary, ctx.topics)
                if rel["score"] < 8:
                    continue
                tree = proj.get("fundingtree") or {}
                tree = tree[0] if isinstance(tree, list) and tree else tree
                levels = [clean_text(_v((tree.get(f"funding_level_{i}") or {}).get("name"))) for i in range(3)]
                orgs = []
                for rel_node in _as_list((proj.get("rels") or {}).get("rel")):
                    name = clean_text(_v(rel_node.get("legalname")))
                    country = (rel_node.get("country") or {}).get("@classid") if isinstance(rel_node.get("country"), dict) else None
                    if name:
                        orgs.append({"name": name, "country": country})
                host = orgs[0] if orgs else {}
                result.items.append({
                    "id": f"grant-oa-{funder.lower()}-{code or sha1(title, 10)}",
                    "title": title, "acronym": clean_text(_v(proj.get("acronym"))) or None, "pi": None,
                    "institution": host.get("name"), "country": host.get("country"),
                    "participants": orgs[:12], "funder": clean_text(_v((tree.get("funder") or {}).get("name"))) or funder,
                    "scheme": " / ".join(l for l in levels if l) or clean_text(_v(proj.get("callidentifier"))),
                    "call": clean_text(_v(proj.get("callidentifier"))) or None, "code": code or None,
                    "amount": _v(proj.get("fundedamount")) or _v(proj.get("totalcost")), "currency": clean_text(_v(proj.get("currency"))) or "EUR",
                    "start": clean_text(_v(proj.get("startdate"))) or None, "end": clean_text(_v(proj.get("enddate"))) or None,
                    "award_date": clean_text(_v(proj.get("startdate"))) or None, "summary": summary[:1500],
                    "topics": sorted({h["label"] for h in rel["hits"]}), "relevance": rel["score"],
                    "source_url": f"https://cordis.europa.eu/project/id/{code}" if funder == "EC" and code.isdigit() else "https://explore.openaire.eu/",
                    "recruitment": {"status": "predicted", "evidence": None},
                })
    return result


# --------------------------------------------------------------------------- OpenAlex (supervisor discovery)
def openalex(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult(record_type="supervisor")
    since = (ctx.now - timedelta(days=365 * int(source.get("since_years") or 3))).date().isoformat()
    countries = source.get("countries") or ["GB", "NL", "DE"]
    authors: dict[str, dict] = {}
    for query in source.get("queries") or ["computational journalism"]:
        params = {
            "search": query, "per-page": 100,
            "filter": f"from_publication_date:{since},authorships.institutions.country_code:{'|'.join(countries)}",
            "select": "id,display_name,publication_year,authorships,doi,cited_by_count",
        }
        if ctx.contact and "@" in ctx.contact and "/" not in ctx.contact:
            params["mailto"] = ctx.contact  # OpenAlex's polite pool takes an email address only
        page = ctx.fetcher.get(source["url"], params=params, headers={"Accept": "application/json"})
        result.pages += 1
        for work in page.json().get("results") or []:
            title = clean_text(work.get("display_name"), 300)
            for au in work.get("authorships") or []:
                inst = next((i for i in au.get("institutions") or [] if i.get("country_code") in countries), None)
                person = au.get("author") or {}
                if not inst or not person.get("id"):
                    continue
                rec = authors.setdefault(person["id"], {
                    "openalex_id": person["id"], "name": person.get("display_name"), "orcid": person.get("orcid"),
                    "works": [], "last_author": 0, "queries": set(), "institutions": {},
                })
                rec["works"].append({"title": title, "year": work.get("publication_year"), "doi": work.get("doi"),
                                     "cited_by": work.get("cited_by_count")})
                rec["queries"].add(query)
                if au.get("author_position") == "last":
                    rec["last_author"] += 1
                key = (inst.get("display_name"), inst.get("country_code"))
                rec["institutions"][key] = max(rec["institutions"].get(key, 0), work.get("publication_year") or 0)
    for rec in authors.values():
        unique_titles = {w["title"] for w in rec["works"]}
        if len(unique_titles) < 2 and rec["last_author"] == 0:
            continue
        (inst_name, country), _ = max(rec["institutions"].items(), key=lambda kv: kv[1])
        works = sorted({w["title"]: w for w in rec["works"]}.values(), key=lambda w: -(w["year"] or 0))[:6]
        result.items.append({
            "id": "sup-oa-" + rec["openalex_id"].rsplit("/", 1)[-1].lower(),
            "name": rec["name"], "institution": inst_name, "country": country, "orcid": rec["orcid"],
            "openalex_id": rec["openalex_id"], "recent_publications": works, "matched_queries": sorted(rec["queries"]),
            "relevant_works": len(unique_titles), "last_author_works": rec["last_author"],
            "verification": "openalex", "interests": sorted(rec["queries"]),
        })
    result.items.sort(key=lambda r: (-r["relevant_works"], -r["last_author_works"]))
    result.items = result.items[: int(source.get("max_people") or 400)]
    return result


# --------------------------------------------------------------------------- ROR (institution websites)
def ror_homepage(name: str, country: str | None, ctx: Context) -> str | None:
    query = f"{name}, {COUNTRY_NAMES.get(country or '', '')}".strip(", ")
    page = ctx.fetcher.get("https://api.ror.org/v2/organizations", params={"affiliation": query},
                           headers={"Accept": "application/json"})
    items = page.json().get("items") or []
    chosen = next((i for i in items if i.get("chosen")), None)
    if chosen is None:
        for item in items:
            org = item.get("organization") or {}
            codes = {((loc.get("geonames_details") or {}).get("country_code")) for loc in org.get("locations") or []}
            if item.get("score", 0) >= 0.9 and (not country or country in codes):
                chosen = item
                break
    if not chosen:
        return None
    for link in (chosen.get("organization") or {}).get("links") or []:
        value = link.get("value") if isinstance(link, dict) else link
        if value and (not isinstance(link, dict) or link.get("type") in (None, "website")):
            return re.sub(r"^http://", "https://", value)
    return None
