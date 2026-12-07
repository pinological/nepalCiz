// charts.js - tiny hand-written SVG/DOM charts for advisors, City View and Explorer
import { el, esc, fmtShort, fmtNum } from './util.js';

// horizontal bar list: items [{name, v, sub?, color?, onClick?, onHover?}]
export function barList(items, opts = {}) {
  const max = opts.max ?? Math.max(...items.map((d) => Math.abs(d.v || 0)), 1e-9);
  const fmt = opts.fmt || fmtShort;
  const wrap = el('div', { class: 'barlist' });
  items.forEach((d, k) => {
    const w = Math.max(0.5, Math.abs(d.v || 0) / max * 100);
    const row = el('div', { class: 'bl-row' + (d.onClick ? ' clickable' : ''), title: d.title || '' },
      el('span', { class: 'bl-rank' }, opts.rank === false ? '' : String(k + 1)),
      el('span', { class: 'bl-name' }, d.name, d.sub ? el('small', {}, ' ' + d.sub) : null),
      el('span', { class: 'bl-bar' }, el('i', { style: { width: w + '%', background: d.color || opts.color || 'var(--gold)' } })),
      el('span', { class: 'bl-val' }, d.label ?? fmt(d.v)));
    if (d.onClick) row.addEventListener('click', d.onClick);
    if (d.onHover) { row.addEventListener('mouseenter', () => d.onHover(true)); row.addEventListener('mouseleave', () => d.onHover(false)); }
    wrap.appendChild(row);
  });
  return wrap;
}

// 100% stacked share bar: parts [{label, v, color}]
export function shareBar(parts, opts = {}) {
  const tot = parts.reduce((a, p) => a + (p.v || 0), 0) || 1;
  const bar = el('div', { class: 'sharebar', style: { height: (opts.h || 16) + 'px' } });
  for (const p of parts) {
    if (!p.v) continue;
    bar.appendChild(el('i', { style: { width: (p.v / tot * 100) + '%', background: p.color }, title: `${p.label}: ${(p.v / tot * 100).toFixed(1)}%` }));
  }
  const leg = el('div', { class: 'legend-row' });
  if (opts.legend !== false) for (const p of parts) if (p.v) leg.appendChild(el('span', {}, el('b', { style: { background: p.color } }), `${p.label} ${(p.v / tot * 100).toFixed(p.v / tot < 0.1 ? 1 : 0)}%`));
  return el('div', { class: 'sharewrap' }, bar, leg);
}

export function donut(parts, size = 120, center = '') {
  const tot = parts.reduce((a, p) => a + (p.v || 0), 0) || 1;
  let a0 = -Math.PI / 2, s = '';
  const r = size / 2 - 4, ri = r * 0.6, c = size / 2;
  for (const p of parts) {
    if (!p.v) continue;
    const a1 = a0 + p.v / tot * Math.PI * 2 - 1e-6;
    const lg = a1 - a0 > Math.PI ? 1 : 0;
    const P = (a, rr) => `${c + rr * Math.cos(a)},${c + rr * Math.sin(a)}`;
    s += `<path d="M${P(a0, r)}A${r},${r} 0 ${lg} 1 ${P(a1, r)}L${P(a1, ri)}A${ri},${ri} 0 ${lg} 0 ${P(a0, ri)}Z" fill="${p.color}"><title>${esc(p.label)}: ${(p.v / tot * 100).toFixed(1)}%</title></path>`;
    a0 = a1;
  }
  s += `<text x="${c}" y="${c + 4}" text-anchor="middle" class="donut-c">${esc(center)}</text>`;
  return el('div', { class: 'donut', html: `<svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}">${s}</svg>` });
}

// small vertical histogram (values array)
export function histogram(values, opts = {}) {
  const v = values.filter((x) => x != null && Number.isFinite(x));
  const W = opts.w || 300, H = opts.h || 70, bins = opts.bins || 30;
  if (!v.length) return el('div', {}, 'no data');
  let lo = opts.domain?.[0] ?? Math.min(...v), hi = opts.domain?.[1] ?? Math.max(...v);
  const log = opts.log && lo > 0;
  const f = (x) => (log ? Math.log(Math.max(x, 1e-9)) : x);
  const L0 = f(lo), L1 = f(hi) === L0 ? L0 + 1 : f(hi);
  const cnt = new Array(bins).fill(0);
  for (const x of v) cnt[Math.max(0, Math.min(bins - 1, Math.floor((f(x) - L0) / (L1 - L0) * bins)))] += opts.weights ? 1 : 1;
  const m = Math.max(...cnt);
  let s = '';
  for (let k = 0; k < bins; k++) {
    const h = cnt[k] / m * (H - 14), x = k / bins * W;
    const col = opts.colorAt ? opts.colorAt((k + 0.5) / bins) : 'var(--gold)';
    s += `<rect x="${x + 0.5}" y="${H - 12 - h}" width="${W / bins - 1}" height="${h}" fill="${col}"/>`;
  }
  const lab = (x) => (opts.fmt || fmtShort)(x);
  s += `<text x="0" y="${H - 1}" class="ax">${esc(lab(lo))}</text><text x="${W}" y="${H - 1}" text-anchor="end" class="ax">${esc(lab(hi))}</text>`;
  return el('div', { class: 'hist', html: `<svg viewBox="0 0 ${W} ${H}" width="100%" preserveAspectRatio="none">${s}</svg>` });
}

// scatter plot (SVG). pts [{x,y,r?,color?,label,key}]; returns {node, setHighlight(key)}
export function scatter(pts, opts = {}) {
  const W = opts.w || 420, H = opts.h || 300, m = { l: 48, r: 10, t: 10, b: 34 };
  const good = pts.filter((p) => p.x != null && p.y != null && Number.isFinite(p.x) && Number.isFinite(p.y) && (!opts.logx || p.x > 0) && (!opts.logy || p.y > 0));
  const fx = opts.logx ? Math.log10 : (x) => x, fy = opts.logy ? Math.log10 : (y) => y;
  const xs = good.map((p) => fx(p.x)), ys = good.map((p) => fy(p.y));
  let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (!good.length) { x0 = 0; x1 = 1; y0 = 0; y1 = 1; }
  if (x0 === x1) { x0 -= 1; x1 += 1; } if (y0 === y1) { y0 -= 1; y1 += 1; }
  const px = (x) => m.l + (fx(x) - x0) / (x1 - x0) * (W - m.l - m.r);
  const py = (y) => H - m.b - (fy(y) - y0) / (y1 - y0) * (H - m.t - m.b);
  let s = `<rect x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" class="plotbg"/>`;
  const ticks = (a, b, log) => {
    const out = [];
    for (let k = 0; k <= 4; k++) { const t = a + (b - a) * k / 4; out.push(log ? Math.pow(10, t) : t); }
    return out;
  };
  for (const t of ticks(x0, x1, opts.logx)) { const x = px(t); s += `<line x1="${x}" x2="${x}" y1="${m.t}" y2="${H - m.b}" class="grid"/><text x="${x}" y="${H - m.b + 13}" text-anchor="middle" class="ax">${esc(fmtShort(t))}</text>`; }
  for (const t of ticks(y0, y1, opts.logy)) { const y = py(t); s += `<line x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}" class="grid"/><text x="${m.l - 4}" y="${y + 3}" text-anchor="end" class="ax">${esc(fmtShort(t))}</text>`; }
  s += `<text x="${(W + m.l) / 2}" y="${H - 3}" text-anchor="middle" class="axl">${esc(opts.xlabel || '')}</text>`;
  s += `<text transform="translate(11,${(H - m.b) / 2}) rotate(-90)" text-anchor="middle" class="axl">${esc(opts.ylabel || '')}</text>`;
  // correlation
  if (good.length > 3) {
    const n = good.length, mx = xs.reduce((a, b) => a + b) / n, my = ys.reduce((a, b) => a + b) / n;
    let sxy = 0, sxx = 0, syy = 0;
    for (let k = 0; k < n; k++) { sxy += (xs[k] - mx) * (ys[k] - my); sxx += (xs[k] - mx) ** 2; syy += (ys[k] - my) ** 2; }
    const rr = sxy / Math.sqrt(sxx * syy || 1);
    s += `<text x="${W - m.r - 4}" y="${m.t + 12}" text-anchor="end" class="axl">r = ${rr.toFixed(2)} · n = ${n}</text>`;
  }
  const order = [...good].sort((a, b) => (b.r || 3) - (a.r || 3));
  for (const p of order) {
    s += `<circle cx="${px(p.x).toFixed(1)}" cy="${py(p.y).toFixed(1)}" r="${(p.r || 3).toFixed(1)}" fill="${p.color || 'var(--gold)'}" data-k="${esc(p.key)}" class="pt"><title>${esc(p.label)}</title></circle>`;
  }
  const node = el('div', { class: 'scatter', html: `<svg viewBox="0 0 ${W} ${H}" width="100%">${s}</svg>` });
  const svg = node.firstChild;
  const byKey = new Map(); svg.querySelectorAll('circle.pt').forEach((c) => byKey.set(c.dataset.k, c));
  let cur = null;
  const api = {
    node,
    setHighlight(k) {
      if (cur) cur.classList.remove('hl');
      cur = k ? byKey.get(k) : null;
      if (cur) { cur.classList.add('hl'); cur.parentNode.appendChild(cur); }
    },
  };
  svg.addEventListener('mouseover', (e) => { const k = e.target.dataset?.k; if (k) opts.onHover?.(k); });
  svg.addEventListener('mouseout', (e) => { if (e.target.dataset?.k) opts.onHover?.(null); });
  svg.addEventListener('click', (e) => { const k = e.target.dataset?.k; if (k) opts.onClick?.(k); });
  return api;
}

export function statTiles(items) {
  return el('div', { class: 'tiles' }, items.map((t) => el('div', { class: 'tile' + (t.onClick ? ' clickable' : ''), onclick: t.onClick || null, title: t.title || '' },
    el('div', { class: 'tile-v' }, t.v), el('div', { class: 'tile-l' }, t.l), t.s ? el('div', { class: 'tile-s' }, t.s) : null)));
}

// meter against Nepal: value v, national n, domain [0,max]
export function meter(label, v, nat, max = 100, fmt = (x) => fmtNum(x, 1) + '%', good = true) {
  const pv = v == null ? 0 : Math.min(100, v / max * 100), pn = nat == null ? null : Math.min(100, nat / max * 100);
  const better = v != null && nat != null ? (good ? v >= nat : v <= nat) : null;
  return el('div', { class: 'meter' },
    el('div', { class: 'meter-l' }, label, el('b', { class: better == null ? '' : better ? 'up' : 'down' }, v == null ? '–' : fmt(v))),
    el('div', { class: 'meter-bar' }, el('i', { style: { width: pv + '%' } }), pn == null ? null : el('u', { style: { left: pn + '%' }, title: 'Nepal: ' + fmt(nat) })),
    nat == null ? null : el('div', { class: 'meter-n' }, 'Nepal ' + fmt(nat)));
}
