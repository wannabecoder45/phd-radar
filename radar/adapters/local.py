"""Local and companion sources: curated records, the GlobalOpp Radar feed, ECB exchange rates."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ..config import CURATED_DIR, load_json
from ..normalize import link_quality
from ..util import clean_text
from . import AdapterResult, Context

DOCTORAL = re.compile(r"ph\.?d|doctoral|doctorate|studentship|predoctoral|praedoc|promovend|doktorand", re.I)


def curated(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult(record_type="mixed")
    base = Path(source.get("dir") or CURATED_DIR)
    for kind, name in (("opportunity", "opportunities.json"), ("competition", "competitions.json"),
                       ("grant", "grants.json"), ("group", "groups.json"), ("supervisor", "supervisors.json")):
        doc = load_json(base / name, {"items": []}) or {"items": []}
        for rec in doc.get("items", []):
            result.items.append({"kind": kind, "record": rec})
    extra = base / "watchlist_public.json"
    if extra.exists():
        doc = load_json(extra, {}) or {}
        for kind, plural in (("group", "groups"), ("grant", "grants"), ("supervisor", "supervisors"), ("opportunity", "opportunities")):
            for rec in doc.get(plural, []):
                result.items.append({"kind": kind, "record": rec})
    return result


def _flatten(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_flatten(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_flatten(v) for v in value)
    return str(value)


INSTITUTION_IN_TEXT = re.compile(
    r"((?:The )?University of [A-Z][\w\-' ]+?|[A-Z][\w\-']+(?: [A-Z][\w\-']+){0,3} University(?: of [A-Z][\w\-]+)?|"
    r"[A-Z][\w\-']+(?: [A-Z][\w\-']+){0,3} (?:Institute|College|School of [A-Z][\w ]+))(?=[\s,.;:]|$)")


def clean_institution(org):
    """The feed's organisation field is sometimes a sentence ("At Aalto University, curiosity moves..."). Keep the name only."""
    org = clean_text(org or "", 200)
    if not org:
        return None
    sentence_like = len(org) > 70 or re.match(r"^(?:at|we|our|join|the [a-z]+ (?:at|in)|are you)\b", org, re.I) \
        or re.search(r"\b(?:is|are|moves?|tackles?|seeks?|offers?|looking)\b", org, re.I)
    if not sentence_like:
        return org
    m = INSTITUTION_IN_TEXT.search(org)
    return re.sub(r"^(?:At|In|From|The)\s+", "", m.group(1)).strip() if m else None


def globalopp(source: dict, ctx: Context) -> AdapterResult:
    """Read PhD items from GlobalOpp Radar's public feed (or a local copy for testing)."""
    result = AdapterResult()
    local_file = source.get("file") or os.environ.get("GLOBALOPP_FILE")
    if local_file:
        data = json.loads(Path(local_file).read_text("utf-8"))
    else:
        page = ctx.fetcher.get(source["url"], headers={"Accept": "application/json"})
        result.pages += 1
        data = page.json()
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("GlobalOpp feed did not contain an item list")
    for it in items:
        category = it.get("category")
        title = it.get("title") or ""
        if category != "phd" and not (category == "fellowship" and DOCTORAL.search(title)):
            continue
        url = it.get("url")
        apply_url = it.get("apply_url")
        official = None
        for candidate in (apply_url, url):
            if candidate and link_quality(candidate) == "official":
                official = candidate
                break
        result.items.append({
            "title": title, "url": url, "official_url": official, "apply_url": apply_url,
            "institution": clean_institution(it.get("org")), "country": it.get("country") or None, "city": it.get("location"),
            "deadline": it.get("deadline"), "salary": it.get("salary"), "intl": it.get("intl"),
            "summary": clean_text(it.get("summary"), 2500),
            "extra": clean_text(_flatten(it.get("clauses")) + " " + _flatten(it.get("evidence")), 4000),
            "published": it.get("posted_at") or it.get("first_seen_at"),
            "discovered_via": "GlobalOpp Radar: " + str(it.get("source") or "feed"),
        })
    return result


def ecb(source: dict, ctx: Context) -> AdapterResult:
    result = AdapterResult(record_type="fx")
    page = ctx.fetcher.get(source["url"], headers={"Accept": "application/xml"})
    result.pages += 1
    date = re.search(r"time=['\"](\d{4}-\d{2}-\d{2})['\"]", page.text)
    rates = {m.group(1): float(m.group(2)) for m in re.finditer(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([\d.]+)['\"]", page.text)}
    if not rates or "GBP" not in rates:
        raise ValueError("ECB file did not contain the expected rates")
    rates["EUR"] = 1.0
    result.items.append({"base": "EUR", "date": date.group(1) if date else None, "rates": rates,
                         "source": "European Central Bank euro foreign exchange reference rates",
                         "source_url": "https://www.ecb.europa.eu/stats/eurofxref/"})
    return result
