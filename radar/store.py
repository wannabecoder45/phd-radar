"""Persistent public datasets with incremental merging and failure protection.

Rules:
- Records are only updated from sources that ran successfully in this run.
- A record disappears only after its sources ran successfully three times without listing it
  (then it is marked 'possibly_closed', and later checked), or after its deadline has passed.
- A run that collects far fewer records than before is treated as degraded: nothing is written.
- Curated (hand-checked) records are never removed by automated runs.
- Every material change (deadline, funding, eligibility, status) is recorded with a timestamp.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from .normalize import MATERIAL, content_hash, dig, status_for
from .util import canonical_url, atomic_write_json, iso, parse_iso, write_gzip_json

MISSING_RUNS_TO_FLAG = 3
ARCHIVE_GRACE_DAYS = 3
MIN_KEEP_RATIO = 0.4
HISTORY_KEEP_DAYS = 730
SNAPSHOT_EVERY_DAYS = 7

FIELD_LABELS = {
    "dates/academic_deadline/utc": "application deadline", "dates/funding_deadline/utc": "funding deadline",
    "dates/internal_deadline/utc": "internal deadline", "dates/start": "start date", "funding/class": "funding type",
    "funding/annual_amount": "funding amount", "funding/monthly_amount": "funding amount",
    "funding/international_eligible": "international eligibility", "funding/international_fees_covered": "international fee cover",
    "requirements/min_ug/level": "undergraduate requirement", "requirements/min_ug/compulsory": "undergraduate requirement",
    "requirements/masters_required": "master's requirement", "requirements/masters_grade/level": "master's grade requirement",
    "requirements/other_languages": "language requirement", "requirements/degree_required_by": "degree completion rule",
    "status": "status",
}


class DegradedRun(RuntimeError):
    """Raised when writing would replace good data with a much smaller dataset."""


def _items(doc) -> list[dict]:
    if isinstance(doc, dict):
        return list(doc.get("items") or [])
    return list(doc or [])


def material_changes(old: dict, new: dict) -> list[str]:
    changed = []
    for path in MATERIAL:
        if dig(old, *path) != dig(new, *path):
            changed.append("/".join(path))
    return changed


def describe_changes(fields: list[str]) -> str:
    labels = []
    for f in fields:
        label = FIELD_LABELS.get(f, f)
        if label not in labels:
            labels.append(label)
    return "Changed: " + ", ".join(labels)


def _record_urls(rec: dict) -> set[str]:
    app = rec.get("application") or {}
    return {canonical_url(u) for u in (app.get("vacancy_url"), app.get("apply_url"), app.get("discovered_url")) if u}


def merge_opportunities(existing: list[dict], incoming: list[dict], source_outcomes: dict[str, str],
                        now: datetime, *, degraded: bool = False, still_listed: set[str] | None = None,
                        rejected: set[str] | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """Merge a run's records into the existing set.

    source_outcomes maps source id -> 'ok' | 'empty_suspicious' | 'failed' | 'skipped'.
    still_listed: links a source still lists but that were not re-read this run (known links skip the detail page),
    so their records count as seen. rejected: links read in full this run that the current rules turn down; their
    automated records are removed (they were kept under older, looser rules).
    Returns (active_items, newly_archived_items, change_events).
    """
    still_listed = still_listed or set()
    rejected = rejected or set()
    stamp = iso(now)
    old_by_id = {r["id"]: r for r in existing}
    new_by_id = {r["id"]: r for r in incoming}
    out: dict[str, dict] = {}
    events: list[dict] = []

    for rid, rec in new_by_id.items():
        old = old_by_id.get(rid)
        if old is None:
            rec = dict(rec)
            rec.update({"first_seen": stamp, "last_seen": stamp, "missing_runs": 0, "changes": []})
            out[rid] = rec
            if rec.get("status") not in ("closed", "expired", "historical"):
                events.append({"at": stamp, "type": "new", "id": rid, "title": rec.get("title")})
            continue
        if old.get("curated") and not rec.get("curated"):
            merged = dict(old)  # never let automated data overwrite a hand-checked record
            merged["source_ids"] = sorted(set(old.get("source_ids") or []) | set(rec.get("source_ids") or []))
        else:
            merged = dict(rec)
            for keep in ("first_seen", "changes", "material_change_at", "link_status", "link_checked_at", "also_listed_at"):
                if keep in old and keep not in rec:
                    merged[keep] = old[keep]
            merged["source_ids"] = sorted(set(old.get("source_ids") or []) | set(rec.get("source_ids") or []))
        merged["last_seen"] = stamp
        merged["missing_runs"] = 0
        merged["first_seen"] = old.get("first_seen") or stamp
        if old.get("status") == "possibly_closed" and merged.get("status") == "possibly_closed":
            merged["status"] = status_for(merged.get("dates") or {}, now)
        changed = material_changes(old, merged)
        merged["content_hash"] = content_hash(merged)
        if changed:
            entry = {"at": stamp, "fields": changed, "summary": describe_changes(changed)}
            merged["changes"] = (list(old.get("changes") or []) + [entry])[-20:]
            merged["material_change_at"] = stamp
            events.append({"at": stamp, "type": "changed", "id": rid, "title": merged.get("title"),
                           "fields": changed, "summary": entry["summary"]})
            if old.get("status") in ("expired", "closed", "possibly_closed") and merged.get("status") == "open":
                events.append({"at": stamp, "type": "reopened", "id": rid, "title": merged.get("title")})
        out[rid] = merged

    for rid, old in old_by_id.items():
        if rid in out:
            continue
        urls = _record_urls(old)
        if not old.get("curated") and urls & rejected:
            continue  # turned down by the current rules: drop quietly, it was never a relevant position
        rec = dict(old)
        if not old.get("curated") and urls & still_listed:
            rec["last_seen"] = stamp
            rec["missing_runs"] = 0
            out[rid] = rec
            continue
        sources = rec.get("source_ids") or []
        auto_sources = [s for s in sources if s != "curated-research"]
        all_ok = bool(auto_sources) and all(source_outcomes.get(s) == "ok" for s in auto_sources)
        if not degraded and all_ok and not rec.get("curated"):
            rec["missing_runs"] = int(rec.get("missing_runs") or 0) + 1
            if rec["missing_runs"] >= MISSING_RUNS_TO_FLAG and rec.get("status") not in ("expired", "possibly_closed", "closed"):
                rec["status"] = "possibly_closed"
                note = {"at": stamp, "fields": ["status"], "summary": "No longer listed by its source(s); check the official page"}
                rec["changes"] = (list(rec.get("changes") or []) + [note])[-20:]
                rec["material_change_at"] = stamp
                events.append({"at": stamp, "type": "possibly_closed", "id": rid, "title": rec.get("title")})
        out[rid] = rec

    active: list[dict] = []
    archived: list[dict] = []
    for rec in out.values():
        before = rec.get("status")
        rec["status"] = status_for(rec.get("dates") or {}, now, before)
        if rec["status"] == "expired" and before != "expired":
            events.append({"at": stamp, "type": "expired", "id": rec["id"], "title": rec.get("title")})
        close = parse_iso((rec.get("dates") or {}).get("close_utc"))
        expired_long = rec["status"] == "expired" and close and close < now - timedelta(days=ARCHIVE_GRACE_DAYS)
        closed_long = rec["status"] in ("closed",) or (rec["status"] == "possibly_closed" and int(rec.get("missing_runs") or 0) >= 8)
        if expired_long or closed_long:
            rec["archived_at"] = stamp
            archived.append(rec)
        else:
            active.append(rec)
    active.sort(key=lambda r: ((r.get("dates") or {}).get("earliest_utc") or "9999", r.get("title") or ""))
    return active, archived, events


def guard_counts(previous: int, new: int, *, legit_drop: int = 0) -> None:
    """Refuse to write when a run would shrink the dataset suspiciously."""
    baseline = max(0, previous - legit_drop)
    if baseline >= 15 and new < baseline * MIN_KEEP_RATIO:
        raise DegradedRun(f"collected {new} records against {baseline} expected; keeping the previous data")


def merge_simple(existing: list[dict], incoming: list[dict], now: datetime, *, keep_fields: tuple = ()) -> list[dict]:
    """Merge grants, supervisors or groups by id; never drop records because one source failed."""
    stamp = iso(now)
    by_id = {r["id"]: dict(r) for r in existing}
    for rec in incoming:
        old = by_id.get(rec["id"])
        if old is None:
            by_id[rec["id"]] = {**rec, "first_seen": stamp, "last_seen": stamp}
            continue
        merged = {**old, **{k: v for k, v in rec.items() if v not in (None, "", [], {})}}
        for key in keep_fields:
            if key in old:
                merged[key] = old[key]
        merged["first_seen"] = old.get("first_seen") or stamp
        merged["last_seen"] = stamp
        merged["source_ids"] = sorted(set(old.get("source_ids") or []) | set(rec.get("source_ids") or []))
        by_id[rec["id"]] = merged
    return list(by_id.values())


def write_dataset(path: Path, items: list[dict], now: datetime, **meta) -> None:
    atomic_write_json(path, {"generated_at": iso(now), "count": len(items), **meta, "items": items})


def snapshot(history_dir: Path, items: list[dict], now: datetime) -> Path | None:
    """At most one compressed snapshot a week (kept for two years), so the repository stays small."""
    history_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(history_dir.glob("opportunities-*.json.gz"))
    recent = (now - timedelta(days=SNAPSHOT_EVERY_DAYS)).date().isoformat()
    path = None
    if not any(p.name[14:24] > recent for p in existing):
        path = history_dir / f"opportunities-{now.date().isoformat()}.json.gz"
        write_gzip_json(path, {"date": now.date().isoformat(), "items": items})
    cutoff = (now - timedelta(days=HISTORY_KEEP_DAYS)).date().isoformat()
    for old in existing:
        if old.name[14:24] < cutoff:
            old.unlink()
    return path


def load_items(path: Path) -> list[dict]:
    from .config import load_json

    return _items(load_json(path, {"items": []}))
