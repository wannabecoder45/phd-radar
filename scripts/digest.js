#!/usr/bin/env node
/* PhD Radar alert digest.
 *
 * Runs daily in GitHub Actions (see .github/workflows/digest.yml). It evaluates the public data against your
 * private profile, which arrives only through repository secrets, and sends a short digest to your own channels:
 * ntfy, Telegram or email. It never prints the digest, your profile or your contacts to the job log or summary.
 *
 * Secrets and variables (all optional except one channel):
 *   RADAR_PROFILE_JSON   the private file exported from the website (profile, contacts, tracker), or a bare profile
 *   RADAR_ALERTS_JSON    alert choices copied from Settings, for example {"alerts":{"deadlines":true,"digest":"daily"}}
 *   RADAR_SITE_URL       your deployed site, used for links (a repository variable, not secret)
 *   NTFY_TOPIC, NTFY_SERVER (default https://ntfy.sh), NTFY_TOKEN
 *   TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
 *   SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, DIGEST_TO, DIGEST_FROM (needs the nodemailer package)
 *
 * Repeats are prevented with a small state file of hashed keys (.cache/digest-sent.json), kept between runs by
 * the Actions cache. Hashes reveal nothing about which opportunities were sent.
 *
 * Local use: node scripts/digest.js --dry-run --profile path/to/private.json   (prints the digest; refused in CI)
 */
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const ROOT = path.resolve(__dirname, '..');
const E = require(path.join(ROOT, 'site', 'assets', 'engine.js'));
const DAY = 86400000;
const THRESHOLDS = [30, 14, 7, 3, 1];
const DEFAULT_ALERTS = { exceptional: true, funded: true, grants: true, eligibility_changes: true, funding_changes: true, windows: true, deadlines: true, followups: true, digest: 'daily', min_score: 60 };

function args(argv) {
  const out = { dryRun: false, period: 'auto', data: path.join(ROOT, 'site', 'data'), state: path.join(ROOT, '.cache', 'digest-sent.json'), now: null, profile: null, out: null };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--dry-run') out.dryRun = true;
    else if (a === '--period') out.period = argv[++i];
    else if (a === '--data') out.data = argv[++i];
    else if (a === '--state') out.state = argv[++i];
    else if (a === '--now') out.now = argv[++i];
    else if (a === '--profile') out.profile = argv[++i];
    else if (a === '--out') out.out = argv[++i];
    else throw new Error('Unknown option ' + a);
  }
  return out;
}
function readJSON(file, fallback) { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { return fallback; } }
function loadData(dir) {
  const names = ['meta', 'opportunities', 'grants', 'competitions', 'changes', 'fx', 'countries'];
  const d = {};
  for (const n of names) d[n] = readJSON(path.join(dir, n + '.json'), null);
  return d;
}
function secretJSON(name) {
  const raw = process.env[name];
  if (!raw) return null;
  try { return JSON.parse(raw); } catch (e) { throw new Error(name + ' is set but is not valid JSON.'); }
}
function hash(key) { return crypto.createHash('sha256').update('phd-radar|' + key).digest('hex').slice(0, 20); }
function fmt(iso) { return E.fmtDate(iso); }
function items(doc) { return (doc && doc.items) || []; }

function buildDigest(data, seed, alerts, now, since, period) {
  const profile = seed ? (seed.profile || (seed.degrees ? seed : null)) : null;
  const trackerList = (seed && seed.tracker) || [];
  const tracker = {}; trackerList.forEach((t) => { tracker[t.id] = t; if (t.opp_id) tracker[t.opp_id] = t; });
  const contacts = (seed && seed.contacts) || [];
  const saved = new Set(((seed && seed.saved) || []).map((s) => s.id || s));
  const ctx = { profile, fx: data.fx, countries: (data.countries || {}).countries, now, tracker };
  const site = (process.env.RADAR_SITE_URL || '').replace(/\/+$/, '');
  const link = (o) => (site ? site + '/#/opp/' + encodeURIComponent(o.id) : ((o.application || {}).vacancy_url || ''));
  const sinceIso = since.toISOString();
  const opps = items(data.opportunities);
  const evals = new Map(opps.map((o) => [o.id, E.evaluate(o, ctx)]));
  const interesting = (o) => { const ev = evals.get(o.id); return tracker[o.id] || saved.has(o.id) || (ev && !ev.hard.length && ev.score.total >= (alerts.min_score || 60)); };
  const sections = [];
  const add = (title, rows) => { if (rows.length) sections.push({ title, rows }); };
  const line = (o, extra) => {
    const ev = evals.get(o.id);
    const d = ev.deadlines.earliest;
    return { key: null, text: o.title + ' (' + [o.institution, o.country_name || o.country].filter(Boolean).join(', ') + '). Score ' + ev.score.total + ', ' + ev.recommendation.label.toLowerCase() + '.' + (d ? ' ' + d.label + ': ' + fmt(d.utc) + '.' : '') + (extra ? ' ' + extra : ''), url: link(o) };
  };
  const isNew = (o) => (o.first_seen || '') >= sinceIso;

  if (alerts.exceptional !== false) {
    add('Exceptional matches', opps.filter((o) => isNew(o) && evals.get(o.id).score.total >= 90 && !evals.get(o.id).hard.length)
      .map((o) => Object.assign(line(o), { key: 'exceptional|' + o.id })));
  }
  if (alerts.funded !== false) {
    add('New funded positions', opps.filter((o) => isNew(o) && evals.get(o.id).primary && evals.get(o.id).score.total < 90 && interesting(o))
      .sort((a, b) => evals.get(b.id).score.total - evals.get(a.id).score.total)
      .map((o) => Object.assign(line(o, E.FUNDING_LABELS[(o.funding || {}).class] + '.'), { key: 'funded|' + o.id })));
  }
  const events = ((data.changes || {}).events || []).filter((e) => (e.at || '') >= sinceIso);
  const byId = new Map(opps.map((o) => [o.id, o]));
  if (alerts.eligibility_changes !== false || alerts.funding_changes !== false) {
    const rows = [];
    for (const e of events) {
      if (e.type !== 'changed') continue;
      const o = byId.get(e.id); if (!o || !interesting(o)) continue;
      const fields = e.fields || [];
      const elig = fields.some((f) => f.startsWith('requirements'));
      const fund = fields.some((f) => f.startsWith('funding'));
      const dates = fields.some((f) => f.startsWith('dates'));
      if ((elig && alerts.eligibility_changes !== false) || (fund && alerts.funding_changes !== false) || dates) {
        rows.push({ key: 'change|' + e.id + '|' + e.at, text: o.title + ': ' + (e.summary || 'details changed') + '.', url: link(o) });
      }
    }
    add('Changes to opportunities you follow', rows);
  }
  if (alerts.windows !== false) {
    const rows = [];
    for (const e of events) {
      if (e.type === 'reopened') { const o = byId.get(e.id); rows.push({ key: 'reopened|' + e.id + '|' + e.at, text: 'Reopened: ' + (e.title || e.id) + '.', url: o ? link(o) : '' }); }
      if (e.type === 'window_opened') rows.push({ key: 'window|' + e.id + '|' + e.at, text: 'A watched call page now mentions an open round: ' + (e.title || e.id) + '. Check it.', url: e.url || '' });
      if (e.type === 'page_changed') rows.push({ key: 'page|' + e.id + '|' + e.at, text: 'A watched call page changed: ' + (e.title || e.id) + '.', url: e.url || '' });
    }
    add('Calls opening or changing', rows);
  }
  if (alerts.grants !== false) {
    add('New grants that may lead to vacancies (predictions, not vacancies)', items(data.grants)
      .filter((g) => (g.first_seen || '') >= sinceIso && (g.relevance || 0) >= 8 && (g.recruitment || {}).status !== 'confirmed')
      .map((g) => ({ key: 'grant|' + g.id, text: (g.acronym ? g.acronym + ': ' : '') + g.title + ', ' + (g.pi || 'PI not named') + ', ' + (g.institution || '') + '. Hiring window estimated ' + ((g.recruitment || {}).window ? (g.recruitment.window.from + ' to ' + g.recruitment.window.to) : 'unknown') + '.', url: g.source_url || '' })));
  }
  if (alerts.deadlines !== false) {
    const rows = [];
    const weekTag = Math.floor(now.getTime() / (7 * DAY));
    for (const o of opps) {
      const ev = evals.get(o.id);
      if (ev.hard.length || !interesting(o)) continue;
      for (const d of ev.deadlines.upcoming) {
        if (!d.compulsory && !d.derived) continue;
        const hit = period === 'weekly' ? (d.daysLeft <= 14) : THRESHOLDS.includes(d.daysLeft);
        if (!hit) continue;
        rows.push({ key: 'deadline|' + o.id + '|' + d.key + '|' + (period === 'weekly' ? 'w' + weekTag : d.daysLeft), sort: d.daysLeft,
          text: (d.daysLeft === 1 ? 'Tomorrow' : 'In ' + d.daysLeft + ' days') + ': ' + d.label + ', ' + o.title + ' (' + fmt(d.utc) + ').', url: link(o) });
      }
    }
    for (const t of trackerList) {
      for (const d of t.deadlines || []) {
        if (!d.date) continue;
        const left = Math.round((new Date(d.date + 'T12:00:00Z') - now) / DAY);
        const hit = period === 'weekly' ? (left >= 0 && left <= 14) : THRESHOLDS.includes(left);
        if (hit) rows.push({ key: 'tdeadline|' + t.id + '|' + d.label + '|' + (period === 'weekly' ? 'w' + weekTag : left), sort: left, text: (left === 1 ? 'Tomorrow' : 'In ' + left + ' days') + ': ' + d.label + ' (' + (t.title || '') + ').', url: '' });
      }
    }
    add('Deadlines coming up', rows.sort((a, b) => a.sort - b.sort));
  }
  if (alerts.followups !== false) {
    const rows = [];
    const today = now.toISOString().slice(0, 10);
    const horizon = new Date(now.getTime() + (period === 'weekly' ? 7 : 1) * DAY).toISOString().slice(0, 10);
    for (const c of contacts) if (c.follow_up && c.follow_up <= horizon && c.follow_up >= sinceIso.slice(0, 10)) rows.push({ key: 'follow|' + c.id + '|' + c.follow_up, text: 'Follow up with ' + c.name + (c.institution ? ' (' + c.institution + ')' : '') + (c.follow_up < today ? ', due ' + fmt(c.follow_up) : '') + '.', url: '' });
    for (const t of trackerList) if (t.follow_up && t.follow_up <= horizon && t.follow_up >= sinceIso.slice(0, 10)) rows.push({ key: 'tfollow|' + t.id + '|' + t.follow_up, text: 'Follow up: ' + (t.title || 'tracker item') + '.', url: '' });
    add('Follow-ups due', rows);
  }
  return { sections, profileLoaded: E.hasProfile(profile) };
}

function render(sections, now, profileLoaded) {
  const total = sections.reduce((a, s) => a + s.rows.length, 0);
  const lines = ['PhD Radar digest, ' + fmt(now.toISOString()), ''];
  if (!profileLoaded) lines.push('No private profile was supplied, so scores ignore your eligibility.', '');
  for (const s of sections) {
    lines.push(s.title + ' (' + s.rows.length + ')');
    for (const r of s.rows) lines.push('- ' + r.text + (r.url ? '\n  ' + r.url : ''));
    lines.push('');
  }
  lines.push('Check the official page before acting. Scores describe fit, not admission chances.');
  return { text: lines.join('\n'), total, title: 'PhD Radar: ' + total + ' update' + (total === 1 ? '' : 's') };
}

async function sendNtfy(msg, urgent) {
  const server = (process.env.NTFY_SERVER || 'https://ntfy.sh').replace(/\/+$/, '');
  const headers = { Title: msg.title, Tags: 'mortar_board', Priority: urgent ? 'high' : 'default' };
  if (process.env.NTFY_TOKEN) headers.Authorization = 'Bearer ' + process.env.NTFY_TOKEN;
  const res = await fetch(server + '/' + encodeURIComponent(process.env.NTFY_TOPIC), { method: 'POST', headers, body: msg.text.slice(0, 3900) });
  if (!res.ok) throw new Error('ntfy answered ' + res.status);
}
async function sendTelegram(msg) {
  const url = 'https://api.telegram.org/bot' + process.env.TELEGRAM_BOT_TOKEN + '/sendMessage';
  const chunks = [];
  for (let i = 0; i < msg.text.length; i += 3900) chunks.push(msg.text.slice(i, i + 3900));
  for (const chunk of chunks) {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ chat_id: process.env.TELEGRAM_CHAT_ID, text: chunk, disable_web_page_preview: true }) });
    if (!res.ok) throw new Error('Telegram answered ' + res.status);
  }
}
async function sendEmail(msg) {
  let nodemailer;
  try { nodemailer = require('nodemailer'); } catch (e) { throw new Error('SMTP is configured but the nodemailer package is not installed.'); }
  const port = +(process.env.SMTP_PORT || 587);
  const transport = nodemailer.createTransport({ host: process.env.SMTP_HOST, port, secure: port === 465, auth: { user: process.env.SMTP_USER, pass: process.env.SMTP_PASS } });
  await transport.sendMail({ from: process.env.DIGEST_FROM || process.env.SMTP_USER, to: process.env.DIGEST_TO || process.env.SMTP_USER, subject: msg.title, text: msg.text });
}
function channels() {
  const list = [];
  if (process.env.NTFY_TOPIC) list.push('ntfy');
  if (process.env.TELEGRAM_BOT_TOKEN && process.env.TELEGRAM_CHAT_ID) list.push('telegram');
  if (process.env.SMTP_HOST && (process.env.DIGEST_TO || process.env.SMTP_USER)) list.push('email');
  return list;
}

async function main() {
  const opt = args(process.argv);
  if (opt.dryRun && process.env.GITHUB_ACTIONS) throw new Error('--dry-run prints personal content and is refused inside GitHub Actions.');
  const now = opt.now ? new Date(opt.now) : new Date();
  const seed = opt.profile ? readJSON(opt.profile, null) : secretJSON('RADAR_PROFILE_JSON');
  const alertDoc = secretJSON('RADAR_ALERTS_JSON') || (seed && seed.settings) || {};
  const alerts = Object.assign({}, DEFAULT_ALERTS, alertDoc.alerts || alertDoc);
  if (alerts.digest === 'off') { console.log('digest: switched off in alert settings'); return 0; }
  let period = opt.period === 'auto' ? (alerts.digest === 'weekly' ? 'weekly' : 'daily') : opt.period;
  if (opt.period === 'auto' && period === 'weekly' && now.getUTCDay() !== 1) { console.log('digest: weekly digest is sent on Mondays'); return 0; }
  const data = loadData(opt.data);
  if (!data.opportunities) throw new Error('No data found in ' + opt.data);
  const state = readJSON(opt.state, { sent: [], last_sent_at: null });
  const sentSet = new Set((state.sent || []).map((s) => s.h));
  const fallback = new Date(now.getTime() - (period === 'weekly' ? 7 : 1) * DAY - 2 * 3600000);
  let since = state.last_sent_at ? new Date(state.last_sent_at) : fallback;
  if (now - since > 8 * DAY) since = new Date(now.getTime() - 8 * DAY);
  const built = buildDigest(data, seed, alerts, now, since, period);
  for (const s of built.sections) s.rows = s.rows.filter((r) => !sentSet.has(hash(r.key)));
  built.sections = built.sections.filter((s) => s.rows.length);
  const msg = render(built.sections, now, built.profileLoaded);
  const summary = 'digest: ' + built.sections.length + ' section(s), ' + msg.total + ' item(s)';
  if (opt.out) fs.writeFileSync(opt.out, msg.text);
  if (opt.dryRun) { process.stdout.write(msg.text + '\n'); }
  if (!msg.total) { console.log(summary + '; nothing new, not sent'); return 0; }
  const via = channels();
  if (!via.length && !opt.dryRun && !opt.out) { console.log(summary + '; no channel configured (set NTFY_TOPIC, TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID, or SMTP_* secrets)'); return 0; }
  const urgent = built.sections.some((s) => s.title === 'Exceptional matches' || s.title === 'Deadlines coming up');
  const okVia = [];
  for (const ch of via) {
    try {
      if (ch === 'ntfy') await sendNtfy(msg, urgent);
      if (ch === 'telegram') await sendTelegram(msg);
      if (ch === 'email') await sendEmail(msg);
      okVia.push(ch);
    } catch (e) { console.error('digest: ' + ch + ' failed: ' + e.message); }
  }
  if (okVia.length || opt.out) {
    const stamp = now.toISOString();
    const keep = (state.sent || []).filter((s) => now - new Date(s.at) < 120 * DAY);
    for (const s of built.sections) for (const r of s.rows) keep.push({ h: hash(r.key), at: stamp });
    fs.mkdirSync(path.dirname(opt.state), { recursive: true });
    fs.writeFileSync(opt.state, JSON.stringify({ last_sent_at: stamp, sent: keep }));
  }
  console.log(summary + (okVia.length ? '; sent via ' + okVia.join(', ') : '; not sent'));
  return via.length && !okVia.length ? 1 : 0;
}

if (require.main === module) {
  main().then((code) => process.exit(code), (err) => { console.error('digest: ' + err.message); process.exit(1); });
}
module.exports = { buildDigest, render, hash };
