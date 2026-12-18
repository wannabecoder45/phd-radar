"""The polite fetcher: robots.txt, rate limits, retries, bot checks and caching. No network is used."""
import pytest

from radar.http import FetchError, PoliteFetcher


class Clock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s

    def now(self):
        return self.t


def make(session, tmp_path=None, **kw):
    clock = Clock()
    f = PoliteFetcher(user_agent="PhDRadarTest/1.0 (+https://example.org)", session=session, sleep=clock.sleep,
                      clock=clock.now, cache_dir=tmp_path, **kw)
    return f, clock


def test_robots_disallow_is_respected(fake_session, fake_response):
    s = fake_session({"https://a.test/robots.txt": fake_response(200, "User-agent: *\nDisallow: /private\n"),
                      "https://a.test/jobs": fake_response(200, "<html>ok</html>")})
    f, _ = make(s)
    assert f.get("https://a.test/jobs").status == 200
    with pytest.raises(FetchError) as e:
        f.get("https://a.test/private/page")
    assert e.value.kind == "robots"


def test_robots_server_error_means_disallow(fake_session, fake_response):
    s = fake_session({"https://b.test/robots.txt": fake_response(503, "down")})
    f, _ = make(s)
    assert f.allowed("https://b.test/anything") is False


def test_missing_robots_allows(fake_session, fake_response):
    s = fake_session({"https://c.test/robots.txt": fake_response(404, ""), "https://c.test/x": fake_response(200, "fine")})
    f, _ = make(s)
    assert f.get("https://c.test/x").text == "fine"


def test_crawl_delay_and_per_host_spacing(fake_session, fake_response):
    s = fake_session({"https://d.test/robots.txt": fake_response(200, "User-agent: *\nCrawl-delay: 10\n"),
                      "https://d.test/": fake_response(200, "page")})
    f, clock = make(s, min_delay=3.0)
    f.get("https://d.test/1")
    f.get("https://d.test/2")
    assert any(abs(x - 10.0) < 0.01 for x in clock.sleeps)


def test_429_retries_with_retry_after(fake_session, fake_response):
    s = fake_session({"https://e.test/robots.txt": fake_response(404, ""),
                      "https://e.test/feed": [fake_response(429, "slow down", {"Retry-After": "7"}), fake_response(200, "ok")]})
    f, clock = make(s)
    assert f.get("https://e.test/feed").text == "ok"
    assert 7.0 in clock.sleeps
    assert f.stats["retries"] == 1


def test_bot_check_is_reported_not_bypassed(fake_session, fake_response):
    page = "<html><title>Just a moment...</title><div id='challenge-form'>Checking your browser</div></html>"
    s = fake_session({"https://f.test/robots.txt": fake_response(404, ""), "https://f.test/x": fake_response(403, page, {"cf-mitigated": "challenge"})})
    f, _ = make(s)
    with pytest.raises(FetchError) as e:
        f.get("https://f.test/x")
    assert e.value.kind == "blocked"
    assert len([c for c in s.calls if c[1] == "https://f.test/x"]) == 1  # no retry against a bot check


def test_conditional_requests_use_the_cache(fake_session, fake_response, tmp_path):
    s = fake_session({"https://g.test/robots.txt": fake_response(404, ""),
                      "https://g.test/feed": [fake_response(200, "v1", {"ETag": '"abc"'}), fake_response(304, "")]})
    f, _ = make(s, tmp_path)
    assert f.get("https://g.test/feed").text == "v1"
    second = f.get("https://g.test/feed")
    assert second.text == "v1" and second.from_cache
    assert s.calls[-1][2].get("If-None-Match") == '"abc"'


def test_offline_mode_makes_no_requests(fake_session):
    s = fake_session({})
    f, _ = make(s, offline=True)
    with pytest.raises(FetchError) as e:
        f.get("https://h.test/")
    assert e.value.kind == "offline" and not s.calls


def test_user_agent_is_identifying(fake_session):
    s = fake_session({})
    make(s)
    assert "PhDRadar" in s.headers["User-Agent"]
