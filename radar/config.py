"""Paths, settings and file loaders."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(os.environ.get("RADAR_ROOT", Path(__file__).resolve().parent.parent))
CONFIG_DIR = ROOT / "config"
SOURCES_DIR = CONFIG_DIR / "sources"
CURATED_DIR = ROOT / "curated"
SITE_DIR = ROOT / "site"
DATA_DIR = SITE_DIR / "data"
HISTORY_DIR = ROOT / "history"
CACHE_DIR = ROOT / ".cache"
PRIVATE_DIR = ROOT / "private"

PIPELINE_VERSION = "1.0.0"
REFRESH_CRON = "17 */6 * * *"      # every six hours at minute 17 (UTC)
WEEKLY_CRON = "41 3 * * 1"         # Mondays 03:41 UTC
DIGEST_CRON = "23 7 * * *"         # daily digest 07:23 UTC

SCHEDULE_HOURS = {"six_hourly": 6, "daily": 24, "weekly": 168}


def offline() -> bool:
    return os.environ.get("RADAR_OFFLINE", "").strip() not in ("", "0", "false", "no")


def contact() -> str:
    return os.environ.get("RADAR_CONTACT", "").strip()


def user_agent() -> str:
    base = "PhDRadarBot/1.0 (personal doctoral-opportunity tracker; respects robots.txt; low request rate)"
    return f"{base}; contact: {contact()}" if contact() else base


def load_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc


def load_yaml(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except FileNotFoundError:
        return default


def topics() -> dict:
    return load_yaml(CONFIG_DIR / "topics.yml", {}) or {}


def countries() -> dict:
    return (load_json(CONFIG_DIR / "countries.json", {}) or {}).get("countries", {})
