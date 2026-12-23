"""Small shared helpers: time, hashing, URLs, text, atomic writes, structured logs."""
from __future__ import annotations

import gzip
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING = re.compile(
    r"^(utm_[a-z]+|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|_hsenc|_hsmi|hsctatracking|ref|referrer|source|src|"
    r"trk|trkid|sessionid|jsessionid|phpsessid|sid|cid|campaign|igshid|from_serp|amp)$",
    re.I,
)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def sha1(text: str, n: int = 12) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def canonical_url(url: str | None) -> str:
    """Normalise a URL so the same page reached different ways gets one identifier."""
    if not url:
        return ""
    url = url.strip()
    parts = urlsplit(url)
    scheme = (parts.scheme or "https").lower()
    if scheme == "http":
        scheme = "https"
    host = parts.netloc.lower()
    if host.endswith(":443") or host.endswith(":80"):
        host = host.rsplit(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False) if not _TRACKING.match(k)]
    query.sort()
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    return urlunsplit((scheme, host, path, urlencode(query), ""))


def host_of(url: str | None) -> str:
    return urlsplit(url or "").netloc.lower().removeprefix("www.")


def clean_text(value: Any, limit: int | None = None) -> str:
    """Strip tags and entities and collapse whitespace."""
    if value is None:
        return ""
    text = str(value)
    if "<" in text and ">" in text:
        text = _TAG.sub(" ", text)
    text = html.unescape(text)
    text = unicodedata.normalize("NFKC", text)
    text = _WS.sub(" ", text).strip()
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


_STOP = {"phd", "ph.d", "doctoral", "position", "positions", "the", "a", "an", "in", "of", "for", "and", "on", "at",
         "to", "with", "studentship", "studentships", "candidate", "fully", "funded", "fellowship", "student"}


def norm_title(text: str) -> str:
    text = clean_text(text).lower()
    text = re.sub(r"[^a-z0-9à-ÿ ]+", " ", text)
    words = [w for w in text.split() if w not in _STOP]
    return " ".join(words)


def slug(text: str, n: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].rstrip("-")


# Adverts sometimes print a contact's personal email or mobile. Those are removed before anything is saved, so one
# advert can never stop a whole update at the privacy check (as happened from 19 to 23 December 2026).
_PERSONAL = (
    (re.compile(r"[A-Za-z0-9._%+-]+@(?:gmail|googlemail|yahoo|hotmail|outlook|live|icloud|proton(?:mail)?)\.[a-z.]+", re.I), "[email in the advert]"),
    (re.compile(r"(?:\+44\s?7\d{3}|\b07\d{3})\s?\d{3}\s?\d{3}\b"), "[phone in the advert]"),
    (re.compile(r"\+91[\s-]?\d{5}[\s-]?\d{5}"), "[phone in the advert]"),
)


def redact_personal(obj: Any) -> Any:
    """Copy of obj with personal email addresses and mobile numbers removed from every string."""
    if isinstance(obj, str):
        if "@" in obj or re.search(r"\d{3}", obj):
            for pattern, label in _PERSONAL:
                obj = pattern.sub(label, obj)
        return obj
    if isinstance(obj, dict):
        return {k: redact_personal(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_personal(v) for v in obj]
    return obj


def atomic_write_json(path: Path, obj: Any, *, compact: bool = False) -> None:
    obj = redact_personal(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            if compact:
                json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))
            else:
                json.dump(obj, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_gzip_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def get_path(obj: Any, dotted: str, default: Any = None) -> Any:
    """Read 'a.b.0.c' style paths from nested dicts and lists."""
    cur = obj
    for part in dotted.split(".") if dotted else []:
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return default
        if cur is None:
            return default
    return cur


class Log:
    """Structured JSON-lines logging to stderr, safe to read in GitHub Actions logs."""

    _lock = threading.Lock()

    def __init__(self, stream=None, quiet: bool = False):
        self.stream = stream or sys.stderr
        self.quiet = quiet

    def _emit(self, level: str, event: str, **fields: Any) -> None:
        if self.quiet and level == "debug":
            return
        record = {"ts": iso(now_utc()), "level": level, "event": event}
        record.update({k: v for k, v in fields.items() if v is not None})
        with self._lock:
            self.stream.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            self.stream.flush()

    def info(self, event: str, **f: Any) -> None:
        self._emit("info", event, **f)

    def warn(self, event: str, **f: Any) -> None:
        self._emit("warn", event, **f)

    def error(self, event: str, **f: Any) -> None:
        self._emit("error", event, **f)

    def debug(self, event: str, **f: Any) -> None:
        self._emit("debug", event, **f)
