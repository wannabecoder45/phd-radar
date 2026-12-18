const test = require('node:test');
const assert = require('node:assert/strict');
const X = require('../../site/assets/exporters.js');
const D = require('../../site/assets/drafts.js');

test('CSV cells cannot run as spreadsheet formulas', () => {
  const csv = X.toCSV([{ a: '=HYPERLINK("x")', b: 'plain, with comma', c: '+1' }], [{ label: 'A', value: 'a' }, { label: 'B', value: 'b' }, { label: 'C', value: 'c' }]);
  assert.match(csv, /'=HYPERLINK/);
  assert.match(csv, /"plain, with comma"/);
  assert.match(csv, /'\+1/);
});

test('ICS has all-day and timed events, reminders and folded lines', () => {
  const ics = X.toICS([
    { uid: 'a', title: 'Deadline: a very long title '.repeat(5), date: '2027-01-08', alarms: [14, 1] },
    { uid: 'b', title: 'Timed', start: '2027-01-13T17:00:00Z', alarms: [7] }
  ], { name: 'PhD Radar' });
  assert.match(ics, /BEGIN:VCALENDAR/);
  assert.match(ics, /DTSTART;VALUE=DATE:20270108/);
  assert.match(ics, /DTSTART:20270113T170000Z/);
  assert.equal((ics.match(/BEGIN:VALARM/g) || []).length, 3);
  for (const line of ics.split('\r\n')) assert.ok(Buffer.byteLength(line) <= 75, line);
});

test('email drafts are plain, short and never sent', () => {
  const draft = D.introEmail({ profile: { name: 'Test Applicant', employers: ['A Newspaper'], portfolio: 'https://example.org' }, supervisor: { name: 'Dr Example', institution: 'Example University' }, opportunity: { title: 'PhD in media', institution: 'Example University', deadline: '2027-01-08T23:59:00Z' } });
  assert.ok(draft.subject && draft.body);
  assert.ok(!/\u2014/.test(draft.body), 'no em dashes');
  assert.ok(draft.body.split(/\s+/).length < 260);
  assert.match(D.mailto('a@example.org', draft), /^mailto:a@example\.org\?subject=/);
});
