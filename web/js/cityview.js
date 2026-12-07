// cityview.js - the City View for one local level (all 753): header, citizens, city districts, economy,
// buildings & works, faith & culture, hazards, compare
import { el, esc, fmtNum, fmtShort, fmtNPRm } from './util.js';
import { barList, shareBar, statTiles, meter, donut } from './charts.js';

const FIG_COLORS = {
  executive: '#2c3e50', scholar: '#2e86c1', engineer: '#17a589', clerk: '#7d8a99', merchant: '#d68910', farmer: '#6b8e23',
  artisan: '#a04000', driver: '#5d6d7e', labourer: '#8e6e53', soldier: '#4a5d23',
  child: '#f5b041', adult: '#5dade2', elder: '#a569bd', reader: '#2e86c1', unlettered: '#b3a68f',
  home: '#c0392b', away: '#2471a3', faith_hindu: '#e8742c', faith_buddhist: '#d9b52c', faith_muslim: '#2e8b57',
  faith_kirat: '#7a5ab5', faith_christian: '#3b6fb6', faith_other: '#a0a0a0', tongue: '#16a085', tongue2: '#c0392b', tongue3: '#95a5a6',
};
const AWAY_COLORS = ['#c0392b', '#e67e22', '#2471a3', '#16a085', '#8e44ad', '#2c3e50', '#d4ac0d', '#1abc9c'];

function figure(color, dim) {
  return `<svg viewBox="0 0 24 24" class="fig${dim ? ' dim' : ''}"><circle cx="12" cy="6.2" r="4" fill="#c8956d"/><path d="M4.5 23 C4.5 14 7.5 11.5 12 11.5 S19.5 14 19.5 23 Z" fill="${color}"/></svg>`;
}

const pctS = (s) => (s == null ? '–' : (s * 100 >= 10 ? (s * 100).toFixed(0) : (s * 100).toFixed(1)) + '%');
const oneIn = (s) => (s > 0 ? Math.max(1, Math.round(1 / s)) : null);

export function renderCityView(app, c, cv) {
  const d = cv.cities[c.id];
  const S = cv.schema;
  const W = app.world, N = app.nation;
  const prov = W.provinces[c.p];
  const root = el('div', { class: 'cityview' });
  const st = d.stats || {};

  // ------------------------------------------------------------------ header
  const crest = el('div', { class: 'crest', style: { background: prov.color } }, el('b', {}, fmtShort(c.pop)), el('small', {}, 'people'));
  root.appendChild(el('div', { class: 'cv-head' }, crest,
    el('div', { class: 'cv-title' },
      el('div', { class: 'insp-kicker' }, 'City View · ', c.type),
      el('h2', {}, c.capital === 'federal' ? '★ ' : c.capital ? '☆ ' : '', c.name),
      el('div', { class: 'muted' }, W.districts[c.d].name, ' District · ', prov.name, ' Province'),
      el('div', { class: 'badge' }, c.badge))));
  const y = c.yields;
  root.appendChild(el('div', { class: 'cv-yields' }, N.yields.map((Y) => el('div', { class: 'cy', title: Y.definition + ' Local level: ' + Y.city },
    el('span', { class: 'cy-i' }, Y.icon), el('b', {}, Y.id === 'gold' ? '≈' + fmtNPRm(y.gold).replace('NPR ', '') : Y.id === 'food' ? '≈' + fmtShort(y.food) : app.YFMT[Y.id](y[Y.id] || 0)),
    el('small', {}, Y.name, c.yrank[Y.id] ? ` #${c.yrank[Y.id]}` : '')))));
  root.appendChild(el('div', { class: 'chips' },
    el('span', { class: 'chip' }, `#${c.rank} of 753 by population`), c.urank ? el('span', { class: 'chip' }, `#${c.urank} of 293 urban`) : null,
    el('span', { class: 'chip' }, `${fmtNum(c.area, 0)} km²`), st.pop_density ? el('span', { class: 'chip' }, `${fmtNum(st.pop_density, 0)} people/km²`) : null,
    st.urban_ward_pct != null ? el('span', { class: 'chip' }, `${fmtNum(st.urban_ward_pct, 0)}% of wards urban`) : null,
    st.growth_district != null ? el('span', { class: 'chip', title: 'District growth rate (local-level growth not published on comparable boundaries)' }, `district growth ${fmtNum(st.growth_district, 2)}%/yr`) : null));

  // tabs
  const tabs = [['citizens', 'Citizens'], ['districts', 'City districts'], ['economy', 'Economy'], ['works', 'Buildings & works'], ['faith', 'Faith & culture'], ['hazards', 'Hazards'], ['compare', 'Compare']];
  const tabbar = el('div', { class: 'tabs', role: 'tablist', 'aria-label': 'City View sections' });
  const pane = el('div', { class: 'tabpane' });
  const show = (id) => {
    tabbar.querySelectorAll('button').forEach((b) => { b.classList.toggle('on', b.dataset.t === id); b.setAttribute('aria-selected', String(b.dataset.t === id)); });
    pane.innerHTML = ''; pane.appendChild(SECTIONS[id]());
    app._cvTab = id;
  };
  for (const [id, lab] of tabs) tabbar.appendChild(el('button', { 'data-t': id, role: 'tab', 'aria-selected': 'false', onclick: () => show(id) }, lab));
  pane.setAttribute('role', 'tabpanel');
  root.appendChild(tabbar); root.appendChild(pane);

  const natLit = N.literacy;
  const SECTIONS = {
    citizens() {
      const n = el('div');
      n.appendChild(el('div', { class: 'meters' },
        meter('Literacy (5+)', st.literacy_rate, natLit),
        meter('Households with someone abroad', st.absentee_hh_share, null, 100, (x) => fmtNum(x, 0) + '%', false),
        meter('Internet at home', st.internet_pct, null),
        meter('Amenities index', st.amenities, null, 100, (x) => fmtNum(x, 0)),
        meter('Concrete (RCC) roofs', st.rcc_roof_pct, null)));
      if (d.standout) {
        n.appendChild(el('div', { class: 'standout' }, el('div', { class: 'so-fig', html: figure(FIG_COLORS[d.standout.fig] || '#999').repeat(3) }),
          el('div', {}, el('b', {}, 'Standout citizens: ' + d.standout.label), el('div', {}, d.standout.text))));
      }
      for (const row of d.citizens) {
        const sch = S.rows[row.id];
        const labels = row.labels || sch.cats.map((x) => x.label);
        // rows with their own labels (mother tongue) may have more or fewer categories than the schema
        const cats = row.labels ? row.labels.map((lab, k) => ({ label: lab, fig: (row.figs || [])[k] || ['tongue', 'tongue2', 'tongue3'][k], nat: null })) : sch.cats;
        const figs = [];
        cats.forEach((cat, k) => {
          const col = row.id === 'away' ? AWAY_COLORS[k % AWAY_COLORS.length] : FIG_COLORS[cat.fig] || '#888';
          for (let j = 0; j < row.n[k]; j++) figs.push(`<span title="${esc(labels[k])} ${pctS(row.s[k])}">${figure(col)}</span>`);
        });
        const legend = el('div', { class: 'fig-legend' });
        cats.forEach((cat, k) => {
          if (row.s[k] <= 0 && !cat.nat) return;
          const col = row.id === 'away' ? AWAY_COLORS[k % AWAY_COLORS.length] : FIG_COLORS[cat.fig] || '#888';
          const sp = row.sp[k];
          legend.appendChild(el('span', { class: 'fl', title: cat.nat != null ? `Nepal: ${pctS(cat.nat)}` : '' }, el('b', { style: { background: col } }), `${labels[k]} ${pctS(row.s[k])}`,
            sp === '+' ? el('em', { class: 'up' }, ' ▲') : sp === '-' ? el('em', { class: 'down' }, ' ▼') : null,
            cat.nat != null ? el('small', { class: 'muted' }, ` (Nepal ${pctS(cat.nat)})`) : null));
        });
        let hint = '';
        if (row.id === 'away') { const s = 1 - row.s[0]; hint = s > 0 ? `About 1 in ${oneIn(s)} of this place's people lives abroad (Nepal: 1 in ${oneIn(1 - sch.cats[0].nat)}).` : ''; }
        if (row.id === 'work') { const k = row.s.indexOf(Math.max(...row.s)); hint = `1 in ${oneIn(row.s[k])} workers here: ${labels[k].toLowerCase()} (Nepal: 1 in ${oneIn(sch.cats[k].nat)}).`; }
        n.appendChild(el('div', { class: 'figrow' },
          el('div', { class: 'fr-h' }, el('b', {}, sch.label), el('span', { class: 'muted' }, row.each ? ` · each figure ≈ ${fmtShort(row.each)} ${sch.unit}` : '')),
          el('div', { class: 'figs', html: figs.join('') }), legend, hint ? el('div', { class: 'muted small' }, hint) : null));
      }
      n.appendChild(el('p', { class: 'muted small' }, 'Census 2021 (NSO). Workforce = occupation of the usually economically active (ISCO-08 major groups). Figures use one neutral skin tone; rows describe what people do, not caste or ethnicity.'));
      return n;
    },
    districts() {
      const n = el('div');
      if (!c.districts.length) n.appendChild(el('p', {}, `No city district passes the rule here. ${c.badge === 'Farming town' ? 'Agriculture employs most workers (> 60%).' : ''}`));
      for (const dd of c.districts) {
        n.appendChild(el('div', { class: 'dcard' },
          el('div', { class: 'dc-i' }, dd.icon),
          el('div', {}, el('b', {}, dd.name), el('span', { class: 'muted' }, ` · ${dd.kind}`),
            el('div', {}, dd.lq != null ? `LQ ${fmtNum(dd.lq, 2)} · ` : '', dd.workers ? `${dd.workers.toLocaleString()} ${dd.id === 'holy_site' ? 'places of worship' : dd.id === 'encampment' ? 'armed-forces residents' : 'workers'}` : '',
              dd.share != null ? ` · ${fmtNum(dd.share, 1)}% of local workers` : ''),
            dd.sub ? el('div', { class: 'muted' }, 'Speciality: ', dd.sub.name, dd.sub.lq ? ` (LQ ${fmtNum(dd.sub.lq, 2)})` : '') : null,
            dd.evidence?.length ? el('div', { class: 'ev' }, '📜 ', dd.evidence.join(' · ')) : null)));
      }
      n.appendChild(el('div', { class: 'callout small' }, el('b', {}, 'Rule: '), app.cityRule));
      return n;
    },
    economy() {
      const n = el('div');
      n.appendChild(statTiles([
        { v: (c.workers || 0).toLocaleString(), l: 'employed (Census 2021)' },
        { v: d.unemployment != null ? fmtNum(d.unemployment, 1) + '%' : '–', l: 'unemployment rate' },
        { v: d.employee_share != null ? fmtNum(d.employee_share, 0) + '%' : '–', l: 'work for an employer' },
        { v: '≈' + fmtNPRm(c.yields.gold), l: 'GVA est. excl. real estate', s: 'derived' },
      ]));
      n.appendChild(el('h4', {}, 'Workers by industry (bar) and location quotient vs Nepal'));
      const items = S.sections.map((s, k) => ({ name: S.sector_names[s], v: d.jobs[k], label: `${fmtShort(d.jobs[k])} · LQ ${d.lq[k] != null ? fmtNum(d.lq[k], 2) : '–'}`,
        color: d.lq[k] >= 1.25 ? '#e0b04a' : d.lq[k] < 0.8 ? '#6d7f94' : '#a99a7a' })).sort((a, b) => b.v - a.v);
      n.appendChild(barList(items, { rank: false }));
      n.appendChild(el('p', { class: 'muted small' }, 'Gold bars: LQ ≥ 1.25 (over-represented). Census 2021 workers by ISIC section, place of residence. GVA estimate: NSO provincial GDP 2024/25 split by workers in each section (economy pipeline). Remittances (≈ a quarter of national GDP inflows) are not in GDP and are not split below national level.'));
      return n;
    },
    works() {
      const n = el('div');
      n.appendChild(el('h4', {}, 'Buildings (mapped in OpenStreetMap)'));
      n.appendChild(el('div', { class: 'buildings' }, S.buildings.map((b, k) => el('div', { class: 'bld' + (d.buildings[k] ? '' : ' none') }, el('span', {}, b.icon), el('b', {}, d.buildings[k]), el('small', {}, b.name)))));
      n.appendChild(el('p', { class: 'muted small' }, 'OSM counts measure what volunteers have mapped; coverage varies by area.'));
      n.appendChild(el('h4', {}, 'Works, wonders and landmarks in this local level'));
      if (!d.works.length) n.appendChild(el('p', { class: 'muted' }, 'None of the mapped works (hydropower, airports, universities, parks, heritage, peaks, glacial lakes) lie here.'));
      else n.appendChild(el('table', { class: 'kv' }, d.works.map((w) => el('tr', {}, el('td', {}, w.type), el('td', {}, el('b', {}, w.name), ' ', w.value)))));
      const wonders = app.wonders.wonders.filter((w) => w.muni_code === c.id);
      if (wonders.length) {
        n.appendChild(el('h4', {}, 'Wonders'));
        n.appendChild(barList(wonders.map((w) => ({ name: w.name, sub: app.wonders.rules.find((r) => r.id === w.rule).name, v: 1, label: '#' + w.rank })), { rank: false }));
      }
      const res = app.resources.items.filter((r) => (d.footprint || []).includes(r.hex));
      if (res.length) {
        n.appendChild(el('h4', {}, 'Resources on its tiles'));
        n.appendChild(el('div', { class: 'chips' }, res.map((r) => { const t = app.map.rtype[r.type]; return el('span', { class: 'chip', title: t.rule }, `${t.icon} ${t.name}: ${r.name}`); })));
      }
      return n;
    },
    faith() {
      const n = el('div');
      const rel = [['Hindu', st.rel_hindu_pct, '#e8742c'], ['Buddhist', st.rel_buddhist_pct, '#d9b52c'], ['Muslim', st.rel_muslim_pct, '#2e8b57'], ['Kirat', st.rel_kirat_pct, '#7a5ab5'], ['Christian', st.rel_christian_pct, '#3b6fb6']];
      const other = Math.max(0, 100 - rel.reduce((a, r) => a + (r[1] || 0), 0));
      n.appendChild(el('h4', {}, 'Religion of residents (Census 2021)'));
      n.appendChild(shareBar([...rel.map(([l, v, col]) => ({ label: l, v, color: col })), { label: 'Other', v: other, color: '#a0a0a0' }]));
      const w = d.worship;
      const wt = Object.values(w).reduce((a, b) => a + b, 0);
      n.appendChild(el('h4', {}, `Places of worship mapped in OSM: ${wt}`));
      if (wt) n.appendChild(el('div', { class: 'row' }, donut([['hindu', '#e8742c'], ['buddhist', '#d9b52c'], ['muslim', '#2e8b57'], ['christian', '#3b6fb6'], ['kirat', '#7a5ab5'], ['other', '#a0a0a0']].map(([k, col]) => ({ label: k, v: w[k], color: col })), 110, String(wt)),
        el('div', { class: 'small' }, Object.entries(w).filter(([, v]) => v).map(([k, v]) => el('div', {}, `${k}: ${v}`)), el('div', { class: 'muted' }, c.pop ? `${(wt / c.pop * 1e4).toFixed(1)} per 10,000 people` : ''))));
      n.appendChild(el('h4', {}, 'Peoples and tongues'));
      n.appendChild(el('table', { class: 'kv' },
        el('tr', {}, el('td', {}, 'Main mother tongue'), el('td', {}, `${st.main_language ?? '–'} (${fmtNum(st.main_language_pct, 1)}%) · then ${st.second_language ?? '–'}`)),
        el('tr', {}, el('td', {}, 'Largest caste/ethnic group'), el('td', {}, `${st.largest_caste ?? '–'} (${fmtNum(st.largest_caste_pct, 1)}%) · then ${st.second_caste ?? '–'} (${fmtNum(st.second_caste_pct, 1)}%)`)),
        el('tr', {}, el('td', {}, 'Ethnic diversity'), el('td', {}, `${fmtNum(st.ethnic_diversity, 2)} (0 = one group, 1 = many)`)),
        el('tr', {}, el('td', {}, 'Language diversity'), el('td', {}, fmtNum(st.language_diversity, 2)))));
      n.appendChild(el('p', { class: 'muted small' }, 'Census categories as published. The largest group is often a minority of the place.'));
      return n;
    },
    hazards() {
      const h = d.hazards || {};
      const n = el('div');
      n.appendChild(statTiles([
        { v: h.mmi_gorkha2015_max != null ? 'MMI ' + fmtNum(h.mmi_gorkha2015_max, 1) : '–', l: '2015 Gorkha quake shaking (max on its tiles)' },
        { v: h.incidents ?? 0, l: 'disaster incidents 2011-25 (BIPAD)' },
        { v: h.deaths ?? 0, l: 'deaths + missing' },
        { v: h.houses_destroyed ?? 0, l: 'houses destroyed' },
        { v: h.landslide_susc != null ? fmtNum(h.landslide_susc, 1) + ' / 5' : '–', l: 'landslide susceptibility (NASA)' },
        { v: h.district_eq2015_deaths ?? '–', l: 'district deaths in 2015 (MoHA)' },
      ]));
      const parts = [['flood', '#2e86c1'], ['landslide', '#a04000'], ['lightning', '#f1c40f'], ['fire', '#e74c3c']].map(([k, col]) => ({ name: k, v: h['incidents_' + k] || 0, label: `${h['incidents_' + k] || 0} incidents · ${h['deaths_' + k] || 0} deaths`, color: col }));
      n.appendChild(el('h4', {}, 'Incidents by hazard'));
      n.appendChild(barList(parts, { rank: false }));
      n.appendChild(el('p', { class: 'muted small' }, 'BIPAD records are reported incidents (structure fires included), not a measure of damage. District disaster index: ' + (h.district_disaster_index ?? '–') + ' (Sindhupalchok = 100).'));
      return n;
    },
    compare() {
      const n = el('div');
      const peers = [c, ...d.peers.map((id) => app.citiesById.get(id)).filter(Boolean)];
      n.appendChild(el('p', { class: 'muted' }, `The 5 ${c.urban ? 'urban' : 'rural'} local levels closest in population.`));
      const rows = [['Population', (x) => x.pop.toLocaleString()], ['Badge', (x) => x.badge], ['Food (t)', (x) => fmtShort(x.yields.food)], ['Production', (x) => fmtShort(x.yields.prod)],
        ['Gold ≈', (x) => fmtNPRm(x.yields.gold)], ['Science', (x) => fmtShort(x.yields.sci)], ['Culture', (x) => fmtShort(x.yields.cult)], ['Faith', (x) => x.yields.faith], ['Districts', (x) => x.districts.map((q) => q.icon).join(' ') || '–']];
      const t = el('table', { class: 'cmp' });
      t.appendChild(el('tr', {}, el('th', {}, ''), peers.map((p) => el('th', {}, el('a', { href: '#', onclick: (e) => { e.preventDefault(); app.openCity(p.id); } }, p.name)))));
      for (const [lab, f] of rows) t.appendChild(el('tr', {}, el('td', {}, lab), peers.map((p) => el('td', {}, String(f(p))))));
      n.appendChild(el('div', { class: 'scrollx' }, t));
      return n;
    },
  };
  show(app._cvTab && SECTIONS[app._cvTab] ? app._cvTab : 'citizens');
  return root;
}
