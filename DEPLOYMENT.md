# Deploying PhD Radar

About 15 minutes. Everything here is free on the plans described.

## 1. Choose public or private

| | Public repository (recommended) | Private repository |
|---|---|---|
| GitHub Actions minutes | Free and unlimited on standard runners | 2,000 minutes a month on GitHub Free |
| GitHub Pages | Free | Needs a paid plan; use Cloudflare Pages instead |
| Who can see the code and public data | Anyone | Only you |
| Your profile, grades, notes, tracker | Never in the repository either way | Never in the repository either way |

This is an estimate, not a measurement: with every source active, the six-hourly refresh and the weekly run should use somewhere around 1,000 to 1,500 minutes a month, which is close to the 2,000-minute allowance of a private repository. If you go private, change the refresh schedule in `.github/workflows/refresh.yml` to every 12 hours (`17 */12 * * *`) and check the usage page after the first week.

## 2. Create the repository and push

```bash
unzip phd-radar.zip && cd phd-radar
git init -b main
git add .
git commit -m "PhD Radar"
gh repo create phd-radar --public --source . --push      # or create it on github.com and push
```

Before the first push, check nothing private is included:

```bash
python scripts/privacy_guard.py
```

## 3. Repository settings

1. **Settings, Actions, General, Workflow permissions:** choose "Read and write permissions" so the refresh can commit data.
2. **Settings, Pages:** set Source to "GitHub Actions". The `pages.yml` workflow deploys `site/` after each refresh.
3. **Settings, Secrets and variables, Actions, Variables:**
   - `RADAR_CONTACT`: a public way to reach you, such as an email address or your portfolio URL. It goes in the User-Agent so site owners can contact you.
   - `RADAR_SITE_URL`: your site address, for links in alerts (for example `https://your-name.github.io/phd-radar`).
4. **Secrets** (only what you use):
   - `RADAR_PRIVATE_TERMS`: words that must never appear in public files, one per line: your full name, student number, exact grade strings. The privacy guard checks for them before every commit and deployment.
   - `RADAR_PROFILE_JSON`: your private profile file's full contents, for the alert digest.
   - `RADAR_ALERTS_JSON`: alert choices, copied from the website's Settings page.
   - One alert channel (below).

## 4. First run

Open **Actions**, choose **Refresh opportunities**, then **Run workflow** with "Run every source now" ticked. Then run **Weekly deep run** once. Afterwards the **Source health** page lists every source with its result and any error. The job summary of each run shows public counts only.

GitHub sometimes starts scheduled runs late, and in public repositories it switches schedules off after 60 days without activity. The data commits normally count as activity; if a schedule is ever switched off, turn it back on from the Actions tab.

## 5. Your private data in the website

Open the site, go to **Settings and private data**, and use **Import private file** with your `phd-radar-private-profile.json`. It is stored in that browser only. Do the same on each device, or set up sync:

**Optional sync between devices**

1. Create a second, **private** repository (for example `phd-radar-private`).
2. Create a fine-grained personal access token with access to that one repository only and "Contents: Read and write".
3. In the website's Settings, enter the repository, the token and a passphrase, then **Push now**. On another device, enter the same details and **Pull and merge**.

The backup is encrypted in the browser with your passphrase before it is uploaded. The token stays in that browser.

## 6. Alerts (pick one or more)

**ntfy (simplest):** install the ntfy app, subscribe to a long random topic name (it acts like a password), and save it as the `NTFY_TOPIC` secret. Messages pass through ntfy.sh; to keep them on your own server, set the `NTFY_SERVER` variable and `NTFY_TOKEN` secret.

**Telegram:** create a bot with @BotFather, send it a message, find your chat ID, and save `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` as secrets.

**Email:** save `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` (an app password, not your main password), `DIGEST_TO` and optionally `DIGEST_FROM`. The workflow installs the `nodemailer` package only when these are set.

Test with **Actions, Alert digest, Run workflow**. The log shows only counts, for example "digest: 3 sections, 7 items; sent via ntfy".

## Alternative: Cloudflare Pages, with an optional login

1. In Cloudflare, **Workers and Pages, Create, Pages, Connect to Git**, pick the repository.
2. Build command: none. Output directory: `site`.
3. Cloudflare rebuilds on every push, including the data commits.
4. To put a login in front of the site, add a Cloudflare Access application for the site's address with an email one-time-PIN policy. The Zero Trust free plan covers up to 50 users.

If you use Cloudflare Pages, you can switch off `pages.yml`.

## Running checks yourself

```bash
pip install -r requirements-dev.txt
python -m pytest -q
node --test tests/js/*.test.js
pip install actionlint-py && actionlint
python scripts/privacy_guard.py
python scripts/build_single.py     # one-file snapshot in dist/, public data only
```

## If something goes wrong

- **A source keeps failing:** the Source health page shows the error. Fix its URL in `config/sources/`, or set `enabled: false`. Sources added automatically switch themselves off after six failures in a row.
- **The run refuses to write data:** a guard stopped a run that would have lost more than 60% of records. The previous data is kept; check the log artifact for the failing sources.
- **A closed call still shows as open:** add a line to `curated/overrides.json` with a `match` (part of its link) and `"status": "closed"`.
- **Something private appears in a file:** the privacy guard fails the workflow before anything is committed or deployed. Remove it from the file, and add the term to `RADAR_PRIVATE_TERMS`.
