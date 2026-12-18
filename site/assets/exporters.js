/* CSV, iCalendar (ICS) and JSON exports. */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.RadarExport = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
  'use strict';

  function csvCell(value) {
    let s = value == null ? '' : String(value);
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; // stop spreadsheet formula injection
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function toCSV(rows, columns) {
    const head = columns.map((c) => csvCell(c.label)).join(',');
    const body = rows.map((r) => columns.map((c) => csvCell(typeof c.value === 'function' ? c.value(r) : r[c.value])).join(','));
    return '\ufeff' + [head].concat(body).join('\r\n');
  }

  function icsEscape(s) { return String(s == null ? '' : s).replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n'); }
  function fold(line) {
    const enc = new TextEncoder();
    const out = [];
    let cur = '';
    let bytes = 0;
    for (const ch of line) {
      const b = enc.encode(ch).length;
      if (bytes + b > 75) { out.push(cur); cur = ' ' + ch; bytes = 1 + b; } else { cur += ch; bytes += b; }
    }
    out.push(cur);
    return out.join('\r\n');
  }
  function stamp(d) { return new Date(d).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, ''); }
  function dateOnly(s) { return String(s).slice(0, 10).replace(/-/g, ''); }
  function nextDay(s) { const d = new Date(String(s).slice(0, 10) + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + 1); return d.toISOString().slice(0, 10).replace(/-/g, ''); }

  /* events: [{uid, title, start (ISO UTC datetime) | date (YYYY-MM-DD), description, url, alarms: [days...]}] */
  function toICS(events, opts) {
    const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//PhD Radar//Deadlines//EN', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
      'X-WR-CALNAME:' + icsEscape((opts && opts.name) || 'PhD Radar deadlines')];
    const now = stamp((opts && opts.now) || new Date());
    for (const ev of events) {
      lines.push('BEGIN:VEVENT', 'UID:' + icsEscape(ev.uid) + '@phd-radar', 'DTSTAMP:' + now);
      if (ev.start) {
        lines.push('DTSTART:' + stamp(ev.start));
        lines.push('DTEND:' + stamp(new Date(new Date(ev.start).getTime() + 30 * 60000)));
      } else {
        lines.push('DTSTART;VALUE=DATE:' + dateOnly(ev.date), 'DTEND;VALUE=DATE:' + nextDay(ev.date));
      }
      lines.push('SUMMARY:' + icsEscape(ev.title));
      if (ev.description) lines.push('DESCRIPTION:' + icsEscape(ev.description));
      if (ev.url) lines.push('URL:' + icsEscape(ev.url));
      for (const days of ev.alarms || []) {
        lines.push('BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:' + icsEscape(ev.title), 'TRIGGER:-P' + days + 'D', 'END:VALARM');
      }
      lines.push('END:VEVENT');
    }
    lines.push('END:VCALENDAR');
    return lines.map(fold).join('\r\n') + '\r\n';
  }

  function download(filename, content, type) {
    // Where downloads are blocked (an embedded preview), the page can show the text to copy instead.
    if (typeof root.__radarDownloadOverride === 'function') return root.__radarDownloadOverride(filename, content, type);
    const blob = new root.Blob([content], { type: type || 'application/octet-stream' });
    const a = root.document.createElement('a');
    a.href = root.URL.createObjectURL(blob);
    a.download = filename;
    root.document.body.appendChild(a);
    a.click();
    setTimeout(() => { root.URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }

  return { csvCell, toCSV, icsEscape, fold, toICS, download };
});
