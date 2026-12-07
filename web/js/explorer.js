// explorer.js - the Cartographer: any column at any level -> sortable table + scatter + map lens, all linked
import { el, fmtNum, fmtShort, percentile } from './util.js';
import { portraitEmb } from './icons.js';
import { scatter } from './charts.js';

const LEVELS = { provinces: 'explorer_provinces', districts: 'explorer_districts', munis: 'explorer_munis' };
const DEFAULTS = {
  provinces: { cols: ['gdp_2024_25_npr_m', 'gdp_per_capita_npr', 'mpi_headcount_pct', 'pop', 'literacy_rate'], x: 'literacy_rate', y: 'mpi_headcount_pct' },
  districts: { cols: ['pop', 'gdp_est_per_capita_npr', 'literacy_rate', 'absentee_rate', 'hydro_mw'], x: 'absentee_rate', y: 'gdp_est_per_capita_npr' },
  munis: { cols: ['pop', 'yield_gold', 'literacy_rate', 'absentee_rate', 'internet_pct'], x: 'literacy_rate', y: 'internet_pct' },
};
const LS = 'nepalciv.explorer';

export async function renderExplorer(app, opts = {}) {
  let st;
  try { st = JSON.parse(localStorage.getItem(LS) || 'null'); } catch { st = null; }
  st = st || { level: 'districts' };
  if (opts.level) st.level = opts.level;
  const root = el('div', { class: 'explorer' });
  root.appendChild(el('div', { class: 'adv-head' }, portraitEmb('explorer', '🧭', true),
    el('div', {}, el('div', { class: 'insp-kicker' }, 'Cartographer'), el('h2', {}, 'Explorer'),
      el('div', { class: 'muted' }, 'Every numeric column from every domain. Pick a level, columns and axes; hover links table, chart and map.'))));
  const body = el('div');
  root.appendChild(body);
  const save = () => { try { localStorage.setItem(LS, JSON.stringify(st)); } catch { /* private mode */ } };

  async function draw() {
    body.innerHTML = '';
    const D = await app.load(LEVELS[st.level]);
    const F = new Map(D.fields.map((f, k) => [f.key, { ...f, k }]));
    const numF = D.fields.filter((f) => f.type === 'num');
    const def = DEFAULTS[st.level];
    const lv = (st[st.level] ||= { cols: def.cols.filter((c) => F.has(c)), x: def.x, y: def.y, sort: def.cols[0], desc: true, logx: false, logy: false, q: '' });
    lv.cols = lv.cols.filter((c) => F.has(c));
    if (!F.has(lv.x)) lv.x = numF[0].key; if (!F.has(lv.y)) lv.y = numF[1].key;
    const col = (key) => D.columns[F.get(key).k];
    const popCol = F.has('pop') ? col('pop') : null;
    const W = app.world;

    // unit -> hexes
    const hexesOf = (key) => {
      const out = [];
      if (st.level === 'provinces') { const k = W.provinces.findIndex((p) => p.code === key); W.prov.forEach((v, i) => v === k && out.push(i)); }
      else if (st.level === 'districts') { const k = W.districts.findIndex((d) => d.code === key); W.dist.forEach((v, i) => v === k && out.push(i)); }
      else { const c = app.citiesById.get(key); if (c) return app.cityHexes(c).length ? app.cityHexes(c) : [c.hex]; }
      return out;
    };
    const unitOfHex = (i) => (st.level === 'provinces' ? W.provinces[W.prov[i]]?.code : st.level === 'districts' ? W.districts[W.dist[i]]?.code : app.cities[W.city[i]]?.id);

    // controls
    const levelSel = el('select', { onchange: (e) => { st.level = e.target.value; save(); draw(); } },
      Object.keys(LEVELS).map((l) => el('option', { value: l, selected: l === st.level }, { provinces: 'Provinces (7)', districts: 'Districts (77)', munis: 'Local levels (753)' }[l])));
    const fieldSel = (cur, on, allowNone) => {
      const s = el('select', { onchange: (e) => on(e.target.value) });
      if (allowNone) s.appendChild(el('option', { value: '' }, '— add a column —'));
      const byDom = {};
      for (const f of numF) (byDom[f.domain_table] ||= []).push(f);
      for (const [dom, fs] of Object.entries(byDom)) s.appendChild(el('optgroup', { label: dom }, fs.map((f) => el('option', { value: f.key, selected: f.key === cur, title: f.description }, f.label + (f.unit ? ` (${f.unit})` : '')))));
      return s;
    };
    body.appendChild(el('div', { class: 'ex-ctrl' },
      el('label', {}, 'Level ', levelSel),
      el('label', {}, 'Find ', el('input', { type: 'search', value: lv.q, placeholder: 'name…', oninput: (e) => { lv.q = e.target.value; save(); renderTable(); } })),
      el('label', {}, 'Add column ', fieldSel('', (v) => { if (v && !lv.cols.includes(v)) { lv.cols.push(v); lv.sort = v; save(); draw(); } }, true))));

    // ---------------------------------------------------------------- table
    const tableWrap = el('div', { class: 'ex-table' });
    body.appendChild(tableWrap);
    let rowEls = new Map();
    function renderTable() {
      tableWrap.innerHTML = '';
      const idx = D.keys.map((_, i) => i).filter((i) => !lv.q || D.names[i].toLowerCase().includes(lv.q.toLowerCase()));
      const sc = F.has(lv.sort) ? col(lv.sort) : null;
      if (sc) idx.sort((a, b) => { const va = sc[a], vb = sc[b]; if (va == null) return 1; if (vb == null) return -1; return lv.desc ? vb - va : va - vb; });
      const t = el('table', { class: 'grid' });
      const head = el('tr', {}, el('th', {}, '#'), el('th', {}, 'Name'));
      for (const c of lv.cols) {
        const f = F.get(c);
        head.appendChild(el('th', { class: 'clickable' + (lv.sort === c ? ' sorted' : ''), title: `${f.description}\nSource: ${f.source || ''}`,
          onclick: () => { lv.desc = lv.sort === c ? !lv.desc : true; lv.sort = c; save(); renderTable(); } },
          f.label, f.unit ? el('small', {}, ' ' + f.unit) : null, lv.sort === c ? (lv.desc ? ' ▼' : ' ▲') : '',
          el('button', { class: 'mini', title: 'Show on the map', onclick: (e) => { e.stopPropagation(); showLens(c); } }, '🗺'),
          el('button', { class: 'mini', title: 'Remove column', onclick: (e) => { e.stopPropagation(); lv.cols = lv.cols.filter((x) => x !== c); save(); renderTable(); } }, '×')));
      }
      t.appendChild(head);
      rowEls = new Map();
      idx.slice(0, 800).forEach((i, r) => {
        const key = D.keys[i];
        const tr = el('tr', { class: 'clickable', onclick: () => pick(key), onmouseenter: () => hover(key, true), onmouseleave: () => hover(key, false) },
          el('td', { class: 'muted' }, String(r + 1)), el('td', {}, D.names[i]),
          lv.cols.map((c) => { const v = col(c)[i]; return el('td', { class: 'num' }, v == null ? '–' : typeof v === 'number' ? fmtNum(v) : String(v)); }));
        rowEls.set(key, tr); t.appendChild(tr);
      });
      tableWrap.appendChild(t);
      tableWrap.appendChild(el('div', { class: 'muted small' }, `${idx.length} rows · click a header to sort, 🗺 to paint it on the map`));
    }

    // ---------------------------------------------------------------- scatter
    const chartBox = el('div');
    body.appendChild(el('h3', {}, 'Scatter'));
    body.appendChild(el('div', { class: 'ex-ctrl' },
      el('label', {}, 'X ', fieldSel(lv.x, (v) => { lv.x = v; save(); renderChart(); })),
      el('label', {}, el('input', { type: 'checkbox', checked: lv.logx, onchange: (e) => { lv.logx = e.target.checked; save(); renderChart(); } }), ' log'),
      el('label', {}, 'Y ', fieldSel(lv.y, (v) => { lv.y = v; save(); renderChart(); })),
      el('label', {}, el('input', { type: 'checkbox', checked: lv.logy, onchange: (e) => { lv.logy = e.target.checked; save(); renderChart(); } }), ' log')));
    body.appendChild(chartBox);
    let sc = null;
    function renderChart() {
      chartBox.innerHTML = '';
      const xs = col(lv.x), ys = col(lv.y);
      const pmax = popCol ? Math.max(...popCol.filter((v) => v != null)) : 1;
      const pts = D.keys.map((key, i) => {
        let color = '#d4c08a';
        if (st.level === 'districts') color = W.provinces[W.districts.find((d) => d.code === key)?.p]?.color;
        else if (st.level === 'munis') color = W.provinces[app.citiesById.get(key)?.p]?.color;
        else color = W.provinces.find((p) => p.code === key)?.color;
        return { key, x: xs[i], y: ys[i], label: `${D.names[i]}\n${F.get(lv.x).label}: ${fmtNum(xs[i])}\n${F.get(lv.y).label}: ${fmtNum(ys[i])}`,
          r: popCol && popCol[i] ? 2 + Math.sqrt(popCol[i] / pmax) * (st.level === 'munis' ? 12 : 14) : 4, color: color || '#d4c08a' };
      });
      sc = scatter(pts, { xlabel: F.get(lv.x).label, ylabel: F.get(lv.y).label, logx: lv.logx, logy: lv.logy, w: 420, h: 300,
        onHover: (k) => (k ? hover(k, true) : hover(null, false)), onClick: (k) => pick(k) });
      chartBox.appendChild(sc.node);
      chartBox.appendChild(el('div', { class: 'muted small' }, `Dot size ∝ √population, colour = province. ${F.get(lv.x).description} | ${F.get(lv.y).description}`));
      chartBox.appendChild(el('div', { class: 'chips' }, el('button', { class: 'chip link', onclick: () => showLens(lv.x) }, '🗺️ Map X'), el('button', { class: 'chip link', onclick: () => showLens(lv.y) }, '🗺️ Map Y')));
    }

    function hover(key, on) {
      if (!on || !key) { app.map.setHighlight(app._exSel ? hexesOf(app._exSel) : null, { dim: false }); sc?.setHighlight(null); rowEls.forEach((r) => r.classList.remove('hl')); return; }
      app.map.setHighlight(hexesOf(key), { dim: false });
      sc?.setHighlight(key);
      rowEls.forEach((r, k) => r.classList.toggle('hl', k === key));
    }
    function pick(key) {
      app._exSel = key;
      if (st.level === 'munis') { app.openCity(key); return; }
      if (st.level === 'districts') { app.openDistrict(key); return; }
      const hs = hexesOf(key); app.map.setHighlight(hs); app.map.frameHexes(hs, 6);
    }
    function showLens(key) {
      const f = F.get(key); const c = col(key);
      const kIndex = new Map(D.keys.map((k, i) => [k, i]));
      const vals = new Array(W.n);
      for (let i = 0; i < W.n; i++) { const u = unitOfHex(i); const j = kIndex.get(u); vals[i] = j == null ? null : c[j]; }
      const nz = vals.filter((v) => v != null);
      const pos = nz.filter((v) => v > 0);
      const log = pos.length === nz.length && pos.length > 0 && percentile(pos, 0.98) / Math.max(percentile(pos, 0.02), 1e-9) > 30;
      app.setLens(null, { id: 'ex_' + key, group: 'Explorer', name: f.label + ` (${st.level})`, unit: f.unit, format: 'num', scale: log ? 'log' : 'lin',
        domain: [percentile(log ? pos : nz, 0.02), percentile(log ? pos : nz, 0.98)], ramp: ['#1b1035', '#4b2377', '#9a3b8a', '#e0645e', '#f9b24a', '#fff3a8'],
        description: `${f.description} Painted per hex from the hex's ${st.level === 'munis' ? 'main local level (max overlap)' : st.level.slice(0, -1)}.`, note: 'Explorer lens: unit values, not hex measurements.', source: f.source, values: vals });
    }
    app.onMapClick = (hex) => {
      const key = unitOfHex(hex); if (!key) return false;
      const tr = rowEls.get(key);
      if (tr) { tr.scrollIntoView({ block: 'center', behavior: 'smooth' }); hover(key, true); }
      return false; // let the inspector open too
    };
    renderTable(); renderChart();
    if (opts.select) { hover(opts.select, true); rowEls.get(opts.select)?.scrollIntoView({ block: 'center' }); }
  }
  await draw();
  return root;
}
