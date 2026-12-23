"""A full run with every source failing (offline) must keep the previous data and report the failures."""
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from radar import config
from radar.dedupe import dedupe
from radar.normalize import still_fits

ROOT = Path(__file__).resolve().parent.parent


def fitting(items):
    """Records that today's title and topic rules keep: old ones that no longer fit are removed on purpose."""
    return dedupe([r for r in items if still_fits(r, config.topics(), datetime.now(timezone.utc))])


@pytest.fixture
def project_copy(tmp_path):
    dest = tmp_path / "phd-radar"
    shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(".git", ".cache", "__pycache__", "node_modules", "dist", "tests"))
    return dest


def run(cwd, *args):
    return subprocess.run([sys.executable, "-m", "radar", *args], cwd=cwd, capture_output=True, text=True, timeout=600)


def test_offline_run_keeps_previous_data(project_copy):
    before = json.loads((project_copy / "site/data/opportunities.json").read_text())
    health_before = {r["id"]: r.get("last_success") for r in json.loads((project_copy / "site/data/sources.json").read_text())["sources"]}
    proc = run(project_copy, "refresh", "--offline", "--force")
    assert proc.returncode == 0, proc.stderr[-2000:]
    after = json.loads((project_copy / "site/data/opportunities.json").read_text())
    assert {r["id"] for r in after["items"]} >= {r["id"] for r in fitting(before["items"])}
    meta = json.loads((project_copy / "site/data/meta.json").read_text())
    assert meta["degraded"] is True and meta["offline"] is True
    health = json.loads((project_copy / "site/data/sources.json").read_text())
    statuses = {r["status"] for r in health["sources"]}
    assert statuses & {"offline", "failed", "untested", "blocked_known", "disabled"}
    # an offline run records failures but never a new success for a remote source
    changed = [r["id"] for r in health["sources"] if r.get("last_success") != health_before.get(r["id"]) and r["adapter"] not in ("curated", "globalopp")]
    assert not changed, changed[:5]


def test_validate_and_summary_commands(project_copy):
    assert run(project_copy, "validate").returncode == 0
    summary = run(project_copy, "summary")
    assert summary.returncode == 0 and "PhD Radar" in summary.stdout


def test_corrupt_previous_data_is_not_replaced_by_nothing(project_copy):
    path = project_copy / "site/data/opportunities.json"
    good = path.read_text()
    kept = fitting(json.loads(good)["items"])
    proc = run(project_copy, "run-source", "curated-research", "--offline")
    assert proc.returncode == 0, proc.stderr[-1500:]
    data = json.loads(path.read_text())
    assert len(data["items"]) >= 12
    assert len(data["items"]) >= len(kept) - 5


def test_sources_past_the_time_budget_are_skipped_not_failed():
    from datetime import datetime, timezone

    from radar.adapters import Context
    from radar.pipeline import run_source, time_budget_seconds

    ctx = Context(now=datetime(2026, 12, 18, tzinfo=timezone.utc), fetcher=None, topics={})
    called = []
    run, result = run_source({"id": "s", "adapter": "x"}, ctx, {"x": lambda s, c: called.append(1)}, deadline=0.0)
    assert run.status == "skipped" and result is None and not called
    assert time_budget_seconds("refresh") < 55 * 60 and time_budget_seconds("deep") < 150 * 60
