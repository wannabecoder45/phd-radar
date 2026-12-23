"""Merge duplicate records: exact canonical-URL matches first, then near-identical titles at the same institution."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .util import canonical_url, norm_title

QUALITY = {"official": 3, "association": 2, "aggregator": 1, "missing": 0}


def _rank(rec: dict) -> tuple:
    return (1 if rec.get("curated") else 0, QUALITY.get(rec.get("link_quality", "missing"), 0),
            len(rec.get("description") or ""))


def _fill(primary: dict, secondary: dict) -> dict:
    """Fill gaps in primary from secondary without overwriting known values."""
    for key, value in secondary.items():
        if key not in primary or primary[key] in (None, "", [], {}):
            primary[key] = value
        elif isinstance(primary[key], dict) and isinstance(value, dict):
            _fill(primary[key], value)
    return primary


def merge_pair(a: dict, b: dict) -> dict:
    primary, secondary = (a, b) if _rank(a) >= _rank(b) else (b, a)
    merged = _fill(dict(primary), secondary)
    merged["id"] = primary["id"]
    merged["source_ids"] = sorted(set(a.get("source_ids") or []) | set(b.get("source_ids") or []))
    also = {u for u in (a.get("canonical_url"), b.get("canonical_url")) if u and u != merged.get("canonical_url")}
    if also:
        merged["also_listed_at"] = sorted(set(merged.get("also_listed_at") or []) | also)
    return merged


TRANSLATED = (("medie och kommunikationsvetenskap", "media communication studies"), ("media communication studies", "media communication studies"),
              ("medie og kommunikasjonsvitenskap", "media communication studies"), ("barn digitala medier", "children digital media"), ("barn och digitala medier", "children digital media"),
              ("statsvetenskap", "political science"), ("journalistik", "journalism"), ("sociologi", "sociology"))
ROLE = re.compile(r"\b(?:doktorandtj[äa]nst|doktorand(?:er)?|stipendiat(?:er)?|promovend(?:us)?|doctoral (?:student|researcher|candidate)s?|"
                  r"phd (?:position|student|candidate|researcher|fellowship)s?|minst en|one|two|a)\b|\bi\b|\bin\b", re.I)


def _title(rec: dict) -> str:
    """Comparable title: role words out and the common Nordic subject names in English, so a Swedish advert matches its translation."""
    text = f" {norm_title(rec.get('title') or '')} "
    for local, english in TRANSLATED:
        text = text.replace(local, english)
    return " ".join(ROLE.sub(" ", text).split()) or norm_title(rec.get("title") or "")


def _same_deadline(a: dict, b: dict) -> bool:
    da = ((a.get("dates") or {}).get("close_utc") or "")[:10]
    db = ((b.get("dates") or {}).get("close_utc") or "")[:10]
    return not da or not db or da == db


def _inst_key(rec: dict) -> str:
    name = re.sub(r"^(lund|göteborg|stockholm|uppsala|umeå|linköping|malmö|örebro|karlstad)s? universitet\b", r"\1 university", (rec.get("institution") or "").lower())
    words = norm_title(name).split()
    return " ".join(words[:3])


def _urls(rec: dict) -> set[str]:
    app = rec.get("application") or {}
    urls = {app.get("vacancy_url"), app.get("apply_url"), app.get("discovered_url"), rec.get("canonical_url")}
    urls |= set(rec.get("match_urls") or [])
    if rec.get("curated"):
        urls |= set((rec.get("verification") or {}).get("sources") or [])
    return {canonical_url(u) for u in urls if u}


def dedupe(items: list[dict], threshold: float = 0.88) -> list[dict]:
    # Automated copies of hand-checked records merge into the checked record, matched by link.
    curated_index: dict[str, str] = {}
    for rec in items:
        if rec.get("curated"):
            for url in _urls(rec):
                curated_index.setdefault(url, rec["id"])
    remapped = []
    for rec in items:
        if not rec.get("curated"):
            target = next((curated_index[u] for u in _urls(rec) if u in curated_index), None)
            if target:
                rec = {**rec, "id": target}
        remapped.append(rec)
    items = remapped
    by_id: dict[str, dict] = {}
    for rec in items:
        key = rec["id"]
        by_id[key] = merge_pair(by_id[key], rec) if key in by_id else rec
    records = list(by_id.values())
    buckets: dict[tuple, list[dict]] = {}
    for rec in records:
        buckets.setdefault((rec.get("country"), _inst_key(rec)), []).append(rec)
    result: list[dict] = []
    for group in buckets.values():
        kept: list[dict] = []
        for rec in sorted(group, key=_rank, reverse=True):
            title = norm_title(rec.get("title") or "")
            for i, other in enumerate(kept):
                ratio = max(SequenceMatcher(None, title, norm_title(other.get("title") or "")).ratio(),
                            0.9 if len(_title(rec)) >= 12 and _title(rec) == _title(other) else 0)
                if ratio >= threshold and _same_deadline(rec, other):
                    kept[i] = merge_pair(other, rec)
                    break
            else:
                kept.append(rec)
        result.extend(kept)
    # Second pass across institutions: the same advert from two portals can carry different or missing institution
    # names. Merge when the titles are near-identical (long enough to be specific), countries do not conflict,
    # and deadlines agree.
    merged: list[dict] = []
    for rec in sorted(result, key=_rank, reverse=True):
        title = norm_title(rec.get("title") or "")
        for i, other in enumerate(merged):
            other_title = norm_title(other.get("title") or "")
            if len(_title(rec)) >= 18 and _title(rec) == _title(other) and _same_deadline(rec, other) \
                    and (not rec.get("country") or not other.get("country") or rec.get("country") == other.get("country")) \
                    and (_inst_key(rec) == _inst_key(other) or "NordMedia" in f"{rec.get('institution')} {other.get('institution')}"):
                merged[i] = merge_pair(other, rec)
                break
            if min(len(title), len(other_title)) < 24:
                continue
            countries_ok = not rec.get("country") or not other.get("country") or rec.get("country") == other.get("country")
            if countries_ok and _same_deadline(rec, other) and (
                    title == other_title or SequenceMatcher(None, title, other_title).ratio() >= 0.95
                    or (len(title) >= 30 and (other_title.startswith(title) or title.startswith(other_title)))):
                merged[i] = merge_pair(other, rec)
                break
        else:
            merged.append(rec)
    return merged
