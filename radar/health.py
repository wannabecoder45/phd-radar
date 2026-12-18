"""Per-source health: what ran, what failed, why, and when it last worked."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

from .util import iso, parse_iso


@dataclass
class SourceRun:
    id: str
    status: str                 # ok | empty | failed | blocked | robots | skipped | disabled | offline
    items: int = 0
    relevant: int = 0
    error_kind: str | None = None
    error: str | None = None
    http_status: int | None = None
    duration_ms: int = 0
    pages: int = 0
    notes: list = field(default_factory=list)
    discovered_url: str | None = None


def outcome_for_merge(run: SourceRun, previous: dict | None) -> str:
    """Translate a run into the outcome the merge step trusts."""
    if run.status != "ok":
        return "failed" if run.status in ("failed", "blocked", "robots", "offline") else "skipped"
    if run.items == 0 and previous and int(previous.get("items_last") or 0) >= 3:
        return "empty_suspicious"
    return "ok"


def update_health(previous: dict, runs: list[SourceRun], registry: list[dict], now: datetime) -> dict:
    stamp = iso(now)
    prev_by_id = {r["id"]: r for r in (previous or {}).get("sources", [])}
    run_by_id = {r.id: r for r in runs}
    rows = []
    for src in registry:
        prev = prev_by_id.get(src["id"], {})
        row = {
            "id": src["id"], "name": src["name"], "category": src.get("category"), "country": src.get("country"),
            "adapter": src.get("adapter"), "url": src.get("url") or prev.get("url"), "schedule": src.get("schedule"),
            "enabled": src.get("enabled", True), "status_hint": src.get("status_hint"),
            "institution": src.get("institution"), "notes": src.get("notes"),
            "status": prev.get("status", "untested"), "last_run": prev.get("last_run"), "last_success": prev.get("last_success"),
            "last_error_at": prev.get("last_error_at"), "consecutive_failures": prev.get("consecutive_failures", 0),
            "error_kind": prev.get("error_kind"), "error": prev.get("error"), "items_last": prev.get("items_last", 0),
            "relevant_last": prev.get("relevant_last", 0), "duration_ms": prev.get("duration_ms"),
            "discovered_url": prev.get("discovered_url"), "history": list(prev.get("history") or []),
        }
        if not row["enabled"]:
            row["status"] = "blocked_known" if src.get("status_hint") == "blocked_known" else "disabled"
        run = run_by_id.get(src["id"])
        if run is not None and run.status != "skipped":
            row["last_run"] = stamp
            row["status"] = run.status
            row["items_last"] = run.items
            row["relevant_last"] = run.relevant
            row["duration_ms"] = run.duration_ms
            if run.discovered_url:
                row["discovered_url"] = run.discovered_url
            if run.status == "ok":
                row["last_success"] = stamp
                row["consecutive_failures"] = 0
                row["error_kind"] = None
                row["error"] = None
            else:
                row["last_error_at"] = stamp
                row["consecutive_failures"] = int(row.get("consecutive_failures") or 0) + 1
                row["error_kind"] = run.error_kind
                row["error"] = run.error
            row["history"] = (row["history"] + [{"at": stamp, "status": run.status, "items": run.items}])[-10:]
        rows.append(row)
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    ever_ok = sum(1 for r in rows if r.get("last_success"))
    return {
        "generated_at": stamp,
        "summary": {
            "implemented": len(rows),
            "enabled": sum(1 for r in rows if r["enabled"]),
            "ok_last_run": counts.get("ok", 0),
            "ever_succeeded": ever_ok,
            "failed": sum(counts.get(k, 0) for k in ("failed", "offline")),
            "blocked": counts.get("blocked", 0) + counts.get("robots", 0) + counts.get("blocked_known", 0),
            "untested": counts.get("untested", 0),
            "disabled": counts.get("disabled", 0),
            "by_status": counts,
        },
        "sources": rows,
    }


def due(src: dict, health_row: dict | None, now: datetime, hours: dict[str, int], force: bool = False) -> bool:
    """Whether a source should run now, based on its schedule and last run time."""
    if force:
        return True
    interval = hours.get(src.get("schedule") or "six_hourly", 6)
    last = parse_iso((health_row or {}).get("last_run"))
    if last is None:
        return True
    return (now - last).total_seconds() >= (interval - 1) * 3600


def as_dict(run: SourceRun) -> dict:
    return asdict(run)
