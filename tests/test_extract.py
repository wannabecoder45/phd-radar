"""Deadline, time zone, funding and requirement extraction."""
from radar.extract import (classify_funding, detect_country, extract_deadlines, extract_requirements, extract_start,
                           find_dates, is_phd, relevance, to_utc)

UK_ADVERT = ("The closing date for applications is 12 January 2027 at 17:00 (UK time). The studentship covers tuition fees "
             "at the international rate and a stipend of £21,805 per year for 3.5 years. Open to UK and international "
             "applicants. Applicants should normally have a 2:1 or a master's degree with merit. Start date: 1 October 2027.")
NL_ADVERT = ("We offer a full-time position as PhD candidate for 4 years. Gross monthly salary of € 2,901 in the first year "
             "rising to € 3,707. The application deadline is 1 March 2027 (23:59 CET).")


def test_uk_deadline_with_time_and_zone():
    d = extract_deadlines(UK_ADVERT, "Europe/London")["academic_deadline"]
    assert d["local"] == "2027-01-12T17:00"
    assert d["utc"] == "2027-01-12T17:00:00Z"  # GMT in January
    assert d["time_stated"] is True


def test_cet_deadline_converted_to_utc():
    d = extract_deadlines(NL_ADVERT, "Europe/Amsterdam")["academic_deadline"]
    assert d["utc"] == "2027-03-01T22:59:00Z"


def test_daylight_saving_boundaries():
    # EU clocks go forward on 28 March 2027 and back on 31 October 2027.
    assert to_utc("2027-03-27T17:00", "Europe/Amsterdam") == "2027-03-27T16:00:00Z"
    assert to_utc("2027-03-28T17:00", "Europe/Amsterdam") == "2027-03-28T15:00:00Z"
    assert to_utc("2027-10-31T12:00", "Europe/London") == "2027-10-31T12:00:00Z"
    assert to_utc("2027-06-01T12:00", "Europe/London") == "2027-06-01T11:00:00Z"
    assert to_utc("2027-01-15T14:00", "Europe/Rome") == "2027-01-15T13:00:00Z"


def test_date_formats():
    found = {d.isoformat() for d, _, _ in find_dates("Deadline: 2027-02-08. Interviews 3 March 2027 and March 15, 2027; start 01.09.2027")}
    assert {"2027-02-08", "2027-03-03", "2027-03-15", "2027-09-01"} <= found


def test_funding_deadline_is_kept_apart_from_academic_deadline():
    text = ("Apply for admission by 3 December 2026. The funding deadline is 13 January 2027 at 17:00. "
            "Application deadline: 27 May 2027.")
    out = extract_deadlines(text, "Europe/London")
    assert out["funding_deadline"]["local"].startswith("2027-01-13")
    assert out["academic_deadline"]["local"].startswith("2027-05-27") or out["academic_deadline"]["local"].startswith("2026-12-03")


def test_start_date():
    assert extract_start(UK_ADVERT)["date"] == "2027-10-01"
    assert extract_start("Start date: as soon as possible")["asap"] is True


def test_uk_studentship_classification():
    f = classify_funding(UK_ADVERT, "GB")
    assert f["class"] == "fully_funded_international"
    assert f["annual_amount"] == 21805 and f["currency"] == "GBP"
    assert f["international_eligible"] is True
    assert f["international_fees_covered"] is True


def test_salary_range_uses_starting_figure():
    f = classify_funding(NL_ADVERT, "NL")
    assert f["class"] == "salaried"
    assert f["annual_amount"] == 2901 * 12
    assert "starting figure" in f["amount_basis"]


def test_allowances_are_not_taken_as_pay():
    text = "MSCA doctoral candidate, employed for 36 months. Living allowance of EUR 3,400 per month plus a mobility allowance of EUR 600 per month."
    f = classify_funding(text, "NL")
    assert f["class"] == "salaried" and f["annual_amount"] == 40800 and f["mobility_rule"] == "msca"


def test_jobs_ac_uk_salary_label_is_not_employment():
    text = "Salary: Fully funded studentship covering UK fees and a tax-free stipend of £20,780. UK students only."
    f = classify_funding(text, "GB")
    assert f["class"] != "salaried"
    assert f["international_eligible"] is False


def test_fee_amounts_are_not_stipends():
    text = "Tuition fees of £28,000 per year are payable by international students. This project is self-funded."
    f = classify_funding(text, "GB")
    assert f["class"] == "self_funded"
    assert f["annual_amount"] in (None, 0) or f["annual_amount"] != 28000


def test_requirements_soft_upper_second_with_masters_alternative():
    r = extract_requirements(UK_ADVERT)
    assert r["min_ug"]["level"] == "2:1"
    assert r["min_ug"]["compulsory"] is False
    assert r["masters_can_supersede_ug"] is True


def test_requirements_compulsory_and_languages():
    text = ("Candidates must hold a master's degree with at least 120 ECTS credits and a thesis of 30 ECTS. "
            "Fluency in Dutch is required. IELTS 7.0 or equivalent.")
    r = extract_requirements(text)
    assert r.get("masters_required") is True
    assert any(l["language"] == "Dutch" for l in r.get("other_languages", []))
    assert r.get("ielts") in (7.0, None) or r.get("english", {}).get("ielts") == 7.0


def test_is_phd_rejects_jobs_that_only_require_a_phd():
    assert is_phd("PhD candidate in Digital Journalism")
    assert not is_phd("Lecturer in Journalism", "Candidates must hold a PhD")
    assert not is_phd("Postdoctoral researcher in media", "requires a PhD")


def test_country_from_institution_not_aggregator_host():
    assert detect_country("", "https://www.jobs.ac.uk/job/ABC", "European University Institute") == "IT"
    assert detect_country("", "https://www.jobs.ac.uk/job/XYZ", "Trinity College Dublin") == "IE"


def test_relevance_scores_topic_terms(topics):
    hi = relevance("PhD position: AI and journalism in the newsroom", "Platform governance and news organisations", topics)
    lo = relevance("PhD in organic chemistry", "Catalysis and synthesis", topics)
    assert hi["score"] >= 10 > lo["score"]


def test_page_furniture_does_not_make_an_advert_relevant(topics):
    footer = "Information for journalists. Follow us on social media. Subscribe to our newsletter. Privacy policy."
    rel = relevance("PhD position on reference processing in autism", "A project in psycholinguistics. " + footer, topics)
    assert rel["score"] < 5


def test_weak_words_alone_are_not_enough(topics):
    rel = relevance("PhD candidate in Operations Management", "Online platforms and democratic institutions in supply chains.", topics)
    assert rel["score"] < 5
    rel2 = relevance("PhD position: platform governance", "Online platforms and democratic institutions.", topics)
    assert rel2["score"] >= 10


def test_job_titles_and_menu_links_are_not_phd_positions():
    assert not is_phd("Generative AI Associate (PhD) - Flexible Hours")
    assert not is_phd("Offene Stellen")
    assert not is_phd("PhD degrees")
    assert not is_phd("Funded doctoral training programmes")
    assert is_phd("Doktorandtjänst i medie- och kommunikationsvetenskap")
    assert is_phd("PhD Studentship: AI and the newsroom")


def test_past_rounds_are_stale():
    from radar.extract import stale_title
    assert stale_title("Our current PhD Scholarships Call for 2026 is here", 2026, 12)
    assert stale_title("PhD studentship 2025 entry", 2026, 3)
    assert not stale_title("PhD studentships for 2027 entry", 2026, 12)
    assert not stale_title("Doctoral programme 2026/27", 2026, 12)
