"""Stop a commit or deployment that would publish personal information.

Runs in GitHub Actions before data is committed, and can be run locally:

    python scripts/privacy_guard.py

Checks:
1. The built-in scan (radar.validate.privacy_check): private schema markers, private profile keys,
   personal email addresses and mobile numbers in site/, curated/ and config/, and private files tracked by git.
2. Files staged for commit that match private paths (private/, *.private.json, profile*.json, backups/, .env).
3. Optional: the RADAR_PRIVATE_TERMS secret, one term per line (for example your full name, student number,
   or exact grade strings). Every git-tracked text file and everything under site/ is searched for these terms.
   Matches are reported by file and term number only, so the terms themselves never appear in logs.

Exit code 1 means something private would be published.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from radar.validate import PRIVATE_PATHS, privacy_check  # noqa: E402

TEXT_SUFFIXES = {".json", ".js", ".html", ".xml", ".yml", ".yaml", ".css", ".md", ".txt", ".py", ".csv", ".ics"}


def git(*args: str) -> list[str]:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [line for line in out.splitlines() if line.strip()]


def private_terms() -> list[str]:
    raw = os.environ.get("RADAR_PRIVATE_TERMS", "")
    terms = [t.strip() for t in raw.replace("\r", "").split("\n")]
    return [t for t in terms if len(t) >= 4]


def files_to_scan() -> list[Path]:
    paths = {ROOT / rel for rel in git("ls-files")}
    paths |= {ROOT / rel for rel in git("diff", "--cached", "--name-only")}
    paths |= {p for p in (ROOT / "site").rglob("*") if p.is_file()}
    return sorted(p for p in paths if p.is_file() and p.suffix in TEXT_SUFFIXES)


def main() -> int:
    problems: list[str] = []
    result = privacy_check(ROOT)
    problems.extend(result["problems"])

    for rel in git("diff", "--cached", "--name-only"):
        if any(p.search(rel) for p in PRIVATE_PATHS):
            problems.append(f"{rel}: private file is staged for commit")

    terms = private_terms()
    if terms:
        lowered = [t.lower() for t in terms]
        for path in files_to_scan():
            try:
                text = path.read_text("utf-8").lower()
            except (UnicodeDecodeError, OSError):
                continue
            for i, term in enumerate(lowered, 1):
                if term in text:
                    problems.append(f"{path.relative_to(ROOT)}: contains private term #{i}")

    report = {
        "ok": not problems,
        "problems": problems,
        "private_terms_checked": len(terms),
        "git_checked": result.get("checked_git", False),
    }
    for line in problems:
        print(f"PRIVACY: {line}", file=sys.stderr)
    print(f"privacy guard: {'ok' if not problems else 'FAILED'}; {len(problems)} problem(s); "
          f"{len(terms)} private term(s) checked; git checked: {report['git_checked']}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
