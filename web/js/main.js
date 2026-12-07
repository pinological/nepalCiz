// main.js - boot, app state, top bar, lenses + legend, tooltip, inspector, search, URL state, help
import { $, $$, el, esc, fmtNum, fmtShort, fmtNPRm, fmtVal, hex2rgb, rgb2css, rampColor, loadJSON, debounce } from './util.js';
import { installEmojiReplacer, setIconRedraw, portraitEmb, sceneImg, ART_V } from './icons.js';
import { HexMap } from './map.js';
import { barList, histogram, statTiles } from './charts.js';
import { renderCityView } from './cityview.js';
import { ADVISORS, renderAdvisor } from './advisors.js';
import { renderExplorer } from './explorer.js';

const app = (window.__app = {
  toggles: { rivers: true, roads: true, rail: true, treks: false, power: false, resources: true, wonders: true, markers: true,
             yields: false, banners: true, districts: true, labels: true, parks: true },
  lens: null, selection: null, lazy: {}, recentLenses: ['density', 'absentee', 'religion'],
});

const YFMT = {
  food: (v) => fmtShort(v) + ' t', prod: fmtShort, gold: (v) => fmtNPRm(v), sci: fmtShort, cult: fmtShort, faith: fmtShort,
  power: (v) => fmtNum(v, 0) + ' MW',
};
app.YFMT = YFMT;

// ============================================================================ boot
const LOAD_TIPS = [
  'Sagarmatha, at 8,848.86 m, is the highest point on Earth.',
  'Nepal has 77 districts and 753 local levels; every one is on this map.',
  "Eight of the world's fourteen 8,000 m peaks stand in or on the border of Nepal.",
  'Over 2 million Nepalis work abroad; their remittances rival the whole farm economy.',
  'Lumbini, in the Terai, is the birthplace of the Buddha.',
  'In a few hours Nepal climbs from jungle at 60 m to ice above 8,000 m.',
  'The 2015 Gorkha earthquake shook almost every hex on this map.',
];
async function boot() {
  const status = $('#loading-msg');
  const t0 = performance.now();
  const fill = $('#ld-fill'), tip = $('#ld-tip');
  let ti = Math.floor(Math.random() * LOAD_TIPS.length);
  tip.textContent = LOAD_TIPS[ti];
  const tipTimer = setInterval(() => { ti = (ti + 1) % LOAD_TIPS.length; tip.textContent = LOAD_TIPS[ti]; }, 2600);
  const img = new Image();
  img.onload = () => { const a = $('#ld-art'); if (a) { a.style.backgroundImage = `url(${img.src})`; a.classList.add('on'); } };
  img.src = `art/ui/title.webp?v=${ART_V}`;
  const steps = ['Surveying the Himalaya…', 'Counting the districts…', 'Laying the hex grid…', 'Raising the peaks…', 'Founding the cities…', 'Ready.'];
  let got = 0;
  const FILES = ['world', 'lenses', 'cities', 'wonders', 'resources', 'nation'];
  const bump = () => { got++; fill.style.width = Math.round(8 + (got / (FILES.length + 1)) * 92) + '%'; status.textContent = steps[Math.min(got, steps.length - 1)]; };
  try {
    const [world, lenses, cities, wonders, resources, nation] = await Promise.all(
      FILES.map((f) => loadJSON(`data/${f}.json`).then((d) => { bump(); return d; })));
    Object.assign(app, { world, lensData: lenses, cities: cities.cities, cityRule: cities.rule, cityTypes: cities.types, wonders, resources, nation });
    app.citiesById = new Map(app.cities.map((c) => [c.id, c]));
    app.lensById = new Map(lenses.lenses.map((l) => [l.id, prepLens(l)]));
    app.improvements = null;
    app.map = new HexMap($('#map'), app);
    buildTopbar(); buildLensDock(); buildSearch(); bindKeys();
    installEmojiReplacer();
    // art arriving (icons, textures, sprites) asks for a redraw; coalesce them, because each one rebuilds the whole
    // offscreen map and the LOD art lands in bursts. The floor follows the measured rebuild cost, so a slow rebuild
    // (deep zoom, big screen) is not repeated 5x a second on top of itself.
    let rdT = 0, rdAt = 0;
    setIconRedraw(() => {
      clearTimeout(rdT);
      const gap = Math.max(200, (app.map?.lastBuild || 0) * 2);
      const wait = Math.max(40, gap - (performance.now() - rdAt));
      rdT = setTimeout(() => { rdAt = performance.now(); if (app.map) { app.map.cache = null; app.map.draw(); } }, wait);
    });
    bump();
    await new Promise((r) => setTimeout(r, Math.max(0, 1600 - (performance.now() - t0))));
    clearInterval(tipTimer);
    const ld = $('#loading'); ld.classList.add('done'); setTimeout(() => ld.remove(), 800);
    await new Promise((r) => setTimeout(r, 30));
    app.map.resize(); app.map.home();
    loadJSON('data/improvements.json').then((im) => { app.improvements = im; app.map.cache = null; app.map.draw(); });
    loadJSON('data/sources.json').then((s) => (app.sources = s));
    readHash();
  } catch (e) {
    clearInterval(tipTimer);
    status.textContent = 'Could not load data: ' + e.message + '. Serve the web/ folder over HTTP (see README).';
    console.error(e);
  }
}

app.load = async (name) => {
  if (!app.lazy[name]) app.lazy[name] = loadJSON(`data/${name}.json`);
  return app.lazy[name];
};

app.cacheKey = () => {
  const L = app.lens;
  return (L ? L.id + '|' + (L._band || '') + '|' + (L._iso ?? '') : 'terrain') + '|' + Object.entries(app.toggles).filter(([, v]) => v).map(([k]) => k).join(',');
};

app.insets = () => {
  const wide = window.innerWidth > 820;
  const dock = $('#dock'), panel = $('#panel');
  return {
    l: wide && dock.classList.contains('open') ? dock.offsetWidth : 0,
    r: wide && panel.classList.contains('open') ? panel.offsetWidth : 0,
    t: 0, b: wide ? 70 : (panel.classList.contains('open') ? window.innerHeight * 0.5 : 60),
  };
};

// ============================================================================ lenses
function prepLens(L) {
  if (L.format === 'category') return L;
  L._ramp = (L.ramp || []).map(hex2rgb);
  const [a, b] = L.domain;
  if (L.scale === 'log') {
    const la = Math.log(Math.max(a, 1e-6)), lb = Math.log(Math.max(b, a * 1.0001, 1e-6));
    L._t = (v) => (v <= 0 ? 0 : (Math.log(v) - la) / (lb - la));
  } else L._t = (v) => (v - a) / ((b - a) || 1);
  return L;
}
app.prepLens = prepLens;

app.setLens = (id, custom) => {
  const L = custom ? prepLens(custom) : id ? app.lensById.get(id) : null;
  if (L) { L._band = null; L._iso = null; }
  app.lens = L || null;
  if (L && !custom) { app.recentLenses = [L.id, ...app.recentLenses.filter((x) => x !== L.id)].slice(0, 3); }
  buildLensDock(); renderLegend(); app.map.cache = null; app.map.draw(); writeHash();
  if (!hashLock) phoneMinDock();
};

function buildLensDock() {
  const dock = $('#lensdock'); dock.innerHTML = '';
  const mk = (label, active, on, title) => el('button', { class: 'ldbtn' + (active ? ' on' : ''), onclick: on, title: title || label }, label);
  dock.appendChild(mk('🔍 Lenses…', false, () => toggleLensPicker(), 'All lenses (L / Shift+L cycles)'));
  dock.appendChild(mk('🗺️ Map ▾', false, (e) => toggleMapMenu(e.currentTarget), 'Map layers'));
  dock.appendChild(mk('⛰️ Terrain', !app.lens, () => app.setLens(null)));
  for (const id of app.recentLenses) {
    const L = app.lensById.get(id); if (!L) continue;
    dock.appendChild(mk(L.name, app.lens?.id === id, () => app.setLens(id)));
  }
  if (app.lens && !app.recentLenses.includes(app.lens.id)) dock.appendChild(mk(app.lens.name, true, () => {}));
}

function toggleLensPicker(force) {
  const p = $('#lenspicker');
  const open = force ?? !p.classList.contains('open');
  p.classList.toggle('open', open);
  if (!open) return;
  p.innerHTML = '';
  p.appendChild(el('div', { class: 'lp-head' }, el('b', {}, 'Lenses'), el('span', {}, ' · each paints every hex with one real number · L / Shift-L to cycle'),
    el('button', { class: 'x', title: 'Close', 'aria-label': 'Close lens picker', onclick: () => toggleLensPicker(false) }, '×')));
  const grid = el('div', { class: 'lp-grid' });
  for (const g of app.lensData.groups) {
    const ls = app.lensData.lenses.filter((l) => l.group === g);
    if (!ls.length) continue;
    grid.appendChild(el('div', { class: 'lp-group' }, el('h4', {}, g),
      ls.map((l) => el('button', { class: 'lp-item' + (app.lens?.id === l.id ? ' on' : ''), title: l.description, onclick: () => { app.setLens(l.id); toggleLensPicker(false); } },
        el('span', { class: 'sw', style: { background: l.ramp ? `linear-gradient(90deg,${l.ramp.join(',')})` : `linear-gradient(90deg,${l.categories.slice(0, 5).map((c) => c.color).join(',')})` } }), l.name))));
  }
  p.appendChild(grid);
}

function toggleMapMenu(anchor) {
  let m = $('#mapmenu');
  if (m) { m.remove(); return; }
  const items = [['rivers', 'Rivers & lakes'], ['roads', 'Highways & roads'], ['rail', 'Railways'], ['treks', 'Trekking routes'], ['power', 'Transmission lines (≥132 kV)'],
    ['resources', 'Resources'], ['wonders', 'Wonders'], ['markers', 'Airports, hydro, peaks…'], ['parks', 'Protected areas'], ['yields', 'Tile yields (zoom in)'],
    ['banners', 'City banners'], ['districts', 'District borders'], ['labels', 'Names']];
  m = el('div', { id: 'mapmenu', class: 'popmenu' }, items.map(([k, lab]) => el('label', {},
    el('input', { type: 'checkbox', checked: app.toggles[k], onchange: (e) => { app.toggles[k] = e.target.checked; app.map.cache = null; app.map.draw(); } }), ' ' + lab)));
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect();
  m.style.left = Math.max(8, r.left) + 'px'; m.style.bottom = (window.innerHeight - r.top + 6) + 'px';
  setTimeout(() => document.addEventListener('pointerdown', function off(e) { if (!m.contains(e.target) && e.target !== anchor) { m.remove(); document.removeEventListener('pointerdown', off); } }), 0);
}

function renderLegend() {
  const lg = $('#legend'); const L = app.lens;
  lg.innerHTML = ''; lg.classList.toggle('open', !!L);
  if (!L) return;
  const src = (app.sources || []).find((s) => s.id === L.source);
  lg.appendChild(el('div', { class: 'lg-head' }, el('b', {}, L.name), L.unit ? el('span', { class: 'unit' }, ' · ' + L.unit) : null,
    el('button', { class: 'x', title: 'Back to terrain', 'aria-label': 'Close lens, back to terrain', onclick: () => app.setLens(null) }, '×')));
  if (L.format === 'category') {
    const sw = el('div', { class: 'lg-cats' });
    L.categories.forEach((c) => sw.appendChild(el('button', { class: 'cat' + (L._iso === c.id ? ' on' : ''), title: 'Click to isolate',
      onclick: () => { L._iso = L._iso === c.id ? null : c.id; app.map.cache = null; app.map.draw(); renderLegend(); } },
      el('b', { style: { background: c.color } }), `${c.name}${c.hexes ? ' · ' + c.hexes : ''}`)));
    lg.appendChild(sw);
  } else {
    const vals = L.values.filter((v) => v != null);
    const [a, b] = L.domain;
    const isLog = L.scale === 'log';
    // log lenses: zeros and values under the domain minimum get their own swatch instead of one giant first bin
    const nZero = isLog ? vals.filter((v) => v <= 0).length : 0;
    const nUnder = isLog ? vals.filter((v) => v > 0 && v < a).length : 0;
    const hv = isLog ? vals.filter((v) => v >= a) : vals;
    const h = histogram(hv.map((v) => Math.max(a, Math.min(b, v))), { domain: [a, b], log: L.scale === 'log', bins: 36, w: 320, h: 54,
      colorAt: (t) => rgb2css(rampColor(L._ramp, t)), fmt: (x) => fmtVal(x, L.format) });
    const svg = h.querySelector('svg');
    svg.addEventListener('mousemove', (e) => {
      const r = svg.getBoundingClientRect(); const t = (e.clientX - r.left) / r.width;
      const inv = (tt) => (L.scale === 'log' ? Math.exp(Math.log(a) + tt * (Math.log(b) - Math.log(a))) : a + tt * (b - a));
      L._band = [inv(Math.max(0, t - 0.06)), inv(Math.min(1, t + 0.06))];
      if (t < 0.03) L._band[0] = -Infinity; if (t > 0.97) L._band[1] = Infinity;
      app.map.cache = null; app.map.draw();
      $('#lg-band').textContent = `showing ${fmtVal(L._band[0] === -Infinity ? a : L._band[0], L.format)} – ${fmtVal(L._band[1] === Infinity ? b : L._band[1], L.format)}`;
    });
    svg.addEventListener('mouseleave', () => { L._band = null; app.map.cache = null; app.map.draw(); $('#lg-band').textContent = 'hover the histogram to isolate a band'; });
    lg.appendChild(h);
    if (nZero || nUnder) {
      lg.appendChild(el('div', { class: 'lg-cats lg-zero' },
        nZero ? el('span', { class: 'cat', title: 'Shown in neutral grey on the map' }, el('b', { style: { background: 'rgb(150,146,138)' } }), `0${L.unit ? ' ' + L.unit : ''}: ${nZero.toLocaleString()} hexes`) : null,
        nUnder ? el('span', { class: 'cat', title: 'Coloured like the lowest bin' }, el('b', { style: { background: rgb2css(rampColor(L._ramp, 0)) } }), `under ${fmtVal(a, L.format)}: ${nUnder.toLocaleString()} hexes`) : null));
    }
    lg.appendChild(el('div', { class: 'lg-ticks' }, el('span', {}, '≤ ' + fmtVal(a, L.format)), el('span', { id: 'lg-band' }, 'hover the histogram to isolate a band'), el('span', {}, '≥ ' + fmtVal(b, L.format))));
  }
  lg.appendChild(el('div', { class: 'lg-desc' }, L.description));
  if (L.note) lg.appendChild(el('div', { class: 'lg-note' }, '⚠ ' + L.note));
  lg.appendChild(el('div', { class: 'lg-src' }, 'Source: ', src ? el('a', { href: src.url?.split(' ')[0], target: '_blank', rel: 'noopener' }, src.name) : L.source || '–'));
}

app.cycleLens = (dir) => {
  const ids = app.lensData.lenses.map((l) => l.id);
  const k = app.lens ? ids.indexOf(app.lens.id) : -1;
  app.setLens(ids[(k + dir + ids.length) % ids.length]);
};

// ============================================================================ top bar + yield reports
function buildTopbar() {
  const N = app.nation, y = N.yields_total;
  const stats = $('#stats'); stats.innerHTML = '';
  const chip = (icon, val, label, onclick) => el('button', { class: 'stat', title: label, onclick }, el('span', { class: 'ic' }, icon), el('span', { class: 'v' }, val), el('span', { class: 'lab' }, label));
  stats.appendChild(chip('👥', fmtShort(N.population), 'Population', () => yieldReport('pop')));
  for (const Y of N.yields) stats.appendChild(chip(Y.icon, (Y.id === 'gold' ? 'NPR ' + (y.gold / 1e6).toFixed(2) + 'T' : YFMT[Y.id](y[Y.id]).replace(' MW', 'MW')), Y.name, () => yieldReport(Y.id)));
  const fade = () => stats.classList.toggle('at-end', stats.scrollLeft + stats.clientWidth >= stats.scrollWidth - 4);
  stats.addEventListener('scroll', fade, { passive: true }); window.addEventListener('resize', fade); setTimeout(fade, 50);
  $('#turn').innerHTML = `Turn <b>2021</b> · ${esc(N.turn_label)}`;
  $('#btn-help').onclick = openHelp;
  $('#btn-adv').onclick = () => openCouncil();
  $('#btn-civs').onclick = () => openCivs();
  $('#btn-exp').onclick = () => app.openAdvisor('explorer');
  $('#btn-home').onclick = () => { app.map.home(true); };
}

function yieldReport(id) {
  const N = app.nation;
  closePop();
  const Y = N.yields.find((x) => x.id === id);
  const box = el('div', { id: 'yieldpop', class: 'pop' });
  const fmt = id === 'pop' ? fmtShort : YFMT[id];
  box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Yield report');
  box.appendChild(el('button', { class: 'x', onclick: closePop, title: 'Close', 'aria-label': 'Close' }, '×'));
  if (Y) {
    box.appendChild(el('h3', {}, `${Y.icon} ${Y.name} = ${Y.unit}`));
    box.appendChild(el('p', {}, Y.definition));
    box.appendChild(el('p', { class: 'muted' }, el('b', {}, 'Per hex: '), Y.hex, el('br'), el('b', {}, 'Per local level: '), Y.city));
  } else {
    box.appendChild(el('h3', {}, '👥 Population = people (Census 2021)'));
    box.appendChild(el('p', {}, `National Population and Housing Census 2021: ${N.population.toLocaleString()} residents; ${fmtShort(N.absentees_abroad)} more were living abroad.`));
  }
  const get = (c) => (id === 'pop' ? c.pop : c.yields[id]);
  const top = [...app.cities].sort((a, b) => (get(b) || 0) - (get(a) || 0)).slice(0, 10);
  box.appendChild(el('h4', {}, 'Leading local levels'));
  box.appendChild(barList(top.map((c) => ({ name: c.name, sub: c.type, v: get(c), label: fmt(get(c)), onClick: () => { closePop(); app.openCity(c.id, true); } })), { color: Y?.color || '#d9c08a' }));
  box.appendChild(el('h4', {}, 'By province (civilization)'));
  box.appendChild(barList(N.provinces.map((p, k) => ({ name: app.world.provinces[k].name, v: id === 'pop' ? p.pop : p.yields[id], label: fmt(id === 'pop' ? p.pop : p.yields[id]), color: app.world.provinces[k].color })), { rank: false }));
  const lensId = id === 'pop' ? 'density' : id === 'power' ? 'hydro' : 'yield_' + id;
  box.appendChild(el('button', { class: 'btn', onclick: () => { closePop(); app.setLens(lensId); } }, 'Show on the map as a lens'));
  document.body.appendChild(box);
  // close on a click anywhere outside the box (registered after this click finishes bubbling)
  setTimeout(() => document.addEventListener('pointerdown', popOutside, true), 0);
}
function popOutside(e) {
  const b = $('#yieldpop');
  if (!b) return document.removeEventListener('pointerdown', popOutside, true);
  if (!b.contains(e.target) && !e.target.closest('.stat')) closePop();
}
function closePop() { $('#yieldpop')?.remove(); document.removeEventListener('pointerdown', popOutside, true); }

// ============================================================================ tooltip
const tip = () => $('#tooltip');
app.onHover = (p, cx, cy, hex) => {
  const t = tip();
  if (!p) { t.style.display = 'none'; return; }
  let html = '';
  if (p.kind === 'city') html = cityTip(p.city);
  else if (p.kind === 'wonder') html = wonderTip(p.item);
  else if (p.kind === 'resource') html = resTip(p.item);
  else if (p.kind === 'marker') html = `<b>${esc(p.item.name)}</b><br>${esc(p.item.label)}`;
  else if (p.kind === 'hex') html = hexTip(p.hex);
  t.innerHTML = html; t.style.display = 'block';
  const W = window.innerWidth, H = window.innerHeight;
  const r = t.getBoundingClientRect();
  t.style.left = Math.min(W - r.width - 8, cx + 16) + 'px';
  t.style.top = Math.min(H - r.height - 8, cy + 14) + 'px';
};

function cityTip(c) {
  const y = c.yields;
  return `<div class="tt-h"><b>${esc(c.name)}</b> <span class="muted">${esc(c.type)}</span></div>
  <div>${esc(app.world.districts[c.d].name)} · ${esc(app.world.provinces[c.p].name)}</div>
  <div class="tt-badge">${esc(c.badge)}${c.capital ? ' · ' + (c.capital === 'federal' ? '★ federal capital' : '☆ provincial capital') : ''}</div>
  <div>👥 <b>${c.pop.toLocaleString()}</b> (#${c.rank} of 753)</div>
  <div class="tt-y">🌾 ${YFMT.food(y.food)} · ⚙️ ${fmtShort(y.prod)} · 💰 ≈${fmtNPRm(y.gold)} · 🔬 ${fmtShort(y.sci)} · 🎭 ${fmtShort(y.cult)} · 🙏 ${y.faith}${y.power ? ' · ⚡ ' + fmtNum(y.power, 0) + ' MW' : ''}</div>
  <div class="muted">click for City View</div>`;
}
function wonderTip(w) {
  const rule = app.wonders.rules.find((r) => r.id === w.rule);
  const mt = Object.entries(w.metrics || {}).filter(([, v]) => v != null).map(([k, v]) => `${k.replace(/_/g, ' ')}: <b>${typeof v === 'number' ? v.toLocaleString() : esc(v)}</b>`).join(' · ');
  return `<div class="tt-h">🏛️ <b>${esc(w.name)}</b></div><div class="tt-badge">Wonder · ${esc(rule?.name)} #${w.rank}${w.curated ? ' (curated)' : ''}</div><div>${mt}</div><div class="muted small">${esc(rule?.text)}</div>`;
}
function resTip(it) {
  const t = app.map.rtype[it.type];
  return `<div class="tt-h">${t.icon} <b>${esc(t.name)}</b> <span class="muted">${t.class} resource</span></div><div>${esc(it.name)}</div><div class="muted small">${esc(t.rule)}</div>`;
}
function hexTip(i) {
  const W = app.world, L = app.lens;
  const ci = W.city[i]; const c = ci >= 0 ? app.cities[ci] : null;
  const cov = W.tables.cover[W.cover[i]]?.name;
  let s = `<div class="tt-h"><b>${esc(c ? c.name : 'Tile')}</b> <span class="muted">${esc(W.districts[W.dist[i]]?.name)} · ${esc(W.provinces[W.prov[i]]?.name)}</span></div>`;
  s += `<div>${esc(cov)} · ${esc(W.physio[i] || '')} · ${W.elev[i].toLocaleString()} m (max ${W.emax[i].toLocaleString()})${W.river_name[i] ? ' · ' + esc(W.river_name[i]) : ''}</div>`;
  if (W.pa_name[i]) s += `<div>🏞️ ${esc(W.pa_name[i])}</div>`;
  s += `<div>👥 ≈${W.pop[i].toLocaleString()} residents</div>`;
  if (L) {
    const v = L.values[i];
    s += `<div class="tt-lens"><b>${esc(L.name)}:</b> ${L.format === 'category' ? esc(L.categories[v]?.name ?? 'no data') : esc(fmtVal(v, L.format))} ${L.format !== 'category' && v != null ? esc(L.unit) : ''}</div>`;
  }
  const t = W.tile;
  s += `<div class="tt-y">Tile: 🌾${t.food[i]} ⚙️${t.prod[i]} 💰${t.gold[i]} 🔬${t.sci[i]} 🎭${t.cult[i]} 🙏${t.faith[i]}</div>`;
  return s;
}

// ============================================================================ selection / panels
app.onPick = (p) => {
  if (!p) return;
  if (p.kind === 'city') app.openCity(p.city.id);
  else if (p.kind === 'wonder') openWonder(p.item);
  else if (p.kind === 'resource') openResource(p.item);
  else if (p.kind === 'marker') { const i = app.map.hexAt(p.item.x, p.item.y); openHex(i, p.item); }
  else if (p.kind === 'hex') {
    // clicking a hex: the extension hook (explorer/advisor) may claim it
    if (app.onMapClick && app.onMapClick(p.hex)) return;
    openHex(p.hex);
  }
};

const isPhone = () => innerWidth <= 820;
// on phones the advisor dock and the panel are both bottom sheets: minimise the dock so the panel is visible
function phoneMinDock() { if (isPhone()) $('#dock')?.classList.add('min'); }
app.openPanel = (node, wide) => {
  phoneMinDock();
  const panel = $('#panel');
  panel.innerHTML = ''; panel.classList.add('open'); panel.classList.toggle('wide', !!wide);
  panel.appendChild(el('button', { class: 'x panel-x', onclick: app.closePanel, title: 'Close (Esc)', 'aria-label': 'Close panel' }, '×'));
  panel.appendChild(node); panel.scrollTop = 0;
};
app.closePanel = () => {
  $('#panel').classList.remove('open', 'wide');
  $('#dock').classList.remove('min');   // phones: bring the advisor back when its result is closed
  app.selection = null; app.map.setHighlight(null); app.map.draw(); writeHash();
};

app.cityHexes = (c) => { const ci = app.cities.indexOf(c); const out = []; app.world.city.forEach((v, i) => v === ci && out.push(i)); return out; };

app.openCity = async (id, fly) => {
  const c = app.citiesById.get(id); if (!c) return;
  app.selection = { city: c, hex: c.hex };
  const hexes = app.cityHexes(c);
  app.map.setHighlight(hexes.length ? hexes : [c.hex], { color: '#ffd96b', dim: false });
  const node = el('div', { class: 'loading-small' }, 'Opening City View…');
  app.openPanel(node, true);
  const cv = await app.load('cityview');
  if (app.selection?.city !== c) return;
  app.openPanel(renderCityView(app, c, cv), true);
  if (fly !== false) app.map.flyTo(c.x, c.y, Math.max(app.map.cam.s, 9 / app.map.R * 1.6));
  writeHash();
};

function openHex(i, marker) {
  if (i < 0) return;
  const W = app.world;
  const ci = W.city[i]; const c = ci >= 0 ? app.cities[ci] : null;
  app.selection = { hex: i };
  app.map.setHighlight(null);
  const d = W.districts[W.dist[i]], p = W.provinces[W.prov[i]];
  const node = el('div', { class: 'insp' });
  node.appendChild(el('div', { class: 'insp-kicker' }, 'Tile ', String(W.q[i]), '_', String(W.r[i])));
  if (marker) node.appendChild(el('div', { class: 'callout' }, el('b', {}, marker.name), el('br'), marker.label));
  node.appendChild(el('h2', {}, c ? c.name : 'Tile'));
  node.appendChild(el('div', { class: 'chips' },
    c ? el('button', { class: 'chip link', onclick: () => app.openCity(c.id) }, '🏙️ City View: ' + c.name) : null,
    el('button', { class: 'chip link', onclick: () => app.openDistrict(d.code) }, 'District: ' + d.name),
    el('button', { class: 'chip link', style: { borderColor: p.color }, onclick: () => openCivs(p.code) }, 'Province: ' + p.name)));
  const cov = W.tables.cover[W.cover[i]]?.name;
  node.appendChild(statTiles([
    { v: W.elev[i].toLocaleString() + ' m', l: 'mean elevation', s: 'max ' + W.emax[i].toLocaleString() + ' m' },
    { v: cov, l: 'land cover', s: W.physio[i] || '' },
    { v: '≈' + W.pop[i].toLocaleString(), l: 'residents', s: W.area[i] + ' km² in Nepal' },
  ]));
  const Y = app.nation.yields;
  node.appendChild(el('h4', {}, 'Tile yields (points) and the real figures behind them'));
  node.appendChild(el('div', { class: 'yieldgrid' }, Y.filter((y) => W.tile[y.id] || y.id === 'power').map((y) => el('div', { class: 'yg', title: y.definition },
    el('span', { class: 'yg-i' }, y.icon), el('b', {}, W.tile[y.id] ? W.tile[y.id][i] : (W.yreal.power[i] ? '⚡' : '0')),
    el('span', {}, y.id === 'gold' ? fmtNPRm(W.yreal.gold[i]) : YFMT[y.id](W.yreal[y.id][i] || 0))))));
  node.appendChild(el('p', { class: 'muted small' }, app.nation.tile_rule_text));
  node.appendChild(el('h4', {}, 'Every lens at this tile'));
  const tb = el('table', { class: 'kv' });
  for (const L of app.lensData.lenses) {
    const v = L.values[i];
    tb.appendChild(el('tr', { class: 'clickable', onclick: () => app.setLens(L.id) }, el('td', {}, L.name),
      el('td', {}, L.format === 'category' ? (L.categories[v]?.name ?? '–') : (v == null ? '–' : fmtVal(v, L.format) + ' ' + (L.format === 'pct' ? '' : L.unit)))));
  }
  node.appendChild(tb);
  app.openPanel(node);
  app.map.draw();
}

app.openDistrict = async (code) => {
  const W = app.world;
  const di = W.districts.findIndex((d) => d.code === code); if (di < 0) return;
  const d = W.districts[di];
  const hexes = []; W.dist.forEach((v, i) => v === di && hexes.push(i));
  app.selection = { district: d };
  app.map.setHighlight(hexes); app.map.frameHexes(hexes, 14);
  const ex = await app.load('explorer_districts');
  const k = ex.keys.indexOf(code);
  const val = (key) => { const f = ex.fields.findIndex((x) => x.key === key); return f >= 0 ? ex.columns[f][k] : null; };
  const node = el('div', { class: 'insp' });
  node.appendChild(el('div', { class: 'insp-kicker' }, 'District (jilla) · ', W.provinces[d.p].name, ' Province'));
  node.appendChild(el('h2', {}, d.name));
  node.appendChild(statTiles([
    { v: fmtShort(val('pop')), l: 'people (2021)', s: `${fmtNum(val('growth_rate_2011_21'), 2)}% / yr growth` },
    { v: fmtNPRm(val('gdp_est_npr_m')), l: '≈ GDP 2024/25', s: 'NPR ' + fmtShort(val('gdp_est_per_capita_npr')) + ' per person' },
    { v: fmtNum(val('literacy_rate'), 1) + '%', l: 'literacy' },
    { v: fmtNum(val('absentee_rate'), 1), l: 'abroad per 100', s: `${fmtNum(val('absentee_hh_share'), 0)}% of households` },
    { v: fmtNum(val('hydro_mw'), 0) + ' MW', l: 'hydropower' },
    { v: fmtShort(val('cereal_prod_t')) + ' t', l: 'cereals' },
  ]));
  const locals = app.cities.filter((c) => c.d === di);
  node.appendChild(el('h4', {}, `${locals.length} local levels`));
  node.appendChild(barList(locals.map((c) => ({ name: c.name, sub: c.class === 'rural' ? 'RM' : c.class, v: c.pop, onClick: () => app.openCity(c.id) })), { color: W.provinces[d.p].color }));
  node.appendChild(el('button', { class: 'btn', onclick: () => { app.openAdvisor('explorer', { level: 'districts', select: code }); } }, 'Open in Explorer'));
  app.openPanel(node);
};

function openWonder(w) {
  const rule = app.wonders.rules.find((r) => r.id === w.rule);
  app.selection = { hex: w.hex };
  app.map.setHighlight(w.hex >= 0 ? [w.hex] : null, { dim: false });
  const node = el('div', { class: 'insp' },
    el('div', { class: 'insp-kicker' }, 'Wonder · ', rule.name, ' · #', String(w.rank)),
    el('h2', {}, w.name),
    sceneImg(w),
    w.desc ? el('p', {}, w.desc) : null,
    statTiles(Object.entries(w.metrics).filter(([, v]) => v != null).map(([k, v]) => ({ v: typeof v === 'number' ? v.toLocaleString() : v, l: k.replace(/_/g, ' ') }))),
    el('div', { class: 'callout' }, el('b', {}, 'Selection rule: '), rule.text, w.curated ? el('div', { class: 'muted' }, 'Curated pick (flagged).') : null),
    el('h4', {}, 'Other wonders by this rule'),
    barList(app.wonders.wonders.filter((x) => x.rule === w.rule).map((x) => ({ name: x.name, v: x.rank, label: '#' + x.rank, onClick: () => { openWonder(x); app.map.flyTo(x.x, x.y, Math.max(app.map.cam.s, 3)); } })), { rank: false, max: 1e9 }));
  const c = app.citiesById.get(w.muni_code);
  if (c) node.appendChild(el('button', { class: 'btn', onclick: () => app.openCity(c.id) }, 'City View: ' + c.name));
  app.openPanel(node);
}

function openResource(it) {
  const t = app.map.rtype[it.type];
  const same = app.resources.items.filter((x) => x.type === it.type);
  app.map.setHighlight(same.map((x) => x.hex), { dim: true, color: t.color });
  const node = el('div', { class: 'insp' },
    el('div', { class: 'insp-kicker' }, t.class, ' resource'),
    el('h2', {}, t.icon + ' ' + t.name),
    el('p', {}, it.name, ' · ', app.world.districts.find((d) => d.code === it.district_code)?.name || ''),
    el('div', { class: 'callout' }, el('b', {}, 'Placement rule: '), t.rule),
    el('h4', {}, `All ${same.length} ${t.name} tiles`),
    barList(same.sort((a, b) => b.value - a.value).slice(0, 25).map((x) => ({ name: app.world.districts.find((d) => d.code === x.district_code)?.name || '', v: x.value, label: fmtShort(x.value) + ' ' + x.unit,
      onClick: () => app.map.flyTo(x.x, x.y, Math.max(app.map.cam.s, 3)) })), { color: t.color }));
  app.openPanel(node);
}

// ============================================================================ civilizations (provinces)
function openCivs(focus) {
  const W = app.world, N = app.nation;
  const node = el('div', { class: 'insp' });
  node.appendChild(el('div', { class: 'insp-kicker' }, 'The seven civilizations'));
  node.appendChild(el('h2', {}, 'Provinces of Nepal'));
  node.appendChild(el('p', { class: 'muted' }, 'Each province plays as a civilization: its colour marks its borders and banners; its "ability" is the industry where its share of output most exceeds Nepal\'s (NSO provincial accounts 2024/25).'));
  W.provinces.forEach((p, k) => {
    const s = N.provinces[k];
    const card = el('div', { class: 'civcard' + (focus === p.code ? ' focus' : ''), style: { borderLeftColor: p.color } },
      el('div', { class: 'civ-h' }, el('b', { style: { color: p.color } }, p.name), el('span', { class: 'ne' }, p.name_ne || ''),
        el('span', { class: 'muted' }, ` · capital ${p.capital}${p.capital_note ? '*' : ''}`)),
      el('div', { class: 'civ-y' }, `👥 ${fmtShort(s.pop)} · 💰 ${fmtNPRm(s.yields.gold)} · NPR ${fmtShort(s.gdp_pc)}/person · 🌾 ${fmtShort(s.yields.food)} t · ⚡ ${fmtNum(s.yields.power, 0)} MW · 🏛️ ${s.wonders} wonders`),
      el('div', { class: 'civ-a' }, el('b', {}, 'Ability — ' + p.ability.name + ': '), p.ability.text),
      el('div', { class: 'muted small' }, `Poverty (MPI 2025 headcount): ${fmtNum(s.mpi_headcount, 1)}% · ${s.cities} urban local levels, ${s.locals} in all · ${fmtShort(s.absentees)} citizens abroad`),
      p.capital_note ? el('div', { class: 'muted small' }, '* ' + p.capital_note) : null);
    card.addEventListener('click', () => {
      const hexes = []; W.prov.forEach((v, i) => v === k && hexes.push(i));
      app.map.setHighlight(hexes, { color: p.color }); app.map.frameHexes(hexes, 6);
    });
    node.appendChild(card);
  });
  app.openPanel(node);
  if (focus) { const k = W.provinces.findIndex((p) => p.code === focus); const hexes = []; W.prov.forEach((v, i) => v === k && hexes.push(i)); app.map.setHighlight(hexes, { color: W.provinces[k].color }); }
}

// ============================================================================ advisors dock
app.openAdvisor = async (id, opts) => {
  const dock = $('#dock');
  shiftForDock(dock);
  dock.classList.add('open'); dock.classList.remove('min'); dock.innerHTML = '';
  dock.appendChild(el('div', { class: 'dock-head' },
    el('button', { class: 'chip', onclick: () => openCouncil() }, '← Council'),
    el('button', { class: 'x dock-min', onclick: toggleDockMin, title: 'Minimise / restore', 'aria-label': 'Minimise or restore advisor' }, '▾'),
    el('button', { class: 'x', onclick: app.closeDock, title: 'Close', 'aria-label': 'Close advisor' }, '×')));
  const body = el('div', { class: 'dock-body' }, el('div', { class: 'loading-small' }, 'Summoning the advisor…'));
  dock.appendChild(body);
  app.currentAdvisor = id;
  const node = id === 'explorer' ? await renderExplorer(app, opts) : await renderAdvisor(app, id);
  body.innerHTML = ''; body.appendChild(node);
  writeHash();
};
app.closeDock = () => { shiftForDock($('#dock'), true); $('#dock').classList.remove('open'); app.currentAdvisor = null; app.onMapClick = null; app.map.setMarks(null); app.map.setHighlight(null); writeHash(); };

// keep the map centred in the free area when the left dock opens / closes (wide screens)
function shiftForDock(dock, closing) {
  if (window.innerWidth <= 820 || dock.classList.contains('open') === !closing) return;
  const w = closing ? dock.offsetWidth : Math.min(440, window.innerWidth * 0.4);
  app.map.cam.cx += (closing ? 1 : -1) * w / 2 / app.map.cam.s; app.map.cache = null; app.map.draw();
}

function toggleDockMin() {
  const d = $('#dock'); d.classList.toggle('min');
  if (!d.classList.contains('min') && isPhone()) $('#panel').classList.remove('open', 'wide');
}
function openCouncil() {
  const dock = $('#dock');
  shiftForDock(dock);
  dock.classList.add('open'); dock.classList.remove('min'); dock.innerHTML = '';
  dock.appendChild(el('div', { class: 'dock-head' }, el('b', { class: 'dock-title' }, 'The Council'),
    el('button', { class: 'x dock-min', onclick: toggleDockMin, title: 'Minimise / restore', 'aria-label': 'Minimise or restore council' }, '▾'),
    el('button', { class: 'x', onclick: app.closeDock, title: 'Close', 'aria-label': 'Close council' }, '×')));
  const body = el('div', { class: 'dock-body' });
  body.appendChild(el('p', { class: 'muted' }, 'Nine advisors brief you from the data; the Cartographer lets you ask your own questions. Every chart links to the map.'));
  const groups = {};
  for (const a of ADVISORS) (groups[a.group] ||= []).push(a);
  for (const [g, list] of Object.entries(groups)) {
    body.appendChild(el('h4', {}, g));
    body.appendChild(el('div', { class: 'council' }, list.map((a) => el('button', { class: 'adv', onclick: () => app.openAdvisor(a.id), style: { '--c': a.color } },
      portraitEmb(a.id, a.emblem, false), el('span', { class: 'adv-t' }, el('b', {}, a.name), el('small', {}, a.role), el('i', {}, a.blurb))))));
  }
  dock.appendChild(body);
}

// ============================================================================ search
function buildSearch() {
  const inp = $('#search'), res = $('#search-res');
  const items = [
    ...app.cities.map((c) => ({ t: c.name, s: `${c.type} · ${app.world.districts[c.d].name}`, w: c.pop, go: () => app.openCity(c.id) })),
    ...app.world.districts.map((d) => ({ t: d.name, s: 'District · ' + app.world.provinces[d.p].name, w: 2e6, go: () => app.openDistrict(d.code) })),
    ...app.wonders.wonders.map((w) => ({ t: w.name, s: 'Wonder', w: 3e6, go: () => { openWonder(w); app.map.flyTo(w.x, w.y, 4); } })),
    ...app.world.provinces.map((p) => ({ t: p.name, s: 'Province (civilization)', w: 5e6, go: () => openCivs(p.code) })),
    ...app.lensData.lenses.map((l) => ({ t: l.name, s: 'Lens · ' + l.group, w: 1e5, go: () => app.setLens(l.id) })),
  ];
  const run = () => {
    const q = inp.value.trim().toLowerCase(); res.innerHTML = '';
    if (!q) { res.style.display = 'none'; return; }
    const scored = [];
    for (const it of items) {
      const t = it.t.toLowerCase();
      const sc = t.startsWith(q) ? 3 : t.split(/[\s(-]+/).some((wd) => wd.startsWith(q)) ? 2 : t.includes(q) ? 1 : 0;
      if (sc) scored.push([sc, it]);
    }
    scored.sort((a, b) => b[0] - a[0] || b[1].w - a[1].w);
    for (const [, it] of scored.slice(0, 12)) res.appendChild(el('div', { class: 'sr', onclick: () => { it.go(); inp.value = ''; res.style.display = 'none'; inp.blur(); } }, el('b', {}, it.t), el('small', {}, ' ' + it.s)));
    res.style.display = scored.length ? 'block' : 'none';
  };
  inp.addEventListener('input', run);
  inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') res.firstChild?.click(); if (e.key === 'Escape') { inp.value = ''; run(); inp.blur(); } });
  inp.addEventListener('blur', () => setTimeout(() => (res.style.display = 'none'), 200));
}

// ============================================================================ keys
function bindKeys() {
  const held = new Set();
  document.addEventListener('keydown', (e) => {
    if (e.target.matches('input, select, textarea')) return;
    const k = e.key;
    if (k === '/' || (k === 'k' && (e.ctrlKey || e.metaKey))) { e.preventDefault(); $('#search').focus(); return; }
    if (k === 'Escape') {
      if ($('#help').classList.contains('open')) return closeHelp();
      if ($('#yieldpop')) return closePop();
      if ($('#lenspicker').classList.contains('open')) return toggleLensPicker(false);
      if ($('#panel').classList.contains('open')) return app.closePanel();
      if ($('#dock').classList.contains('open')) return app.closeDock();
      return;
    }
    if (k === '?') return openHelp();
    if (k === 'l' || k === 'L') return app.cycleLens(e.shiftKey ? -1 : 1);
    if (k === 'r' || k === 'R') { app.toggles.resources = !app.toggles.resources; app.map.cache = null; app.map.draw(); return; }
    if (k === 'y' || k === 'Y') { app.toggles.yields = !app.toggles.yields; app.map.cache = null; app.map.draw(); return; }
    if (k === '+' || k === '=') return app.map.zoomAt(app.map.W / 2, app.map.H / 2, 1.4);
    if (k === '-' || k === '_') return app.map.zoomAt(app.map.W / 2, app.map.H / 2, 1 / 1.4);
    if (k === 'h' || k === 'H') return app.map.home(true);
    if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'a', 'd', 'w', 's'].includes(k)) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;   // leave browser shortcuts (Ctrl+S, Ctrl+D ...) alone
      held.add(k); if (held.size === 1) panLoop(); e.preventDefault();
    }
  });
  document.addEventListener('keyup', (e) => held.delete(e.key));
  window.addEventListener('blur', () => held.clear());
  document.addEventListener('visibilitychange', () => { if (document.hidden) held.clear(); });
  let last = 0;
  function panLoop(t) {
    if (!held.size) { last = 0; app.map.rebuildSoon(); app.onCamera?.(); return; }
    const dt = last ? Math.min(50, t - last) : 16; last = t || performance.now();
    const v = 500 / app.map.cam.s * dt / 1000;
    if (held.has('ArrowLeft') || held.has('a')) app.map.cam.cx -= v;
    if (held.has('ArrowRight') || held.has('d')) app.map.cam.cx += v;
    if (held.has('ArrowUp') || held.has('w')) app.map.cam.cy += v;
    if (held.has('ArrowDown') || held.has('s')) app.map.cam.cy -= v;
    app.map.clampCam(); app.map.draw();
    requestAnimationFrame(panLoop);
  }
}

// ============================================================================ URL state
const INITIAL_HASH = location.hash; // captured before anything can rewrite it
let hashLock = true;                 // released once readHash() has applied the initial state
const writeHash = debounce(() => {
  if (hashLock || !app.map) return;
  const p = new URLSearchParams();
  if (app.lens && app.lensById.has(app.lens.id)) p.set('lens', app.lens.id);
  if (app.selection?.city) p.set('city', app.selection.city.id);
  if (app.currentAdvisor) p.set('adv', app.currentAdvisor);
  const c = app.map.cam;
  p.set('at', `${c.cx.toFixed(1)},${c.cy.toFixed(1)},${Math.log2(c.s / app.map.homeScale).toFixed(2)}`);
  history.replaceState(null, '', '#' + p.toString());
}, 350);
app.onCamera = writeHash;
function readHash() {
  const p = new URLSearchParams(INITIAL_HASH.slice(1));
  hashLock = true;
  if (p.get('at')) {
    const [x, y, z] = p.get('at').split(',').map(Number);
    if ([x, y, z].every(Number.isFinite)) { app.map.cam = { cx: x, cy: y, s: app.map.homeScale * Math.pow(2, z) }; app.map.clampCam(); app.map.cache = null; app.map.touched = true; }
  }
  if (p.get('lens') && app.lensById.has(p.get('lens'))) app.setLens(p.get('lens')); else renderLegend();
  if (p.get('city')) app.openCity(p.get('city'), false);
  if (p.get('adv')) app.openAdvisor(p.get('adv'));
  app.map.draw();
  hashLock = false;
}

// ============================================================================ help
function openHelp() {
  const h = $('#help'); h.classList.add('open');
  const body = $('#help-body'); body.innerHTML = '';
  const N = app.nation;
  const sec = (t, ...k) => el('section', {}, el('h3', {}, t), ...k);
  body.appendChild(sec('What this is',
    el('p', {}, 'Nepal Civ draws the real Nepal as a 4X strategy map. Every number is public data: the 2021 Census, NSO national accounts, MoALD crop statistics, OpenStreetMap, USGS, BIPAD and more. The game words are labels for real figures; every pick of a wonder, resource or city district follows a published rule, quoted below and in the data files.'),
    el('p', {}, 'Inspired by Andrej Karpathy\'s ', el('a', { href: 'https://karpathy.ai/usaciv/', target: '_blank', rel: 'noopener' }, 'usaciv'), ' (MIT). All art is drawn in code; nothing is affiliated with any game publisher.')));
  body.appendChild(sec('Controls', el('ul', {},
    ['Drag / arrows / WASD to pan; wheel, pinch or +/- to zoom; double-click zooms in; H = home view',
      'Click a city banner for its City View; click any tile for its inspector; click a wonder or resource icon for its rule',
      'L / Shift-L cycles lenses; hover the legend histogram to isolate a band; click a category to isolate it',
      '/ or Ctrl-K searches local levels, districts, wonders, provinces and lenses; R toggles resources; Y toggles tile yields; Esc closes',
      'Advisors (council) brief you with charts linked to the map; the Explorer puts any column on a table, a scatter plot and the map'].map((t) => el('li', {}, t)))));
  body.appendChild(sec('Reading the map honestly', el('ul', {},
    ['Missing stays missing (grey), never zero.', '≈ marks derived estimates (district/municipal GDP, hex spreads). Their method is in the field description.',
      'Hex values come from local-level or district data spread to hexes (by WorldPop population or cropland); positions of city districts are schematic.',
      'OpenStreetMap counts (places of worship, hospitals, hotels) measure what is mapped, which varies by area.'].map((t) => el('li', {}, t)))));
  body.appendChild(sec('Yields (top bar, banners)', el('table', { class: 'kv' }, N.yields.map((y) => el('tr', {}, el('td', {}, `${y.icon} ${y.name}`), el('td', {}, el('b', {}, y.unit), ' — ', y.definition, el('br'), el('small', {}, 'Local level: ' + y.city)))))));
  body.appendChild(sec('Tile yields', el('p', {}, N.tile_rule_text), el('p', { class: 'muted' }, 'Thresholds: ' + Object.entries(N.tile_rules).map(([k, v]) => `${k} ${v.join(' / ')}`).join(' · '))));
  body.appendChild(sec('City districts & badges', el('p', {}, app.cityRule),
    el('ul', {}, app.cityTypes.map((t) => el('li', {}, `${t.icon} ${t.name}: ISIC ${t.sections.join(', ') || '—'}${t.needs ? '; needs ' + t.needs : ''}${t.alt ? '; ' + t.alt : ''}. Nickname: ${t.nick}.`))),
    el('p', {}, 'Badge = the strongest district\'s nickname (speciality nickname when its own LQ ≥ 3; LQ ≥ 5 and ≥ 3% of workers overrides). No district: "Farming town" when agriculture is > 60% of workers, else "Diversified". Kathmandu is the Capital city.')));
  body.appendChild(sec('Wonders', el('ul', {}, app.wonders.rules.map((r) => el('li', {}, el('b', {}, r.name + ': '), r.text)))));
  body.appendChild(sec('Resources', el('ul', {}, app.resources.types.map((t) => el('li', {}, `${t.icon} `, el('b', {}, t.name), ` (${t.class}): ${t.rule}`)))));
  body.appendChild(sec('Citizens', el('p', {}, 'City View figure rows use Census 2021 shares with largest-remainder rounding so each row adds up. A category is a specialist (▲) at ≥ 1.5× the national share or (▼) ≤ 0.67×, ignoring categories under 1% in both. The strongest over-represented workforce group is the "Standout citizens" call-out (no invented great people). Rows describe what people do; caste/ethnicity is only a lens with its caveat.')));
  const list = el('ul', { class: 'sources' });
  for (const s of app.sources || []) {
    const url = (s.url || '').split(' ')[0];
    list.appendChild(el('li', {}, el('b', {}, s.name), ' — ', s.publisher || '', s.year ? ` (${s.year})` : '', '. ',
      url.startsWith('http') ? el('a', { href: url, target: '_blank', rel: 'noopener' }, 'link') : url, s.license ? ` · ${s.license}` : '',
      s.notes ? el('div', { class: 'muted small' }, s.notes) : null, el('code', { class: 'sid' }, s.id)));
  }
  body.appendChild(sec(`Sources (${(app.sources || []).length})`, el('p', { class: 'muted' }, 'Map data © OpenStreetMap contributors (ODbL). Full method: docs/CIV_RULES.md in the source.'), list));
  app._helpReturn = document.activeElement; $('#help-close').focus();
}
function closeHelp() { $('#help').classList.remove('open'); app._helpReturn?.focus?.(); }
// keep Tab focus inside the help dialog while it is open
$('#help').addEventListener('keydown', (e) => {
  if (e.key !== 'Tab') return;
  const f = [...$('#help').querySelectorAll('button, a[href], input, select, [tabindex]:not([tabindex="-1"])')].filter((x) => x.offsetParent);
  if (!f.length) return;
  if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
  else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
});
$('#help-close').addEventListener('click', closeHelp);
$('#help').addEventListener('click', (e) => { if (e.target.id === 'help') closeHelp(); });

boot();
