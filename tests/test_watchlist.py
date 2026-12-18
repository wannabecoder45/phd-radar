"""Watchlist import: section detection, preserved IDs, privacy split, no duplicates on re-import."""
import json

from radar.watchlist import import_watchlist, parse_markdown

from conftest import FIXTURES

TEXT = (FIXTURES / "watchlist_sample.md").read_text()


def test_sections_are_classified():
    kinds = [s["key"] for s in parse_markdown(TEXT)]
    for k in ("groups", "grants", "vacancies", "relationships", "reminders", "proposals"):
        assert k in kinds


def test_import_preserves_ids_and_splits_private_from_public(now):
    private, public, report = import_watchlist(TEXT, now)
    legacy = {r["legacy_id"] for r in private["groups"]}
    assert {"G-01", "G-02"} <= legacy
    assert report["preserved_ids"] >= 4
    blob = json.dumps(public)
    assert "friendly" not in blob and "a.person@example.test" not in blob
    assert "Suggested applying" not in blob and "referees" not in blob
    assert "Suggested applying" in json.dumps(private)


def test_historical_vacancies_are_never_open(now):
    _, public, _ = import_watchlist(TEXT, now)
    assert public["opportunities"] and all(o["status"] == "historical" for o in public["opportunities"])


def test_reimport_updates_without_duplicates(now):
    private, public, _ = import_watchlist(TEXT, now)
    private2, public2, report2 = import_watchlist(TEXT, now, private, public)
    assert len(private2["groups"]) == len(private["groups"])
    assert len(public2["grants"]) == len(public["grants"])
    assert report2["new"] == 0 and report2["updated"] > 0


def test_grants_from_watchlist_are_predictions(now):
    _, public, _ = import_watchlist(TEXT, now)
    assert all(g["recruitment"]["status"] == "predicted" for g in public["grants"])
