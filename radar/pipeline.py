"""Run the collection pipeline and write the public datasets under site/data/."""
from __future__ import annotations

import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from email.utils import format_datetime
from xml.sax.saxutils import escape

from . import config
from .adapters import AdapterResult, Context, registry as adapter_registry
from .config import CACHE_DIR, CONFIG_DIR, DATA_DIR, HISTORY_DIR, PIPELINE_VERSION, REFRESH_CRON, SCHEDULE_HOURS, WEEKLY_CRON
from .dedupe import dedupe
from .extract import relevance
from .discover import candidates as discover_candidates, link_recruitment, update_discovered
from .grants import enrich_grants
from .health import SourceRun, due, outcome_for_merge, update_health
from .http import FetchError, PoliteFetcher, describe_error
from .normalize import RULES_VERSION, apply_overrides, from_curated, from_grant, from_raw, still_fits
from .sources import load_registry, summary as registry_summary
from .store import DegradedRun, guard_counts, load_items, merge_opportunities, merge_simple, snapshot, write_dataset
from .supervisors import prepare as prepare_supervisors
from .util import Log, atomic_write_json, canonical_url, iso, now_utc, parse_iso, redact_personal

FAILED_KINDS = {"blocked": "blocked", "robots": "robots", "offline": "offline"}


def next_refresh(now: datetime) -> datetime:
    """Next run of the '17 */6 * * *' schedule (UTC)."""
    candidate = now.replace(minute=17, second=0, microsecond=0)
    candidate = candidate.replace(hour=(now.hour // 6) * 6)
    while candidate <= now:
        candidate += timedelta(hours=6)
    return candidate


def run_source(src: dict, ctx: Context, adapters: dict, deadline: float | None = None) -> tuple[SourceRun, AdapterResult | None]:
    started = time.monotonic()
    if deadline is not None and started > deadline:
        # Out of time for this run: the source stays due and runs first next time.
        return SourceRun(src["id"], "skipped", notes=["time budget reached"]), None
    fn = adapters[src["adapter"]]
    try:
        result = fn(src, ctx)
        status = "ok"
        return SourceRun(src["id"], status, items=len(result.items), pages=result.pages,
                         duration_ms=int((time.monotonic() - started) * 1000), notes=result.notes[:5],
                         discovered_url=result.discovered_url), result
    except Exception as exc:  # every failure is recorded per source; the run continues
        kind, message, status_code = describe_error(exc)
        status = FAILED_KINDS.get(kind, "failed")
        if isinstance(exc, FetchError) and exc.kind == "http_4xx" and exc.status in (401, 403):
            status = "blocked"
        return SourceRun(src["id"], status, error_kind=kind, error=message[:300], http_status=status_code,
                         duration_ms=int((time.monotonic() - started) * 1000)), None


def _merge_archive(archive: list[dict], new_items: list[dict], cap: int = 3000) -> list[dict]:
    by_id = {r["id"]: r for r in archive}
    for rec in new_items:
        by_id[rec["id"]] = rec
    items = sorted(by_id.values(), key=lambda r: r.get("archived_at") or "", reverse=True)
    return items[:cap]


def rss_feed(items: list[dict], now: datetime, site_url: str = "") -> str:
    cutoff = now - timedelta(days=14)
    fresh = [r for r in items if (parse_iso(r.get("first_seen")) or now) >= cutoff and r.get("status") in ("open", "upcoming")]
    fresh.sort(key=lambda r: r.get("first_seen") or "", reverse=True)
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<rss version="2.0"><channel>',
             "<title>PhD Radar: new funded PhD opportunities</title>",
             f"<link>{escape(site_url or 'https://github.com/')}</link>",
             "<description>New funded and salaried PhD opportunities found by PhD Radar (public data only).</description>",
             f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>"]
    for r in fresh[:100]:
        link = (r.get("application") or {}).get("vacancy_url") or ""
        deadline = ((r.get("dates") or {}).get("earliest_utc") or "")[:10] or "not stated"
        desc = f"{r.get('institution') or ''} ({r.get('country_name') or r.get('country') or ''}). Deadline: {deadline}. Funding: {(r.get('funding') or {}).get('class', 'unknown')}."
        pub = parse_iso(r.get("first_seen")) or now
        parts.append("<item>" + f"<title>{escape(r.get('title') or '')}</title><link>{escape(link)}</link>"
                     f"<guid isPermaLink=\"false\">{escape(r['id'])}</guid><pubDate>{format_datetime(pub)}</pubDate>"
                     f"<description>{escape(desc)}</description></item>")
    parts.append("</channel></rss>")
    return "\n".join(parts)


def time_budget_seconds(mode: str) -> float:
    """How long a run may start new sources: RADAR_TIME_BUDGET_MIN, else 38 minutes (refresh) or 120 (deep).
    Workflows stop jobs at 55 and 150 minutes, so a run always has time left to merge and write its data."""
    raw = os.environ.get("RADAR_TIME_BUDGET_MIN", "").strip()
    try:
        minutes = float(raw) if raw else (120.0 if mode == "deep" else 38.0)
    except ValueError:
        minutes = 120.0 if mode == "deep" else 38.0
    return max(1.0, minutes) * 60


def run(mode: str = "refresh", *, offline: bool | None = None, only: list[str] | None = None, force: bool = False,
        now: datetime | None = None, max_workers: int = 6, log: Log | None = None, write: bool = True) -> dict:
    log = log or Log()
    started = time.monotonic()
    deadline = started + time_budget_seconds(mode)
    now = now or now_utc()
    offline = config.offline() if offline is None else offline
    registry = load_registry()
    prev_health = config.load_json(DATA_DIR / "sources.json", {}) or {}
    health_rows = {r["id"]: r for r in prev_health.get("sources", [])}
    prev_meta = config.load_json(DATA_DIR / "meta.json", {}) or {}
    discovery = config.load_json(CACHE_DIR / "discovery.json", {}) or {}
    watch_doc = config.load_json(DATA_DIR / "watch.json", {}) or {}
    watch_state = {p["source_id"]: p for p in watch_doc.get("pages", [])}
    existing_opps = [r for r in load_items(DATA_DIR / "opportunities.json") if still_fits(r, config.topics(), now)]
    archive = load_items(DATA_DIR / "archive.json")
    topics = config.topics()
    countries = config.countries()
    overrides = (config.load_json(config.CURATED_DIR / "overrides.json", {}) or {}).get("items", [])

    fetcher = PoliteFetcher(config.user_agent(), cache_dir=CACHE_DIR / "http", offline=offline,
                            min_delay=float(os.environ.get("RADAR_MIN_DELAY", "3")))
    seen = {canonical_url((r.get("application") or {}).get("vacancy_url")) for r in existing_opps + archive}
    seen |= {canonical_url((r.get("application") or {}).get("discovered_url")) for r in existing_opps if (r.get("application") or {}).get("discovered_url")}
    rules_changed = prev_meta.get("rules_version") != RULES_VERSION and not offline
    if rules_changed:
        seen = set()  # re-read every advert once under the new rules
    ctx = Context(now=now, fetcher=fetcher, topics=topics, seen_urls=seen, discovery=discovery, watch=watch_state,
                  contact=config.contact(), log=log, root=config.ROOT)
    adapters = adapter_registry()

    runs: list[SourceRun] = []
    selected: list[dict] = []
    for src in registry:
        if not src.get("enabled", True):
            continue
        if only and src["id"] not in only:
            continue
        if mode == "refresh" and src.get("schedule") == "weekly" and not (force or only):
            runs.append(SourceRun(src["id"], "skipped"))
            continue
        if not due(src, health_rows.get(src["id"]), now, SCHEDULE_HOURS, force=force or mode == "deep" or bool(only)):
            runs.append(SourceRun(src["id"], "skipped"))
            continue
        selected.append(src)
    # Oldest first, so that when time runs short every source still gets its turn over a few runs.
    # Local records (hand-checked research) always go first.
    selected.sort(key=lambda src: (src.get("adapter") not in ("curated", "ecb"),
                                   (health_rows.get(src["id"]) or {}).get("last_run") or "", src["id"]))
    log.info("run_start", mode=mode, offline=offline, selected=len(selected), registry=len(registry), rules_changed=rules_changed,
             budget_min=round(time_budget_seconds(mode) / 60))

    results: list[tuple[dict, SourceRun, AdapterResult | None]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(run_source, src, ctx, adapters, deadline): src for src in selected}
        for fut in as_completed(futures):
            src = futures[fut]
            source_run, result = fut.result()
            runs.append(source_run)
            results.append((src, source_run, result))
            log.info("source_done", id=src["id"], status=source_run.status, items=source_run.items,
                     error=source_run.error, ms=source_run.duration_ms)

    opps: list[dict] = []
    grants: list[dict] = []
    supervisors: list[dict] = []
    groups: list[dict] = []
    competitions: list[dict] = []
    watch_items: list[dict] = []
    historical: list[dict] = []
    fx = None
    still_listed: set[str] = set()
    rejected_urls: set[str] = set()
    for src, source_run, result in results:
        if result is None:
            continue
        relevant = 0
        if result.record_type == "mixed":
            for wrapped in result.items:
                kind, rec = wrapped["kind"], wrapped["record"]
                if kind == "opportunity":
                    norm = from_curated(rec, now, countries, topics)
                    (historical if norm.get("status") == "historical" else opps).append(norm)
                elif kind == "competition":
                    competitions.append(rec)
                elif kind == "grant":
                    grants.append(from_grant(rec, src, now))
                elif kind == "group":
                    groups.append(rec)
                elif kind == "supervisor":
                    supervisors.append(rec)
                relevant += 1
        elif result.record_type == "opportunity":
            for raw in result.items:
                rec = from_raw(raw, src, now, topics, countries)
                if rec:
                    opps.append(apply_overrides(rec, overrides))
                    relevant += 1
                else:
                    keys = {canonical_url(u) for u in (raw.get("url"), raw.get("official_url")) if u}
                    (still_listed if raw.get("already_known") else rejected_urls).update(keys)
        elif result.record_type in ("grant", "grant_signal"):
            for raw in result.items:
                if result.record_type == "grant":
                    g = from_grant(raw, src, now)
                    if g:
                        grants.append(g)
                        relevant += 1
        elif result.record_type == "supervisor":
            supervisors.extend(result.items)
            relevant = len(result.items)
        elif result.record_type == "watch":
            watch_items.extend(result.items)
            relevant = len(result.items)
        elif result.record_type == "fx" and result.items:
            fx = result.items[0]
        source_run.relevant = relevant

    opps = dedupe(opps)
    outcomes = {r.id: outcome_for_merge(r, health_rows.get(r.id)) for r in runs}
    attempted = [r for r in runs if r.status != "skipped" and r.id != "curated-research"]
    ok_count = sum(1 for r in attempted if r.status == "ok")
    previously_ok = (prev_health.get("summary") or {}).get("ok_last_run", 0)
    degraded = bool(attempted) and (offline or (len(attempted) >= 10 and ok_count / len(attempted) < 0.2 and previously_ok > ok_count))

    events: list[dict] = []
    opps_written = False
    try:
        accepted = {canonical_url(u) for r in opps for u in ((r.get("application") or {}).get("vacancy_url"),
                                                              (r.get("application") or {}).get("apply_url")) if u}
        active, newly_archived, events = merge_opportunities(existing_opps, opps, outcomes, now, degraded=degraded,
                                                             still_listed=still_listed - accepted,
                                                             rejected=set() if degraded else rejected_urls - accepted)
        legit = len(newly_archived) + sum(1 for r in existing_opps if r.get("status") == "expired")
        guard_counts(len([r for r in existing_opps if r.get("status") not in ("expired",)]), len(active), legit_drop=legit)
        archive = _merge_archive(archive, newly_archived + [{**h, "archived_at": h.get("archived_at") or iso(now)} for h in historical])
        active = dedupe(active)          # a new copy can match a record kept from an earlier run
        opps_written = True
    except DegradedRun as exc:
        log.error("degraded_run", reason=str(exc))
        active = existing_opps

    old_grants = load_items(DATA_DIR / "grants.json")
    rel_fn = lambda title, text: relevance(title, text, topics)  # noqa: E731
    grants_all = enrich_grants(merge_simple(old_grants, grants, now), now, rel_fn)
    grants_all = link_recruitment(grants_all, active, now)
    supervisors_all = prepare_supervisors(merge_simple(load_items(DATA_DIR / "supervisors.json"), supervisors, now), topics, grants_all)
    groups_all = merge_simple(load_items(DATA_DIR / "groups.json"), groups, now)

    # Autonomous source discovery: institutions seen in relevant records but not yet monitored
    discovered_doc = config.load_json(DATA_DIR / "discovered_sources.json", {}) or {}
    new_health = {r["id"]: r for r in (prev_health.get("sources") or [])}
    cands = discover_candidates(active, grants_all, supervisors_all, groups_all, registry, countries)
    discovered, added = update_discovered(discovered_doc.get("sources", []), cands, new_health, now,
                                          limit=0 if (only or offline) else (25 if mode == "deep" else 8))
    for entry in added:
        events.append({"at": iso(now), "type": "source_added", "id": entry["id"], "title": entry["name"], "summary": entry["notes"]})

    # Watched pages: keep fingerprints, flag changes and newly announced dates
    for item in watch_items:
        prev = watch_state.get(item["source_id"])
        if prev and item.get("changed"):
            events.append({"at": iso(now), "type": "page_changed", "id": item["source_id"], "title": item["name"],
                           "summary": "The page changed" + (f"; new dates: {', '.join(item['new_dates'])}" if item.get("new_dates") else ""),
                           "url": item["url"]})
            if item.get("opening_words"):
                events.append({"at": iso(now), "type": "window_opened", "id": item["source_id"], "title": item["name"], "url": item["url"]})
        watch_state[item["source_id"]] = item
    comps_by_id: dict[str, dict] = {c["id"]: dict(c) for c in competitions} if competitions else \
        {c["id"]: c for c in load_items(DATA_DIR / "competitions.json")}
    for page in watch_state.values():
        cid = page.get("competition_id")
        if cid and cid in comps_by_id:
            comps_by_id[cid]["watch"] = {k: page.get(k) for k in ("url", "checked_at", "changed", "new_dates", "opening_words", "deadline")}
    competitions_all = sorted(comps_by_id.values(), key=lambda c: (c.get("expected_deadline") or "9999", c.get("name") or ""))

    health = update_health(prev_health, runs, registry, now)
    any_ok = any(r.status == "ok" and r.id != "curated-research" for r in runs)
    meta_counts = _counts(active, archive, grants_all, supervisors_all, groups_all, competitions_all, now)
    meta = {
        "generated_at": iso(now), "mode": mode, "tracking_since": prev_meta.get("tracking_since") or iso(now),
        "rules_version": RULES_VERSION if (rules_changed and not degraded) or prev_meta.get("rules_version") == RULES_VERSION else prev_meta.get("rules_version"),
        "pipeline_version": PIPELINE_VERSION, "offline": offline, "degraded": degraded,
        "last_success_at": iso(now) if any_ok else prev_meta.get("last_success_at"),
        "last_curated_merge_at": iso(now),
        "refresh_cron": REFRESH_CRON, "weekly_cron": WEEKLY_CRON, "next_refresh_utc": iso(next_refresh(now)),
        "counts": meta_counts, "sources": health["summary"], "registry": registry_summary(registry),
        "run": {"attempted": len(attempted), "ok": ok_count, "failed": sum(1 for r in attempted if r.status != "ok"),
                "skipped": sum(1 for r in runs if r.status == "skipped"), "duration_s": round(time.monotonic() - started, 1),
                "requests": fetcher.stats.get("requests"), "cache_hits": fetcher.stats.get("cache_hits"),
                "opportunities_written": opps_written},
    }
    if not write:
        return {"meta": meta, "opportunities": active, "events": events, "health": health}

    if opps_written:
        write_dataset(DATA_DIR / "opportunities.json", active, now)
        write_dataset(DATA_DIR / "archive.json", archive, now)
        snapshot(HISTORY_DIR, active, now)
        (DATA_DIR / "feed.xml").write_text(redact_personal(rss_feed(active, now, os.environ.get("RADAR_SITE_URL", ""))), "utf-8")
    write_dataset(DATA_DIR / "grants.json", grants_all, now)
    write_dataset(DATA_DIR / "supervisors.json", supervisors_all, now)
    write_dataset(DATA_DIR / "groups.json", groups_all, now)
    write_dataset(DATA_DIR / "competitions.json", competitions_all, now)
    atomic_write_json(DATA_DIR / "watch.json", {"generated_at": iso(now), "pages": list(watch_state.values())})
    atomic_write_json(DATA_DIR / "discovered_sources.json", {"generated_at": iso(now), "candidates_waiting": max(0, len(cands) - len(added)),
                                                             "sources": discovered})
    atomic_write_json(DATA_DIR / "sources.json", health)
    changes = config.load_json(DATA_DIR / "changes.json", {"events": []}) or {"events": []}
    cutoff = iso(now - timedelta(days=60))
    merged_events = [e for e in changes.get("events", []) if (e.get("at") or "") >= cutoff] + events
    atomic_write_json(DATA_DIR / "changes.json", {"generated_at": iso(now), "events": merged_events[-800:]})
    if fx:
        atomic_write_json(DATA_DIR / "fx.json", fx)
    elif not (DATA_DIR / "fx.json").exists():
        shutil.copyfile(CONFIG_DIR / "fx_seed.json", DATA_DIR / "fx.json")
    shutil.copyfile(CONFIG_DIR / "countries.json", DATA_DIR / "countries.json")
    atomic_write_json(DATA_DIR / "meta.json", meta)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_json(CACHE_DIR / "discovery.json", ctx.discovery)
    fetcher.close()
    log.info("run_end", **{k: v for k, v in meta["run"].items()}, opportunities=len(active), degraded=degraded)
    return {"meta": meta, "events": events}


def _counts(active, archive, grants, supervisors, groups, competitions, now) -> dict:
    day = iso(now - timedelta(days=1))
    week = iso(now - timedelta(days=7))
    by_class: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for r in active:
        cls = (r.get("funding") or {}).get("class") or "unconfirmed"
        by_class[cls] = by_class.get(cls, 0) + 1
        by_status[r.get("status", "open")] = by_status.get(r.get("status", "open"), 0) + 1
    recent_grants = sum(1 for g in grants if (g.get("award_date") or "") >= (now - timedelta(days=120)).date().isoformat())
    return {
        "opportunities": len(active), "by_status": by_status, "by_class": by_class,
        "new_today": sum(1 for r in active if (r.get("first_seen") or "") >= day),
        "new_week": sum(1 for r in active if (r.get("first_seen") or "") >= week),
        "verified_manual": sum(1 for r in active if r.get("curated")),
        "grants": len(grants), "grants_recent": recent_grants,
        "predicted_recruitment": sum(1 for g in grants if (g.get("recruitment") or {}).get("status") == "predicted"),
        "supervisors": len(supervisors), "groups": len(groups), "competitions": len(competitions), "archive": len(archive),
    }
