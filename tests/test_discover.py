"""Autonomous source discovery and grant recruitment evidence."""
from radar.discover import candidates, link_recruitment, update_discovered

REGISTRY = [{"id": "uni-uva", "name": "University of Amsterdam", "institution": "University of Amsterdam"}]
COUNTRIES = {"NL": {}, "DE": {}, "GB": {}, "DK": {}}


def test_new_institutions_become_candidates_known_ones_do_not():
    opps = [{"id": "o1", "institution": "Erasmus University Rotterdam", "country": "NL", "relevance": {"score": 12}},
            {"id": "o2", "institution": "University of Amsterdam", "country": "NL", "relevance": {"score": 12}},
            {"id": "o3", "institution": "Somewhere Abroad University", "country": "BR", "relevance": {"score": 12}}]
    grants = [{"id": "g1", "institution": "WZB Berlin Social Science Center", "country": "DE", "relevance": 20}]
    names = [c["name"] for c in candidates(opps, grants, [], [], REGISTRY, COUNTRIES)]
    assert names[0] == "WZB Berlin Social Science Center"  # grant hosts weigh more
    assert "Erasmus University Rotterdam" in names
    assert "University of Amsterdam" not in names and "Somewhere Abroad University" not in names


def test_additions_are_capped_and_failing_sources_switched_off(now):
    cands = [{"name": f"Example University {i}", "country": "NL", "reasons": ["test"], "refs": [], "weight": 1} for i in range(10)]
    entries, added = update_discovered([], cands, {}, now, limit=3)
    assert len(added) == 3 and all(e["adapter"] == "auto_discover" and e["status_hint"] == "auto_added" for e in entries)
    health = {entries[0]["id"]: {"consecutive_failures": 6}}
    entries2, added2 = update_discovered(entries, cands, health, now, limit=3)
    assert entries2[0]["enabled"] is False and len(entries2) == 6
    assert len({e["id"] for e in entries2}) == 6  # no duplicates on later runs


def test_recruitment_needs_an_advert_that_names_the_grant(now):
    grants = [{"id": "g", "acronym": "PAY4PLAY", "pi": "Blake Hallinan", "institution": "Aarhus University", "recruitment": {"status": "predicted"}}]
    unrelated = [{"id": "o", "status": "open", "title": "PhD in media studies", "institution": "Aarhus University", "description": "Platforms."}]
    assert link_recruitment(grants, unrelated, now)[0]["recruitment"]["status"] == "predicted"
    other_inst = [{"id": "o", "status": "open", "title": "PhD with Hallinan", "institution": "Elsewhere University", "description": ""}]
    assert link_recruitment(grants, other_inst, now)[0]["recruitment"]["status"] == "predicted"
    named = [{"id": "o9", "status": "open", "title": "PhD position in the ERC project PAY4PLAY", "institution": "Aarhus University",
              "application": {"vacancy_url": "https://au.dk/x"}}]
    rec = link_recruitment(grants, named, now)[0]["recruitment"]
    assert rec["status"] == "confirmed" and rec["evidence"]["opportunity_id"] == "o9"
    closed = [{**named[0], "status": "expired"}]
    assert link_recruitment(grants, closed, now)[0]["recruitment"]["status"] == "predicted"
