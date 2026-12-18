"""Source registry: loads config/sources/*.yml, applies defaults, validates and de-duplicates."""
from __future__ import annotations

from pathlib import Path

from .config import SOURCES_DIR, load_yaml
from .util import slug

ADAPTERS = {"rss", "html_links", "json_api", "jobbnorge", "gtr", "openaire", "openalex", "auto_discover",
            "globalopp", "curated", "ecb", "page_watch"}
CATEGORIES = {"portal", "funder", "dtp", "institute", "university", "grant_db", "supervisor_db", "api", "curated",
              "aggregator", "programme"}
SCHEDULES = {"six_hourly", "daily", "weekly"}
RECORD_TYPE_BY_ADAPTER = {"gtr": "grant", "openaire": "grant", "openalex": "supervisor", "ecb": "fx",
                          "page_watch": "watch", "curated": "mixed"}


class RegistryError(ValueError):
    pass


def _entries(doc) -> tuple[dict, list]:
    if isinstance(doc, list):
        return {}, doc
    if isinstance(doc, dict):
        return doc.get("defaults") or {}, doc.get("sources") or []
    return {}, []


def load_registry(directory: Path = SOURCES_DIR) -> list[dict]:
    registry: list[dict] = []
    seen: set[str] = set()
    covered_institutions: set[str] = set()
    files = sorted(directory.glob("*.yml"))
    # verified feeds load first so universities they already cover are not monitored twice
    files.sort(key=lambda p: (0 if p.stem.startswith("verified") else 1, p.name))
    for path in files:
        defaults, entries = _entries(load_yaml(path))
        for raw in entries:
            entry = {**defaults, **(raw or {})}
            if not entry.get("name"):
                raise RegistryError(f"{path.name}: entry without a name: {raw}")
            if not entry.get("id"):
                prefix = {"university": "uni", "institute": "inst"}.get(entry.get("category"), "src")
                entry["id"] = f"{prefix}-{slug(entry['name'], 56)}"
            entry.setdefault("category", "portal")
            entry.setdefault("schedule", "six_hourly")
            entry.setdefault("enabled", True)
            entry.setdefault("record_type", RECORD_TYPE_BY_ADAPTER.get(entry.get("adapter"), "opportunity"))
            entry.setdefault("institution", entry["name"] if entry.get("category") in ("university", "institute") else None)
            entry["registry_file"] = path.name
            problems = validate_entry(entry)
            if problems:
                raise RegistryError(f"{path.name}: {entry['id']}: " + "; ".join(problems))
            if entry["id"] in seen:
                raise RegistryError(f"{path.name}: duplicate id {entry['id']}")
            inst_key = (entry.get("institution") or "").lower().strip()
            if entry.get("adapter") == "auto_discover" and inst_key and inst_key in covered_institutions:
                entry["enabled"] = False
                entry["status_hint"] = "covered"
                entry["notes"] = "Already monitored through a verified feed for this institution."
            elif entry.get("status_hint") in ("verified_globalopp", "verified_web") and inst_key:
                covered_institutions.add(inst_key)
            seen.add(entry["id"])
            registry.append(entry)
    # Sources the pipeline added on its own (see radar/discover.py)
    if directory == SOURCES_DIR:
        from .config import DATA_DIR, load_json

        for raw in (load_json(DATA_DIR / "discovered_sources.json", {}) or {}).get("sources", []):
            entry = {**raw, "registry_file": "discovered_sources.json"}
            entry.setdefault("record_type", "opportunity")
            if entry.get("id") in seen or validate_entry(entry):
                continue
            inst_key = (entry.get("institution") or "").lower().strip()
            if inst_key in covered_institutions:
                continue
            seen.add(entry["id"])
            registry.append(entry)
    return registry


def validate_entry(entry: dict) -> list[str]:
    problems = []
    if entry.get("adapter") not in ADAPTERS:
        problems.append(f"unknown adapter {entry.get('adapter')!r}")
    if entry.get("category") not in CATEGORIES:
        problems.append(f"unknown category {entry.get('category')!r}")
    if entry.get("schedule") not in SCHEDULES:
        problems.append(f"unknown schedule {entry.get('schedule')!r}")
    needs_url = entry.get("adapter") not in ("curated", "auto_discover")
    if needs_url and not entry.get("url"):
        problems.append("missing url")
    url = entry.get("url")
    if url and not str(url).startswith("https://"):
        problems.append("url must use https")
    return problems


def summary(registry: list[dict]) -> dict:
    out: dict = {"total": len(registry), "enabled": 0, "by_category": {}, "by_adapter": {}, "by_status_hint": {}, "by_country": {}}
    for e in registry:
        out["enabled"] += 1 if e.get("enabled") else 0
        for key, field in (("by_category", "category"), ("by_adapter", "adapter"), ("by_status_hint", "status_hint"),
                           ("by_country", "country")):
            value = str(e.get(field) or "none")
            out[key][value] = out[key].get(value, 0) + 1
    return out
