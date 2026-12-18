"""Polite HTTP fetching: robots.txt, per-host rate limits, retries, conditional caching.

Rules this module enforces:
- robots.txt is read once per host and obeyed (including Crawl-delay, capped at 30 seconds).
- Requests to the same host are spaced by at least `min_delay` seconds, across threads.
- 429 and 5xx responses are retried with exponential backoff, honouring Retry-After.
- Bot-protection pages (CAPTCHA, challenge pages) are reported as 'blocked' and never bypassed.
- Authentication is never attempted.
"""
from __future__ import annotations

import gzip
import json
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib import robotparser
from urllib.parse import urlsplit

import requests

from .util import now_utc, sha1

BLOCK_MARKERS = (
    "cf-chl-", "challenge-platform", "just a moment...", "attention required! | cloudflare",
    "please verify you are a human", "are you a robot", "captcha-delivery", "px-captcha",
    "request unsuccessful. incapsula", "datadome", "access denied</title>",
)


class FetchError(Exception):
    """A failed fetch with a machine-readable kind: network, timeout, http_4xx, http_5xx, robots, blocked, offline, too_large."""

    def __init__(self, kind: str, message: str, *, status: int | None = None, url: str | None = None):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.url = url

    def __str__(self) -> str:  # pragma: no cover - formatting only
        base = super().__str__()
        return f"{self.kind}: {base}" + (f" ({self.url})" if self.url else "")


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    text: str
    headers: dict
    from_cache: bool = False
    elapsed: float = 0.0

    def json(self) -> Any:
        return json.loads(self.text)


class HttpCache:
    """ETag / Last-Modified cache so unchanged pages cost a 304 instead of a full download."""

    def __init__(self, directory: Path, max_age_days: int = 30):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.dir / "index.json"
        self.max_age = max_age_days * 86400
        self._lock = threading.Lock()
        try:
            self.index = json.loads(self.index_path.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.index = {}

    def get(self, url: str) -> dict | None:
        with self._lock:
            entry = self.index.get(url)
        if not entry:
            return None
        body_path = self.dir / entry["file"]
        try:
            with gzip.open(body_path, "rt", encoding="utf-8") as fh:
                return {**entry, "text": fh.read()}
        except (FileNotFoundError, OSError):
            return None

    def put(self, url: str, text: str, headers: dict) -> None:
        etag = headers.get("ETag") or headers.get("etag")
        modified = headers.get("Last-Modified") or headers.get("last-modified")
        if not etag and not modified:
            return
        name = sha1(url, 20) + ".gz"
        with gzip.open(self.dir / name, "wt", encoding="utf-8") as fh:
            fh.write(text)
        with self._lock:
            self.index[url] = {"file": name, "etag": etag, "last_modified": modified, "ts": time.time()}

    def save(self) -> None:
        cutoff = time.time() - self.max_age
        with self._lock:
            stale = [u for u, e in self.index.items() if e.get("ts", 0) < cutoff]
            for url in stale:
                entry = self.index.pop(url)
                try:
                    (self.dir / entry["file"]).unlink()
                except FileNotFoundError:
                    pass
            self.index_path.write_text(json.dumps(self.index), "utf-8")


@dataclass
class PoliteFetcher:
    user_agent: str
    cache_dir: Path | None = None
    min_delay: float = 3.0
    timeout: float = 25.0
    max_retries: int = 3
    respect_robots: bool = True
    max_bytes: int = 6_000_000
    offline: bool = False
    session: Any = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    stats: dict = field(default_factory=lambda: {"requests": 0, "cache_hits": 0, "retries": 0, "robots_blocked": 0})

    def __post_init__(self) -> None:
        if self.session is None:
            self.session = requests.Session()
        try:
            self.session.headers.update({"User-Agent": self.user_agent, "Accept-Language": "en-GB,en;q=0.8"})
        except AttributeError:
            pass
        self._locks: dict[str, threading.Lock] = {}
        self._last: dict[str, float] = {}
        self._delay: dict[str, float] = {}
        self._robots: dict[str, robotparser.RobotFileParser | None] = {}
        self._global = threading.Lock()
        self.cache = HttpCache(self.cache_dir) if self.cache_dir else None

    # -- rate limiting -------------------------------------------------
    def _host_lock(self, host: str) -> threading.Lock:
        with self._global:
            if host not in self._locks:
                self._locks[host] = threading.Lock()
            return self._locks[host]

    def _wait_turn(self, host: str) -> None:
        delay = max(self.min_delay, self._delay.get(host, 0.0))
        last = self._last.get(host)
        if last is not None:
            gap = self.clock() - last
            if gap < delay:
                self.sleep(delay - gap)
        self._last[host] = self.clock()

    # -- robots.txt ----------------------------------------------------
    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urlsplit(url)
        host = parts.netloc.lower()
        if host not in self._robots:
            self._robots[host] = self._load_robots(parts.scheme or "https", host)
        parser = self._robots[host]
        if parser is None:
            return True
        return parser.can_fetch(self.user_agent, url)

    def _load_robots(self, scheme: str, host: str) -> robotparser.RobotFileParser | None:
        robots_url = f"{scheme}://{host}/robots.txt"
        lock = self._host_lock(host)
        with lock:
            self._wait_turn(host)
            try:
                resp = self.session.request("GET", robots_url, timeout=15, allow_redirects=True)
            except requests.Timeout as exc:
                raise FetchError("timeout", "robots.txt timed out", url=robots_url) from exc
            except requests.RequestException as exc:
                raise FetchError("network", f"could not reach host ({type(exc).__name__})", url=robots_url) from exc
        self.stats["requests"] += 1
        parser = robotparser.RobotFileParser()
        status = getattr(resp, "status_code", 0)
        if status >= 500:
            parser.disallow_all = True  # RFC 9309: server error means assume full disallow
        elif status >= 400:
            return None  # no robots.txt: everything allowed
        else:
            parser.parse((getattr(resp, "text", "") or "").splitlines())
            delay = parser.crawl_delay(self.user_agent) or parser.crawl_delay("*")
            if delay:
                self._delay[host] = min(float(delay), 30.0)
        return parser

    # -- fetching ------------------------------------------------------
    def get(self, url: str, *, params: dict | None = None, headers: dict | None = None, method: str = "GET",
            json_body: Any = None, use_cache: bool = True, check_robots: bool = True,
            timeout: float | None = None, max_bytes: int | None = None) -> FetchResult:
        """timeout and max_bytes override the fetcher's defaults for one request (slow APIs, large feeds)."""
        timeout = float(timeout or self.timeout)
        if self.offline:
            raise FetchError("offline", "offline mode: network requests are disabled", url=url)
        prepared = requests.Request(method, url, params=params).prepare()
        full_url = prepared.url
        host = urlsplit(full_url).netloc.lower()
        if check_robots and not self.allowed(full_url):
            self.stats["robots_blocked"] += 1
            raise FetchError("robots", "disallowed by robots.txt", url=full_url)

        cached = self.cache.get(full_url) if (self.cache and use_cache and method == "GET") else None
        req_headers = dict(headers or {})
        if cached:
            if cached.get("etag"):
                req_headers["If-None-Match"] = cached["etag"]
            if cached.get("last_modified"):
                req_headers["If-Modified-Since"] = cached["last_modified"]

        last_error: FetchError | None = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                self.stats["retries"] += 1
            lock = self._host_lock(host)
            with lock:
                self._wait_turn(host)
                started = self.clock()
                try:
                    resp = self.session.request(method, full_url, headers=req_headers, json=json_body,
                                                timeout=timeout, allow_redirects=True, stream=True)
                except requests.Timeout:
                    last_error = FetchError("timeout", f"no response within {timeout:.0f}s", url=full_url)
                    resp = None
                except requests.RequestException as exc:
                    last_error = FetchError("network", f"connection failed ({type(exc).__name__})", url=full_url)
                    resp = None
            self.stats["requests"] += 1
            if resp is None:
                self._backoff(attempt, None)
                continue

            status = resp.status_code
            if status == 304 and cached:
                self.stats["cache_hits"] += 1
                return FetchResult(full_url, full_url, 200, cached["text"], dict(resp.headers), True, self.clock() - started)
            if status == 429 or status >= 500:
                last_error = FetchError("http_5xx" if status >= 500 else "http_4xx", f"HTTP {status}", status=status, url=full_url)
                self._backoff(attempt, resp.headers.get("Retry-After"))
                continue

            text = self._read(resp, full_url, max_bytes or self.max_bytes)
            lowered = text[:6000].lower()
            mitigated = (resp.headers.get("cf-mitigated") or "").lower() == "challenge"
            if mitigated or (status in (401, 403, 503) and any(m in lowered for m in BLOCK_MARKERS)):
                raise FetchError("blocked", "the site served a bot check; PhD Radar does not bypass it", status=status, url=full_url)
            if 400 <= status < 500:
                kind = "blocked" if status in (401, 403) else "http_4xx"
                raise FetchError(kind, f"HTTP {status}", status=status, url=full_url)
            if status == 200 and any(m in lowered for m in BLOCK_MARKERS[:4]):
                raise FetchError("blocked", "the site served a challenge page; not bypassed", status=status, url=full_url)
            if self.cache and method == "GET":
                self.cache.put(full_url, text, dict(resp.headers))
            final = getattr(resp, "url", full_url) or full_url
            return FetchResult(full_url, final, status, text, dict(resp.headers), False, self.clock() - started)

        assert last_error is not None
        raise last_error

    def _read(self, resp: Any, url: str, limit: int | None = None) -> str:
        limit = int(limit or self.max_bytes)
        chunks: list[bytes] = []
        size = 0
        iterator = getattr(resp, "iter_content", None)
        if iterator is None:
            return getattr(resp, "text", "") or ""
        for chunk in iterator(chunk_size=65536):
            if not chunk:
                continue
            size += len(chunk)
            if size > limit:
                raise FetchError("too_large", f"response larger than {limit} bytes", url=url)
            chunks.append(chunk)
        raw = b"".join(chunks)
        encoding = getattr(resp, "encoding", None) or "utf-8"
        try:
            return raw.decode(encoding, errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        if attempt >= self.max_retries:
            return
        wait = None
        if retry_after:
            try:
                wait = float(retry_after)
            except ValueError:
                wait = None
        if wait is None:
            wait = min(60.0, (2 ** attempt) * 2.0 + random.uniform(0, 1.0))
        self.sleep(min(wait, 60.0))

    def close(self) -> None:
        if self.cache:
            self.cache.save()


def describe_error(exc: BaseException) -> tuple[str, str, int | None]:
    """Return (kind, message, status) for logging and source health."""
    if isinstance(exc, FetchError):
        return exc.kind, str(exc.args[0]) if exc.args else exc.kind, exc.status
    return "error", f"{type(exc).__name__}: {exc}"[:300], None


def stamp() -> str:
    return now_utc().isoformat()
