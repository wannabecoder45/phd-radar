"""Grant predictions, the source registry and the privacy check."""
import json

from radar.grants import predict_recruitment
from radar.sources import load_registry, summary, validate_entry
from radar.validate import privacy_check, scan_text_for_private, validate_opportunity


def test_grant_prediction_is_labelled_not_a_vacancy(now):
    g = {"id": "g", "title": "X", "funder": "European Research Council", "scheme": "Starting Grant", "award_date": "2026-09"}
    r = predict_recruitment(g, now)
    assert r["status"] in ("predicted", "window_passed")
    assert r["window"]["from"] <= r["window"]["to"]
    assert r.get("evidence") in (None, "")


def test_grant_with_old_award_has_passed_window(now):
    g = {"id": "g", "title": "X", "funder": "Marie Sklodowska-Curie Actions", "scheme": "Doctoral Network", "award_date": "2023-01"}
    assert predict_recruitment(g, now)["status"] == "window_passed"


def test_registry_loads_and_counts_are_reported():
    reg = load_registry()
    s = summary(reg)
    assert s["total"] == len(reg) >= 400
    assert s["enabled"] <= s["total"]
    assert not [e for e in reg if validate_entry(e)]
    assert len({e["id"] for e in reg}) == len(reg)


def test_registry_rejects_bad_entries():
    assert validate_entry({"id": "x", "name": "X", "adapter": "nope", "url": "http://insecure.test", "category": "portal", "schedule": "daily"})


def test_privacy_scan_flags_profiles_and_contact_details():
    leaked = json.dumps({"schema": "phd-radar-profile/1", "residence_history": [], "email": "someone@gmail.com"})
    hits = scan_text_for_private(leaked, "site/data/x.json")
    assert len(hits) >= 3
    assert not scan_text_for_private('const k = "phd-radar-backup/1"; profile.residence_history', "site/assets/app.js")


def test_repository_passes_the_privacy_check():
    result = privacy_check()
    assert result["ok"], result["problems"]


def test_validate_opportunity_catches_missing_fields():
    assert validate_opportunity({"id": "x"})
