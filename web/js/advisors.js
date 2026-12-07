// advisors.js - nine data-driven advisors. Every list row links to the map (hover highlights, click flies).
import { el, fmtNum, fmtShort, fmtNPRm } from './util.js';
import { portraitEmb } from './icons.js';
import { barList, shareBar, statTiles, donut } from './charts.js';

export const ADVISORS = [
  { id: 'economy', name: 'Economy', role: 'Treasurer of the Realm', emblem: '💰', color: '#f2c94c', group: 'Wealth and work', blurb: 'Who makes what: GDP by province, industry and district.' },
  { id: 'foreign', name: 'Diaspora & Remittances', role: 'Envoy Abroad', emblem: '✈️', color: '#5dade2', group: 'Wealth and work', blurb: 'The 2.2 million citizens abroad, where they went, and who is left at home.' },
  { id: 'agriculture', name: 'Agriculture', role: 'Steward of the Fields', emblem: '🌾', color: '#7fbf3f', group: 'Wealth and work', blurb: 'Rice of the Terai, maize and millet of the hills, tea and cardamom of the east.' },
  { id: 'energy', name: 'Energy & Water', role: 'Minister of Power', emblem: '⚡', color: '#4fd1ff', group: 'Wealth and work', blurb: 'The rivers\' power: hydropower built, building and still in the dark.' },
  { id: 'science', name: 'Knowledge', role: 'Royal Scholar', emblem: '🔬', color: '#4fa3e0', group: 'People and land', blurb: 'Literacy, universities, the internet and the knowledge workforce.' },
  { id: 'culture', name: 'Culture & Tourism', role: 'Keeper of Wonders', emblem: '🏛️', color: '#b07ce0', group: 'People and land', blurb: 'Peaks, parks and monuments: the wonders and the visitors they draw.' },
  { id: 'faith', name: 'Faith', role: 'Keeper of Temples', emblem: '🙏', color: '#e0a24f', group: 'People and land', blurb: 'Hindu, Buddhist, Kirat, Muslim and Christian Nepal, and its pilgrim roads.' },
  { id: 'military', name: 'Frontier & Defence', role: 'General of the Frontier', emblem: '🛡️', color: '#c0392b', group: 'Defence and hazards', blurb: 'Open borders, dry ports, roads over mountains and where soldiers come from.' },
  { id: 'hazards', name: 'Disasters & Risk', role: 'Warden of the Mountains', emblem: '⛰️', color: '#e67e22', group: 'Defence and hazards', blurb: 'Earthquakes, floods, landslides, lightning and glacial lakes.' },
  { id: 'explorer', name: 'Explorer', role: 'Cartographer', emblem: '🧭', color: '#d4c08a', group: 'Your own questions', blurb: 'Any column, any level: table, scatter plot and map lens.' },
];

export async function renderAdvisor(app, id) {
  const A = ADVISORS.find((a) => a.id === id);
  const ad = await app.load('advisors');
  const W = app.world, N = app.nation;
  const root = el('div', { class: 'advisor', style: { '--c': A.color } });
  root.appendChild(el('div', { class: 'adv-head' }, portraitEmb(A.id, A.emblem, true),
    el('div', {}, el('div', { class: 'insp-kicker' }, A.role), el('h2', {}, A.name), el('div', { class: 'muted' }, A.blurb))));

  const distIdx = new Map(W.districts.map((d, k) => [d.code, k]));
  const distHexes = (code) => { const k = distIdx.get(code); const out = []; W.dist.forEach((v, i) => v === k && out.push(i)); return out; };
  const hov = (code) => (on) => app.map.setHighlight(on ? distHexes(code) : null, { dim: false });
  const dl = (list, fmt, color, unit = '') => barList(list.map((d) => ({ name: d.name, v: d.v, label: fmt ? fmt(d.v) : fmtShort(d.v) + unit, onHover: hov(d.code), onClick: () => app.openDistrict(d.code) })), { color: color || A.color });
  const hexItem = (x, fmt) => ({ name: x.name, v: x.v || 0, label: fmt(x.v), onClick: () => x.hex >= 0 && (app.map.setHighlight([x.hex], { dim: false }), app.map.flyTo(app.map.hx[x.hex], app.map.hy[x.hex], Math.max(app.map.cam.s, 4))),
    onHover: (on) => app.map.setHighlight(on && x.hex >= 0 ? [x.hex] : null, { dim: false }) });
  const sec = (title, ...kids) => root.appendChild(el('section', {}, el('h3', {}, title), ...kids));
  const lensBtns = (...ids) => el('div', { class: 'chips' }, ids.map((lid) => { const L = app.lensById.get(lid); return L ? el('button', { class: 'chip link', onclick: () => app.setLens(lid) }, '🗺️ ' + L.name) : null; }));
  const cityList = (key, n, fmt, filter = () => true) => barList([...app.cities].filter(filter).sort((a, b) => (key(b) || 0) - (key(a) || 0)).slice(0, n)
    .map((c) => ({ name: c.name, sub: W.districts[c.d].name, v: key(c), label: fmt(key(c)), onClick: () => app.openCity(c.id), onHover: (on) => app.map.setHighlight(on ? app.cityHexes(c) : null, { dim: false }) })), { color: A.color });
  const provBars = (f, fmt) => barList(W.provinces.map((p, k) => ({ name: p.name, v: f(N.provinces[k], k), label: fmt(f(N.provinces[k], k)), color: p.color,
    onHover: (on) => { const hs = []; if (on) W.prov.forEach((v, i) => v === k && hs.push(i)); app.map.setHighlight(on ? hs : null, { dim: false }); } })), { rank: false });

  switch (id) {
    case 'economy': {
      const tot = N.yields_total.gold;
      root.appendChild(statTiles([
        { v: fmtNPRm(tot), l: 'GDP 2024/25 (current prices, revised)', s: 'NSO national accounts' },
        { v: 'NPR ' + fmtShort(tot * 1e6 / N.population), l: 'per person (2021 census population)' },
        { v: fmtShort(N.workers), l: 'employed (Census 2021)' },
      ]));
      sec('GDP by province', provBars((p) => p.yields.gold, fmtNPRm), lensBtns('gdp_density', 'gdp_pc', 'yield_gold'));
      const sectors = [...ad.gdp_sectors].sort((a, b) => b.v - a.v);
      sec('What Nepal makes (gross value added by ISIC section)', barList(sectors.map((s) => ({ name: s.name, v: s.v, label: fmtNPRm(s.v) + ` · ${(s.v / sectors.reduce((a, b) => a + b.v, 0) * 100).toFixed(1)}%` })), { color: A.color }));
      sec('Richest districts ≈ (GDP estimate)', dl(ad.gdp_top_districts, fmtNPRm),
        el('p', { class: 'muted small' }, '≈ derived: NSO publishes GDP only for provinces. Each province\'s output per industry is split to districts by Census 2021 workers in that industry.'));
      sec('GDP per person ≈: highest and lowest districts', el('div', { class: 'two' }, dl(ad.gdppc_top_districts, (v) => 'NPR ' + fmtShort(v)), dl(ad.gdppc_bottom_districts, (v) => 'NPR ' + fmtShort(v), '#8a7f72')));
      sec('Poverty and income by province', provBars((p) => p.mpi_headcount, (v) => fmtNum(v, 1) + '% MPI poor'),
        el('p', { class: 'muted small' }, 'Multidimensional poverty headcount (OPHI/UNDP Global MPI 2025); survey income by province from NLSS-IV 2022/23 in the Explorer.'));
      sec('Biggest Gold yields among local levels', cityList((c) => c.yields.gold, 10, (v) => '≈' + fmtNPRm(v)));
      break;
    }
    case 'foreign': {
      root.appendChild(statTiles([
        { v: fmtShort(N.absentees_abroad), l: 'citizens living abroad (Census 2021)' },
        { v: fmtNum(N.absentees_abroad / N.population * 100, 1), l: 'abroad per 100 residents' },
        { v: 'Gulf + India', l: 'main destinations' },
      ]));
      const cols = ['#c0392b', '#e67e22', '#2471a3', '#16a085', '#8e44ad', '#2c3e50', '#d4ac0d'];
      sec('Where they went', shareBar(N.absentee_destinations.map((d, k) => ({ label: d.label, v: d.share, color: cols[k] })), { h: 20 }),
        el('p', { class: 'muted small' }, 'Census 2021 absentee population by region of destination. People, not money: remittance inflows (about a quarter of GDP) are published only nationally by Nepal Rastra Bank.'));
      sec('Districts that sent the most (absentees per 100 residents)', dl(ad.absentee_top_districts, (v) => fmtNum(v, 1)), lensBtns('absentee', 'sex_ratio'));
      sec('Households with someone abroad', dl(ad.absentee_hh_top, (v) => fmtNum(v, 0) + '%'));
      sec('Where men are missing (men per 100 women)', dl(ad.sex_ratio_bottom, (v) => fmtNum(v, 1), '#8e44ad'),
        el('p', { class: 'muted small' }, 'Low sex ratios mostly reflect men working abroad.'));
      sec('Emptying and filling (population growth 2011-21, % per year)', el('div', { class: 'two' }, dl(ad.growth_top, (v) => fmtNum(v, 2) + '%', '#16a085'), dl(ad.growth_bottom, (v) => fmtNum(v, 2) + '%', '#c0392b')), lensBtns('growth'));
      break;
    }
    case 'agriculture': {
      const crops = ad.crops_nat;
      root.appendChild(statTiles([
        { v: fmtShort(N.yields_total.food) + ' t', l: 'cereal production 2021/22 (Food yield)' },
        { v: fmtShort(crops.find((c) => c.k === 'paddy_prod_t').v) + ' t', l: 'paddy (rice)' },
        { v: fmtShort(crops.find((c) => c.k === 'milk_prod_t').v) + ' t', l: 'milk' },
        { v: fmtNum(N.nat_emp.A / N.workers * 100, 0) + '%', l: 'of workers farm, fish or tend forests' },
      ]));
      sec('Harvest of Nepal (MoALD 2021/22)', barList(crops.map((c) => ({ name: c.name, v: c.v, label: fmtShort(c.v) + ' t' })), { color: A.color }), lensBtns('farmland', 'yield_food'));
      sec('Granaries: cereal production by district', dl(ad.cereal_top, null, A.color, ' t'));
      sec('Most agricultural districts (share of workers in farming)', dl(ad.agri_share_top, (v) => fmtNum(v, 0) + '%'));
      sec('Livestock', statTiles(Object.entries(ad.livestock_nat).map(([k, v]) => ({ v: fmtShort(v), l: k }))));
      const counts = {}; for (const it of app.resources.items) counts[it.type] = (counts[it.type] || 0) + 1;
      sec('Food & luxury resources on the map', el('div', { class: 'chips' }, app.resources.types.filter((t) => t.class !== 'strategic').map((t) => el('button', { class: 'chip', title: t.rule,
        onclick: () => { const hs = app.resources.items.filter((i) => i.type === t.id).map((i) => i.hex); app.map.setHighlight(hs, { color: t.color }); app.map.frameHexes(hs, 6); } }, `${t.icon} ${t.name} ×${counts[t.id] || 0}`))));
      break;
    }
    case 'energy': {
      const h = ad.hydro_total;
      root.appendChild(statTiles([
        { v: fmtNum(h.operating, 0) + ' MW', l: 'hydropower operating (Wikipedia/NEA/DoED list)' },
        { v: fmtNum(h.construction, 0) + ' MW', l: 'under construction' },
        { v: fmtNum(h.solar, 0) + ' MW', l: 'solar operating' },
        { v: fmtShort(h.lines_km) + ' km', l: 'transmission lines (OSM)' },
      ]));
      sec('Power by province', provBars((p) => p.yields.power, (v) => fmtNum(v, 0) + ' MW'), lensBtns('hydro'),
        el('button', { class: 'chip link', onclick: () => { app.toggles.power = !app.toggles.power; app.map.cache = null; app.map.draw(); } }, '⚡ toggle transmission lines'));
      sec('Largest plants (located on the map)', barList(ad.hydro_plants.slice(0, 16).map((p) => ({ ...hexItem(p, (v) => fmtNum(v, 0) + ' MW'), sub: p.status === 'operating' ? (p.year ? String(p.year) : '') : '(building)', color: p.status === 'operating' ? A.color : '#3a5f7a' })), { color: A.color }));
      sec('Hydropower by district', el('div', { class: 'two' }, el('div', {}, el('h4', {}, 'operating'), dl(ad.hydro_by_district, (v) => fmtNum(v, 0) + ' MW')), el('div', {}, el('h4', {}, 'under construction'), dl(ad.hydro_uc_by_district, (v) => fmtNum(v, 0) + ' MW', '#3a5f7a'))));
      sec('Still in the dark (households with electric lighting)', dl(ad.electricity_bottom, (v) => fmtNum(v, 0) + '%', '#8a7f72'),
        el('p', { class: 'muted small' }, 'Census 2021 main lighting source. Only ≈1,850 of 3,266 operating MW have a plant location; the rest is counted by district only.'));
      break;
    }
    case 'science': {
      root.appendChild(statTiles([
        { v: fmtNum(N.literacy, 1) + '%', l: 'literacy, age 5+ (Census 2021)' },
        { v: fmtShort(N.yields_total.sci), l: 'Science yield: ICT, professional & education workers' },
        { v: fmtShort(ad.universities.reduce((a, u) => a + (u.v || 0), 0)), l: 'university students (UGC via Wikipedia)' },
      ]));
      sec('Universities by enrolment', barList(ad.universities.filter((u) => u.v).map((u) => hexItem(u, fmtShort)), { color: A.color }),
        el('p', { class: 'muted small' }, `Enrolment of all constituent and affiliated campuses credited to the university headquarters. Published for ${ad.universities.filter((u) => u.v).length} of ${ad.universities.length} universities.`));
      sec('Most and least literate districts', el('div', { class: 'two' }, dl(ad.literacy_top, (v) => fmtNum(v, 1) + '%'), dl(ad.literacy_bottom, (v) => fmtNum(v, 1) + '%', '#8a7f72')), lensBtns('literacy', 'internet'));
      sec('Most connected districts (households with internet)', dl(ad.internet_top, (v) => fmtNum(v, 0) + '%'));
      sec('Science yield leaders', cityList((c) => c.yields.sci, 10, fmtShort));
      break;
    }
    case 'culture': {
      root.appendChild(statTiles(app.wonders.rules.map((r) => ({ v: app.wonders.wonders.filter((w) => w.rule === r.id).length, l: r.name, title: r.text }))));
      for (const r of app.wonders.rules) {
        const ws = app.wonders.wonders.filter((w) => w.rule === r.id).sort((a, b) => a.rank - b.rank);
        sec(r.name, el('p', { class: 'muted small' }, r.text), barList(ws.map((w) => ({ name: w.name, v: 1, label: '#' + w.rank, onClick: () => { app.map.setHighlight(w.hex >= 0 ? [w.hex] : null, { dim: false }); app.map.flyTo(w.x, w.y, Math.max(app.map.cam.s, 5)); },
          onHover: (on) => app.map.setMarks(on ? [{ x: w.x, y: w.y, r: 16 }] : null) })), { rank: false, max: 1 }));
      }
      sec('Foreign visitors to protected areas, 2024 (vs 2019)', barList(ad.pa_visitors.filter((p) => p.v).map((p) => ({ ...hexItem(p, fmtShort), sub: p.v2019 ? `2019: ${fmtShort(p.v2019)}` : '' })), { color: A.color }),
        el('p', { class: 'muted small' }, 'Nepal Tourism Statistics 2024 Table 5.5 (DNPWC).'), lensBtns('tourism', 'yield_cult'));
      sec('Most hotels & lodges (OSM) by district', dl(ad.lodging_top, null));
      sec('Culture yield leaders (hotel, restaurant & arts workers)', cityList((c) => c.yields.cult, 10, fmtShort));
      break;
    }
    case 'faith': {
      const cols = ['#e8742c', '#d9b52c', '#2e8b57', '#7a5ab5', '#3b6fb6'];
      sec('What Nepalis profess (Census 2021)', shareBar([...N.religion.map((r, k) => ({ label: r.label, v: r.share, color: cols[k] })), { label: 'Other', v: 1 - N.religion.reduce((a, r) => a + r.share, 0), color: '#a0a0a0' }], { h: 20 }), lensBtns('religion', 'faith_sites'));
      const wb = ad.worship_by_religion;
      sec('Places of worship mapped in OpenStreetMap', el('div', { class: 'row' }, donut(Object.entries(wb).map(([k, v], i) => ({ label: k, v, color: ['#e8742c', '#d9b52c', '#2e8b57', '#3b6fb6', '#7a5ab5', '#a0a0a0'][i] })), 120, fmtShort(Object.values(wb).reduce((a, b) => a + b, 0))),
        el('div', { class: 'small' }, Object.entries(wb).map(([k, v]) => el('div', {}, `${k}: ${v.toLocaleString()}`)))), el('p', { class: 'muted small' }, 'Counts mapped sites, not faith: OSM coverage varies by area.'));
      sec('Most mapped places of worship (districts)', dl(ad.worship_top, null));
      sec('Pilgrimage sites (curated list)', barList(ad.pilgrimage.map((p) => ({ ...hexItem(p, (v) => (v ? fmtShort(v) + ' visitors' : '')), sub: p.religion || '' })), { color: A.color, rank: false }));
      sec('Holy-site cities', cityList((c) => (c.districts.find((d) => d.id === 'holy_site') ? c.yields.faith : 0), 10, (v) => v + ' sites'));
      break;
    }
    case 'military': {
      const roads = ad.roads_nat;
      root.appendChild(statTiles([
        { v: app.improvements?.markers.filter((m) => m.k === 'border').length ?? '–', l: 'border controls mapped (OSM)' },
        { v: ad.dryports.length, l: 'dry ports / customs (OSM)' },
        { v: fmtShort(roads.km_trunk + roads.km_primary) + ' km', l: 'national highways & primary roads' },
        { v: fmtShort(roads.km_rail) + ' km', l: 'railway' },
      ]));
      sec('Gateways: border controls by district', dl(ad.border_crossings_by_district, (v) => String(v)));
      sec('Dry ports and customs offices', barList(ad.dryports.map((p) => ({ ...hexItem({ ...p, v: 1 }, () => p.district || '') })), { rank: false, color: A.color }));
      sec('Where soldiers come from (armed-forces share of workers)', dl(ad.armed_top, (v) => fmtNum(v, 1) + '%'),
        el('p', { class: 'muted small' }, 'Census 2021 occupation (ISCO 0, by residence). No bases, units or headcounts are shown beyond this public table.'));
      sec('Garrison towns (Encampment district)', cityList((c) => (c.districts.find((d) => d.id === 'encampment')?.workers || 0), 10, (v) => fmtShort(v) + ' in uniform'));
      sec('Airports by passengers (2024)', barList(ad.airports.filter((a) => a.v).map((a) => hexItem(a, fmtShort)), { color: A.color }),
        el('p', { class: 'muted small' }, `Passenger counts published for ${ad.airports.filter((a) => a.v).length} of ${ad.airports.length} operating airports; the rest have no public 2024 figure.`));
      sec('Road network (OSM km)', barList(Object.entries(roads).map(([k, v]) => ({ name: k.replace('km_', ''), v, label: fmtShort(v) + ' km' })), { rank: false, color: '#b08a4a' }));
      sec('Most remote districts (mean hours to a city)', dl(ad.tt_city_worst, (v) => fmtNum(v, 1) + ' h'), lensBtns('access_city', 'access_hospital', 'roads'));
      break;
    }
    case 'hazards': {
      const dh = ad.deaths_by_hazard, ih = ad.incidents_by_hazard;
      root.appendChild(statTiles([
        { v: ad.eq2015_deaths_total != null ? Math.round(ad.eq2015_deaths_total).toLocaleString() : 'n/a', l: 'deaths in the 2015 Gorkha earthquake (MoHA)' },
        { v: fmtShort(Object.values(ih).reduce((a, b) => a + b, 0)), l: 'natural-hazard incidents 2011-25 (BIPAD)' },
        { v: fmtShort(Object.values(dh).reduce((a, b) => a + b, 0)), l: 'deaths + missing in them' },
        { v: ad.glof.length, l: 'potentially dangerous glacial lakes in Nepal' },
      ]));
      sec('2015 earthquake: deaths by district', dl(ad.eq2015_deaths, (v) => v.toLocaleString(), '#e74c3c'), lensBtns('quake2015'));
      sec('Houses destroyed in 2015', dl(ad.eq2015_houses, fmtShort, '#c0392b'));
      sec('What kills (BIPAD 2011-25, deaths + missing)', barList(Object.entries(dh).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ name: k.replace('_', ' '), v, label: `${fmtShort(v)} deaths · ${fmtShort(ih[k])} incidents` })), { rank: false, color: A.color }),
        el('p', { class: 'muted small' }, 'Earthquakes excluded (counted from MoHA and the Jajarkot 2023 records). BIPAD fires include structure fires.'), lensBtns('disasters', 'landslide', 'flood', 'hazard_score'));
      sec('District disaster index (Sindhupalchok = 100)', dl(ad.disaster_index, (v) => fmtNum(v, 0)));
      sec('Dangerous glacial lakes (ICIMOD/UNDP 2020)', barList(ad.glof.map((g) => ({ ...hexItem({ ...g, v: 1 }, () => 'rank ' + g.rank), sub: g.basin })), { rank: false, color: '#5dade2' }));
      break;
    }
  }
  root.appendChild(el('p', { class: 'muted small foot' }, 'Hover a row to light it on the map; click to fly there. Sources in the ? panel.'));
  return root;
}
