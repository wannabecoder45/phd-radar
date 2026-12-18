// Eligibility engine rules. Run with: node --test tests/js/
const test = require('node:test');
const assert = require('node:assert/strict');
const E = require('../../site/assets/engine.js');
const PROFILE = require('./profile.fixture.js');

const now = new Date('2026-12-18T09:00:00Z');
function opp(over) {
  return Object.assign({
    id: 'o', title: 'PhD studentship in journalism and media', institution: 'Example University', department: 'School of Media', country: 'GB', status: 'open',
    relevance: { score: 20, hits: [] },
    funding: { class: 'fully_funded_international', annual_amount: 21805, currency: 'GBP', international_eligible: true, international_fees_covered: true },
    requirements: {}, dates: { academic_deadline: { utc: '2027-01-20T17:00:00Z', local: '2027-01-20T17:00', tz: 'Europe/London' }, start: '2027-10-01' },
    verification: { method: 'automated' }
  }, over || {});
}
const ev = (o, profile) => E.evaluate(o, { profile: profile === undefined ? PROFILE : profile, now });
const ug = (e) => e.admission.criteria.find((c) => c.key === 'ug');

test('without a profile nothing is called eligible or apply-now', () => {
  const e = ev(opp({ requirements: { min_ug: { level: '2:1', compulsory: false }, masters_can_supersede_ug: true } }), null);
  assert.equal(e.admission.status, E.ELIG.INSUFFICIENT);
  assert.notEqual(e.recommendation.code, 'APPLY_NOW');
});

test('an Indian grade is never given an invented UK equivalence', () => {
  const e = ev(opp({ requirements: { min_ug: { level: '2:1', compulsory: true } } }));
  assert.equal(ug(e).result, 'clarify');
  assert.equal(e.admission.status, E.ELIG.CLARIFY);
  assert.notEqual(e.recommendation.code, 'APPLY_NOW');
});

test('a recorded official equivalence is used when present', () => {
  const p = Object.assign({}, PROFILE, { equivalence_evidence: [{ institution: 'Example University', ug_class_equivalent: '2:1', source: 'admissions email' }] });
  const e = ev(opp({ requirements: { min_ug: { level: '2:1', compulsory: true } } }), p);
  assert.equal(ug(e).result, 'pass');
});

test('the JOMEC supersede evidence applies only to that school', () => {
  const req = { min_ug: { level: '2:1', compulsory: true } };
  const jomec = ev(opp({ institution: 'Cardiff University', department: 'School of Journalism, Media and Culture (JOMEC)', requirements: req }));
  assert.equal(ug(jomec).result, 'pass');
  assert.match(ug(jomec).detail, /does not carry over/);
  const otherSchool = ev(opp({ institution: 'Cardiff University', department: 'School of Computer Science', requirements: req }));
  assert.equal(ug(otherSchool).result, 'clarify');
  const otherUni = ev(opp({ institution: 'Bristol University', department: 'Journalism', requirements: req }));
  assert.equal(ug(otherUni).result, 'clarify');
});

test('a master\'s alternative with the MSc pending is conditional', () => {
  const e = ev(opp({ requirements: { min_ug: { level: '2:1', compulsory: false }, masters_can_supersede_ug: true } }));
  assert.equal(e.admission.status, E.ELIG.CONDITIONAL);
});

test('a compulsory first-class requirement is a long shot, never apply-now', () => {
  const e = ev(opp({ requirements: { min_ug: { level: 'first', compulsory: true } } }));
  assert.equal(e.admission.status, E.ELIG.LONGSHOT);
  assert.notEqual(e.recommendation.code, 'APPLY_NOW');
});

test('home-only funding is a hard stop', () => {
  const e = ev(opp({ funding: { class: 'competitive_full_scholarship', international_eligible: false } }));
  assert.ok(e.hard.some((h) => h.key === 'funding'));
  assert.equal(e.recommendation.code, 'SKIP');
});

test('MSCA mobility: UK host fails after a year in the UK, Dutch host passes', () => {
  const base = { funding: { class: 'salaried', mobility_rule: 'msca', international_eligible: true }, dates: { academic_deadline: { utc: '2027-06-01T17:00:00Z' }, start: '2028-01-15' } };
  const uk = ev(opp(Object.assign({ country: 'GB' }, base)));
  const nl = ev(opp(Object.assign({ country: 'NL' }, base)));
  assert.equal(uk.funding.status, 'INELIGIBLE');
  assert.notEqual(nl.funding.status, 'INELIGIBLE');
});

test('a start long before the MSc ends is a hard condition', () => {
  const e = ev(opp({ dates: { academic_deadline: { utc: '2027-03-01T17:00:00Z' }, start: '2027-04-01' } }));
  assert.ok(e.hard.some((h) => h.key === 'start'));
  assert.notEqual(e.recommendation.code, 'APPLY_NOW');
});

test('the earliest compulsory deadline is highlighted and a later funding deadline does not hide it', () => {
  const e = ev(opp({ dates: { academic_deadline: { utc: '2027-01-05T17:00:00Z' }, funding_deadline: { utc: '2027-01-20T17:00:00Z' }, start: '2027-10-01' } }));
  assert.equal(e.deadlines.earliest.utc, '2027-01-05T17:00:00Z');
  assert.match(e.deadlines.warning, /comes before the funding deadline/);
});

test('scores stay within 0 to 100 and bands follow the brief', () => {
  const e = ev(opp({ requirements: { min_ug: { level: '2:1', compulsory: false }, masters_can_supersede_ug: true } }));
  assert.ok(e.score.total >= 0 && e.score.total <= 100);
  assert.equal(e.score.parts.reduce((a, p) => a + p.max, 0), 100);
  assert.equal(E.bandFor(91), 'Exceptional match');
  assert.equal(E.bandFor(80), 'Strong match');
  assert.equal(E.bandFor(70), 'Worth applying');
  assert.equal(E.bandFor(60), 'Investigate');
  assert.equal(E.bandFor(59), 'Low priority');
});

test('closed records are never recommended', () => {
  const e = ev(opp({ status: 'historical' }));
  assert.equal(e.recommendation.code, 'CLOSED');
});

test('pasted advert text is read into requirements', () => {
  const r = E.extractRequirementsFromText('Applicants must have a 2:1 or a master\'s degree with merit. Open to UK and international students. Fluent Dutch is desirable.');
  assert.equal(r.requirements.min_ug.level, '2:1');
  assert.equal(r.requirements.masters_can_supersede_ug, true);
  assert.equal(r.funding.international_eligible, true);
  assert.equal(r.requirements.other_languages[0].level, 'desirable');
});
