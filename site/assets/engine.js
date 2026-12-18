/* PhD Radar eligibility, funding and scoring engine.
 * Runs in the browser (window.RadarEngine) and in Node (require) for alerts and tests.
 * Inputs: a public opportunity record, the private profile (kept in the browser), exchange
 * rates and country context. Nothing here sends data anywhere.
 * Scores describe suitability, not admission probability.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.RadarEngine = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const ELIG = {
    CONFIRMED: 'CONFIRMED ELIGIBLE', LIKELY: 'LIKELY ELIGIBLE', CONDITIONAL: 'CONDITIONAL ON MSC RESULT',
    CLARIFY: 'REQUIRES CLARIFICATION', LONGSHOT: 'LONG SHOT', INELIGIBLE: 'INELIGIBLE', INSUFFICIENT: 'INSUFFICIENT EVIDENCE'
  };
  const ELIG_ORDER = [ELIG.CONFIRMED, ELIG.LIKELY, ELIG.CONDITIONAL, ELIG.CLARIFY, ELIG.INSUFFICIENT, ELIG.LONGSHOT, ELIG.INELIGIBLE];
  const FUNDING_LABELS = {
    salaried: 'Salaried doctoral employment', fully_funded_international: 'Fully funded international studentship',
    competitive_full_scholarship: 'Competitive full scholarship', guaranteed_package: 'Guaranteed funding package',
    partial: 'Partial funding', unconfirmed: 'Funding unconfirmed', self_funded: 'Self-funded'
  };
  const PRIMARY_FUNDING = ['salaried', 'fully_funded_international', 'competitive_full_scholarship', 'guaranteed_package'];
  const BANDS = [[90, 'Exceptional match'], [80, 'Strong match'], [70, 'Worth applying'], [60, 'Investigate'], [0, 'Low priority']];
  const UG_RANK = { pass: 0, '2:2': 1, '2:1': 2, first: 3 };
  const UG_LABEL = { '2:2': 'lower second (2:2)', '2:1': 'upper second (2:1)', first: 'first-class degree', pass: 'completed degree' };
  const MG_LABEL = { merit: 'merit', high_merit: 'high merit', distinction: 'distinction' };
  const STAGES = ['Discovered', 'Saved', 'Eligibility clarification needed', 'Supervisor identified', 'Supervisor contacted',
    'Awaiting response', 'Supervisor support confirmed', 'Proposal preparation', 'Documents preparation',
    'Academic application submitted', 'Funding application submitted', 'Interview', 'Reserve list', 'Offer received',
    'Rejected', 'Withdrawn'];

  const EXPERIENCE_SIGNALS = /journalis|newsroom|news organi|editorial|reporting|media industry|practitioner|professional experience|industry experience|fact[- ]?check|news media/i;
  const METHODS_POSITIVE = [/computational/i, /data science|data[- ]driven/i, /python/i, /scrap/i, /text (?:analysis|mining|as data)/i,
    /digital methods/i, /mixed methods/i, /quantitative/i, /content analysis/i, /data visuali[sz]/i, /\bapis?\b/i,
    /natural language processing|\bnlp\b/i, /network analysis/i, /osint|open[- ]source investigation/i, /survey|experiment/i];
  const METHODS_HEAVY = /strong (?:background|skills|knowledge) in (?:mathematics|statistics|machine learning|computer science)|deep learning|reinforcement learning|optimi[sz]ation|theoretical computer science|phd in computer science|signal processing|graph neural|formal methods|interpretability|knowledge editing|large language model (?:training|interpretability)|bio-?inspired|multi-agent|department of computer science|school of computing/i;

  // ------------------------------------------------------------------ helpers
  const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9à-ÿ ]+/g, ' ').replace(/\s+/g, ' ').trim();
  const isoDate = (d) => (d instanceof Date ? d : new Date(d)).toISOString().slice(0, 10);
  const toDate = (v) => (v instanceof Date ? v : (v ? new Date(v) : null));
  const DAY = 86400000;
  function daysBetween(now, utc) { return Math.floor((toDate(utc) - toDate(now)) / DAY); }
  function addDays(utc, n) { return new Date(toDate(utc).getTime() + n * DAY).toISOString(); }
  function addMonths(dateIso, n) { const d = new Date(dateIso + (dateIso.length === 10 ? 'T00:00:00Z' : '')); d.setUTCMonth(d.getUTCMonth() + n); return d.toISOString().slice(0, 10); }
  function fmtDate(iso) {
    if (!iso) return 'not stated';
    const d = new Date(iso.length === 10 ? iso + 'T12:00:00Z' : iso);
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
  }
  function bandFor(score) { for (const [min, label] of BANDS) if (score >= min) return label; return 'Low priority'; }
  function textOf(opp) {
    const parts = [opp.title, opp.description, opp.department, opp.research_group, (opp.topics || []).join(' '),
      (opp.requirements && opp.requirements.notes) || '', (opp.funding && opp.funding.restrictions) || ''];
    return parts.filter(Boolean).join(' ');
  }

  function degrees(p) { return (p && p.degrees) || []; }
  function masters(p) { return degrees(p).filter((d) => d.level === 'master'); }
  function completedMasters(p) { return masters(p).filter((d) => d.completed); }
  function pendingMasters(p) { return masters(p).filter((d) => !d.completed); }
  function bachelor(p) { return degrees(p).find((d) => d.level === 'bachelor'); }
  function hasProfile(p) { return !!(p && !p.placeholder && degrees(p).length); }

  function institutionEvidence(profile, opp, rule) {
    const blob = norm([opp.institution, opp.department, opp.research_group, opp.title].join(' '));
    return ((profile && profile.institution_evidence) || []).filter((ev) => {
      if (ev.rule !== rule || !ev.institution || !blob.includes(norm(ev.institution))) return false;
      if (ev.unit_keywords && ev.unit_keywords.length) return ev.unit_keywords.some((k) => blob.includes(norm(k)));
      return true;
    });
  }
  function equivalenceFor(profile, opp) {
    const inst = norm(opp.institution);
    return ((profile && profile.equivalence_evidence) || []).find((e) => e.institution && inst.includes(norm(e.institution)));
  }

  // ------------------------------------------------------------------ deadlines
  const DEADLINE_KEYS = [
    ['internal_deadline', 'Internal or early deadline', true],
    ['academic_deadline', 'University application deadline', true],
    ['funding_deadline', 'Funding deadline', true],
    ['supervisor_contact_by', 'Contact supervisor by', false]
  ];
  function deadlinesOf(opp, now) {
    now = toDate(now || new Date());
    const d = opp.dates || {};
    const list = [];
    for (const [key, label, compulsory] of DEADLINE_KEYS) {
      const v = d[key];
      if (v && v.utc) {
        list.push({ key, label: v.label || label, utc: v.utc, local: v.local, tz: v.tz, time_stated: v.time_stated !== false,
          daysLeft: daysBetween(now, v.utc), compulsory });
      }
    }
    const compulsory = list.filter((x) => x.compulsory && x.daysLeft >= 0).sort((a, b) => a.utc.localeCompare(b.utc));
    if (opp.application && opp.application.supervisor_contact_required && compulsory.length) {
      const target = addDays(compulsory[0].utc, -21);
      list.push({ key: 'supervisor_derived', label: 'Have supervisor support in place (suggested, 3 weeks before)', utc: target,
        daysLeft: daysBetween(now, target), compulsory: false, derived: true });
    }
    list.sort((a, b) => a.utc.localeCompare(b.utc));
    const upcoming = list.filter((x) => x.daysLeft >= 0);
    const earliest = upcoming.find((x) => x.compulsory) || null;
    let warning = null;
    const acad = d.academic_deadline && d.academic_deadline.utc;
    const fund = d.funding_deadline && d.funding_deadline.utc;
    if (acad && fund && acad < fund) warning = 'The university application deadline (' + fmtDate(acad) + ') comes before the funding deadline (' + fmtDate(fund) + '). Apply to the university first.';
    const internal = list.find((x) => x.key === 'internal_deadline');
    if (internal && internal.daysLeft < 0 && earliest) warning = (internal.label || 'An earlier deadline') + ' passed on ' + fmtDate(internal.utc) + '. Check it does not apply to your department.';
    return { all: list, upcoming, earliest, next: upcoming[0] || null, warning, closeUtc: d.close_utc || null };
  }

  // ------------------------------------------------------------------ admission eligibility
  function admission(opp, profile, now) {
    const req = opp.requirements || {};
    const crit = [];
    const evid = (field) => (req.evidence || []).filter((e) => e.field === field).map((e) => ({ text: e.note, url: e.url || null }));
    const substantive = ['min_ug', 'masters_required', 'masters_grade', 'dissertation_distinction_required', 'research_methods_required',
      'ects_min', 'thesis_min_ects', 'subject_areas', 'english', 'other_languages', 'degree_required_by', 'total_higher_ed_years_min',
      'professional_experience_considered', 'current_masters_students_can_apply', 'max_years_since_masters', 'masters_can_supersede_ug'];
    const hasInfo = substantive.some((k) => req[k] !== undefined && req[k] !== null);
    if (!hasProfile(profile)) {
      return { status: ELIG.INSUFFICIENT, criteria: [{ key: 'profile', label: 'Your profile', result: 'unknown',
        detail: 'Import your private profile (Settings) to check academic eligibility. Public data holds no personal details.' }], personal: false };
    }
    const deadlines = deadlinesOf(opp, now);
    const appDeadline = deadlines.earliest ? deadlines.earliest.utc.slice(0, 10) : null;
    const start = (opp.dates && opp.dates.start) || null;
    const done = completedMasters(profile);
    const pending = pendingMasters(profile);
    const msc = pending[0] || null;

    // Which master's degree can count?
    let qualifying = null;
    let byDate = null;
    const by = req.degree_required_by;
    if (by === 'application') byDate = appDeadline;
    else if (by && String(by).startsWith('date:')) byDate = String(by).slice(5);
    else byDate = start;
    const pendingInTime = pending.filter((d) => d.expected_completion && byDate && d.expected_completion <= byDate);
    if (pendingInTime.length) qualifying = { degree: pendingInTime[0], kind: 'pending' };
    else if (!byDate && msc) qualifying = { degree: msc, kind: 'pending' };
    else if (done.length) qualifying = { degree: done[done.length - 1], kind: 'completed' };

    // 1. Undergraduate degree
    const ug = req.min_ug;
    const supersedeEvidence = institutionEvidence(profile, opp, 'masters_supersedes_ug');
    if (!ug || !ug.level) {
      if (hasInfo) crit.push({ key: 'ug', label: 'Undergraduate degree', result: 'na', detail: 'No undergraduate grade requirement found.' });
    } else if (ug.level === 'pass') {
      crit.push({ key: 'ug', label: 'Undergraduate degree', result: bachelor(profile) ? 'pass' : 'fail',
        detail: bachelor(profile) ? 'A completed undergraduate degree is required, and you have one.' : 'A completed undergraduate degree is required.', evidence: evid('min_ug') });
    } else {
      const label = UG_LABEL[ug.level] || ug.level;
      const equiv = equivalenceFor(profile, opp);
      const b = bachelor(profile) || {};
      const ukClass = b.uk_equivalent || (b.country === 'GB' ? ((/first/i.test(b.grade_text || '') && 'first') || (/2:1|upper second/i.test(b.grade_text || '') && '2:1') || (/2:2|lower second/i.test(b.grade_text || '') && '2:2') || null) : null);
      const degreeWords = (b.grade_text ? b.grade_text + ' ' : '') + 'degree' + (b.institution ? ' from ' + b.institution : '');
      let result; let detail;
      if (supersedeEvidence.length) {
        const ev = supersedeEvidence[0];
        result = 'pass';
        detail = ev.detail + ' This is institution-specific evidence for ' + ev.institution + (ev.unit ? ' (' + ev.unit + ')' : '') + ' and does not carry over to other universities.';
      } else if (equiv && equiv.ug_class_equivalent) {
        const ok = (UG_RANK[equiv.ug_class_equivalent] || 0) >= (UG_RANK[ug.level] || 0);
        result = ok ? 'pass' : (ug.compulsory === false || req.masters_can_supersede_ug ? 'longshot' : 'fail');
        detail = 'Recorded equivalence for this institution: your degree counts as a ' + (UG_LABEL[equiv.ug_class_equivalent] || equiv.ug_class_equivalent) + '. The advert asks for a ' + label + '.';
      } else if (ukClass) {
        const ok = (UG_RANK[ukClass] || 0) >= (UG_RANK[ug.level] || 0);
        result = ok ? 'pass' : (ug.compulsory === false || req.masters_can_supersede_ug ? 'longshot' : 'fail');
        detail = 'Your UK degree is a ' + (UG_LABEL[ukClass] || ukClass) + '; the advert asks for a ' + label + '.';
      } else if (req.masters_can_supersede_ug) {
        result = qualifying && qualifying.kind === 'pending' ? 'conditional' : 'clarify';
        detail = 'The advert accepts a master\'s as an alternative to a ' + label + '. ' + (qualifying && qualifying.kind === 'pending' ? 'Your MSc result will decide this.' : 'Ask whether your completed MA meets that route.');
      } else if (ug.compulsory === false) {
        result = 'longshot';
        detail = 'The advert normally expects a ' + label + '. Your ' + degreeWords + ' has no confirmed UK equivalent here, so this depends on discretion.';
      } else if (ug.level === 'first') {
        result = 'longshot';
        detail = 'A first-class degree is required. No equivalence for your ' + degreeWords + ' is on record, and first-class requirements are rarely waived. Treat this as a long shot unless admissions say otherwise.';
      } else {
        result = 'clarify';
        detail = 'The advert asks for a ' + label + ' or equivalent. No official equivalence for your ' + degreeWords + ' is on record for this institution. Ask admissions before investing time.';
      }
      crit.push({ key: 'ug', label: 'Undergraduate degree', result, detail,
        evidence: evid('min_ug').concat(supersedeEvidence.map((ev) => ({ text: ev.detail, url: ev.url || null, private: true }))) });
    }

    // 2. Master's degree
    if (req.masters_required === true || (by && req.masters_required !== false)) {
      let result; let detail;
      if (qualifying && qualifying.kind === 'pending') {
        result = 'pass';
        detail = 'You will hold the ' + qualifying.degree.subject + ' MSc by ' + fmtDate(byDate || qualifying.degree.expected_completion) + (done.length ? ', and you already hold an MA.' : '.');
      } else if (qualifying) {
        result = 'likely';
        detail = 'Your MSc will not be finished by ' + fmtDate(byDate) + ', so your completed ' + qualifying.degree.subject + ' master\'s (' + qualifying.degree.institution + ') would be the qualifying degree. Check that it is accepted as equivalent.';
      } else {
        result = 'fail';
        detail = 'A completed master\'s is required by ' + fmtDate(byDate) + '.';
      }
      crit.push({ key: 'masters', label: 'Master\'s degree', result, detail, evidence: evid('masters_required').concat(evid('degree_required_by')) });
    } else if (req.masters_required === false) {
      crit.push({ key: 'masters', label: 'Master\'s degree', result: 'na', detail: 'A master\'s is not required.' });
    }

    // 3. Master's grade and dissertation
    const mg = req.masters_grade;
    if (mg && mg.level) {
      const label = (MG_LABEL[mg.level] || mg.level) + (mg.percent ? ' (' + mg.percent + '%)' : '');
      let result; let detail;
      const final = msc && msc.final_classification;
      if (final) {
        const rank = { pass: 0, merit: 1, high_merit: 2, distinction: 3 };
        result = (rank[final] || 0) >= (rank[mg.level] || 0) ? 'pass' : (mg.compulsory === false ? 'longshot' : 'fail');
        detail = 'Your MSc result (' + final + ') against a required ' + label + '.';
      } else if (qualifying && qualifying.kind === 'completed') {
        result = 'clarify';
        detail = 'A ' + label + ' master\'s is required. Your MSc will not be complete in time, so your MA (' + (qualifying.degree.grade_text || 'grade on record') + ') would be judged, and it has no confirmed equivalent. Ask admissions.';
      } else {
        const marks = (msc && msc.interim_marks) || [];
        const avg = marks.length ? Math.round(marks.reduce((a, b) => a + b, 0) / marks.length) : null;
        result = 'conditional';
        detail = 'A ' + label + ' master\'s is required and your MSc result is not known yet' + (avg ? '; your early marks average ' + avg + '%.' : '.');
      }
      crit.push({ key: 'masters_grade', label: 'Master\'s grade', result, detail, evidence: evid('masters_grade') });
    }
    if (req.dissertation_distinction_required) {
      crit.push({ key: 'dissertation', label: 'Dissertation grade', result: msc && msc.final_classification ? 'clarify' : 'conditional',
        detail: 'A distinction in the dissertation is normally expected. Your MSc dissertation is due in summer 2027.', evidence: evid('dissertation_distinction_required') });
    }

    // 4. Research methods
    if (req.research_methods_required) {
      const has = degrees(profile).some((d) => d.research_methods);
      crit.push({ key: 'methods', label: 'Research methods training', result: 'clarify',
        detail: (has ? 'Your MSc includes computational and data methods. ' : '') + 'Confirm it meets this scheme\'s research training requirement' + (req.research_methods_text ? ' (' + req.research_methods_text + ')' : '') + '.' });
    }

    // 5. Credits, years and thesis
    if (req.ects_min) {
      crit.push({ key: 'ects', label: 'Credit requirement', result: 'clarify',
        detail: 'Requires at least ' + req.ects_min + ' ECTS. A UK 180-credit MSc is usually counted as 90 ECTS, and some countries count less. Degrees from outside Europe usually need an official credit evaluation.' });
    }
    if (req.total_higher_ed_years_min) {
      const years = degrees(profile).filter((d) => d.completed).reduce((a, d) => a + (d.years || 0), 0);
      crit.push({ key: 'years', label: 'Years of higher education', result: years >= req.total_higher_ed_years_min ? 'likely' : 'clarify',
        detail: 'Requires ' + req.total_higher_ed_years_min + ' years of higher education. Your completed degrees add up to ' + years + ' years; how degrees from other countries are counted is decided by the university.' });
    }
    if (req.thesis_min_ects) {
      crit.push({ key: 'thesis', label: 'Master\'s thesis', result: 'clarify',
        detail: 'Requires a master\'s thesis of at least ' + req.thesis_min_ects + ' ECTS. ' + (qualifying && qualifying.kind === 'completed' ? 'Your MA dissertation would have to meet this; check how it is credited.' : 'Check how your dissertation is credited.') });
    }
    if (req.max_years_since_masters) {
      crit.push({ key: 'recency', label: 'Recent master\'s', result: 'clarify',
        detail: 'The master\'s should normally be awarded no more than ' + req.max_years_since_masters + ' years before the deadline. Your MSc is not yet awarded and your MA is older; confirm which counts.' });
    }

    // 6. Subject
    if (req.subject_areas && req.subject_areas.length) {
      const mine = norm(degrees(profile).map((d) => d.subject).join(' ') + ' ' + ((profile.subject_keywords || []).join(' ')));
      const MATCH = { communication: /communicat|journalis|media/, media: /media|journalis|communicat/, journalism: /journalis/, 'political science': /political/,
        sociology: /sociolog|social/, 'social science': /political|social|journalis|media/, humanities: /journalis|media|humanit/, 'data science': /data/,
        'computer science': /comput/, 'information science': /information|data/, statistics: /statistic/, mathematics: /mathemat/, law: /\blaw\b/,
        economics: /econom/, psychology: /psycholog/, engineering: /engineer/, philosophy: /philosoph/, 'relevant discipline': /./ };
      const overlap = req.subject_areas.filter((s) => (MATCH[s] || new RegExp(norm(s))).test(mine));
      let result = overlap.length ? 'pass' : (req.subject_technical_only ? 'longshot' : 'clarify');
      if (overlap.length && overlap.every((s) => ['computer science', 'data science', 'statistics', 'mathematics', 'information science'].includes(s)) && req.subject_technical_only) result = 'longshot';
      crit.push({ key: 'subject', label: 'Subject background', result,
        detail: overlap.length ? 'Your degrees cover ' + overlap.join(', ') + '.' : 'The advert asks for a background in ' + req.subject_areas.join(', ') + '.' });
    }

    // 7. Languages
    const eng = req.english;
    if (eng) {
      const ukDone = degrees(profile).some((d) => d.country === 'GB' && d.completed);
      const testNeeded = eng.test_required === true;
      crit.push({ key: 'english', label: 'English', result: testNeeded && !ukDone ? 'clarify' : 'likely',
        detail: testNeeded && !ukDone ? 'A test score (' + (eng.ielts ? 'IELTS ' + eng.ielts : eng.toefl ? 'TOEFL ' + eng.toefl : 'English test') + ') may be needed before your UK MSc is finished. Ask whether your English-medium degrees count.'
          : 'Your degrees were taught in English and you are studying in the UK.' });
    }
    for (const L of req.other_languages || []) {
      const has = (profile.languages || []).some((x) => norm(x.name || x.lang) === norm(L.language));
      crit.push({ key: 'lang_' + norm(L.language), label: L.language + ' language', result: has ? 'pass' : (L.level === 'required' ? 'fail' : 'pass'),
        detail: has ? 'You speak ' + L.language + '.' : (L.level === 'required' ? L.language + ' is required and is not in your profile.' : L.language + ' is listed as desirable, not required.') });
    }

    // 8. Timing of the MSc
    if (req.current_masters_students_can_apply === false && !done.length) {
      crit.push({ key: 'current', label: 'Current master\'s students', result: 'fail', detail: 'Applicants must already hold their master\'s.' });
    }
    if (start && msc && msc.expected_completion && start < msc.expected_completion) {
      crit.push({ key: 'timing', label: 'Start versus MSc completion', result: 'clarify',
        detail: 'The programme starts ' + fmtDate(start) + ', before your MSc ends (' + fmtDate(msc.expected_completion) + ').' + (opp.dates && opp.dates.start_flexible ? ' The advert allows a later start by agreement; ask.' : ' Ask whether a later start or a conditional offer is possible.') });
    }

    // 9. Professional experience (adds weight, never blocks)
    if (req.professional_experience_considered) {
      crit.push({ key: 'experience', label: 'Professional experience', result: 'pass',
        detail: 'The advert says relevant professional experience is considered. Your ' + (profile.experience_years || 'several') + ' years of ' + ((profile.experience_areas || [])[0] || 'professional') + ' experience count here.' });
    }

    const results = crit.map((c) => c.result);
    let status;
    if (!hasInfo) status = ELIG.INSUFFICIENT;
    else if (results.includes('fail')) status = ELIG.INELIGIBLE;
    else if (results.includes('longshot')) status = ELIG.LONGSHOT;
    else if (results.includes('clarify')) status = ELIG.CLARIFY;
    else if (results.includes('conditional')) status = ELIG.CONDITIONAL;
    else {
      const verified = opp.verification && opp.verification.method === 'manual-web';
      const allClean = results.every((r) => r === 'pass' || r === 'na');
      status = verified && allClean && results.includes('pass') ? ELIG.CONFIRMED : ELIG.LIKELY;
    }
    if (!hasInfo) crit.push({ key: 'info', label: 'Requirements', result: 'unknown', detail: 'The entry requirements have not been captured. Read the advert, or ask the department.' });
    return { status, criteria: crit, personal: true, qualifying };
  }

  // ------------------------------------------------------------------ funding eligibility
  function overlapMonths(aFrom, aTo, bFrom, bTo) {
    const s = Math.max(toDate(aFrom).getTime(), toDate(bFrom).getTime());
    const e = Math.min(toDate(aTo).getTime(), toDate(bTo).getTime());
    return e > s ? Math.round((e - s) / (DAY * 30.44)) : 0;
  }
  function mscaMobility(profile, host, recruitIso) {
    const end = toDate(recruitIso);
    const start = new Date(end.getTime()); start.setUTCFullYear(start.getUTCFullYear() - 3);
    let months = 0;
    for (const r of (profile && profile.residence_history) || []) {
      if (r.country !== host) continue;
      const from = r.from && r.from.length === 7 ? r.from + '-01' : r.from;
      const to = r.to ? (r.to.length === 7 ? r.to + '-28' : r.to) : end.toISOString();
      months += overlapMonths(from, to, start, end);
    }
    return months > 12
      ? { result: 'fail', months, detail: 'MSCA mobility rule: you would have lived in ' + host + ' for about ' + months + ' months in the three years before recruitment (' + fmtDate(isoDate(end)) + '). The limit is 12.' }
      : { result: 'pass', months, detail: 'MSCA mobility rule met: about ' + months + ' months in ' + host + ' in the three years before ' + fmtDate(isoDate(end)) + '.' };
  }
  function fundingEligibility(opp, profile, now) {
    const f = opp.funding || {};
    const crit = [];
    if (f.international_eligible === false) crit.push({ key: 'intl', label: 'International applicants', result: 'fail', detail: 'Funding is limited to home students or specific nationalities.' });
    else if (f.international_eligible === true) crit.push({ key: 'intl', label: 'International applicants', result: 'pass', detail: f.nationality_allowed_note || 'International applicants can receive this funding.' });
    else crit.push({ key: 'intl', label: 'International applicants', result: 'unknown', detail: 'The advert does not say whether international applicants can receive this funding.' });
    if (hasProfile(profile) && f.nationality_allowed && f.nationality_allowed.length && !f.nationality_allowed.includes(profile.nationality)) {
      crit.push({ key: 'nationality', label: 'Nationality', result: 'fail', detail: 'Funding is limited to listed nationalities.' });
    }
    if (f.mobility_rule === 'msca') {
      if (hasProfile(profile)) {
        const recruit = (opp.dates && opp.dates.start) || addMonths(isoDate(now || new Date()), 9);
        const r = mscaMobility(profile, opp.country, recruit);
        crit.push({ key: 'msca', label: 'MSCA mobility rule', result: r.result, detail: r.detail });
      } else crit.push({ key: 'msca', label: 'MSCA mobility rule', result: 'unknown', detail: 'Import your profile to check the mobility rule.' });
    }
    if (f.max_age && hasProfile(profile) && profile.age && profile.age > f.max_age) crit.push({ key: 'age', label: 'Age limit', result: 'fail', detail: 'Age limit ' + f.max_age + '.' });
    if (f.restrictions) crit.push({ key: 'restrictions', label: 'Restrictions', result: 'note', detail: f.restrictions });
    const rs = crit.map((c) => c.result);
    const status = rs.includes('fail') ? 'INELIGIBLE' : rs.includes('unknown') ? 'UNCLEAR' : 'ELIGIBLE';
    return { status, criteria: crit };
  }

  // ------------------------------------------------------------------ money
  function toGBP(amount, currency, fx) {
    if (amount == null || !currency) return null;
    const rates = (fx && fx.rates) || {};
    if (currency === 'GBP') return amount;
    if (!rates[currency] || !rates.GBP) return null;
    return amount / rates[currency] * rates.GBP;
  }
  function annualOf(f) { return f.annual_amount || (f.monthly_amount ? f.monthly_amount * 12 : null); }
  function benchmark(opp, countries) {
    const c = countries && countries[opp.country];
    if (!c || !c.benchmark) return null;
    const london = /london/i.test(opp.city || '') && c.benchmark.monthly_london;
    const monthly = london ? c.benchmark.monthly_london : c.benchmark.monthly;
    return { annual: monthly * 12, monthly, currency: c.benchmark.currency, label: c.benchmark.label, source: c.benchmark.source };
  }
  function sufficiency(opp, fx, countries) {
    const f = opp.funding || {};
    const annual = annualOf(f);
    const annualGBP = annual ? toGBP(annual, f.currency, fx) : null;
    const bench = benchmark(opp, countries);
    const benchGBP = bench ? toGBP(bench.annual, bench.currency, fx) : null;
    let status; let detail;
    if (f.class === 'self_funded') { status = 'NONE'; detail = 'No funding.'; }
    else if (f.international_fees_covered === false) { status = 'SHORTFALL'; detail = 'International fees are not covered; you would have to pay the difference.'; }
    else if (f.international_fees_covered === 'limited') { status = 'SHORTFALL_RISK'; detail = f.fee_shortfall || 'The international fee difference is covered only for some awards.'; }
    else if (annualGBP && benchGBP) {
      status = annualGBP >= benchGBP ? 'SUFFICIENT' : 'BELOW_BENCHMARK';
      detail = (status === 'SUFFICIENT' ? 'Above' : 'Below') + ' the official visa living-cost minimum for ' + opp.country + ' (' + bench.label + ').';
    } else if (f.class === 'salaried') { status = 'LIKELY_SUFFICIENT'; detail = 'Salaried employment; amount not captured. Doctoral salaries in this country are normally set above student living costs.'; }
    else if (PRIMARY_FUNDING.includes(f.class)) { status = 'LIKELY_SUFFICIENT'; detail = 'Described as full funding; check the stipend amount.'; }
    else { status = 'UNKNOWN'; detail = 'Funding details not captured.'; }
    const LABEL = { SUFFICIENT: 'Sufficient', LIKELY_SUFFICIENT: 'Probably sufficient', BELOW_BENCHMARK: 'Below living-cost minimum',
      SHORTFALL: 'Fee shortfall', SHORTFALL_RISK: 'Possible fee shortfall', UNKNOWN: 'Unknown', NONE: 'No funding' };
    return { status, label: LABEL[status], detail, annual, annualGBP, benchmark: bench, benchGBP,
      ratio: annualGBP && benchGBP ? annualGBP / benchGBP : null, basis: f.amount_basis || null };
  }

  // ------------------------------------------------------------------ start date
  function startCheck(opp, profile) {
    const d = opp.dates || {};
    const earliest = (profile && profile.earliest_start) || '2027-10-01';
    const msc = pendingMasters(profile)[0];
    const s = d.start;
    if (!s) {
      if (d.start_asap) return { result: 'asap', points: 0, detail: 'Starts as soon as possible, which is likely before you can start (' + fmtDate(earliest) + ').' };
      return { result: 'unknown', points: 3, detail: 'Start date not stated.' };
    }
    if (s >= earliest) return { result: 'pass', points: 5, detail: 'Starts ' + fmtDate(s) + ', on or after your earliest start.' };
    if (d.start_flexible) return { result: 'flexible', points: 3, detail: 'Advertised start ' + fmtDate(s) + ', with a later start possible by agreement.' };
    if (s >= addMonths(earliest, -2)) return { result: 'conflict', points: 2, detail: 'Starts ' + fmtDate(s) + (msc ? ', before your MSc ends (' + fmtDate(msc.expected_completion) + ').' : ', just before your earliest start.') };
    return { result: 'early', points: 0, detail: 'Starts ' + fmtDate(s) + ', well before you can start (' + fmtDate(earliest) + ').' };
  }

  // ------------------------------------------------------------------ score
  const ACAD_POINTS = {};
  ACAD_POINTS[ELIG.CONFIRMED] = 20; ACAD_POINTS[ELIG.LIKELY] = 17; ACAD_POINTS[ELIG.CONDITIONAL] = 14; ACAD_POINTS[ELIG.CLARIFY] = 10;
  ACAD_POINTS[ELIG.INSUFFICIENT] = 8; ACAD_POINTS[ELIG.LONGSHOT] = 5; ACAD_POINTS[ELIG.INELIGIBLE] = 0;
  const FUND_BASE = { salaried: 20, fully_funded_international: 20, guaranteed_package: 19, competitive_full_scholarship: 17, unconfirmed: 6, partial: 4, self_funded: 0 };

  function score(opp, adm, fe, suff, start) {
    const parts = [];
    const text = textOf(opp);
    // Research alignment (30)
    const rel = opp.relevance || { score: 0, hits: [] };
    let alignment = Math.round(Math.min(30, rel.score || 0));
    const why = (rel.hits || []).slice(0, 5).map((h) => '+' + h.points + ' ' + h.label + ' (' + (h.where === 'title' ? 'title' : 'text') + ')');
    const ownProject = opp.own_project || (rel.hits || []).some((h) => /open competition/.test(h.label));
    if (ownProject) {
      const deptFit = /journalis|media|communicat/i.test([opp.department, opp.research_group, opp.title].join(' ')) ? 22 : 18;
      if (alignment < deptFit) { alignment = deptFit; why.push('Open call: you propose your own project, so your own topic can be the proposal' + (deptFit === 22 ? ', in a journalism, media or communication department' : '')); }
    }
    parts.push({ key: 'research', label: 'Research alignment', points: alignment, max: 30, why });
    // Academic eligibility (20)
    parts.push({ key: 'academic', label: 'Academic eligibility', points: ACAD_POINTS[adm.status] != null ? ACAD_POINTS[adm.status] : 8, max: 20, why: [adm.status.toLowerCase()] });
    // Funding completeness (20)
    const f = opp.funding || {};
    let fund = FUND_BASE[f.class] != null ? FUND_BASE[f.class] : 6;
    const fwhy = [FUNDING_LABELS[f.class] || 'Funding unconfirmed'];
    if (suff.status === 'SHORTFALL') { fund -= 10; fwhy.push('international fee shortfall'); }
    if (suff.status === 'SHORTFALL_RISK') { fund -= 4; fwhy.push('possible fee shortfall'); }
    if (suff.status === 'BELOW_BENCHMARK') { fund -= 5; fwhy.push('below the living-cost minimum'); }
    if (fe.status === 'UNCLEAR') { fund -= 3; fwhy.push('international eligibility not stated'); }
    if (fe.status === 'INELIGIBLE') { fund = 0; fwhy.push('you cannot receive this funding'); }
    parts.push({ key: 'funding', label: 'Funding completeness', points: Math.max(0, fund), max: 20, why: fwhy });
    // Professional experience relevance (10)
    let exp = 2; const ewhy = [];
    if (opp.requirements && opp.requirements.professional_experience_considered) { exp = 10; ewhy.push('advert values professional experience'); }
    else if (EXPERIENCE_SIGNALS.test(text)) { exp = 8; ewhy.push('journalism or news focus'); }
    else if (/communicat|media|politic/i.test(text)) { exp = 6; ewhy.push('media or politics focus'); }
    else if (/social|society|digital|democra/i.test(text)) { exp = 4; ewhy.push('social science focus'); }
    parts.push({ key: 'experience', label: 'Professional experience relevance', points: exp, max: 10, why: ewhy });
    // Technical and methodological fit (10)
    const hits = METHODS_POSITIVE.filter((re) => re.test(text)).length;
    let tech = Math.min(10, 4 + hits * 2); const twhy = [hits ? hits + ' method signals' : 'no method details'];
    if (METHODS_HEAVY.test(text)) { tech = Math.min(tech, 3); twhy.push('heavily technical (computer science or maths)'); }
    parts.push({ key: 'methods', label: 'Technical and methodological fit', points: tech, max: 10, why: twhy });
    // Start date (5)
    parts.push({ key: 'start', label: 'Start-date compatibility', points: start.points, max: 5, why: [start.detail] });
    // International accessibility (5)
    let acc = fe.status === 'ELIGIBLE' ? 5 : fe.status === 'UNCLEAR' ? 2 : 0; const awhy = [fe.status.toLowerCase()];
    if (acc === 5 && f.restrictions) { acc = 4; awhy.push('limited places for international applicants'); }
    parts.push({ key: 'international', label: 'International applicant accessibility', points: acc, max: 5, why: awhy });
    const total = parts.reduce((a, p) => a + p.points, 0);
    return { total, band: bandFor(total), parts };
  }

  // ------------------------------------------------------------------ recommendation
  function hardConditions(opp, adm, fe, start, dl) {
    const hard = [];
    if (adm.status === ELIG.INELIGIBLE) {
      const c = adm.criteria.find((x) => x.result === 'fail');
      hard.push({ key: 'admission', reason: 'Academic requirement you cannot meet: ' + (c ? c.detail : 'see eligibility') });
    }
    if (fe.status === 'INELIGIBLE') {
      const c = fe.criteria.find((x) => x.result === 'fail');
      hard.push({ key: 'funding', reason: 'Funding you cannot receive: ' + (c ? c.detail : 'see funding eligibility') });
    }
    if (start.result === 'early' || start.result === 'asap') hard.push({ key: 'start', reason: start.detail });
    if (['expired', 'closed', 'historical'].includes(opp.status)) hard.push({ key: 'closed', reason: 'This opportunity is ' + opp.status + '.' });
    else if (dl.closeUtc && !dl.earliest && dl.all.length) hard.push({ key: 'deadline', reason: 'All deadlines have passed.' });
    return hard;
  }
  // A readable institution name for sentences: drops parenthetical lists such as a consortium's members.
  function instName(opp) {
    const n = String(opp.institution || '').replace(/\s*\([^)]*\)\s*/g, ' ').replace(/\s+/g, ' ').trim();
    return n || 'the department';
  }
  function nextAction(opp, ev, tracker, now) {
    const dl = ev.deadlines;
    const due = dl.earliest;
    const by = (n) => (due ? addDays(due.utc, -n).slice(0, 10) : null);
    const stageIndex = tracker ? STAGES.indexOf(tracker.stage) : -1;
    if (['CLOSED', 'SKIP'].includes(ev.recommendation.code)) return { text: ev.recommendation.reason || 'No action needed.', by: null };
    if (opp.status === 'upcoming') return { text: 'Prepare now and check back when the call opens.', by: (opp.dates && opp.dates.opens) || null };
    if (stageIndex >= STAGES.indexOf('Academic application submitted') && stageIndex <= STAGES.indexOf('Offer received')) return { text: 'Track the outcome and prepare for interview.', by: null };
    const clarify = ev.admission.criteria.find((c) => c.result === 'clarify') || ev.funding.criteria.find((c) => c.result === 'unknown' && c.key === 'intl');
    if (clarify && stageIndex < STAGES.indexOf('Proposal preparation')) {
      const target = by(14);
      const QUESTIONS = {
        ug: 'whether your master\'s degrees can stand in for the undergraduate grade they ask for',
        masters: 'whether your master\'s degrees meet their entry requirement',
        dissertation: 'whether a dissertation still being marked is acceptable',
        methods: 'whether your MSc covers the research methods training they require',
        ects: 'how they count credits for your degrees',
        years: 'how they count your years of higher education',
        thesis: 'whether your master\'s dissertation counts as the thesis they require',
        recency: 'whether your degree dates fit their rule on recent master\'s degrees',
        subject: 'whether your subjects fit their entry requirement',
        english: 'whether your degrees taught in English exempt you from a language test',
        timing: 'whether you can start after your current master\'s ends',
        intl: 'whether international applicants can receive this funding'
      };
      const q = QUESTIONS[clarify.key] || ('about this requirement: ' + clarify.label.toLowerCase());
      return { text: 'Ask ' + instName(opp) + ' ' + q + '.', by: target && target >= isoDate(now) ? target : isoDate(now), key: clarify.key };
    }
    if (opp.application && opp.application.supervisor_contact_required && stageIndex < STAGES.indexOf('Supervisor support confirmed')) {
      const target = by(21);
      return { text: 'Secure a supervisor\'s support' + (opp.application.supervisor_contact_note ? '. ' + opp.application.supervisor_contact_note : '.'), by: target && target >= isoDate(now) ? target : isoDate(now) };
    }
    if (stageIndex < STAGES.indexOf('Documents preparation')) return { text: 'Draft the proposal and ask referees for letters.', by: by(14) };
    return { text: 'Submit the application.', by: due ? due.utc.slice(0, 10) : null };
  }
  function recommend(opp, adm, fe, sc, start, hard) {
    const cls = (opp.funding || {}).class;
    if (['expired', 'closed', 'historical'].includes(opp.status)) return { code: 'CLOSED', label: 'Closed', reason: 'This opportunity is closed.' };
    if (hard.length) return { code: 'SKIP', label: 'Not recommended', reason: hard[0].reason };
    if (opp.status === 'upcoming') return { code: 'WATCH', label: 'Opens later' };
    if (opp.status === 'possibly_closed') return { code: 'CHECK', label: 'Check it is still open' };
    if (!PRIMARY_FUNDING.includes(cls)) return { code: 'FUNDING', label: cls === 'unconfirmed' ? 'Confirm funding first' : 'Outside the funded feed' };
    const okAdm = [ELIG.CONFIRMED, ELIG.LIKELY, ELIG.CONDITIONAL].includes(adm.status);
    if (okAdm && fe.status !== 'UNCLEAR' && sc.total >= 70 && start.result !== 'conflict') return { code: 'APPLY_NOW', label: 'Apply now' };
    if (adm.status === ELIG.LONGSHOT) return { code: 'LONGSHOT', label: 'Long shot' };
    if (adm.status === ELIG.CLARIFY || fe.status === 'UNCLEAR' || start.result === 'conflict' || (okAdm && sc.total >= 70)) return { code: 'CLARIFY', label: 'Clarify, then apply' };
    if (sc.total >= 60) return { code: 'INVESTIGATE', label: 'Investigate' };
    return { code: 'LOW', label: 'Low priority' };
  }

  function reasonsAndWeaknesses(opp, adm, fe, suff, start, sc) {
    const reasons = []; const weak = [];
    const research = sc.parts[0];
    if (research.points >= 18) reasons.push('Research fit: ' + research.why.slice(0, 2).join('; '));
    const cls = (opp.funding || {}).class;
    if (cls === 'salaried') reasons.push('Salaried employment with benefits, no tuition fees.');
    if (cls === 'fully_funded_international') reasons.push('Covers international fees and living costs.');
    if (opp.requirements && opp.requirements.professional_experience_considered) reasons.push('Your professional experience is explicitly valued.');
    if (start.result === 'pass') reasons.push('Start date fits your plans.');
    if (opp.verification && opp.verification.method === 'manual-web') reasons.push('Details checked on official pages on ' + fmtDate(opp.verification.verified_at) + '.');
    for (const c of adm.criteria) if (['clarify', 'conditional', 'longshot', 'fail'].includes(c.result)) weak.push(c.label + ': ' + c.detail);
    for (const c of fe.criteria) if (['fail', 'unknown'].includes(c.result)) weak.push(c.label + ': ' + c.detail);
    if (['SHORTFALL', 'SHORTFALL_RISK', 'BELOW_BENCHMARK'].includes(suff.status)) weak.push('Funding: ' + suff.detail);
    if (opp.competitiveness) weak.push('Competition: ' + opp.competitiveness);
    if (sc.parts[4].points <= 3) weak.push('Methods: the project looks heavily technical for your background.');
    if (['conflict', 'early', 'asap'].includes(start.result)) weak.push('Timing: ' + start.detail);
    return { reasons, weaknesses: weak };
  }

  function evaluate(opp, ctx) {
    ctx = ctx || {};
    const now = toDate(ctx.now || new Date());
    const profile = ctx.profile || null;
    const adm = admission(opp, profile, now);
    const fe = fundingEligibility(opp, profile, now);
    const suff = sufficiency(opp, ctx.fx, ctx.countries);
    const start = startCheck(opp, profile);
    const dl = deadlinesOf(opp, now);
    const sc = score(opp, adm, fe, suff, start);
    const hard = hardConditions(opp, adm, fe, start, dl);
    const rec = recommend(opp, adm, fe, sc, start, hard);
    const ev = { admission: adm, funding: fe, sufficiency: suff, start, deadlines: dl, score: sc, hard, recommendation: rec };
    ev.next = nextAction(opp, ev, ctx.tracker && ctx.tracker[opp.id], now);
    Object.assign(ev, reasonsAndWeaknesses(opp, adm, fe, suff, start, sc));
    ev.primary = PRIMARY_FUNDING.includes((opp.funding || {}).class);
    return ev;
  }
  function evaluateAll(opps, ctx) { return (opps || []).map((o) => ({ opp: o, ev: evaluate(o, ctx) })); }

  // ------------------------------------------------------------------ pasted advert text (Eligibility Checker)
  function extractRequirementsFromText(text) {
    const t = String(text || '');
    const req = { evidence: [] };
    const near = (re, idx, width) => re.test(t.slice(Math.max(0, idx - (width || 120)), idx + (width || 120)));
    const MUST = /must|required|minimum|at least|essential/i; const SOFT = /normally|usually|typically|ideally|preferably|desirable|exceptionally/i;
    let m;
    if ((m = /first[- ]class|1st class/i.exec(t))) req.min_ug = { level: 'first', compulsory: near(SOFT, m.index) ? false : near(MUST, m.index) || null };
    else if ((m = /\b2[:.]1\b|upper second/i.exec(t))) req.min_ug = { level: '2:1', compulsory: near(SOFT, m.index) ? false : near(MUST, m.index) || null };
    else if ((m = /\b2[:.]2\b|lower second/i.exec(t))) req.min_ug = { level: '2:2', compulsory: near(SOFT, m.index) ? false : near(MUST, m.index) || null };
    if (/master'?s (?:degree )?is not (?:required|a prerequisite)/i.test(t)) req.masters_required = false;
    else if ((m = /master'?s|\bm\.?sc\b|\bmres\b|research master/i.exec(t)) && near(MUST, m.index, 90)) req.masters_required = true;
    if (/(?:or|alternatively) (?:a )?master'?s (?:degree )?(?:with|at)|(?:2[:.]1|upper second).{0,40}or (?:a )?(?:relevant )?master/i.test(t)) { req.masters_can_supersede_ug = true; if (req.masters_required === true) req.masters_required = null; }
    if (/master'?s (?:degree )?(?:with|at) distinction|distinction (?:in|at) (?:the |your |a )?master/i.test(t)) req.masters_grade = { level: 'distinction', compulsory: true };
    else if ((m = /(?:high )?merit|(\d{2}) ?(?:%|per ?cent)/i.exec(t)) && /master/i.test(t)) req.masters_grade = { level: /high/i.test(m[0]) || (m[1] && +m[1] >= 65) ? 'high_merit' : 'merit', percent: m[1] ? +m[1] : null, compulsory: true };
    if (/distinction (?:in|for) (?:the |your )?dissertation/i.test(t)) req.dissertation_distinction_required = true;
    if (/research (?:methods|training)|esrc[- ]recognised/i.test(t)) req.research_methods_required = true;
    if ((m = /(\d{2,3})\s*(?:ects|credits)/i.exec(t)) && near(MUST, m.index, 80)) req.ects_min = +m[1];
    const ielts = /ielts[^0-9]{0,30}(\d(?:\.\d)?)/i.exec(t);
    if (ielts || /(?:fluent|excellent|good) (?:command of )?(?:written and spoken |spoken and written )?english/i.test(t)) req.english = { ielts: ielts ? +ielts[1] : null, test_required: !!ielts || null };
    const langs = []; const LANG = /(fluen\w+|good|excellent|proficien\w+|command of|knowledge of)\s+(?:spoken and written\s+|written and spoken\s+)?(dutch|german|swedish|norwegian|danish|finnish|french|spanish|italian|portuguese|welsh)/gi;
    while ((m = LANG.exec(t))) langs.push({ language: m[2][0].toUpperCase() + m[2].slice(1).toLowerCase(), level: near(/desirable|advantage|asset|plus|willing/i, m.index, 70) ? 'desirable' : 'required' });
    if (langs.length) req.other_languages = langs;
    if (/(professional|industry|journalistic|newsroom|work) (?:experience|background).{0,80}(considered|valued|welcome|advantage|asset|substitute)/i.test(t)) req.professional_experience_considered = true;
    if (/final[- ]year|expect(?:ed|ing) to (?:complete|graduate)|currently completing/i.test(t)) req.current_masters_students_can_apply = true;
    if (/(?:must|should) (?:have )?(?:completed|hold|obtained) .{0,60}(?:by|before) (?:the )?(?:application )?deadline/i.test(t)) req.degree_required_by = 'application';
    const funding = {};
    if (/(?:uk|home)[- ](?:fee )?(?:students|applicants) only|only (?:open|available) to (?:uk|home)|(?:eu|eea) (?:nationals|citizens) only/i.test(t)) funding.international_eligible = false;
    else if (/open to (?:all|international|uk and international)|international (?:students|applicants) (?:are|will be) eligible|all nationalities/i.test(t)) funding.international_eligible = true;
    if (/marie (?:sk[łl]odowska[- ])?curie|\bmsca\b|doctoral network/i.test(t)) funding.mobility_rule = 'msca';
    if (/salary|employment contract|tv-?l|promovend|\bcao\b/i.test(t)) funding.class = 'salaried';
    else if (/self[- ]funded|no funding/i.test(t)) funding.class = 'self_funded';
    else if (/(?:uk|home) fees? only|partial(?:ly)? funded/i.test(t)) funding.class = 'partial';
    else if (/stipend|studentship|scholarship|fully funded/i.test(t)) funding.class = funding.international_eligible ? 'fully_funded_international' : 'unconfirmed';
    else funding.class = 'unconfirmed';
    delete req.evidence;
    return { requirements: req, funding };
  }

  function defaultProfile() {
    return { schema: 'phd-radar-profile/1', placeholder: true, degrees: [], languages: [], residence_history: [], earliest_start: '2027-10-01', institution_evidence: [], equivalence_evidence: [] };
  }

  return {
    ELIG, ELIG_ORDER, FUNDING_LABELS, PRIMARY_FUNDING, STAGES, BANDS,
    evaluate, evaluateAll, admission, fundingEligibility, sufficiency, startCheck, deadlinesOf, score, mscaMobility,
    toGBP, bandFor, fmtDate, daysBetween, addDays, addMonths, extractRequirementsFromText, defaultProfile, hasProfile
  };
});
