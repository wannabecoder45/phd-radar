# PhD Radar

PhD Radar finds funded PhD positions, studentships and salaried doctoral posts in media, journalism, communication, AI governance, platform studies and related fields, checks them against your profile, and tracks your applications. It runs for free on GitHub Actions and GitHub Pages (or Cloudflare Pages).

For every opportunity it tries to answer five questions:

1. **Can I apply?** Admission eligibility, from the advert's own requirements.
2. **Am I academically eligible?** Undergraduate grade, master's route, dissertation, methods training, credits, language and timing, each with the evidence it used.
3. **Is the funding enough for an international student?** Funding class, international fee cover, and the amount compared with the official visa living-cost minimum where that has been checked.
4. **How competitive is my profile?** A suitability score out of 100 with the reasons behind it. It describes fit, not your chance of admission.
5. **What next, and by when?** The next action and its date, worked back from the earliest deadline that needs action.

## What is in the box

| Part | Where |
|---|---|
| Website (16 sections plus detail pages and settings) | `site/` |
| Collection pipeline (Python) | `radar/` |
| Source registry (434 sources in YAML) | `config/sources/` |
| Research topics, countries, exchange-rate seed | `config/` |
| Hand-checked records: opportunities, calls, grants, groups, supervisors, corrections | `curated/` |
| Eligibility and scoring engine (shared by the website and the alert digest) | `site/assets/engine.js` |
| Alert digest (ntfy, Telegram or email) | `scripts/digest.js` |
| Privacy guard | `scripts/privacy_guard.py` |
| Scheduled workflows | `.github/workflows/` |
| Tests | `tests/` |
| Deployment steps | `DEPLOYMENT.md` |
| What was and was not tested | `VALIDATION_REPORT.md` |

## How it works

**Collection.** Every six hours GitHub Actions runs `python -m radar refresh`. Each source has an adapter: RSS and Atom feeds, HTML listing pages, JSON APIs (WordPress, Jobbnorge), watched call pages, and `auto_discover`, which finds a university's own vacancy page through the ROR registry. Grants come from UKRI Gateway to Research and OpenAIRE; supervisors from OpenAlex; exchange rates from the European Central Bank. A weekly deep run on Mondays runs everything, including the weekly sources.

**Being a good citizen.** The fetcher reads robots.txt (a server error there means "stay away"), honours Crawl-delay, waits at least 3 seconds between requests to the same site, backs off on errors and on `Retry-After`, uses conditional requests so unchanged pages cost almost nothing, and sends a User-Agent with your contact address so site owners can reach you. When a site shows a bot check, PhD Radar records it as blocked and stops. It never tries to get around authentication or bot checks.

**Keeping good data.** Records are merged by canonical link and by fuzzy title match within an institution. A failed source never removes its records. Records that disappear from a working source are marked "possibly closed" only after three runs. If a run would shrink the dataset sharply, the write is refused and the previous data kept. Hand-checked records are never overwritten by scraped copies. Expired records move to the archive after a short grace period. A weekly compressed snapshot is kept for two years.

**Finding new sources.** When a relevant advert, grant, supervisor or research group belongs to an institution that has no monitor yet, the pipeline adds one (a few per run, never removing any, switching off ones that keep failing). These appear on the Source health page as "Added automatically".

**Grants.** New grants in relevant fields are listed with an estimated hiring window based on the funding scheme. They stay labelled as predictions until a live advert names the project or its principal investigator at the same institution. Then the grant shows "Recruitment confirmed" with a link to that advert.

**Eligibility and funding.** The engine assesses admission and funding separately and gives one of: Confirmed eligible, Likely eligible, Conditional on MSc result, Requires clarification, Long shot, Ineligible, Insufficient evidence. It never invents a degree equivalence. A grade from another country only counts against a UK classification when you record an official equivalence (from a university or UK ENIC) in your profile. Institution-specific evidence, such as a school confirming that a master's supersedes an undergraduate grade, applies only to that school.

**Scores and recommendations.** The score adds research alignment (30), academic eligibility (20), funding completeness (20), professional experience (10), technical and methods fit (10), start-date fit (5) and international accessibility (5). Hard conditions sit outside the score: anything with a compulsory requirement you cannot meet, funding you cannot receive, or a start date you cannot make is never recommended, whatever its score.

## Privacy model

Your profile, grades, contacts, notes and tracker never go into the repository or the public website.

- The public site holds opportunities, grants, groups and source health only.
- Your profile lives in your browser (IndexedDB), imported from your private file under **Settings**. Eligibility is computed in your browser.
- Optional sync between devices stores an encrypted backup (AES-GCM, passphrase-derived key) in a **private** GitHub repository you own.
- The alert digest reads your profile from a GitHub secret and never prints it.
- `scripts/privacy_guard.py` runs before every data commit and every deployment. It blocks private file formats, private fields, personal email addresses and phone numbers, and any word you list in the `RADAR_PRIVATE_TERMS` secret (your name, student number, exact grades).
- Research topics in `config/topics.yml` are public, because the server-side filter needs them. If you would rather keep them private, use a private repository (see the cost note in `DEPLOYMENT.md`).

## Running it locally

```bash
pip install -r requirements-dev.txt
python -m radar refresh            # six-hourly run (sources that are due)
python -m radar deep               # everything, including weekly sources
python -m radar run-source curated-research   # one source
python -m radar validate           # data checks and privacy check
python -m radar sources            # registry summary
python -m http.server --directory site 8000   # then open http://localhost:8000
python -m pytest -q && node --test tests/js/*.test.js
```

Set `RADAR_CONTACT` to a public address of yours so the User-Agent says who runs the bot. `RADAR_OFFLINE=1` makes a run without network requests.

## Adding or changing sources

Add entries to any YAML file in `config/sources/`. The smallest entry is a name and a URL with an adapter:

```yaml
- {name: "Example University PhD vacancies", url: "https://example.ac.uk/jobs/rss", adapter: rss, country: GB, category: university}
```

Adapters: `rss`, `html_links` (optional `link_pattern`, `queries`, `follow_details`), `json_api` (with `fields`), `jobbnorge`, `page_watch` (call pages), `auto_discover` (just a university name), plus the grant and supervisor APIs. Run `python -m radar sources` to check the registry.

Hand-checked records go in `curated/opportunities.json`; corrections such as "this round has closed" go in `curated/overrides.json`.

## Importing your watchlist

```bash
python -m radar import-watchlist path/to/funded_phd_pipeline_watchlist.md
```

This reads headings, tables and bullet lists, keeps your existing IDs, and splits the result in two:

- `private/watchlist_import.json` (git-ignored): everything, including notes, contact history, reminders and proposals. Import it in the website under **Settings**.
- `curated/watchlist_public.json`: group names, institutions, links and grant titles only. Safe to commit.

Old vacancies are imported as historical and are never shown as open. Running the import again updates records instead of duplicating them.

## Alerts

`.github/workflows/digest.yml` sends a daily or weekly digest of new exceptional matches, new funded positions, relevant grants, eligibility and funding changes, newly opened or reopened calls, deadlines at 30, 14, 7, 3 and 1 days, and follow-ups. Each item is sent once. Channels: ntfy (free app), a Telegram bot, or email over SMTP. Set-up steps are in `DEPLOYMENT.md`. The calendar export (`.ics`) in the website also gives you reminders 14, 7 and 1 day before deadlines, without any setup.

## Fixed on 23 December 2026

- From 19 to 23 December every refresh was thrown away: one advert contained a contact's Gmail address and the privacy check refused the whole update. Personal emails and mobile numbers are now removed from adverts before saving; the check still runs as a second line of defence.
- Records kept from earlier runs are checked against today's rules, so menu links and off-topic adverts no longer linger.
- jobs.ac.uk cards give their deadline ("Closes 11 Jan"), university and place. Links to brochures and staff pages no longer replace the advert.
- Notices published more than 120 days ago need a deadline still to come, so years-old mailing-list posts are not shown as open.
- New sources in `config/sources/december_2026.yml`: Times Higher Education, academics.com and Sweden's public job service.

## Wider sweep and easier browsing (23 December 2026)

- 567 more university sources: `config/sources/universities_wide.yml` (home pages from github.com/Hipo/university-domains-list, MIT; read weekly) and `config/sources/varbi_wide.yml` (Varbi feeds). Expect many of the weekly ones to fail or have nothing in these subjects.
- Overview: "Start here" cards. Lists: one-tap views, "Not for me", and the detailed filters folded away.

## Limits to know about

- The first live run happens in your GitHub Actions. Until then, the source health page shows most sources as "not yet run". Expect some sources to fail on the first runs; the page shows why.
- University pages change. A page-structure change can stop an `html_links` source finding links; it will show as working with zero items, or failing.
- Deadlines without a stated time are treated as 23:59 local time, and marked "time not stated".
- Exchange rates are ECB reference rates. Salaries are usually gross; stipends usually tax-free.
- Scores and eligibility are guidance built from adverts. Check the official page before acting.
