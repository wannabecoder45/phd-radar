"""Build a single self-contained HTML file of the website, with the public data and fonts inlined.

    python scripts/build_single.py [--out dist/phd-radar-preview.html]

Useful for previewing or sharing a snapshot without a server. It contains public data only: your profile,
tracker and notes are never included (they live in your browser and can be imported under Settings).
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DATA_FILES = ["meta", "opportunities", "archive", "grants", "supervisors", "groups", "competitions", "sources",
              "changes", "fx", "countries", "watch"]
SCRIPTS = ["engine", "charts", "store", "exporters", "drafts", "app"]


def inline_fonts(css: str) -> str:
    def repl(m: re.Match) -> str:
        name = m.group(1)
        path = SITE / "assets" / "fonts" / name
        if "latin-ext" in name or not path.exists():
            return "url(data:font/woff2;base64,)"  # extended Latin is skipped to keep the file small
        return "url(data:font/woff2;base64," + base64.b64encode(path.read_bytes()).decode() + ")"
    css = re.sub(r"url\(fonts/([^)]+)\)", repl, css)
    return "\n".join(line for line in css.splitlines() if "base64,)" not in line)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist" / "phd-radar-preview.html"))
    args = ap.parse_args()
    html = (SITE / "index.html").read_text("utf-8")
    data = {}
    for name in DATA_FILES:
        path = SITE / "data" / f"{name}.json"
        data[name] = json.loads(path.read_text("utf-8")) if path.exists() else None
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    for marker in ('"schema":"phd-radar-profile', '"schema":"phd-radar-private', '"schema":"phd-radar-backup'):
        if marker in blob:
            print("Refusing to build: private data found in the public data files.", file=sys.stderr)
            return 1
    fonts = inline_fonts((SITE / "assets" / "fonts.css").read_text("utf-8"))
    styles = (SITE / "assets" / "styles.css").read_text("utf-8")
    html = re.sub(r'\s*<meta http-equiv="Content-Security-Policy"[^>]*>', "", html)
    html = re.sub(r'\s*<link rel="(?:preload|alternate|icon)"[^>]*>', "", html)
    html = html.replace('<link rel="stylesheet" href="assets/fonts.css">', "<style>\n" + fonts + "\n</style>")
    html = html.replace('<link rel="stylesheet" href="assets/styles.css">', "<style>\n" + styles + "\n</style>")
    scripts = "<script>window.__RADAR_DATA__ = " + blob + ";</script>\n"
    for name in SCRIPTS:
        code = (SITE / "assets" / f"{name}.js").read_text("utf-8").replace("</script", "<\\/script")
        scripts += f"<script>\n{code}\n</script>\n"
    html = re.sub(r'(?:<script src="assets/[a-z]+\.js"></script>\s*)+', lambda m: scripts, html, count=1)
    html = html.replace('href="data/opportunities.json"', 'href="#/all"')
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, "utf-8")
    print(f"Wrote {out} ({out.stat().st_size // 1024} KB) with {len((data.get('opportunities') or {}).get('items', []))} opportunities.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
