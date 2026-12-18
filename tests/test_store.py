"""Merging runs safely: no data loss on failure, closure detection, expiry, archiving and guards."""
from datetime import timedelta

import pytest

from radar.store import DegradedRun, guard_counts, merge_opportunities, merge_simple, snapshot
from radar.util import iso


def rec(rid, *, src="src-a", deadline="2027-03-01T17:00:00Z", status="open", curated=False, title=None, **kw):
    r = {"id": rid, "title": title or f"PhD position {rid}", "status": status, "source_ids": [src],
         "dates": {"close_utc": deadline, "academic_deadline": {"utc": deadline}} if deadline else {},
         "funding": {"class": "salaried"}, "requirements": {}}
    if curated:
        r["curated"] = True
        r["source_ids"] = ["curated-research"]
    r.update(kw)
    return r


def test_new_records_get_first_seen_and_event(now):
    active, archived, events = merge_opportunities([], [rec("a")], {"src-a": "ok"}, now)
    assert active[0]["first_seen"] == iso(now)
    assert [e["type"] for e in events] == ["new"]


def test_closed_on_arrival_is_archived_without_new_event(now):
    active, archived, events = merge_opportunities([], [rec("a", status="closed")], {"src-a": "ok"}, now)
    assert not active and archived[0]["id"] == "a"
    assert not [e for e in events if e["type"] == "new"]


def test_failed_source_keeps_its_records(now):
    existing, _, _ = merge_opportunities([], [rec("a"), rec("b")], {"src-a": "ok"}, now)
    later = now + timedelta(hours=6)
    active, _, _ = merge_opportunities(existing, [], {"src-a": "failed"}, later)
    assert {r["id"] for r in active} == {"a", "b"}
    assert all(r.get("missing_runs", 0) == 0 for r in active)


def test_missing_from_a_working_source_is_flagged_after_three_runs(now):
    existing, _, _ = merge_opportunities([], [rec("a"), rec("b")], {"src-a": "ok"}, now)
    state = existing
    events_all = []
    for i in range(1, 4):
        state, _, events = merge_opportunities(state, [rec("a")], {"src-a": "ok"}, now + timedelta(hours=6 * i))
        events_all += events
    b = next(r for r in state if r["id"] == "b")
    assert b["status"] == "possibly_closed"
    assert any(e["type"] == "possibly_closed" and e["id"] == "b" for e in events_all)


def test_degraded_run_does_not_count_missing(now):
    existing, _, _ = merge_opportunities([], [rec("a"), rec("b")], {"src-a": "ok"}, now)
    state = existing
    for i in range(1, 5):
        state, _, _ = merge_opportunities(state, [rec("a")], {"src-a": "ok"}, now + timedelta(hours=6 * i), degraded=True)
    assert next(r for r in state if r["id"] == "b")["status"] == "open"


def test_curated_records_are_never_overwritten_or_dropped(now):
    cur = rec("cur-1", curated=True, title="Checked by hand")
    existing, _, _ = merge_opportunities([], [cur], {}, now)
    auto_copy = rec("cur-1", src="src-a", title="Scraped title")
    active, _, _ = merge_opportunities(existing, [auto_copy], {"src-a": "ok"}, now + timedelta(hours=6))
    assert active[0]["title"] == "Checked by hand"
    assert "src-a" in active[0]["source_ids"]
    for i in range(2, 6):
        active, _, _ = merge_opportunities(active, [], {"src-a": "ok"}, now + timedelta(hours=6 * i))
    assert active[0]["status"] == "open"


def test_material_change_is_logged(now):
    existing, _, _ = merge_opportunities([], [rec("a")], {"src-a": "ok"}, now)
    changed = rec("a", deadline="2027-03-15T17:00:00Z")
    active, _, events = merge_opportunities(existing, [changed], {"src-a": "ok"}, now + timedelta(hours=6))
    ev = [e for e in events if e["type"] == "changed"]
    assert ev and any(f.startswith("dates") for f in ev[0]["fields"])
    assert active[0]["changes"][-1]["summary"].startswith("Changed")


def test_expiry_and_archive_after_grace_period(now):
    soon = iso(now + timedelta(days=1))
    existing, _, _ = merge_opportunities([], [rec("a", deadline=soon)], {"src-a": "ok"}, now)
    active, archived, events = merge_opportunities(existing, [rec("a", deadline=soon)], {"src-a": "ok"}, now + timedelta(days=2))
    assert active[0]["status"] == "expired" and any(e["type"] == "expired" for e in events)
    active, archived, _ = merge_opportunities(active, [rec("a", deadline=soon)], {"src-a": "ok"}, now + timedelta(days=10))
    assert not active and archived[0]["id"] == "a" and archived[0]["archived_at"]


def test_guard_refuses_a_collapse():
    guard_counts(100, 90)
    guard_counts(10, 0)  # too small a baseline to judge
    with pytest.raises(DegradedRun):
        guard_counts(100, 12)
    guard_counts(100, 30, legit_drop=40)  # expected expiries lower the baseline


def test_merge_simple_never_drops(now):
    out = merge_simple([{"id": "g1", "title": "Old", "pi": "A"}], [{"id": "g2", "title": "New"}], now)
    assert {r["id"] for r in out} == {"g1", "g2"}
    out = merge_simple(out, [{"id": "g1", "title": "Old", "pi": ""}], now)
    assert next(r for r in out if r["id"] == "g1")["pi"] == "A"  # empty values do not erase known ones


def test_snapshots_are_weekly(tmp_path, now):
    first = snapshot(tmp_path, [{"id": "a"}], now)
    second = snapshot(tmp_path, [{"id": "a"}], now + timedelta(days=3))
    third = snapshot(tmp_path, [{"id": "a"}], now + timedelta(days=8))
    assert first and second is None and third
    assert len(list(tmp_path.glob("*.json.gz"))) == 2


def test_still_listed_links_count_as_seen_and_rejected_ones_are_dropped(now):
    a = rec("a", application={"vacancy_url": "https://uni.test/jobs/1"})
    b = rec("b", application={"vacancy_url": "https://uni.test/jobs/2"})
    existing, _, _ = merge_opportunities([], [a, b], {"src-a": "ok"}, now)
    for i in range(1, 5):
        existing, _, _ = merge_opportunities(existing, [], {"src-a": "ok"}, now + timedelta(hours=6 * i),
                                             still_listed={"https://uni.test/jobs/1"})
    by_id = {r["id"]: r for r in existing}
    assert by_id["a"]["status"] == "open" and by_id["a"]["missing_runs"] == 0
    assert by_id["b"]["status"] == "possibly_closed"
    active, _, _ = merge_opportunities(existing, [], {"src-a": "ok"}, now + timedelta(days=2), rejected={"https://uni.test/jobs/2"})
    assert {r["id"] for r in active} == {"a"}


def test_curated_records_are_never_dropped_by_rules(now):
    cur = rec("cur-1", curated=True, application={"vacancy_url": "https://uni.test/jobs/9"})
    existing, _, _ = merge_opportunities([], [cur], {}, now)
    active, _, _ = merge_opportunities(existing, [], {"src-a": "ok"}, now, rejected={"https://uni.test/jobs/9"})
    assert active[0]["id"] == "cur-1"
