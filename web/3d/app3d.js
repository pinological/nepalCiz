// app3d.js - runs the 2D app's City View, advisors and Explorer inside the 3D page.
// Those modules (../js/cityview.js, advisors.js, explorer.js) only ever talk to an `app` object; this builds one for the 3D viewer.
// `app.map` is a thin shim over the viewer (highlight, fly-to, markers) - the same calls the 2D map answers.
// We do NOT import ../js/main.js: it boots the 2D map on load.
import { el, fmtNum, fmtShort, fmtNPRm } from '../js/util.js';
import { renderCityView } from '../js/cityview.js';
import { ADVISORS, renderAdvisor } from '../js/advisors.js';
import { renderExplorer } from '../js/explorer.js';
import { portraitEmb, installEmojiReplacer } from '../js/icons.js';
import { barList, statTiles } from '../js/charts.js';

const $ = (s) => document.querySelector(s);
const isPhone = () => innerWidth <= 820;

const YFMT = { // yield formatters (same as the 2D app)
  food: (v) => fmtShort(v) + ' t', prod: fmtShort, gold: (v) => fmtNPRm(v), sci: fmtShort, cult: fmtShort, faith: fmtShort,
  power: (v) => fmtNum(v, 0) + ' MW',
};

export function initUI(host) {
  const W = host.W;
  const app = window.__app = {
    toggles: { rivers: true, roads: true, rail: true, treks: false, power: false, resources: true, wonders: true, markers: true, yields: false, banners: true, districts: true, labels: true, parks: true },
    lens: null, selection: null, lazy: {}, recentLenses: [], YFMT,
    world: W, cities: host.cities, citiesById: new Map(host.cities.map((c) => [c.id, c])), cityRule: host.cityRule, cityTypes: host.cityTypes,
    wonders: host.wonders, resources: host.resources, nation: host.nation, lensById: host.lensById, improvements: null,
  };
  // the 2D modules call these on `app.map`; here they steer the 3D camera and draw the highlight outlines
  app.map = {
    hx: host.hx, hy: host.hy, R: W.grid.R, cache: null, draw() {},
    get cam() { return { s: host.camScale() }; },
    rtype: Object.fromEntries(host.resources.types.map((t) => [t.id, t])),
    setHighlight: (hexes, opts) => host.highlight(hexes, opts),
    setMarks: (marks) => host.marks(marks),
    flyTo: (x, y, s) => host.flyTo(x, y, 190 / Math.max(s || 3, 0.05)),   // 2D scale (px per km) -> 3D camera distance (km)
    frameHexes: (hexes, pad) => host.frame(hexes, pad),
  };
  app.load = (name) => (app.lazy[name] ||= fetch(`../data/${name}.json`).then((r) => { if (!r.ok) throw new Error(name + ' ' + r.status); return r.json(); }));
  app.setLens = (id, custom) => host.setLens(id, custom);
  app.cityHexes = (c) => { const ci = app.cities.indexOf(c); const out = []; app.world.city.forEach((v, i) => v === ci && out.push(i)); return out; };
  const needImprovements = async () => { if (!app.improvements) app.improvements = await app.load('improvements'); };

  // ---------------------------------------------------------------- panel (right) and dock (left)
  const panel = $('#panel'), dock = $('#dock');
  const phoneMinDock = () => { if (isPhone()) dock.classList.add('min'); };
  app.openPanel = (node, wide) => {
    phoneMinDock();
    panel.innerHTML = ''; panel.classList.add('open'); panel.classList.toggle('wide', !!wide);
    panel.appendChild(el('button', { class: 'x panel-x', onclick: app.closePanel, title: 'Close (Esc)', 'aria-label': 'Close panel' }, '×'));
    panel.appendChild(node); panel.scrollTop = 0;
  };
  app.closePanel = () => { panel.classList.remove('open', 'wide'); dock.classList.remove('min'); app.selection = null; host.highlight(null); };

  app.openCity = async (id, fly) => {
    const c = app.citiesById.get(id); if (!c) return;
    app.selection = { city: c, hex: c.hex };
    const hexes = app.cityHexes(c);
    host.highlight(hexes.length ? hexes : [c.hex], { color: '#ffd96b' });
    app.openPanel(el('div', { class: 'loading-small' }, 'Opening City View…'), true);
    const [cv] = await Promise.all([app.load('cityview'), needImprovements()]);
    if (app.selection?.city !== c) return;
    app.openPanel(renderCityView(app, c, cv), true);
    if (fly !== false) app.map.flyTo(c.x, c.y, Math.max(host.camScale(), 9 / app.map.R * 1.6));
  };

  app.openDistrict = async (code) => {
    const di = W.districts.findIndex((d) => d.code === code); if (di < 0) return;
    const d = W.districts[di];
    const hexes = []; W.dist.forEach((v, i) => v === di && hexes.push(i));
    app.selection = { district: d };
    host.highlight(hexes); host.frame(hexes, 14);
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
    node.appendChild(el('button', { class: 'btn', onclick: () => app.openAdvisor('explorer', { level: 'districts', select: code }) }, 'Open in Explorer'));
    app.openPanel(node);
  };

  app.openAdvisor = async (id, opts) => {
    dock.classList.add('open'); dock.classList.remove('min'); dock.innerHTML = '';
    dock.appendChild(el('div', { class: 'dock-head' },
      el('button', { class: 'chip', onclick: () => openCouncil() }, '← Council'),
      el('button', { class: 'x dock-min', onclick: toggleDockMin, title: 'Minimise / restore', 'aria-label': 'Minimise or restore advisor' }, '▾'),
      el('button', { class: 'x', onclick: app.closeDock, title: 'Close', 'aria-label': 'Close advisor' }, '×')));
    const body = el('div', { class: 'dock-body' }, el('div', { class: 'loading-small' }, 'Summoning the advisor…'));
    dock.appendChild(body);
    app.currentAdvisor = id;
    await needImprovements();
    const node = id === 'explorer' ? await renderExplorer(app, opts) : await renderAdvisor(app, id);
    // the energy advisor's "toggle transmission lines" chip switches a 2D map layer that the 3D view does not have
    node.querySelectorAll('button').forEach((b) => { if (/toggle transmission lines/i.test(b.textContent)) b.remove(); });
    body.innerHTML = ''; body.appendChild(node);
  };
  app.closeDock = () => { dock.classList.remove('open', 'min'); app.currentAdvisor = null; app.onMapClick = null; host.marks(null); host.highlight(null); };
  function toggleDockMin() {
    dock.classList.toggle('min');
    if (!dock.classList.contains('min') && isPhone()) panel.classList.remove('open', 'wide');
  }
  function openCouncil() {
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
  app.openCouncil = openCouncil;

  // ---------------------------------------------------------------- search + header buttons + keys
  const inp = $('#q'), res = $('#qres');
  const entries = [
    ...app.cities.map((c) => ({ t: c.name, s: `${c.type} · ${W.districts[c.d].name}`, w: c.pop, go: () => app.openCity(c.id) })),
    ...W.districts.map((d) => ({ t: d.name, s: 'District · ' + W.provinces[d.p].name, w: 2e6, go: () => app.openDistrict(d.code) })),
  ];
  const closeSearch = () => { res.style.display = 'none'; res.innerHTML = ''; };
  inp.oninput = () => {
    const q = inp.value.trim().toLowerCase(); if (!q) return closeSearch();
    const hits = entries.filter((e) => e.t.toLowerCase().includes(q)).sort((a, b) => (b.t.toLowerCase().startsWith(q) - a.t.toLowerCase().startsWith(q)) || b.w - a.w).slice(0, 8);
    res.innerHTML = '';
    for (const h of hits) res.appendChild(el('button', { onclick: () => { closeSearch(); inp.value = ''; h.go(); } }, el('b', {}, h.t), el('small', {}, h.s)));
    res.style.display = hits.length ? 'block' : 'none';
  };
  inp.onkeydown = (e) => { if (e.key === 'Enter') res.querySelector('button')?.click(); else if (e.key === 'Escape') { closeSearch(); inp.blur(); } };
  document.addEventListener('pointerdown', (e) => { if (!e.target.closest('.sw')) closeSearch(); });
  $('#t-adv').onclick = () => (dock.classList.contains('open') && !dock.classList.contains('min') ? app.closeDock() : openCouncil());
  addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || e.target.closest('input, select')) return;
    if (panel.classList.contains('open')) app.closePanel(); else if (dock.classList.contains('open')) app.closeDock();
  });
  installEmojiReplacer(); // the data carries emoji; show the painted icons, as the 2D app does
  return app;
}
