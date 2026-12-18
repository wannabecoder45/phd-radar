"""Autonomous source discovery and grant recruitment evidence.

Source discovery: institutions that appear in relevant records (vacancies found through portals, grant hosts,
supervisors and research groups) but have no monitor of their own are added as new `auto_discover` sources.
Each run adds a few at a time (politeness and runtime), never removes any, and switches off one that keeps
failing. The list lives in site/data/discovered_sources.json, so it is public and contains no personal data.

Recruitment evidence: a grant only counts as recruiting when an advert names it (its acronym) or its principal
investigator at the same institution. Until then its hiring window stays a labelled prediction.
"""
from __future__ import annotations

import re
from datetime import datetime

from .util import clean_text, iso, slug

UNIVERSITY_WORDS = re.compile(r"universit|college|école|ecole|hochschule|school of|polytechnic|politecnico|institute of technology", re.I)
NOT_AN_INSTITUTION = re.compile(r"^(?:various|multiple|several|tbc|n/?a|unknown|see advert|consortium|doctoral (?:training|landscape)|"
                                r"dtp|dla|cdt|graduate school\b)", re.I)
DEPARTMENT_ONLY = re.compile(r"^(?:school|department|faculty|centre|center|division|unit|lab|laboratory) (?:of|for)\b", re.I)
MAX_FAILURES = 6


def _norm(name: str) -> str:
    name = clean_text(name or "", 200).lower()
    name = re.sub(r"\(.*?\)", "", name)
    name = re.sub(r"^the\s+", "", name)
    name = re.sub(r"[^a-z0-9à-ÿ]+", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def _known_names(registry: list[dict]) -> set[str]:
    known: set[str] = set()
    for src in registry:
        for value in [src.get("institution"), src.get("name")] + list(src.get("aliases") or []):
            if value:
                known.add(_norm(value))
    return known


def _is_known(name: str, known: set[str]) -> bool:
    n = _norm(name)
    if not n or n in known:
        return True
    return any(len(k) >= 8 and (k in n or n in k) for k in known)


def candidates(opps: list[dict], grants: list[dict], supervisors: list[dict], groups: list[dict],
               registry: list[dict], countries: dict) -> list[dict]:
    """Institutions seen in relevant records that no source monitors yet, best evidence first."""
    known = _known_names(registry)
    found: dict[str, dict] = {}

    def consider(name, country, reason, ref, weight):
        name = clean_text(name or "", 160)
        inner = re.search(r"\(([^)]*(?:universit|college)[^)]*)\)", name, re.I)
        if inner:  # "LASE (University of Kent)" -> the university
            name = inner.group(1).strip()
        if DEPARTMENT_ONLY.search(name) and not UNIVERSITY_WORDS.search(name.split(" of ", 1)[-1] if " of " in name else ""):
            return
        if not name or len(name) < 6 or NOT_AN_INSTITUTION.search(name) or "," in name[:40] and " and " in name:
            return
        if country and country not in countries and country != "EU":
            return
        if _is_known(name, known):
            return
        key = _norm(name)
        entry = found.setdefault(key, {"name": name, "country": country, "reasons": [], "refs": [], "weight": 0})
        entry["weight"] += weight
        if reason not in entry["reasons"]:
            entry["reasons"].append(reason)
        if ref and ref not in entry["refs"]:
            entry["refs"].append(ref)
        if not entry["country"] and country:
            entry["country"] = country

    for o in opps:
        if not o.get("curated") and (o.get("relevance") or {}).get("score", 0) >= 5:
            consider(o.get("institution"), o.get("country"), "a relevant PhD advert found through a portal", o.get("id"), 3)
    for g in grants:
        if (g.get("relevance") or 0) >= 8:
            consider(g.get("institution"), g.get("country"), "hosts a relevant new grant", g.get("id"), 4)
    for s in supervisors:
        if ((s.get("compatibility") or {}).get("score") or 0) >= 50:
            consider(s.get("institution"), s.get("country"), "a potential supervisor works there", s.get("id"), 2)
    for gr in groups:
        consider(gr.get("institution"), gr.get("country"), "a tracked research group is based there", gr.get("id"), 2)
    return sorted(found.values(), key=lambda e: (-e["weight"], e["name"]))


def update_discovered(existing: list[dict], cands: list[dict], health_rows: dict, now: datetime, limit: int) -> tuple[list[dict], list[dict]]:
    """Add up to `limit` new sources; switch off ones that keep failing. Returns (all entries, newly added)."""
    out = [dict(e) for e in existing]
    ids = {e["id"] for e in out}
    for e in out:
        row = health_rows.get(e["id"]) or {}
        if e.get("enabled", True) and int(row.get("consecutive_failures") or 0) >= MAX_FAILURES:
            e["enabled"] = False
            e["status_hint"] = "auto_disabled"
            e["notes"] = (e.get("notes") or "") + f" Switched off after {MAX_FAILURES} failed runs in a row."
    added = []
    for c in cands:
        if len(added) >= limit:
            break
        sid = "disc-" + slug(c["name"], 56)
        if sid in ids:
            continue
        entry = {
            "id": sid, "name": c["name"], "institution": c["name"], "country": c.get("country"),
            "category": "university" if UNIVERSITY_WORDS.search(c["name"]) else "institute",
            "adapter": "auto_discover", "schedule": "daily", "enabled": True, "status_hint": "auto_added",
            "notes": "Added automatically because " + "; ".join(c["reasons"][:3]) + ".",
            "origin_records": c["refs"][:5], "added_at": iso(now),
        }
        out.append(entry)
        ids.add(sid)
        added.append(entry)
    return out, added


def link_recruitment(grants: list[dict], opps: list[dict], now: datetime) -> list[dict]:
    """Mark a grant as recruiting only when a live advert names it or its PI at the same institution."""
    live = [o for o in opps if o.get("status") in ("open", "upcoming", "rolling")]
    out = []
    for g in grants:
        rec = dict(g)
        acronym = (g.get("acronym") or "").strip()
        pi_last = (g.get("pi") or "").split()[-1] if g.get("pi") else ""
        inst = _norm(g.get("institution") or "")
        hit = None
        for o in live:
            text = " ".join(str(x or "") for x in (o.get("title"), o.get("description"), o.get("research_group"),
                                                   " ".join(s.get("name", "") for s in o.get("supervisors") or [])))
            same_inst = inst and (inst in _norm(o.get("institution") or "") or _norm(o.get("institution") or "") in inst)
            if acronym and len(acronym) >= 4 and re.search(r"\b" + re.escape(acronym) + r"\b", text):
                hit = (o, f"The advert names the project {acronym}.")
                break
            if pi_last and len(pi_last) >= 3 and same_inst and re.search(r"\b" + re.escape(pi_last) + r"\b", text):
                hit = (o, f"The advert is at the same institution and names {g.get('pi')}.")
                break
        if hit:
            o, why = hit
            rec["recruitment"] = {**(g.get("recruitment") or {}), "status": "confirmed", "next_check": None,
                                  "evidence": {"opportunity_id": o["id"], "title": o.get("title"),
                                               "url": (o.get("application") or {}).get("vacancy_url"), "found_at": iso(now), "why": why}}
        out.append(rec)
    return out
