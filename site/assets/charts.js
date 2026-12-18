/* Small SVG and HTML charts: the deadline runway, inline bar lists, score meters and the
 * source-status bar. Colours come from CSS variables so light and dark themes each use
 * their own validated steps. Every chart has a text equivalent on the page (a list or table).
 */
(function (root) {
  'use strict';
  const SVGNS = 'http://www.w3.org/2000/svg';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const DAY = 86400000;

  function el(name, attrs, parent) {
    const node = document.createElementNS(SVGNS, name);
    for (const k in attrs || {}) node.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(node);
    return node;
  }
  function tooltip(host) {
    let tip = host.querySelector('.chart-tip');
    if (!tip) { tip = document.createElement('div'); tip.className = 'chart-tip'; tip.setAttribute('role', 'status'); host.appendChild(tip); }
    return {
      show(html, x, y) { tip.innerHTML = html; tip.style.display = 'block'; const w = tip.offsetWidth; const hostW = host.clientWidth; tip.style.left = Math.max(0, Math.min(hostW - w, x - w / 2)) + 'px'; tip.style.top = (y - tip.offsetHeight - 12) + 'px'; },
      hide() { tip.style.display = 'none'; }
    };
  }

  /* Deadline runway: a time axis from today to +days with one mark per deadline.
   * items: [{id, label, sub, utc, emphasis, href}] */
  function runway(host, items, opts) {
    opts = opts || {};
    const now = opts.now ? new Date(opts.now) : new Date();
    const days = opts.days || 120;
    host.innerHTML = '';
    host.classList.add('runway');
    const width = Math.max(320, host.clientWidth || 800);
    const height = opts.height || 150;
    const left = 4; const right = 12; const axisY = height - 40;
    const x = (d) => left + ((new Date(d) - now) / (days * DAY)) * (width - left - right);
    const svg = el('svg', { width, height, viewBox: '0 0 ' + width + ' ' + height, role: 'group', 'aria-label': 'Deadlines over the next ' + days + ' days' }, host);
    el('line', { x1: left, x2: width - right, y1: axisY, y2: axisY, class: 'rw-axis' }, svg);
    // month ticks
    const cursor = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
    while (cursor - now < days * DAY) {
      const cx = x(cursor);
      el('line', { x1: cx, x2: cx, y1: axisY - 4, y2: axisY + 4, class: 'rw-tick' }, svg);
      const t = el('text', { x: cx + 4, y: axisY + 22, class: 'rw-month' }, svg);
      t.textContent = cursor.toLocaleDateString('en-GB', { month: 'short', timeZone: 'UTC' }) + (cursor.getUTCMonth() === 0 ? ' ' + cursor.getUTCFullYear() : '');
      cursor.setUTCMonth(cursor.getUTCMonth() + 1);
    }
    const todayLabel = el('text', { x: left, y: axisY + 22, class: 'rw-month rw-today' }, svg);
    todayLabel.textContent = 'Today';
    const visible = items.filter((it) => { const t = new Date(it.utc) - now; return t >= -DAY && t <= days * DAY; })
      .sort((a, b) => a.utc.localeCompare(b.utc));
    const tip = tooltip(host);
    const rows = [[], [], []];
    const rowY = [axisY - 28, axisY - 52, axisY - 76];
    visible.forEach((it, i) => {
      const cx = Math.max(left + 6, Math.min(width - right - 6, x(it.utc)));
      const g = el('g', { class: 'rw-mark' + (it.emphasis ? ' is-emphasis' : ''), tabindex: '0', role: 'link', 'aria-label': it.label + ', ' + it.sub }, svg);
      el('circle', { cx, cy: axisY, r: 14, class: 'rw-hit' }, g);
      el('circle', { cx, cy: axisY, r: it.emphasis ? 6.5 : 4.5, class: 'rw-dot' }, g);
      // direct labels for the first few, avoiding collisions
      if (i < (opts.maxLabels || 5)) {
        const approx = Math.min(180, 7 * it.label.length);
        for (let r = 0; r < rows.length; r++) {
          const clash = rows[r].some((span) => !(cx + approx < span[0] || cx > span[1]));
          if (!clash) {
            rows[r].push([cx - 2, cx + approx + 8]);
            el('line', { x1: cx, x2: cx, y1: rowY[r] + 4, y2: axisY - 7, class: 'rw-leader' }, g);
            const label = el('text', { x: cx + (cx + approx > width - right ? -approx : 3), y: rowY[r], class: 'rw-label' }, g);
            label.textContent = it.label.length > 26 ? it.label.slice(0, 25) + '…' : it.label;
            break;
          }
        }
      }
      const show = () => { const box = host.getBoundingClientRect(); const cb = g.getBoundingClientRect(); tip.show('<strong>' + esc(it.label) + '</strong><br>' + esc(it.sub), cb.left - box.left + cb.width / 2, cb.top - box.top + 8); };
      g.addEventListener('mouseenter', show); g.addEventListener('focus', show);
      g.addEventListener('mouseleave', tip.hide); g.addEventListener('blur', tip.hide);
      if (it.href) {
        g.addEventListener('click', () => { location.hash = it.href; });
        g.addEventListener('keydown', (e) => { if (e.key === 'Enter') location.hash = it.href; });
      }
    });
    if (!visible.length) {
      const t = el('text', { x: left, y: axisY - 20, class: 'rw-empty' }, svg);
      t.textContent = 'No deadlines in the next ' + days + ' days.';
    }
    return svg;
  }

  /* Inline bars inside table rows. rows: [{label, value, display, benchmark, href, note}] */
  function barList(rows, opts) {
    opts = opts || {};
    const max = opts.max || Math.max(1, ...rows.map((r) => Math.max(r.value || 0, r.benchmark || 0)));
    return rows.map((r) => {
      const w = r.value ? Math.max(1.5, (r.value / max) * 100) : 0;
      const b = r.benchmark ? (r.benchmark / max) * 100 : null;
      return '<div class="bar-row" role="listitem">' +
        '<div class="bar-label">' + (r.href ? '<a href="' + esc(r.href) + '">' + esc(r.label) + '</a>' : esc(r.label)) + (r.note ? '<span class="bar-note">' + esc(r.note) + '</span>' : '') + '</div>' +
        '<div class="bar-track" title="' + esc(r.display || '') + '">' +
        (w ? '<span class="bar-fill" style="width:' + w.toFixed(1) + '%"></span>' : '<span class="bar-missing">amount not captured</span>') +
        (b != null ? '<span class="bar-bench" style="left:' + b.toFixed(1) + '%" aria-hidden="true"></span>' : '') +
        '</div><div class="bar-value">' + esc(r.display || '') + '</div></div>';
    }).join('');
  }

  /* Score meters: [{label, points, max, why}] */
  function meters(parts) {
    return '<ul class="meters">' + parts.map((p) => {
      const pct = p.max ? (p.points / p.max) * 100 : 0;
      return '<li><div class="meter-head"><span>' + esc(p.label) + '</span><span class="num">' + p.points + ' of ' + p.max + '</span></div>' +
        '<div class="meter-track" role="img" aria-label="' + esc(p.label + ': ' + p.points + ' of ' + p.max) + '"><span style="width:' + pct.toFixed(1) + '%"></span></div>' +
        (p.why && p.why.length ? '<p class="meter-why">' + esc(p.why.join('; ')) + '</p>' : '') + '</li>';
    }).join('') + '</ul>';
  }

  /* Status bar with 2px gaps and a labelled legend. segments: [{key, label, count, icon}] */
  function statusBar(segments) {
    const total = segments.reduce((a, s) => a + s.count, 0) || 1;
    const bar = segments.filter((s) => s.count).map((s) =>
      '<span class="seg seg-' + s.key + '" style="flex-grow:' + s.count + '" title="' + esc(s.label + ': ' + s.count) + '"></span>').join('');
    const legend = segments.map((s) => '<li><span class="swatch seg-' + s.key + '" aria-hidden="true"></span><span class="status-icon" aria-hidden="true">' + s.icon + '</span>' +
      esc(s.label) + ' <span class="num">' + s.count + '</span> <span class="muted">(' + Math.round(s.count / total * 100) + '%)</span></li>').join('');
    return '<div class="statusbar" role="img" aria-label="' + esc(segments.map((s) => s.label + ' ' + s.count).join(', ')) + '">' + bar + '</div><ul class="legend">' + legend + '</ul>';
  }

  root.RadarCharts = { runway, barList, meters, statusBar };
})(typeof window !== 'undefined' ? window : globalThis);
