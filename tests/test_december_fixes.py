from datetime import date, datetime, timezone

import re
from bs4 import BeautifulSoup

from radar import config
from radar.adapters.feeds import jobs_ac_uk_card, outbound_official_link
from radar.dedupe import dedupe
from radar.normalize import still_fits
from radar.util import atomic_write_json, redact_personal
from radar.validate import scan_text_for_private

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


def test_personal_contact_in_an_advert_is_removed_not_fatal(tmp_path):
    rec = {"items": [{"description": "Questions: " + "some.person" + "@" + "gmail.com or +44 7911" + " 123456", "email": "jobs@uni.ac.uk"}]}
    path = tmp_path / "x.json"
    atomic_write_json(path, rec)
    text = path.read_text("utf-8")
    assert not scan_text_for_private(text, "x") and "jobs@uni.ac.uk" in text
    assert redact_personal(5) == 5


def test_jobs_ac_uk_card_without_a_year():
    html = """<div><div class=r><a href="/job/DTR322/x">AHRC PhD Studentship</a><p>AHSS</p><p>Oxford Brookes University</p>
    <p>Location: Oxford</p><p>Salary: See advert</p><p>Closes</p><p>15 Jan</p></div><div><a href="/job/DTR323/y">Another one</a></div></div>"""
    a = BeautifulSoup(html, "lxml").find("a")
    out = jobs_ac_uk_card(a, re.compile(r"jobs\.ac\.uk/job/[A-Z0-9]+/"), "https://www.jobs.ac.uk/search/", date(2026, 12, 23))
    assert out["deadline"] == "2027-01-15" and out["institution"] == "Oxford Brookes University" and out["location"] == "Oxford"


def test_brochures_and_staff_pages_are_not_the_advert():
    html = '<a href="https://www.eur.nl/en/media/2023-06-brochure-working">More information</a><a href="https://werkenbij.eur.nl/vacature/123456">Apply</a>'
    assert outbound_official_link(html, "https://www.academictransfer.com/en/jobs/1") == "https://werkenbij.eur.nl/vacature/123456"


def test_old_junk_is_rechecked():
    topics = config.topics()
    rec = lambda title, *hits: {"title": title, "description": "PhD", "relevance": {"hits": list(hits)}}
    open_hit = {"tier": "tier2", "label": "open competition in a relevant discipline", "where": "title"}
    assert not still_fits(rec("EPSRC DLA Studentship - Robust Genetic Circuits", open_hit), topics, NOW)
    assert not still_fits(rec("PhD candidate in Operations Management", {"tier": "tier2", "label": "political behaviour", "where": "text"}), topics, NOW)
    assert not still_fits(rec("PhD degrees", {"tier": "tier1", "label": "journalism and news", "where": "text"}), topics, NOW)
    assert still_fits(rec("PhD in Media and Communication", {"tier": "tier2", "label": "communication and media", "where": "title"}), topics, NOW)
    assert still_fits({**rec("Offene Stellen"), "curated": True}, topics, NOW)


def test_swedish_advert_merges_with_its_translation():
    base = {"institution": "Lund University", "country": "SE", "dates": {}, "application": {}, "link_quality": "official"}
    out = dedupe([{**base, "id": "a", "title": "Doktorand i medie- och kommunikationsvetenskap (barn och digitala medier)"},
                  {**base, "id": "b", "title": "Doctoral student in Media and Communication Studies (children and digital media)"}])
    assert len(out) == 1


def test_years_old_notices_are_not_open():
    from radar.normalize import from_raw, out_of_date
    raw = {"title": "PhD position in media studies", "url": "https://ecrea.eu/page-18206/9072616", "published": "Tue, 07 Jul 2020 10:00:00 GMT",
           "summary": "PhD position in media studies and journalism, salary."}
    src = {"id": "x", "name": "ECREA"}
    assert from_raw(raw, src, NOW, config.topics(), config.countries()) is None
    fresh = {**raw, "published": "Tue, 15 Dec 2026 10:00:00 GMT"}
    assert from_raw(fresh, src, NOW, config.topics(), config.countries())
    assert from_raw({**fresh, "title": "ECREA webinar: publishing for PhD students in media studies"}, src, NOW, config.topics(), config.countries()) is None
    assert not out_of_date("2020-01-01T00:00:00Z", "2027-02-01T00:00:00Z", NOW)


def test_lunds_universitet_is_lund_university():
    base = {"country": "SE", "dates": {}, "application": {}, "link_quality": "official"}
    out = dedupe([{**base, "id": "a", "institution": "Lunds Universitet", "title": "Doktorand i medie- och kommunikationsvetenskap (barn och digitala medier)"},
                  {**base, "id": "b", "institution": "Lund University", "title": "Doctoral student in Media and Communication Studies (children and digital media)"}])
    assert len(out) == 1


def test_university_menu_pages_are_not_positions():
    from radar.normalize import from_raw
    src = {"id": "wide-x", "name": "X University", "adapter": "auto_discover", "country": "DE"}
    raw = lambda title: {"title": title, "url": "https://x.de/jobs/12345", "text": "PhD funding for journalism, media and communication research on platform governance. Studentship."}
    get = lambda title: from_raw(raw(title), src, NOW, config.topics(), config.countries())
    for junk in ("PhD Home Current PhD-Students Prospective PhD Students", "Doctoral Training Centres", "Unsere Stipendiat*innen",
                 "Bewerbungszeitr\u00e4ume f\u00fcr Master- und PhD-Studieng\u00e4nge", "PhD position in Cardiac Surgery"):
        assert get(junk) is None, junk
    assert get("PhD position in Platform Governance")
