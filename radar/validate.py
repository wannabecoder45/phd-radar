"""Validate public datasets and guard against personal data reaching the public site."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .config import CURATED_DIR, DATA_DIR, ROOT, load_json

FUNDING_CLASSES = {"salaried", "fully_funded_international", "competitive_full_scholarship", "guaranteed_package",
                   "partial", "unconfirmed", "self_funded"}
STATUSES = {"open", "upcoming", "expired", "closed", "possibly_closed", "rolling", "historical"}

# Keys and markers that only belong in the private profile or private notes.
PRIVATE_KEYS = ("residence_history", "grade_percent", "grade_cgpa", "date_of_birth", "student_number", "uk_fee_status",
                "interim_marks", "contact_log", "response_status", "private_notes", "institution_evidence",
                "equivalence_evidence", "passport")
# Markers match JSON data ("schema": "..."), not the code that reads or writes those files.
PRIVATE_MARKERS = tuple(f'"schema":{sp}"{name}' for name in ("phd-radar-profile", "phd-radar-private-import",
                                                             "phd-radar-private-seed", "phd-radar-backup")
                        for sp in ("", " "))
# Fictional examples that show the shape of private files. They must keep the fictional name.
EXAMPLE_FILES = {"config/profile.example.json": '"name": "Example Applicant"'}
PERSONAL_PATTERNS = (
    (re.compile(r"[A-Za-z0-9._%+-]+@(?:gmail|googlemail|yahoo|hotmail|outlook|live|icloud|proton(?:mail)?)\.[a-z.]+", re.I), "personal email address"),
    (re.compile(r"(?:\+44\s?7\d{3}|\b07\d{3})\s?\d{3}\s?\d{3}\b"), "UK mobile number"),
    (re.compile(r"\+91[\s-]?\d{5}[\s-]?\d{5}"), "Indian mobile number"),
)
PRIVATE_PATHS = (re.compile(r"(^|/)private/(?!README\.md$)"), re.compile(r"\.private\.json$"), re.compile(r"(^|/)profile(?!\.example)[^/]*\.json$"),
                 re.compile(r"(^|/)backups?/"), re.compile(r"(^|/)\.env"), re.compile(r"watchlist_import\.json$"))


def validate_opportunity(rec: dict) -> list[str]:
    errs = []
    for key in ("id", "title", "status", "funding", "dates", "application"):
        if key not in rec:
            errs.append(f"missing {key}")
    if rec.get("status") not in STATUSES:
        errs.append(f"bad status {rec.get('status')!r}")
    cls = (rec.get("funding") or {}).get("class")
    if cls not in FUNDING_CLASSES:
        errs.append(f"bad funding class {cls!r}")
    for key in ("academic_deadline", "funding_deadline", "internal_deadline"):
        d = (rec.get("dates") or {}).get(key)
        if d and not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", d.get("utc") or ""):
            errs.append(f"{key} has no valid UTC time")
    url = (rec.get("application") or {}).get("vacancy_url")
    if url and not str(url).startswith(("https://", "http://")):
        errs.append("vacancy_url is not a web address")
    return errs


def validate_data(data_dir: Path = DATA_DIR) -> dict:
    report = {"errors": [], "warnings": [], "counts": {}}
    opps = (load_json(data_dir / "opportunities.json", {}) or {}).get("items", [])
    report["counts"]["opportunities"] = len(opps)
    ids = set()
    for rec in opps:
        if rec.get("id") in ids:
            report["errors"].append(f"duplicate id {rec.get('id')}")
        ids.add(rec.get("id"))
        for err in validate_opportunity(rec):
            report["errors"].append(f"{rec.get('id')}: {err}")
        if rec.get("status") == "open" and (rec.get("funding") or {}).get("class") in ("partial", "self_funded"):
            report["warnings"].append(f"{rec.get('id')}: open but outside the primary feed (funding {rec['funding']['class']})")
    for name in ("grants", "supervisors", "groups", "competitions", "archive"):
        doc = load_json(data_dir / f"{name}.json", None)
        if doc is None:
            report["warnings"].append(f"{name}.json missing")
            continue
        report["counts"][name] = len(doc.get("items", []))
        for rec in doc.get("items", []):
            if not rec.get("id"):
                report["errors"].append(f"{name}: record without id")
    for g in (load_json(data_dir / "grants.json", {}) or {}).get("items", []):
        if (g.get("recruitment") or {}).get("status") == "confirmed" and not (g.get("recruitment") or {}).get("evidence"):
            report["errors"].append(f"{g['id']}: recruitment marked confirmed without evidence")
    report["ok"] = not report["errors"]
    return report


def scan_text_for_private(text: str, origin: str) -> list[str]:
    hits = []
    for marker in PRIVATE_MARKERS:
        if marker in text:
            hits.append(f"{origin}: contains private file marker {marker!r}")
    for key in PRIVATE_KEYS:
        if f'"{key}"' in text:
            hits.append(f"{origin}: contains private field {key!r}")
    for pattern, label in PERSONAL_PATTERNS:
        if pattern.search(text):
            hits.append(f"{origin}: looks like it contains a {label}")
    return hits


def privacy_check(root: Path = ROOT) -> dict:
    """Scan everything that would be published or committed."""
    problems: list[str] = []
    public_roots = [root / "site", root / "curated", root / "config"]
    for base in public_roots:
        for path in base.rglob("*"):
            if path.is_file() and path.suffix in (".json", ".js", ".html", ".xml", ".yml", ".css", ".md"):
                try:
                    text = path.read_text("utf-8")
                except UnicodeDecodeError:
                    continue
                rel = str(path.relative_to(root))
                if rel in EXAMPLE_FILES:
                    if EXAMPLE_FILES[rel] not in text:
                        problems.append(f"{rel}: example file no longer uses the fictional example name")
                    hits = [h for h in scan_text_for_private(text, rel) if "private field" not in h and "private file marker" not in h]
                    problems.extend(hits)
                    continue
                problems.extend(scan_text_for_private(text, rel))
    tracked = []
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout
        tracked = out.splitlines()
    except (OSError, subprocess.CalledProcessError):
        tracked = []
    for rel in tracked:
        if any(p.search(rel) for p in PRIVATE_PATHS):
            problems.append(f"{rel}: private file is tracked by git")
    return {"ok": not problems, "problems": problems, "checked_git": bool(tracked)}


def main_report() -> str:
    data = validate_data()
    priv = privacy_check()
    return json.dumps({"data": data, "privacy": priv}, indent=1)
