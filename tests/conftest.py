import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from radar import config  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def now():
    return datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="session")
def topics():
    return config.topics()


@pytest.fixture(scope="session")
def countries():
    return config.countries()


class FakeResponse:
    def __init__(self, status=200, text="", headers=None, url=None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}
        self.url = url
        self.encoding = "utf-8"

    def iter_content(self, chunk_size=65536):
        data = self.text.encode("utf-8")
        for i in range(0, len(data), chunk_size):
            yield data[i:i + chunk_size]


class FakeSession:
    """Plays back scripted responses per URL; records every request."""

    def __init__(self, routes):
        self.routes = {k: list(v) if isinstance(v, list) else [v] for k, v in routes.items()}
        self.calls = []
        self.headers = {}

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs.get("headers") or {}))
        for key, responses in self.routes.items():
            if url.startswith(key):
                resp = responses.pop(0) if len(responses) > 1 else responses[0]
                if isinstance(resp, Exception):
                    raise resp
                if resp.url is None:
                    resp.url = url
                return resp
        return FakeResponse(404, "not found", url=url)


class FakeFetcher:
    """Minimal stand-in for PoliteFetcher used by adapter tests."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []
        self.stats = {"requests": 0, "cache_hits": 0, "retries": 0, "robots_blocked": 0}

    def get(self, url, *, params=None, headers=None, **_):
        from radar.http import FetchResult

        self.calls.append((url, params))
        key = url if not params else url + "?" + "&".join(f"{k}={v}" for k, v in params.items())
        text = self.pages.get(key, self.pages.get(url))
        if text is None:
            from radar.http import FetchError

            raise FetchError("http_4xx", "HTTP 404", status=404, url=url)
        return FetchResult(url, url, 200, text, {}, False, 0.01)


@pytest.fixture
def fake_session():
    return FakeSession


@pytest.fixture
def fake_response():
    return FakeResponse


@pytest.fixture
def fake_fetcher():
    return FakeFetcher
