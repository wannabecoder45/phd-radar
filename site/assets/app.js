/* PhD Radar dashboard. Public data comes from data/*.json; personal data stays in this browser. */
(function () {
  'use strict';
  const E = window.RadarEngine;
  const S = window.RadarStore;
  const X = window.RadarExport;
  const D = window.RadarDrafts;
  const C = window.RadarCharts;
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const DAY = 86400000;

  const state = {
    data: {}, profile: null, tracker: {}, contacts: {}, saved: {}, searches: [], settings: {},
    filters: {}, evals: new Map(), archiveEvals: new Map(), after: [], now: new Date(), lastVisit: null
  };

  // ------------------------------------------------------------------ formatting
  const fmtDate = (iso) => E.fmtDate(iso);
  function fmtShort(iso) { if (!iso) return '-'; const d = new Date(iso.length === 10 ? iso + 'T12:00:00Z' : iso); return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }); }
  function relDays(n) {
    if (n == null || isNaN(n)) return '';
    if (n === 0) return 'today';
    if (n === 1) return 'tomorrow';
    if (n === -1) return 'yesterday';
    return n > 0 ? 'in ' + n + ' days' : Math.abs(n) + ' days ago';
  }
  function clip(text, n) { text = String(text || ''); return text.length > n ? text.slice(0, n - 1).replace(/\s+\S*$/, '') + '…' : text; }
  function sentence(s) { s = String(s || '').toLowerCase(); return s.charAt(0).toUpperCase() + s.slice(1); }
  function money(amount, cur) {
    if (amount == null) return 'Not captured';
    try { return new Intl.NumberFormat('en-GB', { style: 'currency', currency: cur || 'EUR', maximumFractionDigits: 0 }).format(amount); }
    catch (e) { return Math.round(amount).toLocaleString('en-GB') + ' ' + (cur || ''); }
  }
  const ELIG_TONE = {}; ELIG_TONE[E.ELIG.CONFIRMED] = ['good', '✓']; ELIG_TONE[E.ELIG.LIKELY] = ['good', '✓']; ELIG_TONE[E.ELIG.CONDITIONAL] = ['warn', '◐'];
  ELIG_TONE[E.ELIG.CLARIFY] = ['warn', '?']; ELIG_TONE[E.ELIG.INSUFFICIENT] = ['neutral', '…']; ELIG_TONE[E.ELIG.LONGSHOT] = ['risk', '◔']; ELIG_TONE[E.ELIG.INELIGIBLE] = ['risk', '✕'];
  function eligBadge(status) { const [tone, icon] = ELIG_TONE[status] || ['neutral', '…']; return '<span class="badge tone-' + tone + '"><span aria-hidden="true">' + icon + '</span> ' + esc(sentence(status)) + '</span>'; }
  const REC_TONE = { APPLY_NOW: 'good', CLARIFY: 'warn', WATCH: 'neutral', INVESTIGATE: 'neutral', LONGSHOT: 'risk', SKIP: 'risk', CLOSED: 'neutral', FUNDING: 'neutral', CHECK: 'warn', LOW: 'neutral' };
  function recBadge(rec) { return '<span class="rec rec-' + (REC_TONE[rec.code] || 'neutral') + '">' + esc(rec.label) + '</span>'; }
  function fundingText(cls) { return E.FUNDING_LABELS[cls] || 'Funding unconfirmed'; }
  function countryName(code) { const c = ((state.data.countries || {}).countries || {})[code]; return c ? c.name : (code || 'Country not stated'); }
  function items(name) { return (state.data[name] && state.data[name].items) || []; }
  function oppById(id) { return items('opportunities').find((o) => o.id === id) || items('archive').find((o) => o.id === id); }
  function evalOf(opp) {
    if (state.evals.has(opp.id)) return state.evals.get(opp.id);
    if (!state.archiveEvals.has(opp.id)) state.archiveEvals.set(opp.id, E.evaluate(opp, ctx()));
    return state.archiveEvals.get(opp.id);
  }
  function ctx() { return { profile: state.profile, fx: state.data.fx, countries: (state.data.countries || {}).countries, now: state.now, tracker: state.tracker }; }
  function toast(msg) { const t = $('#toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('show'), 2600); }

  // ------------------------------------------------------------------ data
  async function loadData() {
    if (window.__RADAR_DATA__) { state.data = window.__RADAR_DATA__; return; }
    const names = ['meta', 'opportunities', 'archive', 'grants', 'supervisors', 'groups', 'competitions', 'sources', 'changes', 'fx', 'countries', 'watch'];
    const stamp = Date.now();
    const docs = await Promise.all(names.map((n) => fetch('data/' + n + '.json?v=' + stamp).then((r) => (r.ok ? r.json() : null)).catch(() => null)));
    names.forEach((n, i) => { state.data[n] = docs[i]; });
  }
  async function loadPrivate() {
    state.profile = await S.getValue('profile', null);
    state.settings = await S.getValue('settings', {}) || {};
    state.lastVisit = await S.getValue('lastVisit', null);
    state.tracker = {}; (await S.all('tracker')).forEach((t) => { state.tracker[t.id] = t; });
    state.contacts = {}; (await S.all('contacts')).forEach((c) => { state.contacts[c.id] = c; });
    state.saved = {}; (await S.all('saved')).forEach((s) => { state.saved[s.id] = s; });
    state.searches = await S.all('searches');
    try { state.filters = JSON.parse(localStorage.getItem('phd-radar:filters') || '{}'); } catch (e) { state.filters = {}; }
  }
  function recompute() {
    state.evals.clear(); state.archiveEvals.clear();
    const c = ctx();
    for (const o of items('opportunities')) state.evals.set(o.id, E.evaluate(o, c));
  }
  async function refreshPrivate() { await loadPrivate(); recompute(); render(); }
  function saveFilters() { try { localStorage.setItem('phd-radar:filters', JSON.stringify(state.filters)); } catch (e) { /* storage may be unavailable */ } }

  // ------------------------------------------------------------------ shared pieces
  function deadlineCell(ev) {
    const d = ev.deadlines.earliest;
    if (!d) return '<div class="row-date"><span class="d">No date</span><span class="left">check advert</span></div>';
    const urgent = d.daysLeft <= 14 ? ' is-urgent' : '';
    return '<div class="row-date' + urgent + '"><span class="d">' + esc(fmtShort(d.utc)) + '</span><span class="left">' + esc(relDays(d.daysLeft)) + '</span></div>';
  }
  function oppRow(opp) {
    const ev = evalOf(opp);
    const saved = !!state.saved[opp.id];
    const meta = [opp.institution, opp.city, countryName(opp.country)].filter(Boolean).map(esc).join(', ');
    return '<li class="row" data-id="' + esc(opp.id) + '">' + deadlineCell(ev) +
      '<div class="row-main"><a class="row-title" href="#/opp/' + encodeURIComponent(opp.id) + '">' + esc(opp.title) + '</a>' +
      '<p class="row-meta">' + meta + '</p>' +
      '<p class="row-tags">' + (E.hasProfile(state.profile) ? eligBadge(ev.admission.status) : '') + '<span class="tag">' + esc(fundingText((opp.funding || {}).class)) + '</span>' + recBadge(ev.recommendation) +
      (opp.curated ? '<span class="tag tag-verified" title="Checked by hand on official pages">Checked ' + esc(fmtShort((opp.verification || {}).verified_at)) + '</span>' : '') +
      (opp.link_quality === 'aggregator' ? '<span class="tag tag-quiet" title="The official employer page has not been found yet">Aggregator link</span>' : '') + '</p></div>' +
      '<div class="row-score"><span class="score-num">' + ev.score.total + '</span><span class="score-band">' + esc(ev.score.band) + '</span></div>' +
      '<button class="star" type="button" data-action="save" data-id="' + esc(opp.id) + '" aria-pressed="' + saved + '" aria-label="' + (saved ? 'Remove from saved' : 'Save') + '">' + (saved ? '★' : '☆') + '</button>' +
      '<button class="star not-me" type="button" data-action="hide" data-id="' + esc(opp.id) + '" title="Not for me" aria-label="Not for me: hide ' + esc(opp.title) + '">×</button></li>';
  }
  function oppList(list, empty) {
    if (!list.length) return '<p class="empty">' + esc(empty || 'Nothing matches these filters. Widen the filters or clear the search.') + '</p>';
    return '<ul class="rows">' + list.map(oppRow).join('') + '</ul>';
  }
  function query() { return (($('#q') || {}).value || '').trim().toLowerCase(); }
  function matchesQuery(opp, q) {
    if (!q) return true;
    const blob = [opp.title, opp.institution, opp.department, opp.city, countryName(opp.country), (opp.topics || []).join(' '), (opp.funding || {}).class].join(' ').toLowerCase();
    return q.split(/\s+/).every((w) => blob.includes(w));
  }
  const FILTER_DEFAULTS = { country: '', funding: '', elig: '', within: '', min: '', region: '', sort: 'score', hideHard: true, quick: '' };
  // One-tap views that work without a profile. Each adds to the filters below it.
  const NORDIC = ['SE', 'NO', 'DK', 'FI', 'IS'];
  const words = (o) => [o.title, o.department, (o.topics || []).join(' ')].join(' ');
  const daysTo = (o) => { const d = evalOf(o).deadlines.earliest; return d ? d.daysLeft : null; };
  const QUICK = {
    soon: ['Closing in 14 days', (o) => { const d = daysTo(o); return d != null && d >= 0 && d <= 14; }],
    month: ['Closing in 30 days', (o) => { const d = daysTo(o); return d != null && d >= 0 && d <= 30; }],
    fresh: ['New this week', (o) => state.now - new Date(o.first_seen || 0) < 7 * DAY],
    funded: ['Full funding or salary', (o) => E.PRIMARY_FUNDING.includes((o.funding || {}).class)],
    intl: ['Open to international students', (o) => (o.funding || {}).international_eligible === true],
    own: ['Bring your own topic', (o) => !!o.own_project],
    media: ['Journalism & media', (o) => /journalis|media|communicat|news/i.test(words(o))],
    ai: ['AI & platforms', (o) => /\bai\b|artificial|algorithm|platform|language model|digital|data/i.test(words(o))],
    politics: ['Politics & society', (o) => /politic|democra|sociolog|social science|international relations/i.test(words(o))],
    uk: ['UK', (o) => o.country === 'GB'],
    nordic: ['Nordic countries', (o) => NORDIC.includes(o.country)],
    nl: ['Netherlands & Belgium', (o) => ['NL', 'BE'].includes(o.country)],
    german: ['Germany, Austria, Switzerland', (o) => ['DE', 'AT', 'CH'].includes(o.country)],
    checked: ['Checked by hand', (o) => !!o.curated]
  };
  function quickBar(view, f, base) {
    const list = base.filter((o) => !isHidden(o.id));
    const chips = Object.keys(QUICK).map((k) => [k, QUICK[k][0], list.filter(QUICK[k][1]).length]).filter((x) => x[2] || f.quick === x[0]);
    return '<div class="quick" role="group" aria-label="Quick views">' + chips.map(([k, label, n]) => '<button type="button" class="qk" data-action="quick" data-view="' + esc(view) + '" data-quick="' + k + '" aria-pressed="' + (f.quick === k) + '">' + esc(label) + ' <b>' + n + '</b></button>').join('') + '</div>';
  }
  // Adverts marked "Not for me" stay hidden in this browser until brought back.
  let hiddenIds = [];
  try { hiddenIds = JSON.parse(localStorage.getItem('phd-radar:hidden') || '[]'); } catch (e) { hiddenIds = []; }
  function isHidden(id) { return hiddenIds.includes(id); }
  function setHidden(ids) { hiddenIds = ids; try { localStorage.setItem('phd-radar:hidden', JSON.stringify(ids)); } catch (e) { /* storage may be unavailable */ } }
  // Places to start, one per kind, never the same advert twice.
  function startCards() {
    const used = new Set();
    const pool = items('opportunities').filter((o) => !isHidden(o.id) && !evalOf(o).hard.length && ['open', 'rolling', 'upcoming'].includes(o.status)).sort((a, b) => evalOf(b).score.total - evalOf(a).score.total);
    const byDate = (list) => list.slice().sort((a, b) => ((daysTo(a) == null ? 9e3 : daysTo(a)) - (daysTo(b) == null ? 9e3 : daysTo(b))));
    const rows = [
      ['First to close', 'month', byDate(pool.filter((o) => QUICK.funded[1](o) && daysTo(o) != null))],
      ['Closest to your field', 'media', pool.filter((o) => QUICK.media[1](o) && daysTo(o) !== 0)],
      ['Paid as a job', null, pool.filter((o) => (o.funding || {}).class === 'salaried')],
      ['Bring your own topic', 'own', byDate(pool.filter((o) => QUICK.own[1](o)))],
      ['AI and platforms', 'ai', pool.filter(QUICK.ai[1])],
      ['Newest find', 'fresh', pool.slice().sort((a, b) => (b.first_seen || '').localeCompare(a.first_seen || ''))]
    ];
    const cards = rows.map(([label, quick, list]) => {
      const o = list.find((x) => !used.has(x.id)); if (!o) return '';
      used.add(o.id); const d = daysTo(o);
      return '<article class="start-card"><p class="start-kind">' + esc(label) + '</p><h3><a href="#/opp/' + encodeURIComponent(o.id) + '">' + esc(clip(o.title, 96)) + '</a></h3><p class="small muted">' + esc([o.institution, countryName(o.country)].filter(Boolean).join(', ')) + '</p>' +
        '<p class="start-foot"><span class="' + (d != null && d <= 21 ? 'is-soon' : '') + '">' + esc(d == null ? 'Check the advert for a date' : 'Closes ' + relDays(d)) + '</span>' +
        (quick ? '<button type="button" class="linklike" data-action="quick" data-view="all" data-quick="' + quick + '" data-go="1">See more</button>' : '<a href="#/salaried">See more</a>') + '</p></article>';
    }).join('');
    return cards ? '<section class="start" aria-label="Start here"><h2>Start here</h2><div class="start-grid">' + cards + '</div></section>' : '';
  }
  function filtersFor(view) { state.filters[view] = Object.assign({}, FILTER_DEFAULTS, state.filters[view] || {}); return state.filters[view]; }
  function applyFilters(list, f) {
    const q = query();
    let out = list.filter((o) => matchesQuery(o, q));
    out = out.filter((o) => {
      if (isHidden(o.id)) return false;
      if (f.quick && QUICK[f.quick] && !QUICK[f.quick][1](o)) return false;
      const ev = evalOf(o);
      const cls = (o.funding || {}).class;
      if (f.country && o.country !== f.country) return false;
      if (f.region && String(o.region_priority) !== f.region) return false;
      if (f.funding === 'primary' && !E.PRIMARY_FUNDING.includes(cls)) return false;
      if (f.funding && f.funding !== 'primary' && f.funding !== cls) return false;
      if (f.elig === 'ok' && ![E.ELIG.CONFIRMED, E.ELIG.LIKELY].includes(ev.admission.status)) return false;
      if (f.elig && f.elig !== 'ok' && ev.admission.status !== f.elig) return false;
      if (f.within) { const d = ev.deadlines.earliest; if (!d || d.daysLeft > +f.within) return false; }
      if (f.min && ev.score.total < +f.min) return false;
      if (f.hideHard && ev.hard.length) return false;
      return true;
    });
    const by = {
      score: (a, b) => evalOf(b).score.total - evalOf(a).score.total,
      deadline: (a, b) => ((evalOf(a).deadlines.earliest || {}).utc || '9999').localeCompare((evalOf(b).deadlines.earliest || {}).utc || '9999'),
      newest: (a, b) => (b.first_seen || '').localeCompare(a.first_seen || ''),
      title: (a, b) => (a.title || '').localeCompare(b.title || '')
    };
    return out.sort(by[f.sort] || by.score);
  }
  function filterBar(view, f, list) {
    const countries = Array.from(new Set(list.map((o) => o.country).filter(Boolean))).sort((a, b) => countryName(a).localeCompare(countryName(b)));
    const opt = (v, label, cur) => '<option value="' + esc(v) + '"' + (String(cur) === String(v) ? ' selected' : '') + '>' + esc(label) + '</option>';
    const eligOpts = [['', 'Any eligibility'], ['ok', 'Confirmed or likely']].concat(E.ELIG_ORDER.map((s) => [s, sentence(s)]));
    return '<form class="filters" data-filters="' + esc(view) + '" aria-label="Filters">' +
      '<label>Country<select name="country">' + opt('', 'All countries', f.country) + countries.map((c) => opt(c, countryName(c), f.country)).join('') + '</select></label>' +
      '<label>Region<select name="region">' + opt('', 'All', f.region) + opt('1', 'Priority 1', f.region) + opt('2', 'Priority 2', f.region) + opt('3', 'Priority 3', f.region) + '</select></label>' +
      '<label>Funding<select name="funding">' + opt('', 'Any funding', f.funding) + opt('primary', 'Funded or salaried', f.funding) + Object.keys(E.FUNDING_LABELS).map((k) => opt(k, E.FUNDING_LABELS[k], f.funding)).join('') + '</select></label>' +
      '<label>Eligibility<select name="elig">' + eligOpts.map(([v, l]) => opt(v, l, f.elig)).join('') + '</select></label>' +
      '<label>Deadline<select name="within">' + opt('', 'Any time', f.within) + ['14', '30', '60', '90'].map((d) => opt(d, 'Within ' + d + ' days', f.within)).join('') + '</select></label>' +
      '<label>Minimum score<input type="number" name="min" min="0" max="100" step="5" value="' + esc(f.min) + '" inputmode="numeric"></label>' +
      '<label>Sort by<select name="sort">' + opt('score', 'Score', f.sort) + opt('deadline', 'Deadline', f.sort) + opt('newest', 'Newest', f.sort) + opt('title', 'Title', f.sort) + '</select></label>' +
      '<label class="check"><input type="checkbox" name="hideHard"' + (f.hideHard ? ' checked' : '') + '> Hide ones I cannot take</label>' +
      '<button type="button" class="btn-quiet" data-action="save-search" data-view="' + esc(view) + '">Save this search</button></form>';
  }
  function section(title, body, extra) { return '<section class="block"><h2>' + esc(title) + '</h2>' + (extra || '') + body + '</section>'; }

  // ------------------------------------------------------------------ views
  const VIEWS = {};

  VIEWS.overview = function () {
    const all = items('opportunities');
    const meta = state.data.meta || {};
    const counts = meta.counts || {};
    const evs = all.map((o) => ({ o, ev: evalOf(o) }));
    const actionable = evs.filter((x) => ['APPLY_NOW', 'CLARIFY'].includes(x.ev.recommendation.code) && x.ev.next && x.ev.next.by)
      .sort((a, b) => a.ev.next.by.localeCompare(b.ev.next.by) || b.ev.score.total - a.ev.score.total);
    const top = actionable[0];
    const noProfile = !E.hasProfile(state.profile);
    let hero;
    if (noProfile) {
      const open = all.filter((o) => ['open', 'rolling'].includes(o.status) && !isHidden(o.id));
      const next = open.filter((o) => QUICK.funded[1](o) && daysTo(o) != null && daysTo(o) >= 0).sort((a, b) => daysTo(a) - daysTo(b))[0];
      hero = '<h1 class="next-move">' + open.length + ' PhDs are open now.</h1><p class="next-meta">' +
        (next ? 'The next funded one to close is <a href="#/opp/' + encodeURIComponent(next.id) + '">' + esc(next.title) + '</a>, ' + esc(next.institution || '') + ', ' + esc(relDays(daysTo(next))) + '. ' : '') +
        'To check your own eligibility too, import your profile file in <a href="#/settings">Settings</a>. It stays in this browser.</p>';
    } else if (top) {
      const d = top.ev.deadlines.earliest;
      const parts = splitSentences(top.ev.next.text);
      const byDays = Math.round((new Date(top.ev.next.by + 'T12:00:00Z') - state.now) / DAY);
      hero = '<p class="hero-kicker">Your next move, by ' + esc(fmtDate(top.ev.next.by)) + (byDays <= 0 ? ' (today)' : ' (' + esc(relDays(byDays)) + ')') + '</p>' +
        '<h1 class="next-move' + (parts[0].length > 64 ? ' is-long' : '') + '">' + esc(parts[0]) + '</h1>' +
        '<p class="next-meta">For <a href="#/opp/' + encodeURIComponent(top.o.id) + '">' + esc(top.o.title) + '</a>, ' + esc(top.o.institution || '') + '. ' +
        (parts[1] ? esc(parts[1]) + ' ' : '') + (d ? 'The deadline is ' + esc(fmtDate(d.utc)) + ' (' + esc(relDays(d.daysLeft)) + ').' : '') + '</p>';
    } else {
      hero = '<h1 class="next-move">No urgent action. Review new opportunities and upcoming calls.</h1>';
    }
    const runwayItems = evs.filter((x) => x.ev.deadlines.earliest && !x.ev.hard.length && x.ev.primary).map((x) => ({
      id: x.o.id, label: shortName(x.o), sub: fmtDate(x.ev.deadlines.earliest.utc) + ', ' + relDays(x.ev.deadlines.earliest.daysLeft) + ', score ' + x.ev.score.total,
      utc: x.ev.deadlines.earliest.utc, emphasis: top && x.o.id === top.o.id, href: '#/opp/' + encodeURIComponent(x.o.id)
    }));
    Object.values(state.tracker).forEach((t) => (t.deadlines || []).forEach((dl) => { if (dl.date) runwayItems.push({ id: t.id + dl.label, label: dl.label, sub: (t.title || '') + ', ' + fmtDate(dl.date), utc: dl.date + 'T23:59:00Z', href: '#/tracker' }); }));
    state.after.push(() => { const host = $('#runway'); if (!host) return; const narrow = host.clientWidth < 560; C.runway(host, runwayItems, { now: state.now, days: narrow ? 75 : 120, maxLabels: narrow ? 2 : 5 }); const note = $('#runway-days'); if (note) note.textContent = narrow ? '75' : '120'; });
    const strong = evs.filter((x) => x.ev.score.total >= 80 && !x.ev.hard.length).length;
    const upcoming30 = evs.filter((x) => x.ev.deadlines.earliest && x.ev.deadlines.earliest.daysLeft <= 30 && !x.ev.hard.length).length;
    const verifiedFunded = all.filter((o) => o.curated && E.PRIMARY_FUNDING.includes((o.funding || {}).class) && o.status === 'open').length;
    const inProgress = Object.values(state.tracker).filter((t) => { const i = E.STAGES.indexOf(t.stage); return i >= E.STAGES.indexOf('Supervisor contacted') && i <= E.STAGES.indexOf('Interview'); }).length;
    const src = meta.sources || {};
    const ledger = [
      ['New today', counts.new_today || 0], ['New this week', counts.new_week || 0], ['Verified funded, open', verifiedFunded],
      ['Strong matches (80+)', noProfile ? '<span><a href="#/settings">Import profile</a></span>' : strong], ['Deadlines in 30 days', upcoming30], ['Applications in progress', inProgress],
      ['Possible future vacancies', counts.predicted_recruitment || 0], ['New relevant grants', counts.grants_recent || 0],
      ['Sources working', (src.ever_succeeded || 0) + ' <span>of ' + (src.enabled || 0) + '</span>'],
      ['Sources failing', (src.failed || 0) + (src.blocked ? ' <span>(' + src.blocked + ' blocked)</span>' : '')],
      ['Last successful update', '<span>' + (meta.last_success_at ? esc(fmtShort(meta.last_success_at)) + ', ' + new Date(meta.last_success_at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }) + ' UTC' : 'Not yet') + '</span>'],
      ['Next refresh', '<span id="countdown">' + countdownText(meta.next_refresh_utc) + '</span>']
    ];
    const changes = ((state.data.changes || {}).events || []).slice(-60).reverse().slice(0, 8);
    const fresh = meta.tracking_since && (state.now - new Date(meta.tracking_since)) < 7 * DAY;
    const grants = items('grants').filter((g) => (g.recruitment || {}).status === 'predicted').slice(0, 5);
    return (window.__RADAR_PREVIEW__ ? '<div class="notice"><p><strong>Preview snapshot.</strong> This copy shows data from ' + esc(fmtDate(meta.generated_at)) + ' and does not refresh. Once deployed, the site updates every six hours. Anything you import here stays in this browser.</p></div>' : '') +
      '<section class="hero">' + hero + '<div id="runway" class="runway-host" aria-describedby="runway-note"></div>' +
      '<p id="runway-note" class="small muted">Next <span id="runway-days">120</span> days. Each mark is the earliest deadline that needs action for a funded opportunity.' + (noProfile ? '' : ' The highlighted mark is your next move.') + '</p></section>' + startCards() +
      '<section class="ledger" aria-label="Key numbers"><dl>' + ledger.map(([k, v]) => '<div><dt>' + esc(k) + '</dt><dd>' + v + '</dd></div>').join('') + '</dl></section>' +
      (fresh ? '<p class="ledger-note small muted">Tracking began on ' + esc(fmtDate(meta.tracking_since)) + ', so every record counts as new this week.' + (meta.offline ? ' The last run could not reach the live sources, so these records come from hand-checked research and an earlier feed.' : '') + '</p>' : '') +
      '<div class="split">' + section('Act next', actionable.length ? '<ol class="actions">' + actionable.slice(0, 7).map((x) => '<li><span class="when">' + esc(fmtShort(x.ev.next.by)) + '</span><div><a href="#/opp/' + encodeURIComponent(x.o.id) + '">' + esc(x.ev.next.text) + '</a><p class="small muted">' + esc(shortName(x.o)) + ', score ' + x.ev.score.total + '</p></div></li>').join('') + '</ol>' : '<p class="empty">Nothing needs action yet.</p>') +
      section('Recent changes', changes.length ? '<ul class="changes">' + changes.map(changeItem).join('') + '</ul>' : '<p class="empty">No changes recorded yet. The next refresh will start the log.</p>') + '</div>' +
      section('Possible future vacancies', grants.length ? '<ul class="plain">' + grants.map((g) => '<li><strong>' + esc(g.acronym || g.title) + '</strong>, ' + esc(g.pi || 'PI not named') + ', ' + esc(g.institution || '') +
        '. <span class="muted">Prediction, not a vacancy: likely hiring ' + esc(windowText(g)) + '.</span></li>').join('') + '</ul><p><a href="#/grants">All tracked grants</a></p>' : '<p class="empty">No predictions yet.</p>');
  };
  function splitSentences(text) {
    const m = String(text || '').match(/^(.+?[.!?])\s+(.+)$/);
    return m ? [m[1], m[2]] : [String(text || ''), ''];
  }
  function shortInstitution(name) {
    const n = String(name || '').replace(/^The /, '').split(/[,(]/)[0].trim();
    const known = { 'London School of Economics and Political Science': 'LSE', 'European University Institute': 'EUI', 'Dublin City University': 'DCU', 'University College London': 'UCL', 'Queen Mary University of London': 'QMUL', 'King\'s College London': 'KCL', 'Trinity College Dublin': 'Trinity Dublin', 'University of East Anglia': 'UEA', 'Sheffield Hallam University': 'Sheffield Hallam' };
    if (known[n]) return known[n];
    return n.replace(/^University of /, '').replace(/ University$/, '').replace(/^Universit(?:y|é|à|ät|eit|at) /, '');
  }
  function shortName(o) {
    if (o.short) return o.short;
    const inst = shortInstitution(o.institution);
    const t = String(o.title || '').replace(/^(?:fully[- ]funded |funded )?(?:phd|doctoral) (?:studentship|position|candidate|researcher|fellowship|student)s?(?: in| on| for)?:?\s*/i, '').split(/[,:(]/)[0].trim();
    return (inst ? inst + ': ' : '') + (t.length > 38 ? t.slice(0, 37) + '…' : t);
  }
  function windowText(g) { const w = (g.recruitment || {}).window; if (!w) return 'timing unknown'; const f = (m) => new Date(m + '-01T12:00:00Z').toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' }); return f(w.from) + ' to ' + f(w.to); }
  function changeItem(e) {
    const label = { new: 'New', changed: 'Changed', expired: 'Deadline passed', possibly_closed: 'No longer listed', reopened: 'Reopened', page_changed: 'Page changed', window_opened: 'Call may be open', source_added: 'New source' }[e.type] || e.type;
    const link = oppById(e.id) ? '#/opp/' + encodeURIComponent(e.id) : (e.url || '#/upcoming');
    return '<li><span class="when">' + esc(fmtShort(e.at)) + '</span><div><span class="tag">' + esc(label) + '</span> <a href="' + esc(link) + '">' + esc(e.title || e.id) + '</a>' + (e.summary ? '<p class="small muted">' + esc(e.summary) + '</p>' : '') + '</div></li>';
  }
  function countdownText(iso) {
    if (!iso) return 'Not scheduled';
    const ms = new Date(iso) - Date.now();
    if (ms <= 0) return 'Due now (GitHub can delay scheduled runs)';
    const h = Math.floor(ms / 3600000); const m = Math.floor((ms % 3600000) / 60000);
    return 'in ' + (h ? h + ' h ' : '') + m + ' min';
  }

  function listView(view, title, intro, base) {
    const f = filtersFor(view);
    const list = applyFilters(base, f);
    return '<header class="page-head"><h1>' + esc(title) + '</h1><p class="lede">' + intro + '</p></header>' + quickBar(view, f, base) + '<details class="more-filters"' + (['country', 'region', 'funding', 'elig', 'within', 'min'].some((k) => f[k]) || f.sort !== 'score' ? ' open' : '') + '><summary>More filters and sorting</summary>' + filterBar(view, f, base) + '</details>' +
      '<p class="count small muted">' + list.length + ' of ' + base.length + ' shown' + (f.hideHard && base.some((o) => evalOf(o).hard.length) ? ', ' + base.filter((o) => evalOf(o).hard.length).length + " you can't take are hidden" : '') + (base.some((o) => isHidden(o.id)) ? ', ' + base.filter((o) => isHidden(o.id)).length + ' marked not for me. <button type="button" class="linklike" data-action="unhide">Bring back</button>' : '') + '</p>' + oppList(list);
  }
  VIEWS.apply = function () {
    const all = items('opportunities');
    const now = all.filter((o) => evalOf(o).recommendation.code === 'APPLY_NOW');
    const clarify = all.filter((o) => evalOf(o).recommendation.code === 'CLARIFY');
    const f = filtersFor('apply');
    return '<header class="page-head"><h1>Apply now</h1><p class="lede">Funded or salaried positions you appear to qualify for, scoring 70 or more, with an open deadline. Anything with a requirement you cannot meet is never listed here.</p></header>' +
      filterBar('apply', f, now.concat(clarify)) + oppList(applyFilters(now, f), 'Nothing meets every condition yet. Check the "Clarify first" list below.') +
      section('Clarify first, then apply', '<p class="lede small">Good fits with one open question, such as a degree equivalence or a start date. Each shows the question to ask.</p>' + oppList(applyFilters(clarify, f), 'No items need clarification.'));
  };
  VIEWS.funded = function () {
    const base = items('opportunities').filter((o) => ['fully_funded_international', 'competitive_full_scholarship', 'guaranteed_package'].includes((o.funding || {}).class));
    return listView('funded', 'Fully funded PhDs', 'Studentships and scholarships that cover fees and living costs. Check the funding panel on each for international fee cover.', base);
  };
  VIEWS.salaried = function () {
    const base = items('opportunities').filter((o) => (o.funding || {}).class === 'salaried');
    return listView('salaried', 'Salaried PhDs', 'Doctoral positions with an employment contract, salary and benefits, common in the Netherlands, the Nordic countries, Germany, Switzerland and Austria.', base);
  };
  VIEWS.all = function () {
    return listView('all', 'All opportunities', 'Everything currently tracked, including positions with unconfirmed funding. Hand-checked records are marked.', items('opportunities'));
  };
  VIEWS.search = function () { return VIEWS.all(); };

  VIEWS.upcoming = function () {
    const comps = items('competitions');
    const grants = items('grants').filter((g) => (g.recruitment || {}).status === 'predicted');
    const upcomingOpps = items('opportunities').filter((o) => o.status === 'upcoming');
    const compRows = comps.map((c) => '<tr><td><a href="' + esc(c.url) + '" rel="noopener" target="_blank">' + esc(c.name) + '</a><p class="small muted">' + esc(c.pattern || '') + '</p>' +
      (c.eligibility_note ? '<p class="small">' + esc(c.eligibility_note) + '</p>' : '') + (c.watch && c.watch.changed ? '<p class="small"><span class="tag tone-warn">Page changed ' + esc(fmtShort(c.watch.checked_at)) + '</span></p>' : '') + '</td>' +
      '<td>' + esc(countryName(c.country)) + '</td><td>' + (c.status === 'confirmed' ? '<span class="badge tone-good">✓ Confirmed</span>' : '<span class="badge tone-neutral">◌ Expected</span>') + '</td>' +
      '<td>' + esc(monthRange(c.expected_open, c.expected_deadline)) + '<p class="small muted">' + esc(c.basis || '') + '</p></td><td>' + esc(fundingText(c.funding_class)) + '</td><td>' + esc(fmtShort(c.next_check)) + '</td></tr>').join('');
    return '<header class="page-head"><h1>Upcoming opportunities</h1><p class="lede">Calls that are not open yet. "Expected" dates are predictions from earlier rounds; nothing here is an open vacancy until its own advert says so.</p></header>' +
      section('Annual competitions and expected calls', '<div class="table-wrap"><table><thead><tr><th>Call</th><th>Country</th><th>Status</th><th>Expected window</th><th>Funding</th><th>Next check</th></tr></thead><tbody>' + compRows + '</tbody></table></div>') +
      section('Announced but not open yet', oppList(upcomingOpps, 'None at the moment.')) +
      section('Predicted recruitment from new grants', grants.length ? '<ul class="plain">' + grants.map((g) => '<li><a href="' + esc(g.source_url || '#/grants') + '" target="_blank" rel="noopener">' + esc(g.acronym ? g.acronym + ': ' + g.title : g.title) + '</a>, ' + esc(g.pi || 'PI not named') + ', ' + esc(g.institution || '') + '. <span class="muted">Prediction: ' + esc(windowText(g)) + '. ' + esc((g.recruitment || {}).basis || '') + '</span></li>').join('') + '</ul>' : '<p class="empty">No predictions yet.</p>');
  };
  function monthRange(a, b) {
    const f = (m) => (m ? new Date(m + (m.length === 7 ? '-01' : '') + 'T12:00:00Z').toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' }) : '?');
    return a || b ? 'Opens ' + f(a) + ', closes ' + f(b) : 'Not known';
  }

  VIEWS.grants = function () {
    const q = query();
    const list = items('grants').filter((g) => !q || [g.title, g.acronym, g.pi, g.institution, g.funder, (g.topics || []).join(' ')].join(' ').toLowerCase().includes(q));
    const rows = list.map((g) => {
      const r = g.recruitment || {};
      const evid = r.status === 'confirmed' && r.evidence && r.evidence.opportunity_id ? '<p class="small"><a href="#/opp/' + encodeURIComponent(r.evidence.opportunity_id) + '">' + esc(r.evidence.title || 'Advert') + '</a>. ' + esc(r.evidence.why || '') + '</p>' : '';
      const rec = r.status === 'confirmed' ? '<span class="badge tone-good">✓ Recruitment confirmed</span>' + evid : r.status === 'window_passed' ? '<span class="badge tone-neutral">◌ Main window passed</span>' : '<span class="badge tone-neutral">◌ Predicted</span>';
      return '<tr><td><a href="' + esc(g.source_url || '#') + '" target="_blank" rel="noopener">' + esc(g.acronym ? g.acronym + ': ' : '') + esc(g.title) + '</a><p class="small muted">' + esc((g.topics || []).join(', ')) + '</p></td>' +
        '<td>' + esc(g.pi || 'Not named') + '</td><td>' + esc(g.institution || '') + '<br><span class="small muted">' + esc(countryName(g.country)) + '</span></td><td>' + esc(g.funder || '') + '<br><span class="small muted">' + esc(g.scheme || '') + '</span></td>' +
        '<td class="num">' + esc(g.amount ? money(g.amount, g.currency) : 'Not captured') + '</td><td>' + esc(g.award_date ? fmtShort(g.award_date) : '-') + '</td><td class="num">' + Math.round(g.relevance || 0) + '</td>' +
        '<td>' + rec + '<p class="small">' + esc(windowText(g)) + '</p></td><td>' + esc(fmtShort(r.next_check)) + '</td></tr>';
    }).join('');
    return '<header class="page-head"><h1>Research grants</h1><p class="lede">Recently awarded projects that may hire doctoral candidates in the next 6 to 24 months. A grant is shown as a vacancy only when there is recruitment evidence; until then the hiring window is a labelled prediction.</p></header>' +
      '<div class="table-wrap"><table><thead><tr><th>Project</th><th>Principal investigator</th><th>Institution</th><th>Funder and scheme</th><th>Amount</th><th>Awarded</th><th>Relevance</th><th>Recruitment</th><th>Next check</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  };

  VIEWS.supervisors = function () {
    const q = query();
    const contactsByName = {};
    Object.values(state.contacts).forEach((c) => { contactsByName[(c.supervisor_id || '') || ''] = c; contactsByName[String(c.name || '').toLowerCase()] = c; });
    const f = filtersFor('supervisors');
    if (f.fit === undefined) { f.fit = '50'; }
    const all = items('supervisors');
    const fitOf = (s) => (s.compatibility || {}).score || 0;
    const list = all.filter((s) => (!q || [s.name, s.institution, (s.interests || []).join(' '), s.group].join(' ').toLowerCase().includes(q)) &&
      (s.verification !== 'openalex' || fitOf(s) >= +(f.fit || 0)) && (!f.country || s.country === f.country))
      .sort((a, b) => (a.verification === 'openalex') - (b.verification === 'openalex') || fitOf(b) - fitOf(a) || a.name.localeCompare(b.name));
    const sc = Array.from(new Set(all.map((s) => s.country).filter(Boolean))).sort((a, b) => countryName(a).localeCompare(countryName(b)));
    const opt = (v, l, cur) => '<option value="' + esc(v) + '"' + (String(cur) === String(v) ? ' selected' : '') + '>' + esc(l) + '</option>';
    const filterForm = '<form class="filters" data-filters="supervisors"><label>Minimum fit for researchers found automatically<select name="fit">' +
      ['0', '30', '50', '70', '90'].map((v) => opt(v, v === '0' ? 'Show all' : v + ' or more', f.fit)).join('') + '</select></label>' +
      '<label>Country<select name="country">' + opt('', 'All countries', f.country || '') + sc.map((c) => opt(c, countryName(c), f.country || '')).join('') + '</select></label></form>' +
      '<p class="count small muted">' + list.length + ' of ' + all.length + ' shown. People from your own lists come first; others were found through recent publications (OpenAlex) and are sorted by fit.</p>';
    const extra = Object.values(state.contacts).filter((c) => !items('supervisors').some((s) => s.id === c.supervisor_id || s.name.toLowerCase() === String(c.name || '').toLowerCase()));
    const rows = list.map((s) => {
      const c = contactsByName[s.id] || contactsByName[s.name.toLowerCase()];
      return '<tr><td><strong>' + esc(s.name) + '</strong>' + (s.verification === 'seed' ? '<p class="small muted">From your earlier target list; check the official profile</p>' : s.verification === 'openalex' ? '<p class="small muted">Found through recent publications</p>' : '') + '</td><td>' + esc(s.institution || '') + '<br><span class="small muted">' + esc(s.group || '') + '</span></td>' +
        '<td class="num">' + ((s.compatibility || {}).score || 0) + '</td><td class="small">' + esc((s.interests || []).join(', ')) + ((s.grants || []).length ? '<br><span class="tag">Grant: ' + esc(s.grants.join(', ').replace(/grant-erc-/g, '')) + '</span>' : '') + '</td>' +
        '<td class="small">' + (c ? esc(c.status || '') + (c.last_contacted ? '<br>Last contact ' + esc(fmtShort(c.last_contacted)) : '') + (c.follow_up ? '<br>Follow up ' + esc(fmtShort(c.follow_up)) : '') : '<span class="muted">No contact logged</span>') + '</td>' +
        '<td class="actions-cell"><button type="button" class="btn-quiet" data-action="log-contact" data-sup="' + esc(s.id) + '">Log contact</button><button type="button" class="btn-quiet" data-action="draft-email" data-sup="' + esc(s.id) + '">Draft email</button></td></tr>';
    }).join('');
    const extraRows = extra.map((c) => '<tr><td><strong>' + esc(c.name) + '</strong></td><td>' + esc(c.institution || '') + '</td><td class="num">-</td><td class="small muted">Private contact</td><td class="small">' + esc(c.status || '') + (c.follow_up ? '<br>Follow up ' + esc(fmtShort(c.follow_up)) : '') + '</td><td class="actions-cell"><button type="button" class="btn-quiet" data-action="log-contact" data-contact="' + esc(c.id) + '">Edit</button></td></tr>').join('');
    return '<header class="page-head"><h1>Supervisor intelligence</h1><p class="lede">Researchers working on your topics. Fit scores compare their public work with your interests. Contact history is private to this browser. Emails are drafts only; nothing is sent automatically.</p></header>' +
      filterForm + '<div class="table-wrap"><table><thead><tr><th>Name</th><th>Institution</th><th>Fit</th><th>Research interests</th><th>Your contact</th><th><span class="visually-hidden">Actions</span></th></tr></thead><tbody>' + rows + extraRows + '</tbody></table></div>';
  };

  VIEWS.groups = function () {
    const q = query();
    const list = items('groups').filter((g) => !q || [g.name, g.institution, (g.topics || []).join(' '), (g.people || []).join(' ')].join(' ').toLowerCase().includes(q));
    return '<header class="page-head"><h1>Research groups</h1><p class="lede">Groups to watch. An active group, one that advertises any post or wins a grant, is often about to hire.</p></header><ul class="rows plain-rows">' +
      list.map((g) => '<li class="row-simple"><div><strong>' + (g.url ? '<a href="' + esc(g.url) + '" target="_blank" rel="noopener">' + esc(g.name) + '</a>' : esc(g.name)) + '</strong>, ' + esc(g.institution || '') + ' <span class="muted">(' + esc(countryName(g.country)) + ')</span>' +
        '<p class="small">' + esc((g.people || []).join(', ')) + (g.topics && g.topics.length ? '<span class="muted">. Topics: ' + esc(g.topics.join(', ')) + '</span>' : '') + '</p>' +
        (g.recruitment_evidence ? '<p class="small">' + esc(g.recruitment_evidence) + '</p>' : '') + '<p class="small muted">' + (g.verification === 'verified' ? 'Checked ' + esc(fmtShort(g.verified_at)) : 'From your earlier target list; not yet checked') + '</p></div></li>').join('') + '</ul>';
  };

  VIEWS.eligibility = function () {
    const p = state.profile;
    const options = items('opportunities').map((o) => '<option value="' + esc(o.id) + '">' + esc(shortName(o)) + '</option>').join('');
    const profileSummary = E.hasProfile(p)
      ? '<ul class="plain">' + (p.degrees || []).map((d) => '<li>' + esc(d.level === 'bachelor' ? 'Bachelor\'s' : 'Master\'s') + ': ' + esc(d.subject) + ', ' + esc(d.institution) + ' (' + esc(d.completed ? (d.grade_text || 'completed') : 'expected ' + fmtDate(d.expected_completion)) + ')</li>').join('') +
        '<li>Earliest start: ' + esc(fmtDate(p.earliest_start)) + '</li><li>Institution-specific evidence: ' + ((p.institution_evidence || []).length ? esc(p.institution_evidence.map((e) => e.institution + ' (' + e.unit + ')').join('; ')) : 'none') + '</li></ul>'
      : '<p class="notice">No profile loaded. Import it in <a href="#/settings">Settings</a>.</p>';
    return '<header class="page-head"><h1>Eligibility checker</h1><p class="lede">Admission and funding eligibility are assessed separately. Evidence shown is from official pages; equivalences are never assumed.</p></header>' +
      '<div class="split">' + section('Your profile (private)', profileSummary) +
      section('Check a tracked opportunity', '<label class="stack">Opportunity<select id="checker-opp"><option value="">Choose one</option>' + options + '</select></label><div id="checker-out"></div>') + '</div>' +
      section('Check an advert you found', '<p class="small muted">Paste the advert text. PhD Radar reads requirements with rules, not a language model, so check anything it marks unclear.</p><label class="stack visually-hidden-label">Advert text<textarea id="checker-text" rows="8"></textarea></label><button type="button" data-action="checker-paste">Check this advert</button><div id="checker-paste-out"></div>');
  };
  function eligibilityPanel(opp, ev) {
    const icon = { pass: '✓', likely: '✓', na: '·', conditional: '◐', clarify: '?', longshot: '◔', fail: '✕', unknown: '…', note: 'i', risk: '!' };
    const tone = { pass: 'good', likely: 'good', na: 'neutral', conditional: 'warn', clarify: 'warn', longshot: 'risk', fail: 'risk', unknown: 'neutral', note: 'neutral' };
    const crit = (list) => '<ul class="criteria">' + list.map((c) => '<li class="tone-' + (tone[c.result] || 'neutral') + '"><span class="crit-icon" aria-hidden="true">' + (icon[c.result] || '·') + '</span><div><strong>' + esc(c.label) + '</strong> <span class="small muted">(' + esc(c.result) + ')</span><p>' + esc(c.detail) + '</p>' +
      ((c.evidence || []).filter((e) => e.text || e.url).map((e) => '<p class="evidence">' + (e.private ? 'Your private evidence: ' : 'Evidence: ') + esc(e.text || '') + (e.url ? ' <a href="' + esc(e.url) + '" target="_blank" rel="noopener">source</a>' : '') + '</p>').join('')) + '</div></li>').join('') + '</ul>';
    return '<div class="elig-grid"><div><h3>Academic admission ' + eligBadge(ev.admission.status) + '</h3>' + crit(ev.admission.criteria) + '</div>' +
      '<div><h3>Funding eligibility <span class="badge tone-' + (ev.funding.status === 'ELIGIBLE' ? 'good' : ev.funding.status === 'INELIGIBLE' ? 'risk' : 'warn') + '">' + esc(sentence(ev.funding.status)) + '</span></h3>' + crit(ev.funding.criteria) +
      '<h3>Is the money enough?</h3><p><span class="badge tone-' + (['SUFFICIENT', 'LIKELY_SUFFICIENT'].includes(ev.sufficiency.status) ? 'good' : ['UNKNOWN'].includes(ev.sufficiency.status) ? 'neutral' : 'warn') + '">' + esc(ev.sufficiency.label) + '</span> ' + esc(ev.sufficiency.detail) + '</p></div></div>';
  }

  VIEWS.opp = function (args) {
    const id = decodeURIComponent(args[0] || '');
    const opp = oppById(id);
    if (!opp) return '<p class="empty">This opportunity is no longer in the data. It may have been archived. <a href="#/archive">Open the archive</a>.</p>';
    const ev = evalOf(opp);
    const f = opp.funding || {};
    const app = opp.application || {};
    const d = opp.dates || {};
    const tracked = state.tracker[opp.id];
    const dl = ev.deadlines;
    const deadlineRows = dl.all.map((x) => '<li class="' + (dl.earliest && x.utc === dl.earliest.utc && x.key === dl.earliest.key ? 'is-earliest' : '') + (x.daysLeft < 0 ? ' is-past' : '') + '"><span class="when">' + esc(fmtDate(x.utc)) + '</span><div>' + esc(x.label) +
      '<p class="small muted">' + esc(x.local ? x.local.replace('T', ' ') + ' ' + x.tz + (x.time_stated === false ? ' (time not stated; end of day assumed)' : '') : '') + ', ' + esc(relDays(x.daysLeft)) + '</p></div></li>').join('');
    const facts = [
      ['Funding type', fundingText(f.class)], ['Amount', f.annual_amount || f.monthly_amount ? money(f.annual_amount || f.monthly_amount * 12, f.currency) + ' a year' + (f.monthly_amount ? ' (' + money(f.monthly_amount, f.currency) + ' a month)' : '') : 'Not captured'],
      ['Basis', f.amount_basis || 'Not stated'], ['Duration', f.duration_years ? f.duration_years + ' years' : 'Not stated'],
      ['International tuition', f.international_fees_covered === true ? 'Covered' : f.international_fees_covered === false ? 'Not covered' : f.international_fees_covered === 'limited' ? 'Covered for some awards only' : 'Not stated'],
      ['Fee shortfall', f.fee_shortfall || 'Not stated'], ['Research costs', f.research_expenses || 'Not stated'], ['Benefits', f.benefits || 'Not stated'],
      ['Health insurance', f.health_insurance || 'Not stated'], ['Relocation and visa', f.relocation || f.visa_info || 'Not stated'],
      ['Funding with admission', f.guaranteed_with_admission === true ? 'Guaranteed' : f.separate_competition ? 'Separate competitive application' : f.guaranteed_with_admission === false ? 'Not guaranteed' : 'Not stated'],
      ['Restrictions', f.restrictions || (f.international_eligible === false ? 'Home students only' : 'None stated')]
    ];
    const sup = (opp.supervisors || []).map((s) => '<li>' + esc(s.name) + (s.role ? ', <span class="muted">' + esc(s.role) + '</span>' : '') + (s.email ? ' <a href="mailto:' + esc(s.email) + '">' + esc(s.email) + '</a>' : '') + (s.profile_url ? ' <a href="' + esc(s.profile_url) + '" target="_blank" rel="noopener">profile</a>' : '') + '</li>').join('');
    return '<article class="detail"><header class="page-head"><p class="crumbs"><a href="javascript:history.back()">Back</a></p><h1>' + esc(opp.title) + '</h1>' +
      '<p class="lede">' + esc([opp.institution, opp.department].filter(Boolean).join(', ')) + '<br>' + esc([opp.city, countryName(opp.country)].filter(Boolean).join(', ')) + '</p>' +
      '<p class="row-tags">' + (E.hasProfile(state.profile) ? eligBadge(ev.admission.status) : '') + '<span class="tag">' + esc(fundingText(f.class)) + '</span>' + recBadge(ev.recommendation) + '<span class="tag">Score ' + ev.score.total + ', ' + esc(ev.score.band) + '</span></p></header>' +
      '<div class="detail-grid"><div class="detail-main">' +
      '<section class="callout"><h2>Next action</h2><p class="callout-text">' + esc(ev.next.text) + (ev.next.by ? ' <strong>By ' + esc(fmtDate(ev.next.by)) + '.</strong>' : '') + '</p>' +
      (dl.earliest ? '<p>Earliest deadline that needs action: <strong>' + esc(dl.earliest.label) + ', ' + esc(fmtDate(dl.earliest.utc)) + '</strong> (' + esc(relDays(dl.earliest.daysLeft)) + ').</p>' : '<p>No upcoming deadline is recorded. Check the advert.</p>') +
      (dl.warning ? '<p class="warning">' + esc(dl.warning) + '</p>' : '') + (ev.hard.length ? '<p class="warning">' + esc(ev.hard.map((h) => h.reason).join(' ')) + '</p>' : '') + '</section>' +
      section('About this opportunity', '<p>' + esc(opp.description || 'No description captured.') + '</p>' + (opp.research_group ? '<p><strong>Research group:</strong> ' + esc(opp.research_group) + '</p>' : '') + (sup ? '<h3>People</h3><ul class="plain">' + sup + '</ul>' : '')) +
      section('Why it scored ' + ev.score.total, C.meters(ev.score.parts) + '<p class="small muted">Scores describe fit, not your chance of admission.</p>') +
      section('Eligibility', eligibilityPanel(opp, ev)) +
      section('Funding', '<dl class="facts">' + facts.map(([k, v]) => '<div><dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd></div>').join('') + '</dl>' + ((f.evidence || []).length ? '<p class="evidence">Evidence: ' + f.evidence.map((e) => esc(e.note || '') + (e.url ? ' <a href="' + esc(e.url) + '" target="_blank" rel="noopener">source</a>' : '')).join(' ') + '</p>' : '')) +
      section('Dates', '<ul class="timeline">' + deadlineRows + '</ul><p>Start: ' + esc(d.start ? fmtDate(d.start) : (d.start_text || 'not stated')) + (d.start_flexible ? ' (flexible by agreement)' : '') + '. ' + esc(ev.start.detail) + '</p>' +
        (d.opens ? '<p>Opened: ' + esc(fmtDate(d.opens)) + '</p>' : '') + (d.interviews ? '<p>Interviews: ' + esc(d.interviews) + '</p>' : '') + (d.outcome ? '<p>Outcome: ' + esc(d.outcome) + '</p>' : '')) +
      section('Applying', ((app.documents || []).length ? '<h3>Documents</h3><ul class="plain">' + app.documents.map((x) => '<li>' + esc(x) + '</li>').join('') + '</ul>' : '<p class="muted">Required documents not captured.</p>') +
        (app.proposal ? '<p><strong>Proposal:</strong> ' + esc(app.proposal) + '</p>' : '') + (app.references ? '<p><strong>References:</strong> ' + esc(app.references) + '</p>' : '') +
        (app.supervisor_contact_required ? '<p class="warning">Supervisor support is required. ' + esc(app.supervisor_contact_note || '') + '</p>' : '')) +
      '<div class="split">' + section('Reasons to apply', ev.reasons.length ? '<ul class="plain">' + ev.reasons.map((r) => '<li>' + esc(r) + '</li>').join('') + '</ul>' : '<p class="muted">None stand out yet.</p>') +
      section('Possible weaknesses', ev.weaknesses.length ? '<ul class="plain">' + ev.weaknesses.map((r) => '<li>' + esc(r) + '</li>').join('') + '</ul>' : '<p class="muted">None found.</p>') + '</div>' +
      section('Verification', '<p>' + esc(opp.verification && opp.verification.method === 'manual-web' ? 'Checked by hand on ' + fmtDate(opp.verification.verified_at) + '.' : 'Collected automatically' + (opp.last_seen ? '; last seen ' + fmtDate(opp.last_seen) : '') + '.') + ' ' + esc((opp.verification || {}).notes || '') + '</p>' +
        '<ul class="plain small">' + ((opp.verification || {}).sources || []).map((u) => '<li><a href="' + esc(u) + '" target="_blank" rel="noopener">' + esc(u) + '</a></li>').join('') + '</ul>' +
        (opp.link_quality === 'aggregator' ? '<p class="warning">The link goes to an aggregator. The employer\'s own page has not been found yet.</p>' : '') +
        ((opp.changes || []).length ? '<h3>Change log</h3><ul class="plain small">' + opp.changes.map((c) => '<li>' + esc(fmtDate(c.at)) + ': ' + esc(c.summary) + '</li>').join('') + '</ul>' : '')) +
      '</div><aside class="detail-side" aria-label="Actions"><div class="side-box">' +
      (app.vacancy_url ? '<a class="btn" href="' + esc(app.vacancy_url) + '" target="_blank" rel="noopener">Open the official page</a>' : '') +
      (app.apply_url && app.apply_url !== app.vacancy_url ? '<a class="btn btn-quiet" href="' + esc(app.apply_url) + '" target="_blank" rel="noopener">Application link</a>' : '') +
      '<button type="button" class="btn-quiet" data-action="save" data-id="' + esc(opp.id) + '">' + (state.saved[opp.id] ? 'Saved' : 'Save') + '</button>' +
      (tracked ? '<a class="btn-quiet btn" href="#/tracker">In tracker: ' + esc(tracked.stage) + '</a>' : '<button type="button" class="btn-quiet" data-action="track" data-id="' + esc(opp.id) + '">Add to application tracker</button>') +
      '<button type="button" class="btn-quiet" data-action="ics-opp" data-id="' + esc(opp.id) + '">Add deadlines to calendar (.ics)</button>' +
      ((opp.supervisors || []).length ? '<button type="button" class="btn-quiet" data-action="draft-email" data-opp="' + esc(opp.id) + '">Draft an email to the contact</button>' : '') +
      '</div><dl class="facts compact"><div><dt>Last verified</dt><dd>' + esc(opp.last_verified ? fmtDate(opp.last_verified) : 'Not checked by hand') + '</dd></div><div><dt>First seen</dt><dd>' + esc(fmtDate(opp.first_seen)) + '</dd></div><div><dt>Found through</dt><dd>' + esc(opp.discovered_via || 'Curated research') + '</dd></div></dl></aside></div></article>';
  };

  VIEWS.tracker = function () {
    const cards = Object.values(state.tracker);
    const cols = E.STAGES.map((stage) => {
      const inStage = cards.filter((c) => (c.stage || 'Discovered') === stage);
      return '<section class="kcol" data-stage="' + esc(stage) + '" aria-label="' + esc(stage) + '"><h2>' + esc(stage) + ' <span class="num muted">' + inStage.length + '</span></h2><ul>' +
        inStage.map((c) => {
          const opp = c.opp_id ? oppById(c.opp_id) : null;
          const next = (c.deadlines || []).map((x) => x.date).filter(Boolean).sort()[0] || (opp && evalOf(opp).deadlines.earliest ? evalOf(opp).deadlines.earliest.utc.slice(0, 10) : null) || c.follow_up;
          const done = (c.checklist || []).filter((x) => x.done).length;
          return '<li class="kcard" draggable="true" data-card="' + esc(c.id) + '"><button type="button" class="kcard-open" data-action="open-card" data-card="' + esc(c.id) + '">' + esc(c.title || (opp && opp.title) || 'Untitled') + '</button>' +
            '<p class="small muted">' + esc(opp ? opp.institution || '' : '') + (next ? (opp ? ', ' : '') + 'next ' + esc(fmtShort(next)) : '') + ((c.checklist || []).length ? ', checklist ' + done + '/' + c.checklist.length : '') + '</p>' +
            '<div class="kmove"><button type="button" data-action="move" data-dir="-1" data-card="' + esc(c.id) + '" aria-label="Move to previous stage">‹</button><button type="button" data-action="move" data-dir="1" data-card="' + esc(c.id) + '" aria-label="Move to next stage">›</button></div></li>';
        }).join('') + '</ul></section>';
    }).join('');
    return '<header class="page-head"><h1>Application tracker</h1><p class="lede">Drag cards between stages, or use the arrow buttons. Everything here is private to this browser. Export a backup now and then.</p></header>' +
      '<div class="toolbar"><button type="button" data-action="new-card">Add a card</button><button type="button" class="btn-quiet" data-action="export-csv">Export CSV</button><button type="button" class="btn-quiet" data-action="export-json">Export JSON</button>' +
      '<button type="button" class="btn-quiet" data-action="export-ics">Export calendar (.ics)</button><label class="btn-quiet btn file-btn">Import JSON<input type="file" accept="application/json" data-action="import-json" hidden></label></div>' +
      '<div class="kanban" role="list">' + cols + '</div>';
  };

  function calendarEvents() {
    const evs = [];
    for (const o of items('opportunities')) {
      const ev = evalOf(o);
      if (ev.hard.length && !state.tracker[o.id]) continue;
      if (!ev.primary && !state.tracker[o.id] && !state.saved[o.id]) continue;
      for (const d of ev.deadlines.all) if (d.daysLeft >= -1) evs.push({ uid: o.id + '-' + d.key, date: d.utc.slice(0, 10), start: d.time_stated && !d.derived ? d.utc : null, title: d.label + ': ' + shortName(o), chip: shortName(o), oppId: o.id, kind: d.derived ? 'suggested' : 'deadline', href: '#/opp/' + encodeURIComponent(o.id), url: (o.application || {}).vacancy_url, alarms: d.derived ? [3, 1] : [14, 7, 1] });
    }
    for (const t of Object.values(state.tracker)) {
      for (const d of t.deadlines || []) if (d.date) evs.push({ uid: t.id + '-' + d.label, date: d.date, title: d.label + ': ' + (t.title || ''), chip: d.label, kind: 'tracker', href: '#/tracker', alarms: [3, 1] });
      if (t.follow_up) evs.push({ uid: t.id + '-follow', date: t.follow_up, title: 'Follow up: ' + (t.title || ''), chip: 'Follow up: ' + (t.title || ''), kind: 'followup', href: '#/tracker', alarms: [1] });
    }
    for (const c of Object.values(state.contacts)) if (c.follow_up) evs.push({ uid: c.id + '-follow', date: c.follow_up, title: 'Follow up with ' + c.name, chip: c.name, kind: 'followup', href: '#/supervisors', alarms: [1] });
    return evs.sort((a, b) => a.date.localeCompare(b.date));
  }
  const KIND_LABEL = { deadline: 'Deadline', suggested: 'Suggested date', tracker: 'Your deadline', followup: 'Follow-up' };
  VIEWS.calendar = function () {
    const evs = calendarEvents();
    const today = state.now.toISOString().slice(0, 10);
    const months = [0, 1, 2].map((k) => { const d = new Date(Date.UTC(state.now.getUTCFullYear(), state.now.getUTCMonth() + k, 1)); return d; });
    const grid = months.map((m) => {
      const y = m.getUTCFullYear(); const mo = m.getUTCMonth();
      const first = (new Date(Date.UTC(y, mo, 1)).getUTCDay() + 6) % 7;
      const daysIn = new Date(Date.UTC(y, mo + 1, 0)).getUTCDate();
      let cells = '';
      for (let i = 0; i < first; i++) cells += '<div class="cal-cell is-blank"></div>';
      for (let day = 1; day <= daysIn; day++) {
        const iso = y + '-' + String(mo + 1).padStart(2, '0') + '-' + String(day).padStart(2, '0');
        const here = evs.filter((e) => e.date === iso);
        cells += '<div class="cal-cell' + (iso === today ? ' is-today' : '') + (here.length ? ' has-events' : '') + '"><span class="cal-day">' + day + '</span>' +
          here.slice(0, 3).map((e) => '<a class="cal-ev cal-' + e.kind + '" href="' + esc(e.href) + '" title="' + esc(e.title) + '"><span class="visually-hidden">' + esc(KIND_LABEL[e.kind]) + ': </span>' + esc(e.chip || e.title) + '</a>').join('') + (here.length > 3 ? '<span class="small muted">+' + (here.length - 3) + ' more</span>' : '') + '</div>';
      }
      return '<section class="cal-month"><h2>' + esc(m.toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })) + '</h2><div class="cal-grid" role="grid"><div class="cal-head">Mon</div><div class="cal-head">Tue</div><div class="cal-head">Wed</div><div class="cal-head">Thu</div><div class="cal-head">Fri</div><div class="cal-head">Sat</div><div class="cal-head">Sun</div>' + cells + '</div></section>';
    }).join('');
    const agenda = evs.filter((e) => e.date >= today).slice(0, 40).map((e) => '<li><span class="when">' + esc(fmtShort(e.date)) + '</span><div><a href="' + esc(e.href) + '">' + esc(e.title) + '</a> <span class="tag">' + esc(KIND_LABEL[e.kind]) + '</span></div></li>').join('');
    const key = '<ul class="legend cal-key"><li><span class="cal-ev cal-deadline" aria-hidden="true">&nbsp;</span>Official deadline</li><li><span class="cal-ev cal-suggested" aria-hidden="true">&nbsp;</span>Suggested date (supervisor support)</li><li><span class="cal-ev cal-tracker" aria-hidden="true">&nbsp;</span>Your own deadline</li><li><span class="cal-ev cal-followup" aria-hidden="true">&nbsp;</span>Follow-up</li></ul>';
    return '<header class="page-head"><h1>Deadline calendar</h1><p class="lede">Deadlines for funded opportunities you can take, your own tracker deadlines and follow-ups. Export to your calendar app to get reminders 14, 7 and 1 day before.</p>' +
      '<div class="toolbar"><button type="button" data-action="export-ics-all">Export all to calendar (.ics)</button></div></header>' +
      key + '<div class="cal-wrap">' + grid + '</div>' + section('Coming up', agenda ? '<ol class="actions">' + agenda + '</ol>' : '<p class="empty">No dates ahead.</p>');
  };

  VIEWS.funding = function () {
    const fx = state.data.fx || {};
    const rows = items('opportunities').filter((o) => ['open', 'upcoming'].includes(o.status) && E.PRIMARY_FUNDING.includes((o.funding || {}).class)).map((o) => ({ o, ev: evalOf(o) }));
    rows.sort((a, b) => (b.ev.sufficiency.annualGBP || 0) - (a.ev.sufficiency.annualGBP || 0));
    const bars = C.barList(rows.map((r) => ({ label: shortName(r.o), href: '#/opp/' + encodeURIComponent(r.o.id), value: r.ev.sufficiency.annualGBP,
      benchmark: r.ev.sufficiency.benchGBP, display: r.ev.sufficiency.annualGBP ? money(r.ev.sufficiency.annualGBP, 'GBP') + ' a year' : '', note: r.ev.sufficiency.label })));
    const table = rows.map((r) => { const f = r.o.funding || {}; const s = r.ev.sufficiency;
      return '<tr><td><a href="#/opp/' + encodeURIComponent(r.o.id) + '">' + esc(shortName(r.o)) + '</a></td><td>' + esc(countryName(r.o.country)) + '</td><td>' + esc(fundingText(f.class)) + '</td>' +
        '<td class="num">' + esc(s.annual ? money(s.annual, f.currency) : 'Not captured') + '</td><td class="small">' + esc(f.amount_basis || '') + '</td><td class="num">' + esc(s.annualGBP ? money(s.annualGBP, 'GBP') : '-') + '</td>' +
        '<td class="num">' + esc(s.annualGBP ? money(s.annualGBP / 12, 'GBP') : '-') + '</td><td class="num">' + esc(s.benchGBP ? money(s.benchGBP, 'GBP') : 'Not verified') + '</td><td class="num">' + esc(s.ratio ? s.ratio.toFixed(2) + 'x' : '-') + '</td>' +
        '<td>' + esc(f.international_fees_covered === true ? 'Yes' : f.international_fees_covered === 'limited' ? 'Some awards' : f.international_fees_covered === false ? 'No' : 'Not stated') + '</td></tr>'; }).join('');
    return '<header class="page-head"><h1>Funding comparison</h1><p class="lede">Annual funding converted to pounds, against the official minimum a student visa applicant must show for living costs in that country (the tick). Assumptions: exchange rates are ECB reference rates of ' + esc(fx.date || 'unknown date') + '; salaries are usually gross before tax, stipends usually tax-free; a benchmark is shown only where it was verified.</p></header>' +
      section('Annual funding in pounds', rows.length ? '<div class="bars" role="list">' + bars + '</div><p class="small muted">Bar: annual amount. Tick: visa living-cost minimum (where verified). Rows without an amount still need checking.</p>' : '<p class="empty">No funded opportunities with amounts yet.</p>') +
      section('Table view', '<div class="table-wrap"><table><thead><tr><th>Opportunity</th><th>Country</th><th>Type</th><th>Amount (local)</th><th>Basis</th><th>Per year (GBP)</th><th>Per month (GBP)</th><th>Living-cost minimum (GBP)</th><th>Ratio</th><th>International fees</th></tr></thead><tbody>' + table + '</tbody></table></div>');
  };

  VIEWS.countries = function () {
    const conf = (state.data.countries || {}).countries || {};
    const byC = {};
    for (const o of items('opportunities')) {
      const c = o.country || '??';
      byC[c] = byC[c] || { open: 0, funded: 0, salaried: 0, next: null };
      const ev = evalOf(o);
      if (o.status === 'open') byC[c].open += 1;
      if (E.PRIMARY_FUNDING.includes((o.funding || {}).class)) byC[c].funded += 1;
      if ((o.funding || {}).class === 'salaried') byC[c].salaried += 1;
      const d = ev.deadlines.earliest; if (d && (!byC[c].next || d.utc < byC[c].next)) byC[c].next = d.utc;
    }
    const codes = Array.from(new Set(Object.keys(conf).concat(Object.keys(byC)))).filter((c) => c !== '??' && c !== 'EU');
    codes.sort((a, b) => ((conf[a] || {}).priority || 9) - ((conf[b] || {}).priority || 9) || (byC[b] ? byC[b].open : 0) - (byC[a] ? byC[a].open : 0));
    const max = Math.max(1, ...codes.map((c) => (byC[c] || {}).open || 0));
    const rows = codes.map((c) => { const k = conf[c] || {}; const s = byC[c] || { open: 0, funded: 0, salaried: 0 }; const b = k.benchmark;
      return '<tr><td><a href="#/all?country=' + esc(c) + '">' + esc(k.name || c) + '</a><br><span class="small muted">Priority ' + esc(k.priority || '-') + '</span></td>' +
        '<td><div class="mini-bar"><span style="width:' + ((s.open / max) * 100).toFixed(0) + '%"></span></div><span class="num">' + s.open + '</span></td><td class="num">' + s.funded + '</td><td class="num">' + s.salaried + '</td><td>' + esc(s.next ? fmtShort(s.next) : '-') + '</td>' +
        '<td class="small">' + esc(k.model || '') + (k.duration ? ' ' + esc(k.duration) + '.' : '') + '</td><td class="small">' + (b ? esc(money(b.monthly, b.currency)) + ' a month' + (b.monthly_london ? ' (' + esc(money(b.monthly_london, b.currency)) + ' London)' : '') + '<br><span class="muted">' + esc(b.label) + '</span>' : '<span class="muted">Not verified</span>') + '</td>' +
        '<td class="small">' + (k.visa ? '<a href="' + esc(k.visa.url) + '" target="_blank" rel="noopener">' + esc(k.visa.route) + '</a>' : '') + '</td></tr>'; }).join('');
    return '<header class="page-head"><h1>Country explorer</h1><p class="lede">How PhDs are funded in each country, what is open now, and the official living-cost minimum where it has been verified.</p></header>' +
      '<div class="table-wrap"><table><thead><tr><th>Country</th><th>Open now</th><th>Funded</th><th>Salaried</th><th>Next deadline</th><th>Typical model</th><th>Living-cost minimum</th><th>Visa route</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  };

  VIEWS.saved = function () {
    const savedOpps = Object.keys(state.saved).map(oppById).filter(Boolean);
    const searches = state.searches.map((s) => '<li class="row-simple"><div><strong>' + esc(s.name) + '</strong><p class="small muted">' + esc(s.view) + (s.query ? ', search "' + esc(s.query) + '"' : '') + '</p></div><div><button type="button" data-action="apply-search" data-id="' + esc(s.id) + '">Open</button> <button type="button" class="btn-quiet" data-action="delete-search" data-id="' + esc(s.id) + '">Delete</button></div></li>').join('');
    return '<header class="page-head"><h1>Saved</h1><p class="lede">Opportunities you starred and searches you saved. Stored in this browser.</p></header>' +
      section('Saved opportunities', oppList(savedOpps, 'Star an opportunity to keep it here.')) + section('Saved searches', searches ? '<ul class="rows plain-rows">' + searches + '</ul>' : '<p class="empty">Use "Save this search" on any list.</p>');
  };

  VIEWS.sources = function () {
    const doc = state.data.sources || { sources: [], summary: {} };
    const f = filtersFor('sources');
    const q = query();
    const statusOf = (r) => (['ok'].includes(r.status) ? 'ok' : ['failed', 'offline', 'empty'].includes(r.status) ? 'failed' : ['blocked', 'robots', 'blocked_known'].includes(r.status) ? 'blocked' : 'untested');
    const groups = { ok: 0, failed: 0, blocked: 0, untested: 0 };
    doc.sources.forEach((r) => { groups[statusOf(r)] += 1; });
    const segs = [{ key: 'failed', label: 'Failed last run', count: groups.failed, icon: '✕' }, { key: 'ok', label: 'Working', count: groups.ok, icon: '✓' },
      { key: 'blocked', label: 'Blocked or refused', count: groups.blocked, icon: '!' }, { key: 'untested', label: 'Not yet run, disabled or covered', count: groups.untested, icon: '◌' }];
    const list = doc.sources.filter((r) => (!f.status || statusOf(r) === f.status) && (!f.category || r.category === f.category) && (!q || [r.name, r.institution, r.country, r.adapter, r.error].join(' ').toLowerCase().includes(q)));
    const cats = Array.from(new Set(doc.sources.map((r) => r.category))).sort();
    const label = { ok: '✓ Working', failed: '✕ Failed', blocked: '! Blocked', untested: '◌ Not yet run' };
    const tone = { ok: 'good', failed: 'risk', blocked: 'warn', untested: 'neutral' };
    const rows = list.slice(0, 600).map((r) => { const st = statusOf(r); const hint = { verified_globalopp: 'Worked in GlobalOpp Radar', verified_web: 'Address checked by hand', unverified_url: 'Address not yet confirmed', discovery: 'Website found through ROR', blocked_known: 'Known to refuse automated access', covered: 'Covered by another feed', local: 'Local records', untested: 'Not tested', auto_added: 'Added automatically', auto_disabled: 'Switched off after repeated failures' }[r.status_hint] || '';
      return '<tr><td>' + (r.url ? '<a href="' + esc(r.url) + '" target="_blank" rel="noopener">' + esc(r.name) + '</a>' : esc(r.name)) + (r.discovered_url ? '<br><span class="small muted">Vacancy page: ' + esc(r.discovered_url) + '</span>' : '') + '</td>' +
        '<td>' + esc(r.category) + '</td><td>' + esc(r.country || '-') + '</td><td>' + esc(r.adapter) + '</td><td><span class="badge tone-' + tone[st] + '">' + label[st] + '</span>' + (r.last_run && !['blocked_known', 'covered', 'auto_added', 'auto_disabled'].includes(r.status_hint) ? '' : '<br><span class="small muted">' + esc(hint) + '</span>') + '</td>' +
        '<td>' + esc(r.last_success ? fmtShort(r.last_success) : 'Never') + '</td><td>' + esc(r.last_run ? fmtShort(r.last_run) : 'Never') + '</td><td class="num">' + (r.items_last || 0) + '</td><td class="small" title="' + esc(r.error || r.notes || '') + '">' + esc(clip(r.error || r.notes || '', 140)) + '</td></tr>'; }).join('');
    const opt = (v, l, cur) => '<option value="' + esc(v) + '"' + (cur === v ? ' selected' : '') + '>' + esc(l) + '</option>';
    return '<header class="page-head"><h1>Source health</h1><p class="lede">Every monitored source, whether it worked on its last run, and why it failed. A failed source never removes records it found earlier.</p></header>' +
      section('Status', C.statusBar(segs) + '<p class="small muted">' + doc.sources.length + ' sources registered, ' + ((doc.summary || {}).enabled || 0) + ' enabled. Last checked ' + esc(fmtDate(doc.generated_at)) + '.</p>') +
      '<form class="filters" data-filters="sources"><label>Status<select name="status">' + opt('', 'Any status', f.status || '') + ['ok', 'failed', 'blocked', 'untested'].map((s) => opt(s, label[s].slice(2), f.status || '')).join('') + '</select></label>' +
      '<label>Category<select name="category">' + opt('', 'Any category', f.category || '') + cats.map((c) => opt(c, c, f.category || '')).join('') + '</select></label></form>' +
      '<p class="count small muted">' + list.length + ' shown</p><div class="table-wrap"><table><thead><tr><th>Source</th><th>Category</th><th>Country</th><th>Method</th><th>Status</th><th>Last success</th><th>Last run</th><th>Items</th><th>Error or note</th></tr></thead><tbody>' + rows + '</tbody></table></div>';
  };

  VIEWS.archive = function () {
    const q = query();
    const list = items('archive').filter((o) => matchesQuery(o, q));
    return '<header class="page-head"><h1>Archive</h1><p class="lede">Closed, expired and historical records, kept for reference. Historical records from your watchlist are never shown as open.</p></header>' +
      (list.length ? '<ul class="rows">' + list.map((o) => '<li class="row-simple"><div><a href="#/opp/' + encodeURIComponent(o.id) + '">' + esc(o.title) + '</a><p class="small muted">' + esc([o.institution, countryName(o.country)].filter(Boolean).join(', ')) + '. ' + esc(sentence(o.status)) + (o.archived_at ? ', archived ' + esc(fmtShort(o.archived_at)) : '') + '</p>' + ((o.verification || {}).notes ? '<p class="small">' + esc(o.verification.notes) + '</p>' : '') + '</div></li>').join('') + '</ul>' : '<p class="empty">The archive is empty.</p>');
  };

  VIEWS.settings = function () {
    const p = state.profile;
    const sync = state.settings.sync || {};
    const alerts = Object.assign({ exceptional: true, funded: true, grants: true, eligibility_changes: true, funding_changes: true, windows: true, deadlines: true, followups: true, digest: 'daily' }, state.settings.alerts || {});
    const alertKeys = [['exceptional', 'New exceptional matches (90+)'], ['funded', 'New fully funded or salaried positions'], ['grants', 'Relevant new grants'], ['eligibility_changes', 'Changes in eligibility requirements'],
      ['funding_changes', 'Changes in funding'], ['windows', 'Newly opened or reopened calls'], ['deadlines', 'Upcoming deadlines (30, 14, 7, 3 and 1 days)'], ['followups', 'Supervisor follow-ups (through your calendar export)']];
    const digestConfig = JSON.stringify({ alerts }, null, 1);
    return '<header class="page-head"><h1>Settings and private data</h1><p class="lede">Your profile, tracker, contacts and notes live only in this browser (storage: ' + esc(S.mode) + '). The public site never contains them.</p></header>' +
      section('Profile', (E.hasProfile(p) ? '<p>Profile loaded for <strong>' + esc(p.name || 'you') + '</strong>.</p>' : '<p class="notice">No profile loaded. Personal eligibility is switched off.</p>') +
        '<div class="toolbar"><label class="btn file-btn">Import private file<input type="file" accept="application/json" data-action="import-seed" hidden></label>' +
        '<button type="button" class="btn-quiet" data-action="profile-export">Export profile</button><button type="button" class="btn-quiet" data-action="profile-clear">Remove profile from this browser</button></div>' +
        '<details><summary>Edit profile as JSON</summary><label class="stack">Profile JSON<textarea id="profile-json" rows="14" spellcheck="false">' + esc(JSON.stringify(p || E.defaultProfile(), null, 1)) + '</textarea></label><button type="button" data-action="profile-save">Save profile</button></details>') +
      section('Backup and restore', '<p>Exports include the tracker, contacts, saved items and settings.</p><div class="toolbar"><button type="button" data-action="backup">Download backup (JSON)</button>' +
        '<label class="btn btn-quiet file-btn">Restore backup<input type="file" accept="application/json" data-action="restore" hidden></label></div>' +
        '<div class="toolbar"><label>Passphrase<input type="password" id="passphrase" autocomplete="new-password" minlength="8"></label><button type="button" class="btn-quiet" data-action="backup-enc">Download encrypted backup</button>' +
        '<label class="btn btn-quiet file-btn">Restore encrypted backup<input type="file" accept="application/json" data-action="restore-enc" hidden></label></div>') +
      section('Sync between devices (optional)', '<p class="small">Stores an encrypted backup in a <strong>private</strong> GitHub repository you own, using a fine-grained token with contents access to that repository only. The token stays in this browser.</p>' +
        '<div class="form-grid"><label>Repository (owner/name)<input id="sync-repo" value="' + esc(sync.repo || '') + '" placeholder="your-github-name/phd-radar-private"></label><label>File path<input id="sync-path" value="' + esc(sync.path || 'phd-radar-backup.json') + '"></label>' +
        '<label>Token<input id="sync-token" type="password" value="' + esc(sync.token || '') + '" autocomplete="off"></label><label>Passphrase<input id="sync-pass" type="password" autocomplete="new-password"></label></div>' +
        '<div class="toolbar"><button type="button" data-action="sync-save">Save sync settings</button><button type="button" class="btn-quiet" data-action="sync-push">Push now</button><button type="button" class="btn-quiet" data-action="sync-pull">Pull and merge</button></div>') +
      section('Alerts', '<form id="alert-form" class="checks">' + alertKeys.map(([k, l]) => '<label class="check"><input type="checkbox" name="' + k + '"' + (alerts[k] ? ' checked' : '') + '> ' + esc(l) + '</label>').join('') +
        '<label>Digest<select name="digest"><option value="daily"' + (alerts.digest === 'daily' ? ' selected' : '') + '>Daily</option><option value="weekly"' + (alerts.digest === 'weekly' ? ' selected' : '') + '>Weekly</option><option value="off"' + (alerts.digest === 'off' ? ' selected' : '') + '>Off</option></select></label></form>' +
        '<button type="button" data-action="alerts-save">Save alert choices</button><p class="small">For phone or email digests, GitHub Actions needs these choices and your profile as repository secrets (see the README). Copy this into the <code>RADAR_ALERTS_JSON</code> secret:</p><pre class="code">' + esc(digestConfig) + '</pre>') +
      section('Display', '<button type="button" data-action="theme">Switch light or dark theme</button>');
  };

  // ------------------------------------------------------------------ render and routing
  const NAV_ALIAS = { '': 'overview', search: 'all' };
  function parseHash() {
    const raw = location.hash.replace(/^#\/?/, '');
    const [path, qs] = raw.split('?');
    const parts = path.split('/').filter(Boolean);
    return { name: NAV_ALIAS[parts[0] || ''] || parts[0] || 'overview', args: parts.slice(1), params: new URLSearchParams(qs || '') };
  }
  function render() {
    const { name, args, params } = parseHash();
    if (params.get('country')) { filtersFor(name).country = params.get('country'); saveFilters(); }
    const view = VIEWS[name] || VIEWS.overview;
    state.after = [];
    const main = $('#main');
    main.innerHTML = view(args);
    $$('.nav a').forEach((a) => { if (a.getAttribute('href') === '#/' + name) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    navCounts();
    state.after.forEach((fn) => { try { fn(); } catch (e) { console.error(e); } });
    document.title = ((main.querySelector('h1') || {}).textContent || 'Overview').slice(0, 60) + ' | PhD Radar';
    document.body.classList.remove('nav-open');
  }
  function navCounts() {
    const all = items('opportunities');
    const n = {
      apply: all.filter((o) => evalOf(o).recommendation.code === 'APPLY_NOW').length,
      funded: all.filter((o) => ['fully_funded_international', 'competitive_full_scholarship', 'guaranteed_package'].includes((o.funding || {}).class)).length,
      salaried: all.filter((o) => (o.funding || {}).class === 'salaried').length,
      all: all.length, tracker: Object.keys(state.tracker).length, saved: Object.keys(state.saved).length, grants: items('grants').length
    };
    $$('[data-count]').forEach((el) => { const v = n[el.dataset.count]; el.textContent = v ? String(v) : ''; });
  }
  function routeChanged() { render(); const h = $('#main h1'); if (h) { h.setAttribute('tabindex', '-1'); h.focus({ preventScroll: true }); } window.scrollTo(0, 0); }

  // ------------------------------------------------------------------ actions
  function readFile(input) { return new Promise((resolve, reject) => { const f = input.files && input.files[0]; if (!f) return reject(new Error('No file chosen')); const r = new FileReader(); r.onload = () => resolve(r.result); r.onerror = () => reject(r.error); r.readAsText(f); }); }
  function dialog(title, body, onMount) {
    const dlg = $('#dlg');
    $('#dlg-title').textContent = title;
    $('#dlg-body').innerHTML = body;
    if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
    if (onMount) onMount($('#dlg-body'));
  }
  function closeDialog() { const dlg = $('#dlg'); if (dlg.open && dlg.close) dlg.close(); else dlg.removeAttribute('open'); }
  function askText(title, label, value) {
    return new Promise((resolve) => {
      let done = false; const finish = (v) => { if (!done) { done = true; resolve(v); } };
      dialog(title, '<form id="ask-form" class="card-form"><label class="stack">' + esc(label) + '<input id="ask-input" value="' + esc(value || '') + '" required autocomplete="off"></label>' +
        '<div class="toolbar"><button type="submit">Save</button><button type="button" class="btn-quiet" data-action="dlg-close">Cancel</button></div></form>', (body) => {
        const input = $('#ask-input', body); input.focus();
        $('#ask-form', body).addEventListener('submit', (e) => { e.preventDefault(); const v = input.value.trim(); finish(v || null); closeDialog(); });
        $('#dlg').addEventListener('close', () => finish(null), { once: true });
      });
    });
  }
  function askConfirm(title, message, okLabel) {
    return new Promise((resolve) => {
      let done = false; const finish = (v) => { if (!done) { done = true; resolve(v); } };
      dialog(title, '<p>' + esc(message) + '</p><div class="toolbar"><button type="button" class="danger-btn" id="ask-ok">' + esc(okLabel || 'Confirm') + '</button><button type="button" class="btn-quiet" data-action="dlg-close">Cancel</button></div>', (body) => {
        $('#ask-ok', body).addEventListener('click', () => { finish(true); closeDialog(); });
        $('#dlg').addEventListener('close', () => finish(false), { once: true });
      });
    });
  }
  function showExport(filename, content) {
    dialog('Copy ' + filename, '<p class="small">Downloads are blocked here, so copy the text below and save it as <strong>' + esc(filename) + '</strong>. On your deployed site this button downloads the file.</p>' +
      '<label class="stack visually-hidden-label">Contents<textarea id="export-text" rows="14" readonly spellcheck="false">' + esc(content) + '</textarea></label>' +
      '<div class="toolbar"><button type="button" id="export-copy">Copy</button></div>', (body) => {
      $('#export-copy', body).addEventListener('click', async () => { try { await navigator.clipboard.writeText(content); toast('Copied'); } catch (e) { const t = $('#export-text', body); t.focus(); t.select(); toast('Press Ctrl+C or Cmd+C to copy'); } });
    });
  }

  async function toggleSave(id) {
    if (state.saved[id]) { await S.del('saved', id); toast('Removed from saved'); } else { await S.put('saved', { id, saved_at: new Date().toISOString() }); toast('Saved'); }
    await refreshPrivate();
  }
  async function track(id) {
    const o = oppById(id);
    await S.put('tracker', { id, opp_id: id, title: o ? o.title : id, stage: 'Saved', notes: '', deadlines: [], references: [], checklist: defaultChecklist(o) });
    toast('Added to the tracker'); await refreshPrivate();
  }
  function defaultChecklist(o) {
    const docs = ((o && o.application && o.application.documents) || []).slice(0, 8);
    const base = docs.length ? docs : ['CV', 'Research proposal', 'Cover letter', 'Transcripts', 'References requested'];
    return base.map((label) => ({ label, done: false }));
  }
  async function moveCard(id, dir) {
    const c = state.tracker[id]; if (!c) return;
    const i = Math.max(0, Math.min(E.STAGES.length - 1, E.STAGES.indexOf(c.stage || 'Discovered') + dir));
    await S.put('tracker', Object.assign({}, c, { stage: E.STAGES[i] })); toast('Moved to ' + E.STAGES[i]); await refreshPrivate();
  }
  function openCard(id) {
    const c = state.tracker[id] || { id: 'trk-' + Date.now().toString(36), title: '', stage: 'Discovered', deadlines: [], references: [], checklist: [] };
    const stageOpts = E.STAGES.map((s) => '<option' + (s === c.stage ? ' selected' : '') + '>' + esc(s) + '</option>').join('');
    const dls = (c.deadlines || []).map((d, i) => '<div class="inline"><input name="dl-label-' + i + '" value="' + esc(d.label) + '" aria-label="Deadline label"><input type="date" name="dl-date-' + i + '" value="' + esc(d.date || '') + '" aria-label="Deadline date"></div>').join('');
    const refs = (c.references || []).map((r, i) => '<div class="inline"><input name="ref-name-' + i + '" value="' + esc(r.name) + '" aria-label="Referee"><select name="ref-status-' + i + '" aria-label="Status">' + ['Not asked', 'Asked', 'Agreed', 'Submitted'].map((s) => '<option' + (s === r.status ? ' selected' : '') + '>' + s + '</option>').join('') + '</select></div>').join('');
    const checks = (c.checklist || []).map((x, i) => '<label class="check"><input type="checkbox" name="chk-' + i + '"' + (x.done ? ' checked' : '') + '> ' + esc(x.label) + '</label>').join('');
    dialog(c.title || 'New card', '<form id="card-form" class="card-form" data-card="' + esc(c.id) + '">' +
      '<label class="stack">Title<input name="title" value="' + esc(c.title || '') + '" required></label><label class="stack">Stage<select name="stage">' + stageOpts + '</select></label>' +
      '<label class="stack">Follow-up reminder<input type="date" name="follow_up" value="' + esc(c.follow_up || '') + '"></label>' +
      '<fieldset><legend>Your deadlines</legend>' + dls + '<div class="inline"><input name="dl-label-new" placeholder="Add a deadline label" aria-label="New deadline label"><input type="date" name="dl-date-new" aria-label="New deadline date"></div></fieldset>' +
      '<fieldset><legend>Checklist</legend>' + checks + '<input name="chk-new" placeholder="Add a checklist item" aria-label="New checklist item"></fieldset>' +
      '<fieldset><legend>References</legend>' + refs + '<div class="inline"><input name="ref-name-new" placeholder="Add a referee" aria-label="New referee"></div></fieldset>' +
      '<label class="stack">Notes<textarea name="notes" rows="4">' + esc(c.notes || '') + '</textarea></label><label class="stack">Interview preparation<textarea name="interview_notes" rows="3">' + esc(c.interview_notes || '') + '</textarea></label>' +
      '<div class="toolbar"><button type="submit">Save card</button>' + (state.tracker[c.id] ? '<button type="button" class="btn-quiet danger" data-action="delete-card" data-card="' + esc(c.id) + '">Delete card</button>' : '') + '</div></form>',
    (body) => {
      $('#card-form', body).addEventListener('submit', async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const next = Object.assign({}, c, { title: fd.get('title'), stage: fd.get('stage'), follow_up: fd.get('follow_up') || null, notes: fd.get('notes'), interview_notes: fd.get('interview_notes') });
        next.deadlines = (c.deadlines || []).map((d, i) => ({ label: fd.get('dl-label-' + i), date: fd.get('dl-date-' + i) })).filter((d) => d.label || d.date);
        if (fd.get('dl-label-new') || fd.get('dl-date-new')) next.deadlines.push({ label: fd.get('dl-label-new') || 'Deadline', date: fd.get('dl-date-new') });
        next.checklist = (c.checklist || []).map((x, i) => ({ label: x.label, done: !!fd.get('chk-' + i) }));
        if (fd.get('chk-new')) next.checklist.push({ label: fd.get('chk-new'), done: false });
        next.references = (c.references || []).map((r, i) => ({ name: fd.get('ref-name-' + i), status: fd.get('ref-status-' + i) })).filter((r) => r.name);
        if (fd.get('ref-name-new')) next.references.push({ name: fd.get('ref-name-new'), status: 'Not asked' });
        await S.put('tracker', next); closeDialog(); toast('Card saved'); await refreshPrivate();
      });
    });
  }
  function supervisorById(id) { return items('supervisors').find((s) => s.id === id); }
  function contactFor(sup) { return Object.values(state.contacts).find((c) => c.supervisor_id === sup.id || String(c.name || '').toLowerCase() === String(sup.name || '').toLowerCase()); }
  function logContact(supId, contactId) {
    const sup = supId ? supervisorById(supId) : null;
    const c = (contactId && state.contacts[contactId]) || (sup && contactFor(sup)) || { id: 'c-' + (sup ? sup.id.replace(/^sup-/, '') : Date.now().toString(36)), name: sup ? sup.name : '', institution: sup ? sup.institution : '', supervisor_id: sup ? sup.id : null };
    dialog('Contact log: ' + (c.name || 'new contact'), '<form id="contact-form" class="card-form"><label class="stack">Name<input name="name" value="' + esc(c.name || '') + '"></label><label class="stack">Institution<input name="institution" value="' + esc(c.institution || '') + '"></label>' +
      '<label class="stack">Date last contacted<input type="date" name="last_contacted" value="' + esc((c.last_contacted || '').length === 10 ? c.last_contacted : '') + '"></label><label class="stack">Response status<input name="status" value="' + esc(c.status || '') + '" list="status-list"></label>' +
      '<datalist id="status-list"><option>Awaiting response</option><option>Replied</option><option>Supportive</option><option>Declined</option><option>Get in touch later</option></datalist>' +
      '<label class="stack">Follow-up date<input type="date" name="follow_up" value="' + esc(c.follow_up || '') + '"></label><label class="stack">Public professional email<input type="email" name="email" value="' + esc(c.email || '') + '"></label>' +
      '<label class="stack">Personal notes<textarea name="notes" rows="5">' + esc(c.notes || '') + '</textarea></label><div class="toolbar"><button type="submit">Save contact</button></div></form>',
    (body) => { $('#contact-form', body).addEventListener('submit', async (e) => { e.preventDefault(); const fd = new FormData(e.target); const next = Object.assign({}, c); ['name', 'institution', 'last_contacted', 'status', 'follow_up', 'email', 'notes'].forEach((k) => { next[k] = fd.get(k) || null; }); await S.put('contacts', next); closeDialog(); toast('Contact saved'); await refreshPrivate(); }); });
  }
  function draftEmail(supId, oppId) {
    const opp = oppId ? oppById(oppId) : null;
    let sup = supId ? supervisorById(supId) : null;
    if (!sup && opp && (opp.supervisors || [])[0]) sup = Object.assign({ institution: opp.institution }, opp.supervisors[0]);
    if (!sup) return;
    const contact = sup.id ? contactFor(sup) : null;
    const ev = opp ? evalOf(opp) : null;
    const draft = contact && contact.last_contacted ? D.followUpEmail({ profile: state.profile || {}, supervisor: sup, lastContacted: contact.last_contacted })
      : D.introEmail({ profile: state.profile || {}, supervisor: sup, opportunity: opp ? { title: opp.title, institution: opp.institution, deadline: ev && ev.deadlines.earliest ? ev.deadlines.earliest.utc : null } : null });
    const email = (contact && contact.email) || sup.email || '';
    dialog('Email draft for ' + sup.name, '<p class="small muted">A draft in your words to edit. PhD Radar never sends email.' + (E.hasProfile(state.profile) ? '' : ' Import your profile to fill in your details.') + '</p>' +
      '<label class="stack">Subject<input id="draft-subject" value="' + esc(draft.subject) + '"></label><label class="stack">Message<textarea id="draft-body" rows="16">' + esc(draft.body) + '</textarea></label>' +
      '<div class="toolbar"><button type="button" data-action="copy-draft">Copy</button>' + (email ? '<a class="btn btn-quiet" href="' + esc(D.mailto(email, draft)) + '">Open in your mail app</a><span class="small">To: ' + esc(email) + '</span>' : '<span class="small muted">No public email on record; copy the draft instead.</span>') + '</div>');
  }
  function icsFor(events, name) { X.download(name, X.toICS(events.map((e) => ({ uid: e.uid, title: e.title, start: e.start, date: e.date, url: e.url, alarms: e.alarms, description: 'From PhD Radar. Check the official page before acting.' })), { name: 'PhD Radar' }), 'text/calendar'); }

  async function onAction(el, ev) {
    const a = el.dataset.action;
    try {
      if (a === 'save') return toggleSave(el.dataset.id);
      if (a === 'quick') {
        const f = filtersFor(el.dataset.view); f.quick = f.quick === el.dataset.quick && !el.dataset.go ? '' : el.dataset.quick; saveFilters();
        if (el.dataset.go) { location.hash = '#/' + el.dataset.view; return; }
        render(); const again = $('.qk[data-quick="' + el.dataset.quick + '"]'); if (again) again.focus(); return;
      }
      if (a === 'hide') { setHidden(hiddenIds.concat(el.dataset.id)); render(); toast('Hidden. Bring it back from the line above the list.'); return; }
      if (a === 'unhide') { setHidden([]); render(); return; }
      if (a === 'track') return track(el.dataset.id);
      if (a === 'move') return moveCard(el.dataset.card, +el.dataset.dir);
      if (a === 'open-card') return openCard(el.dataset.card);
      if (a === 'new-card') return openCard(null);
      if (a === 'delete-card') { const id = el.dataset.card; if (await askConfirm('Delete this card?', 'This removes the card, its checklist and notes from this browser. It cannot be undone.', 'Delete card')) { await S.del('tracker', id); toast('Card deleted'); await refreshPrivate(); } return; }
      if (a === 'log-contact') return logContact(el.dataset.sup, el.dataset.contact);
      if (a === 'draft-email') return draftEmail(el.dataset.sup, el.dataset.opp);
      if (a === 'copy-draft') { const text = 'Subject: ' + $('#draft-subject').value + '\n\n' + $('#draft-body').value; await navigator.clipboard.writeText(text); toast('Copied'); return; }
      if (a === 'ics-opp') { const o = oppById(el.dataset.id); const e = evalOf(o); return icsFor(e.deadlines.all.filter((d) => d.daysLeft >= 0).map((d) => ({ uid: o.id + '-' + d.key, title: d.label + ': ' + shortName(o), start: d.time_stated ? d.utc : null, date: d.utc.slice(0, 10), url: (o.application || {}).vacancy_url, alarms: [14, 7, 1] })), 'phd-radar-' + o.id + '.ics'); }
      if (a === 'export-ics' || a === 'export-ics-all') return icsFor(a === 'export-ics' ? calendarEvents().filter((e) => !e.oppId || state.tracker[e.oppId]) : calendarEvents(), a === 'export-ics' ? 'phd-radar-tracker.ics' : 'phd-radar-calendar.ics');
      if (a === 'export-csv') return X.download('phd-radar-tracker.csv', X.toCSV(Object.values(state.tracker), [
        { label: 'Title', value: 'title' }, { label: 'Stage', value: 'stage' }, { label: 'Opportunity id', value: 'opp_id' }, { label: 'Follow-up', value: 'follow_up' },
        { label: 'Deadlines', value: (r) => (r.deadlines || []).map((d) => d.label + ' ' + d.date).join('; ') }, { label: 'Checklist done', value: (r) => (r.checklist || []).filter((x) => x.done).length + '/' + (r.checklist || []).length },
        { label: 'References', value: (r) => (r.references || []).map((x) => x.name + ' (' + x.status + ')').join('; ') }, { label: 'Notes', value: 'notes' }, { label: 'Updated', value: 'updated_at' }]), 'text/csv');
      if (a === 'export-json') return X.download('phd-radar-tracker.json', JSON.stringify({ schema: 'phd-radar-backup/1', exported_at: new Date().toISOString(), data: { tracker: Object.values(state.tracker) } }, null, 1), 'application/json');
      if (a === 'backup') return X.download('phd-radar-backup-' + new Date().toISOString().slice(0, 10) + '.json', JSON.stringify(await S.exportAll(), null, 1), 'application/json');
      if (a === 'backup-enc') { const enc = await S.encrypt(await S.exportAll(), $('#passphrase').value); return X.download('phd-radar-backup-encrypted-' + new Date().toISOString().slice(0, 10) + '.json', JSON.stringify(enc), 'application/json'); }
      if (a === 'profile-export') return X.download('phd-radar-profile.json', JSON.stringify(state.profile || {}, null, 1), 'application/json');
      if (a === 'profile-clear') { if (await askConfirm('Remove your profile from this browser?', 'Keep a copy of your private file first. Your tracker and contacts stay.', 'Remove profile')) { await S.del('kv', 'profile'); toast('Profile removed'); await refreshPrivate(); } return; }
      if (a === 'profile-save') { const parsed = JSON.parse($('#profile-json').value); if (!parsed.degrees) throw new Error('A profile needs a "degrees" list.'); delete parsed.placeholder; await S.setValue('profile', parsed); toast('Profile saved'); return refreshPrivate(); }
      if (a === 'alerts-save') { const fd = new FormData($('#alert-form')); const alerts = { digest: fd.get('digest') }; $$('#alert-form input[type=checkbox]').forEach((i) => { alerts[i.name] = i.checked; }); await S.setValue('settings', Object.assign({}, state.settings, { alerts })); toast('Alert choices saved'); return refreshPrivate(); }
      if (a === 'sync-save') { await S.setValue('settings', Object.assign({}, state.settings, { sync: { repo: $('#sync-repo').value.trim(), path: $('#sync-path').value.trim(), token: $('#sync-token').value.trim() } })); toast('Sync settings saved'); return refreshPrivate(); }
      if (a === 'sync-push' || a === 'sync-pull') { const cfg = Object.assign({}, state.settings.sync || {}, { passphrase: $('#sync-pass').value }); if (!cfg.repo || !cfg.token) throw new Error('Save the repository and token first.'); if (a === 'sync-push') { await S.githubPush(cfg); toast('Encrypted backup pushed'); } else { const n = await S.githubPull(cfg); toast('Merged ' + Object.values(n).reduce((x, y) => x + y, 0) + ' records'); await refreshPrivate(); } return; }
      if (a === 'save-search') { const name = await askText('Save this search', 'Name'); if (!name) return; await S.put('searches', { id: 's-' + Date.now().toString(36), name, view: el.dataset.view, filters: filtersFor(el.dataset.view), query: query() }); toast('Search saved'); return refreshPrivate(); }
      if (a === 'apply-search') { const s = state.searches.find((x) => x.id === el.dataset.id); if (!s) return; state.filters[s.view] = Object.assign({}, s.filters); saveFilters(); $('#q').value = s.query || ''; location.hash = '#/' + s.view; return; }
      if (a === 'delete-search') { await S.del('searches', el.dataset.id); toast('Search deleted'); return refreshPrivate(); }
      if (a === 'theme') return toggleTheme();
      if (a === 'checker-paste') {
        const text = $('#checker-text').value; if (!text.trim()) throw new Error('Paste the advert text first.');
        const parsed = E.extractRequirementsFromText(text);
        const fake = { id: 'pasted', title: 'Pasted advert', requirements: parsed.requirements, funding: parsed.funding, dates: {}, verification: { method: 'pasted' }, relevance: { score: 0, hits: [] } };
        $('#checker-paste-out').innerHTML = eligibilityPanel(fake, E.evaluate(fake, ctx())) + '<details><summary>What PhD Radar read from the text</summary><pre class="code">' + esc(JSON.stringify(parsed, null, 1)) + '</pre></details>';
        return;
      }
      if (a === 'menu') { document.body.classList.toggle('nav-open'); return; }
      if (a === 'dlg-close') return closeDialog();
    } catch (err) { console.error(err); toast(err.message || String(err)); }
  }
  async function onFile(input) {
    const a = input.dataset.action;
    try {
      const text = await readFile(input);
      const doc = JSON.parse(text);
      if (a === 'import-seed') { const n = await S.importSeed(doc); toast('Imported: profile ' + n.profile + ', contacts ' + n.contacts + ', tracker ' + n.tracker); }
      if (a === 'restore' || a === 'import-json') { const n = await S.importAll(doc); toast('Restored ' + Object.values(n).reduce((x, y) => x + y, 0) + ' records'); }
      if (a === 'restore-enc') { const n = await S.importAll(await S.decrypt(doc, $('#passphrase').value)); toast('Restored ' + Object.values(n).reduce((x, y) => x + y, 0) + ' records'); }
      await refreshPrivate();
    } catch (err) { console.error(err); toast(err.message || 'That file could not be read.'); } finally { input.value = ''; }
  }

  // ------------------------------------------------------------------ theme
  function applyTheme(t) { document.documentElement.dataset.theme = t; try { localStorage.setItem('phd-radar:theme', t); } catch (e) { /* ignore */ } const b = $('#theme-btn'); if (b) b.setAttribute('aria-label', t === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'); }
  function toggleTheme() { applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'); render(); }

  // ------------------------------------------------------------------ wiring
  function wire() {
    document.addEventListener('click', (e) => {
      const el = e.target.closest('[data-action]');
      if (el && el.tagName !== 'INPUT') { e.preventDefault(); onAction(el, e); }
    });
    document.addEventListener('change', (e) => {
      const t = e.target;
      if (t.matches('input[type=file][data-action]')) return onFile(t);
      const form = t.closest('[data-filters]');
      if (form) {
        const view = form.dataset.filters; const f = filtersFor(view);
        const fd = new FormData(form);
        Object.keys(f).forEach((k) => { if (k === 'hideHard') f[k] = !!fd.get('hideHard'); else if (fd.has(k)) f[k] = fd.get(k); });
        ['status', 'category', 'fit', 'country'].forEach((k) => { if (fd.has(k)) f[k] = fd.get(k); });
        saveFilters(); render();
      }
      if (t.id === 'checker-opp' && t.value) { const o = oppById(t.value); $('#checker-out').innerHTML = eligibilityPanel(o, evalOf(o)) + '<p><a href="#/opp/' + encodeURIComponent(o.id) + '">Open the full record</a></p>'; }
    });
    let qTimer;
    $('#q').addEventListener('input', () => { clearTimeout(qTimer); qTimer = setTimeout(() => { const n = parseHash().name; if (!['all', 'funded', 'salaried', 'apply', 'grants', 'supervisors', 'groups', 'archive', 'sources'].includes(n)) location.hash = '#/all'; else render(); }, 160); });
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && !/input|textarea|select/i.test(document.activeElement.tagName)) { e.preventDefault(); $('#q').focus(); }
    });
    document.addEventListener('dragstart', (e) => { const card = e.target.closest && e.target.closest('.kcard'); if (card) { e.dataTransfer.setData('text/plain', card.dataset.card); card.classList.add('is-dragging'); } });
    document.addEventListener('dragend', (e) => { const card = e.target.closest && e.target.closest('.kcard'); if (card) card.classList.remove('is-dragging'); });
    document.addEventListener('dragover', (e) => { const col = e.target.closest && e.target.closest('.kcol'); if (col) { e.preventDefault(); col.classList.add('is-over'); } });
    document.addEventListener('dragleave', (e) => { const col = e.target.closest && e.target.closest('.kcol'); if (col && !col.contains(e.relatedTarget)) col.classList.remove('is-over'); });
    document.addEventListener('drop', async (e) => {
      const col = e.target.closest && e.target.closest('.kcol'); if (!col) return;
      e.preventDefault(); col.classList.remove('is-over');
      const id = e.dataTransfer.getData('text/plain'); const c = state.tracker[id];
      if (c && c.stage !== col.dataset.stage) { await S.put('tracker', Object.assign({}, c, { stage: col.dataset.stage })); toast('Moved to ' + col.dataset.stage); await refreshPrivate(); }
    });
    window.addEventListener('hashchange', routeChanged);
    let resizeTimer;
    window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { if (parseHash().name === 'overview') render(); }, 200); });
    setInterval(() => { const el = $('#countdown'); if (el) el.textContent = countdownText((state.data.meta || {}).next_refresh_utc); }, 30000);
  }

  async function boot() {
    if (window.__RADAR_PREVIEW__) window.__radarDownloadOverride = (name, content) => showExport(name, content);
    let theme = null;
    try { theme = localStorage.getItem('phd-radar:theme'); } catch (e) { theme = null; }
    applyTheme(theme || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
    wire();
    await S.open();
    await Promise.all([loadData(), loadPrivate()]);
    state.now = new Date();
    recompute();
    const meta = state.data.meta || {};
    $('#data-stamp').textContent = meta.generated_at ? 'Data updated ' + E.fmtDate(meta.generated_at) : 'Data not loaded';
    const q = $('#q'); const fitPlaceholder = () => { q.placeholder = window.innerWidth < 560 ? 'Search' : 'Search titles, universities, topics'; };
    fitPlaceholder(); window.addEventListener('resize', fitPlaceholder);
    render();
    try { await S.setValue('lastVisit', new Date().toISOString()); } catch (e) { /* ignore */ }
    window.__radarReady = true;
  }
  window.PhDRadar = { state, render, VIEWS, boot };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
