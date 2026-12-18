#!/usr/bin/env python3
"""Convert GlobalOpp Radar's academic source definitions into PhD Radar registry entries.

GlobalOpp Radar (the job radar in wannabecoder45/globalopp-radar) already runs these
feeds and pages in GitHub Actions. Its stats.json records whether each one worked in the
latest run. This script keeps only the academic and PhD-related definitions, carries over
the last known status, and writes a YAML file that PhD Radar's registry loader reads.

Usage:
    python scripts/import_globalopp_sources.py SOURCES_JSON STATS_JSON > config/sources/verified_from_globalopp.yml
"""
from __future__ import annotations

import json
import re
import sys

import yaml

ACADEMIC = re.compile(
    r"universit|ph\.?d|doctor|varbi|rss\.aspx|ecrea|euraxess|studentship|research jobs|academic|"
    r"college|institut|helsinki|epfl|kth|ntnu|aalto|tampere|aarhus|nordmedia|jobbnorge|\bdtp\b|esrc|ahrc|"
    r"landscape|\blse\b|eth z|uzh|univie|scholarship|school of economics",
    re.I,
)
JOB_SEARCH = re.compile(
    r"jobs\.ac\.uk jobs:|unijobs: (research assistant|data analyst|research associate)|student opportunities|"
    r"careers$|officer|data analyst|research assistant|research associate|newsroom|washington post|nhs|jobshop|"
    r"institute for government|journalis[mt] fellowships|public staff vacancies",
    re.I,
)
PORTAL_HOSTS = (
    "jobs.ac.uk", "euraxess", "academictransfer", "ecrea", "nordmedianetwork", "timeshighereducation",
    "findaphd", "academicpositions", "daad", "jobbnorge", "scholarshipdb", "nature.com",
)
INSTITUTION_WORDS = re.compile(r"universit|college|school|epfl|eth z|kth|ntnu|aalto|institute|hochschule", re.I)


def slug(text: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:58].rstrip("-")


def schedule_for(hours) -> str:
    try:
        hours = float(hours)
    except (TypeError, ValueError):
        return "six_hourly"
    if hours <= 6:
        return "six_hourly"
    if hours <= 24:
        return "daily"
    return "weekly"


def category_for(entry: dict) -> str:
    blob = " ".join(str(entry.get(k, "")) for k in ("name", "url", "org")).lower()
    if any(host in blob for host in PORTAL_HOSTS):
        return "portal"
    if INSTITUTION_WORDS.search(blob):
        return "university"
    return "institute"


def convert(sources: dict, stats: dict) -> list[dict]:
    health = {s.get("name"): s for s in stats.get("sources", [])}
    out: list[dict] = []
    seen: set[str] = set()

    def add(entry: dict, adapter: str, **extra) -> None:
        name = entry.get("name") or entry.get("org") or "Unnamed source"
        sid = "gor-" + slug(name)
        if sid in seen:
            return
        seen.add(sid)
        h = health.get(name, {})
        error = (h.get("error") or "").strip()
        refused = "403" in error or entry.get("enabled") is False
        record = {
            "id": sid,
            "name": name,
            "category": category_for(entry),
            "country": (entry.get("country") or None) or None,
            "adapter": adapter,
            "schedule": schedule_for(entry.get("every_hours")),
            "enabled": not refused,
            "status_hint": "blocked_known" if refused else ("verified_globalopp" if h.get("ok") else "untested"),
            "provenance": "GlobalOpp Radar sources.json; status from its run of "
            + str(stats.get("generated_at", "unknown"))[:10],
        }
        if entry.get("org"):
            record["institution"] = entry["org"]
        if refused:
            record["notes"] = (
                "The site refused automated requests in GlobalOpp Radar's run ("
                + (error or entry.get("off_reason", "disabled"))[:120]
                + "). PhD Radar does not try to get around this. Check the site by hand."
            )
        record.update({k: v for k, v in extra.items() if v not in (None, "", [], {})})
        out.append(record)

    for entry in sources.get("feeds", []):
        if not entry.get("url"):
            continue
        blob = " ".join(str(entry.get(k, "")) for k in ("name", "url", "org", "category"))
        if entry.get("category") == "phd" or (ACADEMIC.search(blob) and not JOB_SEARCH.search(entry.get("name", ""))):
            add(entry, "rss", url=entry["url"])

    for entry in sources.get("pages", []):
        blob = " ".join(str(entry.get(k, "")) for k in ("name", "url", "org", "category"))
        is_phd = entry.get("category") == "phd" or re.search(r"phd|doctor|studentship|dtp|esrc|ahrc|landscape", entry.get("name", ""), re.I)
        if entry.get("parser") == "wp_json":
            base = (entry.get("bases") or [""])[0].rstrip("/")
            add(
                entry, "json_api",
                url=f"{base}/wp-json/wp/v2/{entry.get('post_type', 'posts')}?per_page={entry.get('per_page', 40)}",
                fields={"title": "title.rendered", "url": "link", "summary": "content.rendered", "published": "date"},
                html_fields=["title", "summary"],
            )
            continue
        if entry.get("parser") == "academictransfer":
            add(entry, "html_links", url=entry["url"], queries=entry.get("queries"), query_param="q",
                link_pattern=r"academictransfer\.com/(en|nl)/jobs/\d+/", follow_details=True,
                max_follow=min(int(entry.get("detail_limit", 10)), 12))
            continue
        if not entry.get("url"):
            continue
        if is_phd or (ACADEMIC.search(blob) and not JOB_SEARCH.search(entry.get("name", ""))):
            add(
                entry, "html_links", url=entry["url"], link_pattern=entry.get("link_regex"),
                follow_details=bool(entry.get("details")), max_follow=min(int(entry.get("detail_limit", 8) or 8), 12),
            )

    for entry in sources.get("apis", []):
        if entry.get("type") == "jobbnorge":
            add(entry, "jobbnorge", url="https://publicapi.jobbnorge.no/v1/Jobs", queries=entry.get("queries"), country="NO")
    return out


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    sources = json.load(open(sys.argv[1], encoding="utf-8"))
    stats = json.load(open(sys.argv[2], encoding="utf-8"))
    entries = convert(sources, stats)
    header = (
        "# Generated by scripts/import_globalopp_sources.py from GlobalOpp Radar's source definitions.\n"
        "# status_hint records the last known result in GlobalOpp Radar's own GitHub Actions run.\n"
        "# PhD Radar re-tests every entry on its first run and reports the result on the Source Health page.\n"
    )
    sys.stdout.write(header + yaml.safe_dump(entries, sort_keys=False, allow_unicode=True, width=200))
    print(f"{len(entries)} entries written", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
