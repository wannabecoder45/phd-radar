"""Source adapters. Each adapter takes a registry entry and returns raw items for normalisation.

Adding a source usually needs only a YAML entry. Adding a new kind of source means writing one
function with the signature collect(source, ctx) -> AdapterResult and registering it below.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from ..http import PoliteFetcher
from ..util import Log


@dataclass
class Context:
    now: datetime
    fetcher: PoliteFetcher
    topics: dict
    seen_urls: set = field(default_factory=set)
    discovery: dict = field(default_factory=dict)
    watch: dict = field(default_factory=dict)
    contact: str = ""
    log: Log = field(default_factory=Log)
    root: Any = None
    max_follow_default: int = 8


@dataclass
class AdapterResult:
    items: list = field(default_factory=list)
    record_type: str = "opportunity"
    pages: int = 0
    notes: list = field(default_factory=list)
    discovered_url: str | None = None


def registry() -> dict[str, Callable]:
    from . import feeds, local, research_apis

    return {
        "rss": feeds.rss,
        "html_links": feeds.html_links,
        "json_api": feeds.json_api,
        "jobbnorge": feeds.jobbnorge,
        "page_watch": feeds.page_watch,
        "auto_discover": feeds.auto_discover,
        "gtr": research_apis.gtr,
        "openaire": research_apis.openaire,
        "openalex": research_apis.openalex,
        "curated": local.curated,
        "globalopp": local.globalopp,
        "ecb": local.ecb,
    }
