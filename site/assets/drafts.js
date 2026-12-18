/* Introductory and follow-up email drafts. Drafts only: PhD Radar never sends email.
 * Every personal detail comes from the private profile in the browser. Nothing about the applicant is written here,
 * because this file is part of the public website. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.RadarDrafts = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  function fmt(iso) {
    if (!iso) return '';
    return new Date(String(iso).length === 10 ? iso + 'T12:00:00Z' : iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
  }
  function monthYear(iso) { return fmt(iso).replace(/^\d+ /, ''); }
  function joinList(list) { return list.length > 1 ? list.slice(0, -1).join(', ') + ' and ' + list[list.length - 1] : (list[0] || ''); }
  function sentence(text) { const t = String(text || '').trim(); return t && !/[.!?]$/.test(t) ? t + '.' : t; }
  function background(p) {
    const area = (p.experience_areas || [])[0];
    const years = p.experience_years ? 'about ' + p.experience_years + ' years' : 'several years';
    const employers = joinList((p.employers || []).slice(0, 3));
    let first = area ? 'I have ' + years + ' of experience in ' + area : 'I have ' + years + ' of professional experience';
    if (employers) first += ', including ' + employers;
    first += '.';
    const current = (p.degrees || []).find((d) => d.level === 'master' && !d.completed);
    if (current) first += ' I am now doing a master\'s in ' + current.subject + ' at ' + current.institution + (current.expected_completion ? ', which I finish in ' + monthYear(current.expected_completion) : '') + '.';
    return first;
  }
  function topic(p) { return sentence(p.research_pitch || (p.dissertation ? 'My project is about ' + p.dissertation.replace(/^[A-Z]/, (c) => c.toLowerCase()) : '')) || '[One sentence on your research project.]'; }
  function topicShort(p) { return p.research_short || 'PhD supervision'; }
  function startWindow(p) {
    if (!p.earliest_start) return 'the next intake';
    const y = +String(p.earliest_start).slice(0, 4);
    return monthYear(p.earliest_start) + ' or ' + (y + 1);
  }
  function introEmail(opts) {
    const p = opts.profile || {};
    const s = opts.supervisor || {};
    const o = opts.opportunity || null;
    const recent = (s.recent_publications || [])[0];
    const interest = (s.interests || [])[0];
    const hook = recent && recent.title ? 'your work on "' + recent.title + '"' : (interest ? 'your research on ' + interest : 'your research');
    const lines = ['Dear ' + (s.name || 'the researcher') + ',', '', background(p), '',
      'I am writing because ' + hook + ' is close to what I want to study for a PhD. ' + topic(p), ''];
    if (o) {
      const dl = o.deadline ? ', which closes on ' + fmt(o.deadline) : '';
      lines.push('I have seen the ' + o.title + ' at ' + (o.institution || 'your university') + dl + '. Could we talk about whether this project could fit, and whether you would consider supporting an application?');
    } else {
      lines.push('Are you taking on PhD students for a start in ' + startWindow(p) + '? I would also like to know which funding routes at ' + (s.institution || 'your university') + ' are open to international applicants.');
    }
    lines.push('');
    lines.push((p.portfolio ? 'My portfolio is at ' + p.portfolio + '. ' : '') + 'I can send a two-page research outline.');
    lines.push('', 'Kind regards,', p.name || '[Your name]');
    const subject = o ? 'PhD enquiry: ' + topicShort(p) + ' (' + o.title.slice(0, 60) + ')' : 'Prospective PhD student: ' + topicShort(p);
    return { subject, body: lines.join('\n') };
  }
  function followUpEmail(opts) {
    const p = opts.profile || {};
    const s = opts.supervisor || {};
    const when = opts.lastContacted ? ' on ' + fmt(opts.lastContacted) : '';
    const body = ['Dear ' + (s.name || 'the researcher') + ',', '',
      'I wrote to you' + when + ' about a possible PhD' + (p.research_short ? ' on ' + p.research_short : '') + '.', '',
      'Could we keep in touch, and is there space for a student starting in ' + startWindow(p) + '?', '',
      'Kind regards,', p.name || '[Your name]'].join('\n');
    return { subject: 'Following up: PhD enquiry', body };
  }
  function mailto(to, draft) {
    return 'mailto:' + encodeURIComponent(to || '').replace(/%40/g, '@') + '?subject=' + encodeURIComponent(draft.subject) + '&body=' + encodeURIComponent(draft.body);
  }
  return { introEmail, followUpEmail, mailto };
});
