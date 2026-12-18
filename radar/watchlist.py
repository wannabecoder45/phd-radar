"""Import funded_phd_pipeline_watchlist.md (or any similar markdown watchlist).

The parser reads headings, markdown tables and bullet lists. It sorts content into sections:
research groups, grants, vacancy and reporting log, deadline reminders, academic relationships,
research proposals and historical monitoring records.

Privacy split:
- Public file (curated/watchlist_public.json): group names, institutions, links, funders and
  grant titles only. No notes, no people's contact history, no emails.
- Private file (private/watchlist_import.json, never committed): everything, including notes,
  contact history, reminders and proposals. Import it into the website from Settings.

Existing identifiers are preserved, and re-importing the same file updates records instead of
duplicating them. Historical vacancies are imported as 'historical' and never shown as open.
"""
from __future__ import annotations

import re
from datetime import datetime

from .util import clean_text, iso, sha1, slug

SECTIONS = [
    ("groups", r"research group|group register|\bgroups?\b|labs?\b"),
    ("grants", r"grant|funding award|awarded"),
    ("vacancies", r"vacanc|reporting log|vacancy log|positions? log"),
    ("reminders", r"deadline|reminder|calendar"),
    ("relationships", r"relationship|contact|academic|supervisor|outreach|correspondence"),
    ("proposals", r"proposal"),
    ("monitoring", r"monitor|histor|run log|scan log|archive"),
]
ID_KEYS = ("id", "ref", "reference", "code", "key", "no", "#", "number")
ID_PATTERN = re.compile(r"\b([A-Z]{1,5}-?\d{1,4}[A-Z]?)\b")
PUBLIC_GROUP_KEYS = {"name", "group", "lab", "institution", "university", "country", "url", "website", "link", "topics", "focus",
                     "research_focus", "pi", "lead", "leads", "people"}
PUBLIC_GRANT_KEYS = {"title", "project", "name", "acronym", "pi", "principal_investigator", "institution", "university", "country",
                     "funder", "scheme", "programme", "amount", "currency", "start", "end", "award_date", "awarded", "url", "link", "source"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def norm_key(key: str) -> str:
    key = clean_text(key).lower().strip(" *_`")
    key = re.sub(r"[^a-z0-9#]+", "_", key).strip("_")
    return key or "col"


def classify_heading(text: str) -> str:
    for key, pattern in SECTIONS:
        if re.search(pattern, text, re.I):
            return key
    return "other"


def _split_row(line: str) -> list[str]:
    inner = line.strip().strip("|")
    return [clean_text(cell) for cell in re.split(r"(?<!\\)\|", inner)]


def parse_markdown(text: str) -> list[dict]:
    """Return a list of sections: {key, heading, rows, items, notes}."""
    sections: list[dict] = []
    current = {"key": "other", "heading": "(top)", "rows": [], "items": [], "notes": []}
    sections.append(current)
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            current = {"key": classify_heading(heading.group(2)), "heading": clean_text(heading.group(2)), "rows": [], "items": [], "notes": []}
            sections.append(current)
            i += 1
            continue
        if stripped.startswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            if len(block) >= 2 and re.match(r"^\|?\s*:?-{2,}", block[1].strip().strip("|").strip()):
                header = [norm_key(h) for h in _split_row(block[0])]
                for raw in block[2:]:
                    cells = _split_row(raw)
                    if not any(cells):
                        continue
                    row = {header[j] if j < len(header) else f"col{j}": cells[j] for j in range(len(cells))}
                    current["rows"].append(row)
            continue
        bullet = re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if bullet:
            indent = len(bullet.group(1).replace("\t", "    "))
            content = bullet.group(2).strip()
            kv = re.match(r"^\**([^:*]{1,40})\**\s*:\s*(.+)$", content)
            if indent >= 2 and current["items"]:
                parent = current["items"][-1]
                if kv:
                    parent[norm_key(kv.group(1))] = clean_text(kv.group(2))
                else:
                    parent.setdefault("details", []).append(clean_text(content))
            else:
                item = {"text": clean_text(content)}
                if kv:
                    item[norm_key(kv.group(1))] = clean_text(kv.group(2))
                current["items"].append(item)
            i += 1
            continue
        if stripped:
            current["notes"].append(clean_text(stripped))
        i += 1
    return [s for s in sections if s["rows"] or s["items"] or s["notes"]]


def legacy_id(section: str, rec: dict) -> str:
    for key in ID_KEYS:
        if rec.get(key):
            return clean_text(rec[key])
    first = next(iter(rec.values()), "") if rec else ""
    m = ID_PATTERN.search(str(first)) or ID_PATTERN.search(str(rec.get("text", "")))
    if m:
        return m.group(1)
    name = rec.get("name") or rec.get("group") or rec.get("title") or rec.get("project") or rec.get("text") or ""
    inst = rec.get("institution") or rec.get("university") or ""
    return f"{section[:3]}-{sha1(name.lower() + '|' + inst.lower(), 8)}"


def _list(value) -> list[str]:
    if not value:
        return []
    return [v.strip() for v in re.split(r"[;,/]| and ", str(value)) if v.strip()]


def _url(rec: dict) -> str | None:
    for key in ("url", "website", "link", "source", "official_link"):
        value = rec.get(key)
        if value:
            m = re.search(r"https?://[^\s)>\]]+", str(value))
            if m:
                return m.group(0).replace("http://", "https://", 1)
    m = re.search(r"https?://[^\s)>\]]+", " ".join(str(v) for v in rec.values()))
    return m.group(0).replace("http://", "https://", 1) if m else None


def _amount(value) -> float | None:
    if not value:
        return None
    text = str(value).replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(m|million|k|thousand)?", text, re.I)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    return num * 1_000_000 if unit in ("m", "million") else num * 1000 if unit in ("k", "thousand") else num


def _date(value) -> str | None:
    from .extract import find_dates

    if not value:
        return None
    found = find_dates(str(value))
    return found[0][0].isoformat() if found else None


def import_watchlist(text: str, now: datetime, existing_private: dict | None = None,
                     existing_public: dict | None = None) -> tuple[dict, dict, dict]:
    sections = parse_markdown(text)
    private = dict(existing_private or {})
    private.setdefault("schema", "phd-radar-private-import/1")
    public = dict(existing_public or {})
    report = {"sections": [], "preserved_ids": 0, "new": 0, "updated": 0}
    store_keys = {"groups": "groups", "grants": "grants", "vacancies": "vacancy_log", "reminders": "reminders",
                  "relationships": "relationships", "proposals": "proposals", "monitoring": "monitoring", "other": "other"}

    def upsert(bucket: list, rec: dict) -> None:
        for idx, old in enumerate(bucket):
            if old.get("legacy_id") == rec["legacy_id"]:
                bucket[idx] = {**old, **rec, "imported_at": old.get("imported_at"), "updated_at": iso(now)}
                report["updated"] += 1
                return
        bucket.append({**rec, "imported_at": iso(now)})
        report["new"] += 1

    for sec in sections:
        records = sec["rows"] + sec["items"]
        report["sections"].append({"heading": sec["heading"], "kind": sec["key"], "records": len(records), "notes": len(sec["notes"])})
        bucket = private.setdefault(store_keys[sec["key"]], [])
        if sec["notes"]:
            private.setdefault("section_notes", {})[sec["heading"]] = sec["notes"]
        for rec in records:
            lid = legacy_id(sec["key"], rec)
            if not lid.startswith(sec["key"][:3] + "-"):
                report["preserved_ids"] += 1
            upsert(bucket, {"legacy_id": lid, "section": sec["heading"], **rec})

    groups_pub, grants_pub, opps_pub = [], [], []
    for rec in private.get("groups", []):
        name = rec.get("name") or rec.get("group") or rec.get("lab") or rec.get("text")
        if not name:
            continue
        groups_pub.append({
            "id": "wl-" + slug(rec["legacy_id"], 40), "legacy_id": rec["legacy_id"], "name": clean_text(name, 160),
            "institution": rec.get("institution") or rec.get("university"), "country": (rec.get("country") or "")[:2].upper() or None,
            "url": _url(rec), "topics": _list(rec.get("topics") or rec.get("focus") or rec.get("research_focus")),
            "people": _list(rec.get("pi") or rec.get("lead") or rec.get("leads") or rec.get("people")),
            "verification": "imported", "recruitment_evidence": None,
        })
    for rec in private.get("grants", []):
        title = rec.get("title") or rec.get("project") or rec.get("name") or rec.get("text")
        if not title:
            continue
        grants_pub.append({
            "id": "wl-" + slug(rec["legacy_id"], 40), "legacy_id": rec["legacy_id"], "title": clean_text(title, 300),
            "acronym": rec.get("acronym"), "pi": rec.get("pi") or rec.get("principal_investigator"),
            "institution": rec.get("institution") or rec.get("university"), "country": (rec.get("country") or "")[:2].upper() or None,
            "funder": rec.get("funder") or rec.get("scheme") or rec.get("programme"), "scheme": rec.get("scheme"),
            "amount": _amount(rec.get("amount")), "currency": rec.get("currency") or None,
            "award_date": _date(rec.get("award_date") or rec.get("awarded")), "start": _date(rec.get("start")),
            "source_url": _url(rec), "recruitment": {"status": "predicted", "evidence": None}, "verification": "imported",
        })
    for rec in private.get("vacancy_log", []):
        title = rec.get("title") or rec.get("position") or rec.get("vacancy") or rec.get("name") or rec.get("text")
        if not title:
            continue
        deadline = _date(rec.get("deadline") or rec.get("closing_date") or rec.get("closes"))
        opps_pub.append({
            "id": "wl-" + slug(rec["legacy_id"], 40), "legacy_id": rec["legacy_id"], "title": clean_text(EMAIL.sub("", title), 300),
            "institution": rec.get("institution") or rec.get("university"), "country": (rec.get("country") or "")[:2].upper() or None,
            "status": "historical", "type": "studentship",
            "dates": {"academic_deadline": deadline} if deadline else {},
            "funding": {"class": "unconfirmed"}, "requirements": {},
            "application": {"vacancy_url": _url(rec)},
            "verification": {"method": "imported", "notes": "From your watchlist. Historical: revalidate on the official page before treating it as open."},
        })
    public["groups"], public["grants"], public["opportunities"] = groups_pub, grants_pub, opps_pub
    public["imported_at"] = iso(now)
    private["imported_at"] = iso(now)
    report["public_counts"] = {"groups": len(groups_pub), "grants": len(grants_pub), "historical_vacancies": len(opps_pub)}
    return private, public, report
