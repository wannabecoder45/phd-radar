# Validation report

Built and checked on 18 December 2026. This report says what was tested, what could not be tested, and why. Nothing here is estimated unless it says so.

## First live run (GitHub Actions, 18 December 2026, 13:03 to 13:23 UTC)

The pipeline now runs in the private repository wannabecoder45/phd-radar. The first full run tried 415 sources in 20 minutes with 1,942 requests:

| Result | Sources |
|---|---|
| Working | 321 |
| Failed (mostly university sites whose vacancy page could not be found automatically, plus a few broken links and timeouts) | 58 |
| Refused automated access (bot checks or HTTP 403), not bypassed | 31 |
| Disallowed by robots.txt, respected | 6 |
| Known to block, switched off before the run | 14 |
| Covered by another feed | 4 |

It found 68 opportunities (12 checked by hand, 56 automated) and 424 researchers through recent publications. Review of those results led to stricter filters (menus and footers ignored, job titles and past rounds rejected, duplicates across portals merged), and a second full run applies them. The UKRI grants API timed out and the ECREA feed was too large for the default limit; both limits were raised.

The rest of this report describes the build before the live run.

## The most important limitation

The build environment could reach only package registries and GitHub. Every university site, job portal, funder page and research API was blocked by the environment's network proxy. So **no live source was run during the build**. The scrapers, the APIs and the scheduled workflows will run for the first time in your GitHub Actions. The first run's Source health page is the real test of which sources work.

What stands in for live testing here: adapters tested against saved pages, a full pipeline run with every source failing (to prove nothing is lost), and evidence from your existing GlobalOpp Radar project, whose source statistics show which of the imported feeds worked in its own runs.

## Sources

| | Count |
|---|---|
| Registered sources | 434 |
| Enabled | 416 |
| Disabled: known to refuse automated access (from GlobalOpp Radar's runs) | 14 |
| Disabled: already covered by another feed for the same institution | 4 |
| Ran successfully in this environment | 2 (hand-checked research records, and a local copy of the GlobalOpp Radar feed) |
| Live remote sources tested in this environment | 0 |

Of the 416 enabled sources, by the evidence available now:

| Evidence | Count |
|---|---|
| Worked in GlobalOpp Radar's own scheduled runs | 82 |
| Address checked by hand on the web during research | 24 |
| Address taken from official sites but not confirmed | 64 |
| University monitors that find the vacancy page themselves through ROR (first run discovers the page) | 232 |
| APIs and other sources not yet tested | 13 |
| Local records | 1 |

The brief asked for at least 500 monitored sources. The registry has 434, which is **below that target**. Sources are added in YAML, and the pipeline now also adds monitors on its own when relevant adverts, grants, supervisors or groups point to an institution it does not watch yet (8 per refresh, 25 per weekly run). The honest count of working sources will only be known after the first live runs.

By adapter: 266 automatic vacancy-page discovery, 112 HTML listing pages, 29 watched call pages, 19 RSS feeds, and 8 APIs and local sources (UKRI Gateway to Research, OpenAIRE, OpenAlex, ECB rates, Jobbnorge, a WordPress vacancies API, the GlobalOpp feed and the hand-checked records). Countries covered: 36.

## Data shipped with the first version

| | Count | Notes |
|---|---|---|
| Active opportunities | 28 | 12 checked by hand on official pages on 18 Dec 2026; 16 from a copy of the GlobalOpp Radar feed |
| By funding class | 5 competitive full scholarships, 2 fully funded international studentships, 3 salaried posts, 18 with funding unconfirmed | Unconfirmed ones stay out of the funded lists |
| Archived | 5 | Rounds confirmed closed (WGSSS and SENSS 2027 entry) |
| Expected and annual calls | 18 | Labelled "Expected" with the basis for each date |
| Grants | 6 | All predictions; none has recruitment evidence yet |
| Research groups | 20 | Most from your earlier target list, not yet re-checked |
| Supervisors | 24 | Public professional information only |

No opportunity, grant or deadline was invented. Where a fact could not be confirmed it is marked (for example "funding unconfirmed", "time not stated", "partly verified").

## Automated tests

All run in the build environment on 18 Dec 2026.

| Suite | Result | Covers |
|---|---|---|
| Python, extraction | 16 passed | Deadlines with times and zones, daylight-saving changes, date formats, funding classes, salary ranges, allowances, fee amounts, requirements, PhD detection, country detection, topic relevance |
| Python, data safety | 11 passed | New, changed, expired and archived records; failed sources keep records; "possibly closed" only after three runs; degraded runs; hand-checked records protected; collapse guard; weekly snapshots |
| Python, normalising and duplicates | 9 passed | Canonical links, curated protection, link and fuzzy-title merging, closures |
| Python, polite fetching | 9 passed | robots.txt rules (including server-error means stay away), Crawl-delay, per-site spacing, 429 with Retry-After, bot checks reported and never retried, conditional requests, offline mode |
| Python, adapters on saved pages | 5 passed | RSS, HTML listings, JSON API, call-page change detection, incremental detail fetching |
| Python, watchlist import | 5 passed | Section detection, preserved IDs, private and public split, historical never open, re-import without duplicates (on a synthetic file) |
| Python, grants, registry, privacy | 7 passed | Predictions labelled, registry validity, privacy scan |
| Python, discovery | 3 passed | New institutions become monitors, caps, switching off failing ones, recruitment only with a naming advert |
| Python, full offline pipeline | 3 passed | Every source failing: data kept, failures reported, commands work |
| Browser, desktop and mobile | 14 passed | All 18 sections render without errors, profile import, filters and search, tracker add and move and persistence after reload, CSV, JSON, calendar and backup downloads, skip link, in-page dialogs and copy boxes where downloads are blocked |
| JavaScript, engine | 13 passed | No invented equivalences, institution-specific evidence stays with that school, conditional MSc route, long shots, home-only funding, MSCA mobility (UK host fails, Dutch host passes), start-date hard stop, earliest deadline, score bands |
| JavaScript, exports and drafts | 3 passed | CSV formula protection, calendar files with reminders, plain drafts |
| JavaScript, digest | 2 passed | Each alert sent once; nothing personal in the log; local preview refused inside Actions |
| Workflow lint (actionlint 1.7.12) | No problems | All five workflows |
| Privacy guard | Passed | Including a check for 12 personal terms (names, student number, grades, institutions, employers): none appear in any public file |

Totals: 82 Python tests and 18 JavaScript tests passed; none failed or were skipped in this environment. The browser tests skip themselves where no Chrome is installed, which includes GitHub's test workflow.

## Visual checks

Desktop (1440 wide) and mobile (390 wide) screenshots of the main sections were reviewed in light and dark themes. The private preview page was also opened in the same viewer you will use, at desktop and phone widths: it loaded all its data files with no errors. Fixes made after review: headline length on the overview, readable labels on the deadline runway, search field spacing, calendar labels, mobile calendar markers, toolbar wrapping, long consortium names in actions, and an import prompt in place of a next move when no profile is loaded.

## Not tested, and why

| Item | Why | What happens instead |
|---|---|---|
| Live scraping of every source | Network blocked in the build environment | First run in your GitHub Actions; Source health page shows results and errors |
| GitHub Actions runs | No PhD Radar repository exists in your GitHub account, and these tools cannot create one | Workflows pass the linter; deployment steps in `DEPLOYMENT.md` |
| Deployment to GitHub Pages or Cloudflare | Same reason | A private preview page was created from the site files, and `scripts/build_single.py` makes a one-file copy |
| Alert delivery | No channel secrets set | Digest built and checked locally; sending code paths need your ntfy, Telegram or SMTP details |
| Your watchlist file | `funded_phd_pipeline_watchlist.md` was not attached | Importer tested on a synthetic file with the same kinds of sections |
| Visa living-cost benchmarks | Only Germany and the UK were confirmed from official or official-citing sources | Other countries show "Not verified" rather than a guess |
