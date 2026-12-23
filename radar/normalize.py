"""Turn adapter output and curated records into the public opportunity format.

Public records describe the opportunity only. Nothing about the applicant is stored here;
personal eligibility is worked out in the browser against the private profile.
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from .extract import (PHD_ROLE, stale_title, COUNTRY_TZ, classify_funding, detect_country, extract_deadlines, extract_requirements,
                      extract_start, institution_country, is_phd, relevance, to_utc)
from .util import canonical_url, clean_text, host_of, iso, parse_iso, sha1

AGGREGATOR_HOSTS = (
    "jobs.ac.uk", "euraxess.ec.europa.eu", "academictransfer.com", "findaphd.com", "academicpositions.com",
    "timeshighereducation.com", "scholarshipdb.net", "nature.com", "jooble", "indeed.", "linkedin.com",
    "icanstudent.com", "opportunitydesk", "scholars4dev", "jobindex.dk", "jobbank.dk", "jobrxiv.org",
    "postgraduatestudentships.co.uk", "phdportal.com", "mastersportal.com",
)
ASSOCIATION_HOSTS = ("ecrea.eu", "nordmedianetwork.org", "wildapricot.org", "jobbnorge.no")
# Open calls where applicants propose their own project in a relevant discipline (DTPs, DLAs, faculty scholarships).
OPEN_COMPETITION = re.compile(
    r"(\besrc\b|\bahrc\b|\bdtp\b|doctoral training|doctoral landscape|landscape award|\bdla\b|graduate school for the social sciences|"
    r"studentships? in (?:the )?(?:arts|humanities|social sciences?)|social sciences?|\bpolitics\b|political (?:science|sciences|and social)|"
    r"international relations|sociology|media studies|communication studies|journalism|humanities)", re.I)
# Bump when the relevance or filtering rules change: the next run then re-reads every advert in full,
# so records kept under older rules are checked again.
RULES_VERSION = "2026-12-23.3"
FUNDED_WORDS = re.compile(r"(fully[- ]funded|studentships?|scholarships?|stipend|funded|bursar)", re.I)
# Titles naming a field outside the brief, even inside an AHRC or ESRC scheme.
OFF_TOPIC_TITLE = re.compile(r"\b(?:epsrc|bbsrc|nerc|mrc|stfc|engineering|physical sciences|architect\w*|education|nursing|health|medic\w*|"
                             r"biolog\w*|chemi\w*|physic\w*|genetic\w*|materials?|climate|environment\w*|archaeolog\w*|music|theatre|"
                             r"classics|law\b|economics|psycholog\w*|geograph\w*|operations management|marketing|quantitative finance|autis\w*|"
                             r"detonation|circuits?|decarboni\w*|astronom\w*|seismolog\w*|crypto\w*|robotics|mechanic\w*|photonic\w*|energy|cardiac|surgery|surgical|ing[ée]nieur\w*|sustainab\w*)", re.I)


def off_topic(title: str, rel: dict) -> bool:
    """A title naming another field ("Genetic Circuits", "Operations Management") is out, unless it also names one of ours."""
    return bool(OFF_TOPIC_TITLE.search(title)) and not any(h.get("where") == "title" and h.get("label") != OPEN_LABEL for h in rel.get("hits") or [])


MAX_AGE_DAYS = 120
EVENT_TITLE = re.compile(r"\b(?:webinar|workshop|conference|summer (?:school|doctoral programme)|winter school|survey|questionnaire|mentoring|call for papers|handbook|symposium|seminar)\b", re.I)


def out_of_date(published, close_utc, now: datetime) -> bool:
    """A notice published months ago counts as open only if it states a deadline that is still to come. Mailing-list
    feeds such as ECREA's go back years, and most old notices give no date a reader could check."""
    when = parse_iso(published) if published else None
    if when is None and published:
        try:
            when = parsedate_to_datetime(str(published))
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return False
    close = parse_iso(close_utc) if close_utc else None
    return bool(when and (now - when).days > MAX_AGE_DAYS and not (close and close >= now))


def names_a_position(title: str, rel: dict) -> bool:
    """For university sites read through their general vacancy pages, where menus and advice pages look like adverts:
    the title itself must name a doctoral post or award and one of the subjects (or an open round in them)."""
    if SITE_PAGE.search(title) or not PHD_ROLE.search(title):
        return False
    return any(h.get("where") == "title" for h in rel.get("hits") or [])


SITE_PAGE = re.compile(r"^(?:our|unsere|current|prospective|how to|candidater|des emplois|bewerbung\w*)\b|prospective phd|current phd|phd home|"
                       r"training centres?\b(?!.*studentship)|master- und", re.I)


def still_fits(rec: dict, topics: dict, now: datetime) -> bool:
    """Today's title and topic rules applied to a record kept from an earlier run. Hand-checked records always stay."""
    if rec.get("curated"):
        return True
    title, rel = rec.get("title") or "", rec.get("relevance") or {}
    if re.match(r"[A-Z][A-Z ,'&-]{7,}: ", title):         # an older copy with the university still in the title; it is read again without it
        return False
    ids = rec.get("source_ids") or []
    if ids and all(str(i).startswith(("wide-", "uni-", "disc-")) for i in ids) and not names_a_position(title, rel):
        return False
    if out_of_date(rec.get("published"), (rec.get("dates") or {}).get("close_utc"), now):
        return False
    # the whole of ECREA's old notices came in on 23 December 2026; only notices naming a doctoral post in the title count
    if "ecrea.eu/" in str(rec.get("canonical_url")) and not (PHD_ROLE.search(title) and rec.get("published")):
        return False
    if EVENT_TITLE.search(title) or not is_phd(title, rec.get("description") or "") or stale_title(title, now.year, now.month) or off_topic(title, rel):
        return False
    weak = set(topics.get("weak_groups") or [])
    hits = rel.get("hits") or []
    return not hits or any(h.get("where") == "title" or h.get("tier") == "tier1" or h.get("label") not in weak for h in hits)


OPEN_LABEL = "open competition in a relevant discipline"


def tidy_title(title: str) -> str:
    """Cleans titles harvested from listing pages: repeated words and a description run into the title."""
    t = re.sub(r"^(ph\.?d)\s+\1\b", r"\1", title or "", flags=re.I)
    cut = re.search(r"\s(?:We (?:invite|are|offer|seek|look)|You will|The (?:position|project|successful)|Are you|Do you)\b", t)
    if cut and cut.start() >= 20:
        t = t[:cut.start()]
    return t.strip(" .,:;-–")

MATERIAL = (
    ("dates", "academic_deadline", "utc"), ("dates", "funding_deadline", "utc"), ("dates", "internal_deadline", "utc"),
    ("dates", "start"), ("funding", "class"), ("funding", "annual_amount"), ("funding", "monthly_amount"),
    ("funding", "international_eligible"), ("funding", "international_fees_covered"),
    ("requirements", "min_ug", "level"), ("requirements", "min_ug", "compulsory"), ("requirements", "masters_required"),
    ("requirements", "masters_grade", "level"), ("requirements", "other_languages"), ("requirements", "degree_required_by"),
    ("status",),
)


def dig(obj, *path):
    cur = obj
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def link_quality(url: str | None) -> str:
    host = host_of(url)
    if not host:
        return "missing"
    if any(a in host for a in AGGREGATOR_HOSTS):
        return "aggregator"
    if any(a in host for a in ASSOCIATION_HOSTS):
        return "association"
    return "official"


def deadline_obj(raw, tz: str) -> dict | None:
    """Accept {'local','tz','time_stated'}, 'YYYY-MM-DD' or an ISO datetime and return a full deadline object."""
    if not raw:
        return None
    if isinstance(raw, dict):
        local = raw.get("local")
        zone = raw.get("tz") or tz
        if not local:
            return None
        if len(local) == 10:
            local += "T23:59"
            stated = False
        else:
            stated = bool(raw.get("time_stated", True))
        out = {"local": local[:16], "tz": zone, "time_stated": stated}
        if raw.get("label"):
            out["label"] = raw["label"]
        if raw.get("evidence"):
            out["evidence"] = raw["evidence"]
    else:
        text = str(raw).strip()
        if not text:
            return None
        if len(text) == 10:
            out = {"local": text + "T23:59", "tz": tz, "time_stated": False}
        else:
            dt = parse_iso(text)
            if dt is None:
                return None
            out = {"local": dt.strftime("%Y-%m-%dT%H:%M"), "tz": "UTC", "time_stated": True}
    try:
        out["utc"] = to_utc(out["local"], out["tz"])
    except (ValueError, KeyError):
        return None
    return out


def finish_dates(dates: dict, country: str | None) -> dict:
    tz = COUNTRY_TZ.get(country or "", "Europe/London")
    out = dict(dates or {})
    for key in ("academic_deadline", "funding_deadline", "internal_deadline", "supervisor_contact_by"):
        if key in out:
            out[key] = deadline_obj(out.get(key), tz)
    utcs = [out[k]["utc"] for k in ("academic_deadline", "funding_deadline", "internal_deadline") if out.get(k)]
    compulsory = [out[k]["utc"] for k in ("academic_deadline", "funding_deadline") if out.get(k)]
    out["earliest_utc"] = min(utcs) if utcs else None
    out["close_utc"] = max(compulsory) if compulsory else (max(utcs) if utcs else None)
    return out


def status_for(dates: dict, now: datetime, current: str | None = None) -> str:
    if current in ("closed", "possibly_closed", "historical"):
        return current
    close = parse_iso(dates.get("close_utc"))
    opens = dates.get("opens")
    if close and close < now:
        return "expired"
    if opens and str(opens) > now.date().isoformat():
        return "upcoming"
    return current if current in ("open", "rolling", "upcoming") else "open"


def content_hash(rec: dict) -> str:
    material = {"/".join(p): dig(rec, *p) for p in MATERIAL}
    return sha1(json.dumps(material, sort_keys=True, default=str), 16)


def priority_for(country: str | None, countries: dict) -> int:
    if country in countries:
        return int(countries[country].get("priority", 3))
    return 2 if country else 3


def from_curated(rec: dict, now: datetime, countries: dict, topics: dict | None = None) -> dict:
    out = copy.deepcopy(rec)
    if topics and not out.get("relevance"):
        text = " ".join(str(x or "") for x in (out.get("description"), out.get("department"), out.get("research_group"),
                                               " ".join(out.get("topics") or [])))
        rel = relevance(out.get("title") or "", text, topics)
        if rel["score"] < 5 and OPEN_COMPETITION.search(f"{out.get('title')} {out.get('department') or ''}"):
            rel["hits"].append({"tier": "tier2", "label": "open competition in a relevant discipline", "where": "title", "points": 5})
            rel["score"] = max(rel["score"], 5.0)
        out["relevance"] = {"score": rel["score"], "hits": rel["hits"]}
    out["id"] = rec["id"]
    country = out.get("country")
    out["country_name"] = countries.get(country, {}).get("name", country)
    out["region_priority"] = priority_for(country, countries)
    out["dates"] = finish_dates(out.get("dates") or {}, country)
    out["status"] = status_for(out["dates"], now, out.get("status"))
    app = out.setdefault("application", {})
    url = app.get("vacancy_url") or app.get("apply_url")
    out["canonical_url"] = canonical_url(url)
    out["link_quality"] = link_quality(url)
    ver = out.setdefault("verification", {})
    ver.setdefault("method", "manual-web")
    out["last_verified"] = ver.get("verified_at")
    out["source_ids"] = sorted(set(out.get("source_ids") or []) | {"curated-research"})
    funding = out.setdefault("funding", {})
    if funding.get("annual_amount") and not funding.get("monthly_amount"):
        funding["monthly_amount"] = round(funding["annual_amount"] / 12)
    if funding.get("monthly_amount") and not funding.get("annual_amount"):
        funding["annual_amount"] = round(funding["monthly_amount"] * 12)
    out.setdefault("requirements", {})
    out.setdefault("type", "salaried" if funding.get("class") == "salaried" else "studentship")
    out["curated"] = True
    out["content_hash"] = content_hash(out)
    return out


def from_raw(raw: dict, source: dict, now: datetime, topics: dict, countries: dict) -> dict | None:
    """Build a public record from an adapter item, or return None when it is not a relevant PhD."""
    title = tidy_title(clean_text(raw.get("title"), 300))
    text = clean_text(" ".join(str(raw.get(k) or "") for k in ("summary", "text", "salary", "extra")), 30000)
    url = raw.get("official_url") or raw.get("url")
    if not title or not url:
        return None
    if not source.get("trust_phd") and not is_phd(title, text):
        return None
    if stale_title(title, now.year, now.month) or EVENT_TITLE.search(title) or ("ecrea.eu/" in url and not PHD_ROLE.search(title)):
        return None
    rel = relevance(title, text, topics)
    if rel["score"] < float(topics.get("min_relevance", 5)) and OPEN_COMPETITION.search(title) and not rel["negative"] \
            and not OFF_TOPIC_TITLE.search(title) and FUNDED_WORDS.search(f"{title} {text[:1500]}"):
        rel["hits"].append({"tier": "tier2", "label": "open competition in a relevant discipline", "where": "title", "points": 5})
        rel["score"] = max(rel["score"], 5.0)
        raw = {**raw, "own_project": True}
    if rel["score"] < float(topics.get("min_relevance", 5)) and not source.get("keep_all"):
        return None
    if off_topic(title, rel) and not source.get("keep_all"):
        return None
    if source.get("adapter") == "auto_discover" and not names_a_position(title, rel):
        return None
    institution = clean_text(raw.get("institution") or raw.get("org") or source.get("institution") or "", 200)
    country = institution_country(institution) or raw.get("country") \
        or (source.get("country") if source.get("country") not in (None, "EU") else None) or detect_country(text, url, institution)
    tz = COUNTRY_TZ.get(country or "", "Europe/London")
    deadlines = extract_deadlines(text, tz)
    if raw.get("deadline") and not deadlines.get("academic_deadline"):
        deadlines["academic_deadline"] = deadline_obj(str(raw["deadline"])[:10], tz)
    start = extract_start(text)
    funding = classify_funding(f"{title}. {text} {raw.get('salary') or ''}", country)
    if raw.get("intl") is True and funding.get("international_eligible") is None:
        funding["international_eligible"] = True
    if funding.get("annual_amount"):
        funding["monthly_amount"] = round(funding["annual_amount"] / 12)
    requirements = extract_requirements(text)
    dates = finish_dates({**deadlines, "start": start["date"], "start_asap": start["asap"],
                          "start_flexible": start["flexible"], "start_text": start["evidence"]}, country)
    official = raw.get("official_url") or (url if link_quality(url) == "official" else None)
    vacancy = official or url
    rec = {
        "id": "opp-" + sha1(canonical_url(vacancy), 12),
        "title": title,
        "institution": institution or None,
        "department": clean_text(raw.get("department"), 200) or None,
        "country": country,
        "country_name": countries.get(country or "", {}).get("name", country),
        "city": clean_text(raw.get("location") or raw.get("city"), 80) or None,
        "region_priority": priority_for(country, countries),
        "type": "salaried" if funding["class"] == "salaried" else "studentship",
        "topics": sorted({h["label"] for h in rel["hits"]}),
        "relevance": {"score": rel["score"], "hits": rel["hits"]},
        "description": clean_text(raw.get("summary") or raw.get("text"), 1400),
        "funding": funding,
        "requirements": requirements,
        "dates": dates,
        "application": {"vacancy_url": vacancy, "apply_url": raw.get("apply_url") or official,
                        "documents": [], "discovered_url": url if url != vacancy else None},
        "supervisors": raw.get("supervisors") or [],
        "verification": {"method": "automated", "verified_at": None, "sources": [url]},
        "discovered_via": raw.get("discovered_via") or source.get("name"),
        "source_ids": [source["id"]],
        "canonical_url": canonical_url(vacancy),
        "link_quality": link_quality(vacancy),
        "published": raw.get("published"),
        "own_project": bool(raw.get("own_project")),
    }
    if out_of_date(rec["published"], dates.get("close_utc"), now):
        return None
    rec["status"] = status_for(rec["dates"], now)
    rec["content_hash"] = content_hash(rec)
    return rec


def from_grant(raw: dict, source: dict, now: datetime) -> dict | None:
    title = clean_text(raw.get("title"), 400)
    if not title:
        return None
    key = raw.get("id") or f"{raw.get('funder')}|{raw.get('code') or title}|{raw.get('pi') or ''}"
    out = {k: v for k, v in raw.items() if v not in (None, "", [])}
    out["id"] = raw.get("id") or "grant-" + sha1(str(key), 12)
    out["title"] = title
    out["source_ids"] = sorted(set(raw.get("source_ids") or []) | {source["id"]})
    return out


def iso_now(now: datetime) -> str:
    return iso(now)


def apply_overrides(rec: dict, overrides: list[dict]) -> dict:
    """Apply hand corrections (status, notes) from curated/overrides.json."""
    links = " ".join(str(x or "") for x in (rec.get("canonical_url"), (rec.get("application") or {}).get("vacancy_url"),
                                             (rec.get("application") or {}).get("discovered_url"),
                                             " ".join((rec.get("verification") or {}).get("sources") or [])))
    for ov in overrides:
        hit = (ov.get("match") and ov["match"] in links) or \
              (ov.get("match_title") and ov["match_title"].lower() in (rec.get("title") or "").lower())
        if not hit:
            continue
        if ov.get("status"):
            rec["status"] = ov["status"]
        ver = rec.setdefault("verification", {})
        ver["notes"] = ov.get("note") or ver.get("notes")
        ver["override"] = True
        if ov.get("competition_id"):
            rec["competition_id"] = ov["competition_id"]
        rec["content_hash"] = content_hash(rec)
    return rec
