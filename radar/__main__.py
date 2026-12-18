"""Command line: python -m radar <command>

Commands:
  refresh            six-hourly run (portals, feeds, curated records)
  deep               weekly run (also grants, supervisors, discovery, weekly pages)
  run-source ID ...  run only the named sources (forces them)
  import-watchlist FILE   import a markdown watchlist (writes private + public files)
  validate           validate public data and run the privacy check (exit 1 on problems)
  sources            print a summary of the source registry
  summary            print a Markdown run summary (public counts only) for the GitHub job summary
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .util import Log, atomic_write_json, now_utc


def run_summary() -> str:
    """Markdown for the job summary. Public figures only; never profile or tracker data."""
    meta = config.load_json(config.DATA_DIR / "meta.json", {}) or {}
    health = config.load_json(config.DATA_DIR / "sources.json", {}) or {}
    run = meta.get("run") or {}
    counts = meta.get("counts") or {}
    src = meta.get("sources") or {}
    lines = [
        f"### PhD Radar {meta.get('mode', 'run')} at {meta.get('generated_at', '?')}",
        "",
        f"- Opportunities: {counts.get('opportunities', 0)} active, {counts.get('archive', 0)} archived, {counts.get('new_today', 0)} new in 24 hours",
        f"- Sources: {src.get('ok_last_run', 0)} worked this run, {src.get('ever_succeeded', 0)} have ever worked, {src.get('failed', 0)} failed, {src.get('blocked', 0)} blocked, {src.get('enabled', 0)} enabled",
        f"- This run: {run.get('attempted', 0)} sources attempted, {run.get('ok', 0)} ok, {run.get('failed', 0)} failed, {run.get('requests', 0)} requests, {run.get('duration_s', 0)} s; degraded: {meta.get('degraded')}",
        "",
    ]
    failing = [r for r in health.get("sources", []) if r.get("status") in ("failed", "blocked", "robots", "empty")]
    if failing:
        lines += ["| Source | Status | Error |", "|---|---|---|"]
        for r in sorted(failing, key=lambda x: x.get("name", ""))[:60]:
            err = str(r.get("error") or "").replace("|", "/")[:120]
            lines.append(f"| {r.get('name')} | {r.get('status')} | {err} |")
        if len(failing) > 60:
            lines.append(f"\n{len(failing) - 60} more failing sources are listed on the Source health page.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="radar", description="PhD Radar pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("refresh", "deep"):
        p = sub.add_parser(name)
        p.add_argument("--offline", action="store_true", help="do not make network requests")
        p.add_argument("--force", action="store_true", help="ignore per-source schedules")
        p.add_argument("--workers", type=int, default=6)
    p = sub.add_parser("run-source")
    p.add_argument("ids", nargs="+")
    p.add_argument("--offline", action="store_true")
    p = sub.add_parser("import-watchlist")
    p.add_argument("file")
    sub.add_parser("validate")
    sub.add_parser("sources")
    sub.add_parser("summary")
    args = parser.parse_args(argv)
    log = Log()

    if args.cmd in ("refresh", "deep"):
        from .pipeline import run

        result = run(args.cmd, offline=args.offline or None, force=args.force, max_workers=args.workers, log=log)
        print(json.dumps(result["meta"]["run"], indent=1))
        return 0
    if args.cmd == "run-source":
        from .pipeline import run

        result = run("refresh", offline=args.offline or None, only=args.ids, log=log)
        print(json.dumps(result["meta"]["run"], indent=1))
        return 0
    if args.cmd == "import-watchlist":
        from .watchlist import import_watchlist

        text = Path(args.file).read_text("utf-8")
        private_path = config.PRIVATE_DIR / "watchlist_import.json"
        public_path = config.CURATED_DIR / "watchlist_public.json"
        private, public, report = import_watchlist(text, now_utc(), config.load_json(private_path, None),
                                                   config.load_json(public_path, None))
        atomic_write_json(private_path, private)
        atomic_write_json(public_path, public)
        print(json.dumps(report, indent=1))
        print(f"Private records: {private_path} (import this file in the website under Settings).", file=sys.stderr)
        print(f"Public registers: {public_path} (safe to commit; no notes or contact history).", file=sys.stderr)
        return 0
    if args.cmd == "validate":
        from .validate import privacy_check, validate_data

        data = validate_data()
        priv = privacy_check()
        print(json.dumps({"data": data, "privacy": priv}, indent=1))
        return 0 if data["ok"] and priv["ok"] else 1
    if args.cmd == "summary":
        print(run_summary())
        return 0
    if args.cmd == "sources":
        from .sources import load_registry, summary

        print(json.dumps(summary(load_registry()), indent=1))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
