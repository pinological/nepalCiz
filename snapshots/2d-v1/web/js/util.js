// util.js - formatting, colour and DOM helpers (no dependencies)

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v);
    else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
    else if (k === 'html') e.innerHTML = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    e.appendChild(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return e;
}

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// ---------------------------------------------------------------- numbers
export function fmtNum(v, digits) {
  if (v == null || Number.isNaN(v)) return '–';
  const a = Math.abs(v);
  if (digits != null) return v.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: 0 });
  if (a >= 100) return Math.round(v).toLocaleString('en-US');
  if (a >= 10) return v.toLocaleString('en-US', { maximumFractionDigits: 1 });
  if (a >= 1) return v.toLocaleString('en-US', { maximumFractionDigits: 2 });
  if (a === 0) return '0';
  return v.toLocaleString('en-US', { maximumSignificantDigits: 2 });
}

export function fmtShort(v) {
  if (v == null || Number.isNaN(v)) return '–';
  const a = Math.abs(v);
  if (a >= 1e9) return (v / 1e9).toFixed(a >= 1e10 ? 0 : 1) + 'B';
  if (a >= 1e6) return (v / 1e6).toFixed(a >= 1e7 ? 0 : 1) + 'M';
  if (a >= 1e4) return Math.round(v / 1e3) + 'K';
  if (a >= 1e3) return (v / 1e3).toFixed(1) + 'K';
  return fmtNum(v);
}

// NPR million -> readable rupees
export function fmtNPRm(m) {
  if (m == null) return '–';
  const r = m * 1e6;
  if (r >= 1e12) return 'NPR ' + (r / 1e12).toFixed(2) + ' trn';
  if (r >= 1e9) return 'NPR ' + (r / 1e9).toFixed(r >= 1e11 ? 0 : 1) + ' bn';
  if (r >= 1e6) return 'NPR ' + (r / 1e6).toFixed(0) + ' m';
  return 'NPR ' + fmtNum(r);
}

export function fmtVal(v, fmt, unit) {
  if (v == null) return 'no data';
  switch (fmt) {
    case 'pct': return fmtNum(v, 1) + '%';
    case 'pct01': return fmtNum(v * 100, 1) + '%';
    case 'int': return Math.round(v).toLocaleString('en-US');
    default: return fmtNum(v);
  }
}

export const pct = (v, d = 1) => (v == null ? '–' : (v * 100).toFixed(d) + '%');

// ---------------------------------------------------------------- colour
export function hex2rgb(h) {
  h = h.replace('#', '');
  if (h.length === 3) h = h.split('').map((c) => c + c).join('');
  const n = parseInt(h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
export const rgb2css = (c, a = 1) => (a >= 1 ? `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})` : `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`);
export const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
export const shadeRgb = (c, k) => (k >= 0 ? mix(c, [255, 250, 235], k) : mix(c, [18, 16, 28], -k));

export function rampColor(ramp, t) {
  t = Math.max(0, Math.min(1, t));
  const n = ramp.length - 1;
  const i = Math.min(n - 1, Math.floor(t * n));
  return mix(ramp[i], ramp[i + 1], t * n - i);
}

// deterministic per-hex pseudo random
export function rng(seed) {
  let s = (seed * 2654435761) >>> 0 || 1;
  return () => {
    s ^= s << 13; s >>>= 0; s ^= s >> 17; s ^= s << 5; s >>>= 0;
    return s / 4294967296;
  };
}

export function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

export async function loadJSON(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

export function percentile(arr, p) {
  const a = arr.filter((v) => v != null && Number.isFinite(v)).sort((x, y) => x - y);
  if (!a.length) return null;
  const i = (a.length - 1) * p;
  const lo = Math.floor(i), hi = Math.ceil(i);
  return a[lo] + (a[hi] - a[lo]) * (i - lo);
}
