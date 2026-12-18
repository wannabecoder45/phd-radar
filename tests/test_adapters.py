"""Adapters run against saved pages, so they can be tested without the network."""
from radar.adapters import Context
from radar.adapters.feeds import html_links, json_api, page_watch, rss
from radar.normalize import from_raw

from conftest import FIXTURES


def ctx(fetcher, now, topics, **kw):
    return Context(now=now, fetcher=fetcher, topics=topics, **kw)


def test_rss_reads_items_and_follows_only_phd_links(fake_fetcher, now, topics, countries):
    f = fake_fetcher({"https://jobs.uni.test/rss": (FIXTURES / "feed.xml").read_text(),
                      "https://jobs.uni.test/vacancy/101": (FIXTURES / "detail.html").read_text()})
    src = {"id": "uni-rss", "name": "Uni", "url": "https://jobs.uni.test/rss", "country": "NL", "institution": "Test University", "follow_details": True}
    res = rss(src, ctx(f, now, topics))
    assert len(res.items) == 2
    followed = [c[0] for c in f.calls if "vacancy" in c[0]]
    assert followed == ["https://jobs.uni.test/vacancy/101"]
    recs = [from_raw(i, src, now, topics, countries) for i in res.items]
    kept = [r for r in recs if r]
    assert len(kept) == 1 and kept[0]["institution"] == "Test University"


def test_follow_skips_known_links(fake_fetcher, now, topics):
    f = fake_fetcher({"https://jobs.uni.test/rss": (FIXTURES / "feed.xml").read_text()})
    src = {"id": "uni-rss", "name": "Uni", "url": "https://jobs.uni.test/rss", "follow_details": True}
    res = rss(src, ctx(f, now, topics, seen_urls={"https://jobs.uni.test/vacancy/101"}))
    assert res.items[0].get("already_known") is True
    assert len(f.calls) == 1


def test_html_links_harvests_phd_links(fake_fetcher, now, topics):
    f = fake_fetcher({"https://uni.test/jobs": (FIXTURES / "listing.html").read_text()})
    src = {"id": "uni-html", "name": "Uni", "url": "https://uni.test/jobs"}
    res = html_links(src, ctx(f, now, topics))
    urls = {i["url"] for i in res.items}
    assert "https://uni.test/vacancies/phd-platform-governance" in urls
    assert "https://elsewhere.test/doctoral-researcher-misinformation" in urls
    assert not any("lecturer" in u for u in urls)


def test_json_api_maps_fields(fake_fetcher, now, topics):
    f = fake_fetcher({"https://nordmedia.test/wp-json/wp/v2/vacant-positions": (FIXTURES / "wp.json").read_text()})
    src = {"id": "nm", "name": "NordMedia", "url": "https://nordmedia.test/wp-json/wp/v2/vacant-positions",
           "fields": {"title": "title.rendered", "url": "link", "summary": "content.rendered", "published": "date"},
           "html_fields": ["title", "summary"]}
    res = json_api(src, ctx(f, now, topics))
    assert len(res.items) == 1 and res.items[0]["summary"].startswith("Salaried PhD position")


def test_page_watch_detects_change_and_opening(fake_fetcher, now, topics):
    src = {"id": "call", "name": "Fellowship call", "url": "https://funder.test/call", "competition_id": "comp-x"}
    first = page_watch(src, ctx(fake_fetcher({src["url"]: (FIXTURES / "call_v1.html").read_text()}), now, topics))
    item = first.items[0]
    assert item["first_check"] and not item["changed"] and not item["opening_words"]
    watch = {"call": {"fingerprint": item["fingerprint"], "dates": item["dates"]}}
    second = page_watch(src, ctx(fake_fetcher({src["url"]: (FIXTURES / "call_v2.html").read_text()}), now, topics, watch=watch))
    item2 = second.items[0]
    assert item2["changed"] and item2["opening_words"]
    assert "2027-03-02" in item2["new_dates"]
