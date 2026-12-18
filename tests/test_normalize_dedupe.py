"""Turning raw items into records, curated protection and duplicate merging."""
import copy
from datetime import timedelta

from radar.dedupe import dedupe
from radar.normalize import apply_overrides, from_curated, from_raw, status_for
from radar.util import canonical_url

SOURCE = {"id": "test-src", "name": "Test source", "category": "portal", "country": "NL"}


def raw(title="PhD candidate: AI, journalism and platform governance", url="https://www.uva.nl/en/vacancies/123?utm_source=x",
        text="Fully funded PhD position on AI in newsrooms and news organisations. Gross monthly salary EUR 2,901. "
             "Deadline: 1 March 2027.", **kw):
    return {"title": title, "url": url, "summary": text, "institution": "University of Amsterdam", **kw}


def test_canonical_url_strips_tracking():
    assert canonical_url("http://www.example.org/a/?utm_source=x&b=2&a=1#frag") == "https://example.org/a?a=1&b=2"


def test_from_raw_builds_public_record(now, topics, countries):
    rec = from_raw(raw(), SOURCE, now, topics, countries)
    assert rec["country"] == "NL" and rec["status"] == "open"
    assert rec["funding"]["class"] == "salaried"
    assert rec["dates"]["academic_deadline"]["utc"].startswith("2027-03-01")
    assert rec["verification"]["method"] == "automated"
    assert rec["id"].startswith("opp-")
    # nothing personal can be in an automated record
    assert "profile" not in rec and "notes" not in rec


def test_irrelevant_and_non_phd_items_are_dropped(now, topics, countries):
    assert from_raw(raw(title="Lecturer in Journalism", text="Must hold a PhD in journalism."), SOURCE, now, topics, countries) is None
    assert from_raw(raw(title="PhD in organic chemistry", text="Catalysis and synthesis of polymers."), SOURCE, now, topics, countries) is None


def test_expired_status(now):
    past = {"close_utc": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert status_for(past, now) == "expired"
    assert status_for({"opens": "2027-05-01"}, now) == "upcoming"
    assert status_for({}, now, "closed") == "closed"


def test_curated_record_gets_relevance_and_flags(now, topics, countries):
    cur = {"id": "cur-x", "title": "PhD studentships in Journalism and Media", "institution": "Cardiff University", "country": "GB",
           "dates": {"academic_deadline": {"local": "2027-01-08T23:59", "time_stated": False}},
           "application": {"vacancy_url": "https://www.cardiff.ac.uk/x"}, "funding": {"class": "fully_funded_international", "annual_amount": 21805},
           "verification": {"verified_at": "2026-12-18", "sources": ["https://www.cardiff.ac.uk/x"]}}
    rec = from_curated(cur, now, countries, topics)
    assert rec["curated"] is True and rec["relevance"]["score"] > 0
    assert rec["funding"]["monthly_amount"] == round(21805 / 12)
    assert rec["dates"]["academic_deadline"]["utc"] == "2027-01-08T23:59:00Z"


def test_automated_copy_merges_into_curated_by_link(now, topics, countries):
    cur = from_curated({"id": "cur-uva", "title": "PhD: AI and journalism", "institution": "University of Amsterdam", "country": "NL",
                        "application": {"vacancy_url": "https://www.uva.nl/en/vacancies/123"}, "funding": {"class": "salaried"},
                        "verification": {"verified_at": "2026-12-18"}}, now, countries, topics)
    auto = from_raw(raw(), SOURCE, now, topics, countries)
    out = dedupe([auto, cur])
    assert len(out) == 1
    assert out[0]["id"] == "cur-uva" and out[0]["curated"] is True
    assert "test-src" in out[0]["source_ids"]


def test_fuzzy_duplicates_from_two_portals_merge(now, topics, countries):
    a = from_raw(raw(), SOURCE, now, topics, countries)
    b = from_raw(raw(title="PhD Candidate: AI, Journalism & Platform Governance", url="https://www.academictransfer.com/en/jobs/999/"),
                 {**SOURCE, "id": "other-src"}, now, topics, countries)
    out = dedupe([a, b])
    assert len(out) == 1
    assert set(out[0]["source_ids"]) == {"test-src", "other-src"}


def test_different_positions_are_not_merged(now, topics, countries):
    a = from_raw(raw(), SOURCE, now, topics, countries)
    b = from_raw(raw(title="PhD candidate: misinformation and political communication on platforms",
                     url="https://www.uva.nl/en/vacancies/456"), SOURCE, now, topics, countries)
    assert len(dedupe([a, b])) == 2


def test_override_closes_a_round(now, topics, countries):
    rec = from_raw(raw(), SOURCE, now, topics, countries)
    out = apply_overrides(copy.deepcopy(rec), [{"match": "uva.nl/en/vacancies/123", "status": "closed", "note": "Round closed"}])
    assert out["status"] == "closed"
