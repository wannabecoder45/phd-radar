"""Browser smoke test of every section, the tracker, filters, exports and persistence.

Runs only where Playwright and a Chrome or Chromium browser are installed (skipped in CI by default).
Uses a fictional profile, never your real one.
"""
import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pw = pytest.importorskip("playwright.sync_api")
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
pytestmark = pytest.mark.skipif(not CHROME, reason="no Chrome or Chromium installed")

ROUTES = ["overview", "apply", "funded", "salaried", "all", "upcoming", "eligibility", "tracker", "calendar", "funding",
          "saved", "grants", "supervisors", "groups", "countries", "sources", "archive", "settings"]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def server():
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(ROOT / "site")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    yield f"http://127.0.0.1:{port}"
    proc.terminate()


@pytest.fixture(scope="module")
def seed():
    node = subprocess.run(["node", "-e", "process.stdout.write(JSON.stringify(require('./tests/js/profile.fixture.js')))"],
                          cwd=ROOT, capture_output=True, text=True, check=True)
    profile = json.loads(node.stdout)
    return {"schema": "phd-radar-private-seed/1", "profile": profile,
            "contacts": [{"id": "c-example", "name": "Dr Example", "institution": "Example University", "status": "Awaiting response", "follow_up": "2027-01-10"}],
            "tracker": [], "settings": {"alerts": {"digest": "daily"}}}


@pytest.fixture(scope="module", params=[{"width": 1366, "height": 900}, {"width": 390, "height": 844}], ids=["desktop", "mobile"])
def page(server, seed, request):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox", "--disable-background-networking", "--no-first-run"],
                                    proxy={"server": "http://127.0.0.1:9", "bypass": "127.0.0.1"})
        ctx = browser.new_context(viewport=request.param, bypass_csp=True, accept_downloads=True)
        pg = ctx.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
        pg.goto(server + "/index.html#/settings")
        pg.wait_for_function("window.__radarReady === true")
        pg.evaluate("async (seed) => { await RadarStore.importSeed(seed); }", seed)
        pg.reload()
        pg.wait_for_function("window.__radarReady === true")
        yield pg
        ctx.close()
        browser.close()


def test_every_section_renders_without_errors(page, server):
    for route in ROUTES:
        page.goto(f"{server}/index.html#/{route}")
        page.wait_for_timeout(120)
        h1 = page.locator("#main h1").first.inner_text()
        assert h1.strip(), route
    first = page.evaluate("PhDRadar.state.data.opportunities.items[0].id")
    page.goto(f"{server}/index.html#/opp/{first}")
    page.wait_for_timeout(150)
    assert page.locator(".callout").count() == 1
    assert not page.errors, page.errors[:5]


def test_profile_is_used_and_stays_local(page, server):
    page.goto(f"{server}/index.html#/overview")
    assert page.locator(".notice").count() == 0  # profile loaded, so no warning


def test_filters_and_search(page, server):
    page.goto(f"{server}/index.html#/all")
    total = page.locator(".rows > li.row").count()
    page.click(".more-filters > summary")
    page.select_option("form[data-filters=all] select[name=funding]", "salaried")
    page.wait_for_timeout(150)
    salaried = page.locator(".rows > li.row").count()
    assert 0 < salaried <= total
    page.select_option("form[data-filters=all] select[name=funding]", "")
    page.fill("#q", "zzzz-no-match")
    page.wait_for_timeout(400)
    assert page.locator(".rows > li.row").count() == 0
    page.fill("#q", "")
    page.wait_for_timeout(400)


def test_tracker_add_move_and_persist(page, server):
    page.goto(f"{server}/index.html#/all")
    first = page.locator(".rows > li.row").first
    opp_id = first.get_attribute("data-id")
    page.goto(f"{server}/index.html#/opp/{opp_id}")
    btn = page.locator("button[data-action=track]")
    if btn.count():
        btn.click()
        page.wait_for_timeout(300)
    page.goto(f"{server}/index.html#/tracker")
    card = page.locator(f".kcard[data-card='{opp_id}']")
    assert card.count() == 1
    stage_before = card.locator("xpath=ancestor::section[1]").get_attribute("data-stage")
    card.locator("button[data-dir='1']").click()
    page.wait_for_timeout(300)
    card = page.locator(f".kcard[data-card='{opp_id}']")
    stage_after = card.locator("xpath=ancestor::section[1]").get_attribute("data-stage")
    assert stage_after != stage_before
    page.reload()
    page.wait_for_function("window.__radarReady === true")
    page.goto(f"{server}/index.html#/tracker")
    assert page.locator(f".kcard[data-card='{opp_id}']").locator("xpath=ancestor::section[1]").get_attribute("data-stage") == stage_after


def test_exports_download(page, server):
    page.goto(f"{server}/index.html#/tracker")
    for action, suffix in (("export-csv", ".csv"), ("export-json", ".json"), ("export-ics", ".ics")):
        with page.expect_download() as dl:
            page.click(f"button[data-action={action}]")
        assert dl.value.suggested_filename.endswith(suffix)
    page.goto(f"{server}/index.html#/settings")
    with page.expect_download() as dl:
        page.click("button[data-action=backup]")
    backup = json.loads(Path(dl.value.path()).read_text())
    assert backup["schema"] == "phd-radar-backup/1" and backup["data"]["tracker"]


def test_keyboard_focus_and_skip_link(page, server):
    page.goto(f"{server}/index.html#/overview")
    page.reload()
    page.wait_for_function("window.__radarReady === true")
    page.keyboard.press("Tab")
    focused = page.evaluate("document.activeElement.className")
    assert "skip" in focused


def test_preview_mode_dialogs_replace_downloads_and_popups(page, server):
    ctx = page.context.browser.new_context(viewport={"width": 1280, "height": 900}, bypass_csp=True)
    ctx.add_init_script("window.__RADAR_PREVIEW__ = true")
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(server + "/index.html#/overview")
    pg.wait_for_function("window.__radarReady === true")
    text = pg.locator("#main").inner_text()
    assert "Preview snapshot" in text and "import your profile" in text
    pg.goto(server + "/index.html#/tracker")
    pg.click("button[data-action=export-csv]")
    assert pg.locator("#export-text").count() == 1
    pg.click("button[data-action=dlg-close]")
    pg.goto(server + "/index.html#/all")
    pg.click(".more-filters > summary")
    pg.click("button[data-action=save-search]")
    pg.fill("#ask-input", "My test search")
    pg.click("#ask-form button[type=submit]")
    pg.wait_for_timeout(300)
    pg.goto(server + "/index.html#/saved")
    assert "My test search" in pg.locator("#main").inner_text()
    assert not errors, errors
    ctx.close()


def test_quick_views_start_cards_and_hiding(page, server):
    page.goto(f"{server}/index.html#/overview")
    page.wait_for_selector(".start-card")
    links = page.eval_on_selector_all(".start-card h3 a", "els => els.map(e => e.getAttribute('href'))")
    assert len(links) >= 3 and len(set(links)) == len(links)
    page.goto(f"{server}/index.html#/all")
    total = page.locator(".rows > li.row").count()
    page.click('.qk[data-quick="uk"]')
    page.wait_for_timeout(150)
    uk = page.locator(".rows > li.row").count()
    assert 0 < uk < total
    page.locator('[data-action="hide"]').first.click()
    page.wait_for_timeout(150)
    assert page.locator(".rows > li.row").count() == uk - 1 and "not for me" in page.inner_text(".count")
    page.click('[data-action="unhide"]')
    page.click('.qk[data-quick="uk"]')
    page.wait_for_timeout(150)
    assert page.locator(".rows > li.row").count() == total
