// tiles.js - painted terrain for close zoom (terrain view only).
//   * seamless ground textures, anchored in WORLD space, so neighbouring hexes of the same ground flow together
//   * cut-out sprites (peaks, hills, villages, towns, named cities, wonders) placed on top
// Everything loads lazily and returns null until ready, so the flat map keeps working while images arrive.
import { notifyArtLoaded, ART_V } from './icons.js';

export const TILE_ZOOM = 22;   // hex radius (px) from which the painted terrain replaces the flat colour + glyphs
export const TEX_KM = 36;      // one 768 px texture repeat covers this many km in the world
const TEX_PX = 768;

// ---------------------------------------------------------------------------------------- images
// Every texture and sprite has two sizes: the full art and a small twin (art/tex_small, art/sprites_small).
// The twin is a fraction of the bytes and decodes instantly, so the painted map can appear the moment the user
// crosses the threshold and sharpen as the full art arrives - instead of sitting flat until everything lands.
const imgs = new Map();
const LOD_TEX_PX = 192;             // pixel width of a tex_small tile (it still covers TEX_KM of ground)
const lodNames = new Set();         // '<kind>/<name>' that has a small twin (from art/manifest.json)
const hasLod = (kind, name) => lodNames.has(kind + '/' + name);

function loadImg(dir, name) {
  const key = dir + '/' + name;
  let rec = imgs.get(key);
  if (!rec) {
    const im = new Image();
    rec = { im, ok: false, bad: false };
    // decode() decodes off the main thread; without it the first drawImage() of each 768 px texture decodes
    // synchronously and costs a visible stall exactly when the painted terrain kicks in.
    const ready = () => { rec.ok = true; notifyArtLoaded(); };
    im.onload = () => { if (im.decode) im.decode().then(ready, ready); else ready(); };
    im.onerror = () => { rec.bad = true; };
    im.src = `art/${dir}/${name}.webp?v=${ART_V}`;
    imgs.set(key, rec);
  }
  return rec;
}
// the full image once decoded, else its small twin, else null (the caller keeps the flat colour)
function imgFor(kind, name) {
  const hi = loadImg(kind, name);
  if (hi.ok) return hi.im;
  if (!hasLod(kind, name)) return null;
  const lo = loadImg(kind + '_small', name);
  return lo.ok ? lo.im : null;
}
export const spriteImage = (n) => imgFor('sprites', n);
const isBad = (kind, name) => !!imgs.get(kind + '/' + name)?.bad;

const patterns = new Map();         // name -> {p, lvl} (a pattern must be rebuilt when the resolution changes)
const patPx = new WeakMap();        // pattern -> pixel width of the image it repeats, for anchor()
let scratch = null;
export function texPattern(name) {
  const hi = loadImg('tex', name);
  const lvl = hi.ok ? 'hi' : hasLod('tex', name) && loadImg('tex_small', name).ok ? 'lo' : null;
  if (!lvl) return null;
  const rec = patterns.get(name);
  if (rec && rec.lvl === lvl) return rec.p;
  scratch ||= document.createElement('canvas').getContext('2d');
  const p = scratch.createPattern(lvl === 'hi' ? hi.im : imgs.get('tex_small/' + name).im, 'repeat');
  patPx.set(p, lvl === 'hi' ? TEX_PX : LOD_TEX_PX);
  patterns.set(name, { p, lvl });
  return p;
}
// pattern -> screen: anchored at the world origin (ox, oy) with s px per km, so it never slides over the land.
// The scale follows the resolution actually loaded, so a small twin covers exactly the same ground as the full art.
export function anchor(p, ox, oy, s) {
  const k = (TEX_KM * s) / (patPx.get(p) || TEX_PX);
  p.setTransform(new DOMMatrix([k, 0, 0, k, ox, oy]));
  return p;
}

// ---------------------------------------------------------------------------------------- terrain textures
const h32 = (a, b = 0, s = 1) => { let x = (Math.imul(a | 0, 2654435761) ^ Math.imul(b | 0, 40503) ^ Math.imul(s, 2246822519)) >>> 0; x ^= x >>> 15; x = Math.imul(x, 2246822519) >>> 0; x ^= x >>> 13; return (x >>> 0) / 4294967296; };
const patch = (W, i, size, s = 1) => h32(Math.floor(W.q[i] / size), Math.floor(W.r[i] / size), s); // one value per patch of ~size x size hexes
const pick = (arr, u) => arr[Math.min(arr.length - 1, Math.floor(u * arr.length))];

// ground texture for hex i (cover ids from data/world.json: 0 farmland ... 11 shrubland)
export function terrainTexture(W, i) {
  const cov = W.cover[i], rel = W.relief[i], el = W.elev[i], emax = W.emax[i];
  if (cov === 10) return 'tex_water';
  if (rel >= 3) return cov === 8 || emax > 5600 ? 'tex_snow' : 'tex_rock';
  switch (cov) {
    case 0: return pick(['tex_paddy', 'tex_paddy_gold', 'tex_farm'], patch(W, i, 3));
    case 1: return patch(W, i, 3) < 0.5 ? 'tex_terraces' : 'tex_terraces_gold';
    case 2: return el < 350 && patch(W, i, 4, 2) < 0.4 ? 'tex_jungle' : 'tex_sal_forest';
    case 3: return el > 2200 && patch(W, i, 3, 3) < 0.6 ? 'tex_rhodo' : 'tex_hill_forest';
    case 4: return 'tex_conifer';
    case 5: return el < 700 ? 'tex_terai_grass' : (el > 2800 ? 'tex_meadow' : 'tex_grass');
    case 6: return emax > 5200 ? 'tex_tundra' : 'tex_meadow';
    case 7: return 'tex_desert';
    case 8: return el > 4800 && patch(W, i, 3, 4) < 0.5 ? 'tex_ice' : 'tex_snow';
    case 9: return 'tex_farm';
    case 11: return el < 1500 ? 'tex_scrub' : 'tex_meadow';
    default: return 'tex_grass';
  }
}

// ---------------------------------------------------------------------------------------- sprites
const WONDER_SPRITES = [
  ['Boudhanath', 'spr_boudhanath'], ['Kathmandu Durbar', 'spr_durbar'], ['Lumbini', 'spr_lumbini'], ['Bhaktapur Durbar', 'spr_bhaktapur'],
  ['Janaki Mandir', 'spr_janaki'], ['Swayambhunath', 'spr_swayambhu'], ['Pashupatinath', 'spr_pashupatinath'], ['Patan Durbar', 'spr_patan'],
  ['Changu Narayan', 'spr_temple'], ['Budhanilkantha', 'spr_temple'], ['Muktinath', 'spr_gompa'], ['Manakamana', 'spr_temple'],
  ['Pathibhara', 'spr_temple'], ['Gadhimai', 'spr_temple'], ['Halesi', 'spr_temple'], ['Kalinchowk', 'spr_temple'], ['Devghat', 'spr_temple'],
  ['Chitwan National Park', 'spr_park'], ['Bardiya National Park', 'spr_park'], ['Sagarmatha National Park', 'spr_camp'],
  ['Upper Tamakoshi', 'spr_dam'], ['Kaligandaki A', 'spr_dam'], ['Marsyangdi Hydropower', 'spr_dam'],
];
// cities with their own hand-made look
const CITY_SPRITES = {
  Kathmandu: 'spr_city_big', Pokhara: 'spr_pokhara_town', Lalitpur: 'spr_patan', Bhaktapur: 'spr_bhaktapur', Biratnagar: 'spr_biratnagar',
  Birgunj: 'spr_birgunj', Janakpurdham: 'spr_janakpur_city', Janakpur: 'spr_janakpur_city', Bharatpur: 'spr_bharatpur', Butwal: 'spr_butwal',
  Dharan: 'spr_dharan', Hetauda: 'spr_hetauda', Nepalgunj: 'spr_nepalgunj', Dhangadhi: 'spr_dhangadhi', Itahari: 'spr_itahari',
  Tansen: 'spr_tansen', Gorkha: 'spr_gorkha', Dhulikhel: 'spr_dhulikhel', Namche: 'spr_namche', Surkhet: 'spr_surkhet',
  Birendranagar: 'spr_surkhet', 'Lumbini Sanskritik': 'spr_lumbini', Namobuddha: 'spr_dhulikhel', Panauti: 'spr_town_newari_b',
};
const VARIANTS = { // generic art per kind, picked per city by hash so neighbours differ
  newari: ['spr_town_newari', 'spr_town_newari_b'], // the dense brick clusters only (the single-house-and-pagoda art is too large for a hex)
  modern: ['spr_city_modern', 'spr_city_modern_b', 'spr_city_modern_c'],
  hill: ['spr_village_hill', 'spr_village_hill_b', 'spr_village_hill_c'],
  terai: ['spr_village_terai', 'spr_village_terai_b', 'spr_village_terai_c'],
  sherpa: ['spr_village_sherpa', 'spr_village_sherpa_b'],
  market: ['spr_town_terai', 'spr_town_newari_b'],
};
const NEWAR_CORE = new Set(['Kathmandu', 'Lalitpur', 'Bhaktapur', 'Kirtipur', 'Madhyapur Thimi', 'Changunarayan', 'Suryabinayak', 'Banepa',
  'Panauti', 'Dhulikhel', 'Namobuddha', 'Godawari', 'Mahalaxmi', 'Konjyosom', 'Bethanchowk', 'Nala', 'Bhaktapur']);
// neutral look by size and altitude (we cannot hand-paint 753 places, so only a few names get their own art)
function genericCity(c, W) {
  const el = W.elev[c.hex], u = h32(c.hex, 7);
  if (NEWAR_CORE.has(c.name)) return pick(VARIANTS.newari, u);
  if (c.pop >= 250000) return pick(VARIANTS.modern, u);
  if (el > 2600) return pick(VARIANTS.sherpa, u);
  if (c.pop >= 60000) return el < 400 ? pick(VARIANTS.market, u) : pick(VARIANTS.modern, u);
  if (el < 400) return pick(VARIANTS.terai, u);
  return pick(VARIANTS.hill, u);
}

const hexKey = (q, r) => q * 100000 + r;
const NEI = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, -1], [-1, 1]];

// one sprite per hex: {i, name, w (hex radii wide)}
export function buildSprites(app, W, hx, hy) {
  const out = [], taken = new Set(), at = new Map();
  for (let i = 0; i < W.n; i++) at.set(hexKey(W.q[i], W.r[i]), i);
  const add = (i, name, w, tall, dx = 0, dy = 0) => { out.push({ i, name, w, tall, dx, dy }); taken.add(i); };

  // 1. cities, largest first
  for (const c of app.cities.filter((x) => x.urban).sort((a, b) => b.pop - a.pop)) {
    if (taken.has(c.hex)) continue;
    add(c.hex, CITY_SPRITES[c.name] || genericCity(c, W), c.pop >= 250000 ? 1.75 : c.pop >= 60000 ? 1.5 : 1.25, 1.35);
  }
  // 2. heritage wonders: their own hex if free, else the nearest free neighbour (the medallion stays on the true spot)
  for (const [needle, sprite] of WONDER_SPRITES) {
    for (const wd of app.wonders.wonders) {
      if (!wd.name.includes(needle) || wd.hex < 0) continue;
      let h = wd.hex;
      if (taken.has(h)) {
        let best = null, bd = 1e9;
        for (const [dq, dr] of NEI) {
          const j = at.get(hexKey(W.q[h] + dq, W.r[h] + dr));
          if (j == null || taken.has(j) || W.cover[j] === 10 || W.relief[j] >= 3) continue;
          const d = Math.hypot(hx[j] - wd.x, hy[j] - wd.y);
          if (d < bd) { bd = d; best = j; }
        }
        if (best == null) continue;
        h = best;
      }
      const small = sprite === 'spr_temple' || sprite === 'spr_stupa' || sprite === 'spr_gompa';
      add(h, sprite, small ? 0.85 : 1.2, small ? 1.1 : 1.4);
    }
  }
  // 3. mountains and hills
  const SNOW_HI = ['spr_peak_a', 'spr_peak_b', 'spr_peak_c', 'spr_peak_d', 'spr_peak_e'];
  const SNOW_LO = ['spr_ridge', 'spr_peak_c', 'spr_peak_e', 'spr_ridge'];
  const ROCK = ['spr_rock_mtn', 'spr_rock_mtn_b', 'spr_rock_mtn_c', 'spr_rock_mtn_d'];
  const DESERT = ['spr_desert_mtn_a', 'spr_desert_mtn_b', 'spr_desert_mtn_c'];
  const HILLS = ['spr_hill', 'spr_hill_b', 'spr_hill_c', 'spr_hill_d'];
  const range = (i, list, n, w0, tall) => { // n overlapping peaks jittered inside the hex so neighbouring hexes join into a range
    for (let k = 0; k < n; k++) {
      const j = h32(i, 20 + k), jx = (h32(i, 30 + k) - 0.5) * 1.05, jy = (h32(i, 40 + k) - 0.5) * 0.6;
      out.push({ i, name: pick(list, j), w: k === 0 ? w0 : w0 * (0.72 + 0.2 * h32(i, 50 + k)), tall, dx: k === 0 ? 0 : jx, dy: k === 0 ? 0 : jy });
    }
    taken.add(i);
  };
  for (let i = 0; i < W.n; i++) {
    if (taken.has(i)) continue;
    const rel = W.relief[i], cov = W.cover[i], emax = W.emax[i];
    if (rel >= 3 || (rel === 2 && cov === 8)) {
      if (cov === 8 || emax > 5600) range(i, emax > 7000 ? SNOW_HI : SNOW_LO, emax > 6500 ? 3 : 2, 1.75, 2.3);
      else range(i, cov === 7 ? DESERT : ROCK, 2, 1.55, 1.8);
    } else if (rel === 2) {
      if (cov === 7) range(i, DESERT, 2, 0.95, 1.1);
      else if (cov === 5 || cov === 6 || cov === 11) range(i, ROCK, 2, 0.95, 1.1);
      else if (h32(i, 13) < 0.6) range(i, HILLS, 2, 0.95, 1.0);
    }
  }
  return out;
}

const FALLBACK = { spr_pokhara_town: 'spr_pokhara' };
// draw sprites back-to-front (by screen y); a sprite stands on its hex with its base a little below the centre
export function drawSprites(ctx, sprites, hx, hy, P, rp, vis) {
  const list = [];
  for (const s of sprites) {
    if (!vis(hx[s.i], hy[s.i])) continue;
    const [sx, sy] = P(hx[s.i], hy[s.i]);
    list.push([sy + (s.dy || 0) * rp, sx + (s.dx || 0) * rp, s]);
  }
  list.sort((a, b) => a[0] - b[0]);
  for (const [sy, sx, s] of list) {
    let im = spriteImage(s.name);
    if (!im && isBad('sprites', s.name)) im = spriteImage(FALLBACK[s.name] || s.name.replace(/_[a-e]$/, '')); // missing variant: use its base art
    if (!im) continue;
    let w = rp * s.w, h = w * (im.height / im.width);
    const maxH = rp * (s.tall || 1.4); // tall things (pagodas, stupas) must not tower over the neighbours
    if (h > maxH) { w *= maxH / h; h = maxH; }
    ctx.drawImage(im, sx - w / 2, sy + rp * 0.5 - h, w, h);
  }
}

// ---------------------------------------------------------------------------------------- soft blend between grounds
const qrMaps = new WeakMap();
export function hexNeighbors(W, i) {
  let m = qrMaps.get(W);
  if (!m) { m = new Map(); for (let k = 0; k < W.n; k++) m.set(hexKey(W.q[k], W.r[k]), k); qrMaps.set(W, m); }
  const out = [];
  for (const [dq, dr] of NEI) { const j = m.get(hexKey(W.q[i] + dq, W.r[i] + dr)); if (j != null) out.push(j); }
  return out;
}
let maskCache = null;
function featherMask(fr, rp, dpr) {
  const key = Math.round(fr * 10) + '|' + dpr;
  if (maskCache && maskCache.key === key) return maskCache.cv;
  const n = Math.ceil(2 * fr * dpr), cv = document.createElement('canvas');
  cv.width = cv.height = n;
  const c = cv.getContext('2d'), g = c.createRadialGradient(n / 2, n / 2, rp * dpr * 0.8, n / 2, n / 2, fr * dpr);
  g.addColorStop(0, 'rgba(0,0,0,1)'); g.addColorStop(1, 'rgba(0,0,0,0)');
  c.fillStyle = g; c.fillRect(0, 0, n, n);
  maskCache = { key, cv };
  return cv;
}
let tmpCv = null;
// after the hard hex fills: re-paint every hex whose neighbours have a different ground with a feathered edge, so grounds blend
export function featherGrounds(ctx, W, hexes, texOf, P, S, rp, dpr, hx, hy) {
  const fr = rp * 1.4, n = Math.ceil(2 * fr * dpr);
  if (!tmpCv) tmpCv = document.createElement('canvas');
  if (tmpCv.width !== n) { tmpCv.width = tmpCv.height = n; }
  const tc = tmpCv.getContext('2d'), mask = featherMask(fr, rp, dpr), org = P(0, 0);
  for (const i of hexes) {
    const name = texOf(i);
    if (!hexNeighbors(W, i).some((j) => texOf(j) !== name)) continue;
    const pat = texPattern(name);
    if (!pat) continue;
    const [sx, sy] = P(hx[i], hy[i]);
    tc.setTransform(1, 0, 0, 1, 0, 0); tc.globalCompositeOperation = 'source-over'; tc.clearRect(0, 0, n, n);
    tc.setTransform(dpr, 0, 0, dpr, 0, 0);
    anchor(pat, org[0] - (sx - fr), org[1] - (sy - fr), S);
    tc.fillStyle = pat; tc.fillRect(0, 0, 2 * fr, 2 * fr);
    tc.setTransform(1, 0, 0, 1, 0, 0); tc.globalCompositeOperation = 'destination-in'; tc.drawImage(mask, 0, 0);
    ctx.drawImage(tmpCv, 0, 0, n, n, sx - fr, sy - fr, 2 * fr, 2 * fr);
  }
}

// ---------------------------------------------------------------------------------------- lakes (real OSM outlines)
const inRing = (x, y, r) => { let c = false; for (let a = 0, b = r.length - 2; a < r.length; b = a, a += 2) { if ((r[a + 1] > y) !== (r[b + 1] > y) && x < (r[b] - r[a]) * (y - r[a + 1]) / (r[b + 1] - r[a + 1]) + r[a]) c = !c; } return c; };
function lakeInfo(lk) { // bounding box and open-water spots (for boats), cached on the lake
  if (lk._info) return lk._info;
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
  const big = lk.rings.reduce((a, b) => (b.length > a.length ? b : a), lk.rings[0]);
  for (const r of lk.rings) for (let k = 0; k < r.length; k += 2) { x0 = Math.min(x0, r[k]); x1 = Math.max(x1, r[k]); y0 = Math.min(y0, r[k + 1]); y1 = Math.max(y1, r[k + 1]); }
  const spots = [], e = Math.min(x1 - x0, y1 - y0) * 0.12;
  for (let t = 0; t < 400 && spots.length < 6; t++) {
    const x = x0 + (x1 - x0) * h32(t, 1, 77), y = y0 + (y1 - y0) * h32(t, 2, 77);
    if (inRing(x, y, big) && inRing(x + e, y, big) && inRing(x - e, y, big) && inRing(x, y + e, big) && inRing(x, y - e, big)) spots.push([x, y]);
  }
  // lakes are small next to an 8 km hex: draw them bigger around their centre (small ones most) so they read as lakes
  const f = lk.area < 1 ? 3.2 : lk.area < 6 ? 2.7 : lk.area < 20 ? 1.9 : 1.4, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  lk._info = { x0: cx + (x0 - cx) * f, y0: cy + (y0 - cy) * f, x1: cx + (x1 - cx) * f, y1: cy + (y1 - cy) * f, spots, f, cx, cy, ox0: x0, oy0: y0, ox1: x1, oy1: y1 };
  return lk._info;
}
export function drawLakePolys(ctx, polys, P, S, rp, wTex, tiled, vis) {
  const org = tiled && wTex ? P(0, 0) : null;
  for (const lk of polys) {
    const inf = lakeInfo(lk);
    if (Math.sqrt(lk.area) * inf.f * S < 2.5) continue;
    if (!vis((inf.x0 + inf.x1) / 2, (inf.y0 + inf.y1) / 2, Math.max(inf.x1 - inf.x0, inf.y1 - inf.y0) * S)) continue;
    ctx.beginPath();
    for (const r of lk.rings) { // closed, smoothed outline (two averaging passes + quadratic splines through the midpoints)
      let q = [];
      for (let k = 0; k < r.length; k += 2) q.push(P(inf.cx + (r[k] - inf.cx) * inf.f, inf.cy + (r[k + 1] - inf.cy) * inf.f));
      if (q.length > 3 && q[0][0] === q[q.length - 1][0] && q[0][1] === q[q.length - 1][1]) q.pop();
      const n = q.length;
      if (n < 4) continue;
      for (let pass = 0; pass < 2; pass++) q = q.map((pt, i) => { const a = q[(i + n - 1) % n], b = q[(i + 1) % n]; return [(a[0] + 2 * pt[0] + b[0]) / 4, (a[1] + 2 * pt[1] + b[1]) / 4]; });
      ctx.moveTo((q[n - 1][0] + q[0][0]) / 2, (q[n - 1][1] + q[0][1]) / 2);
      for (let i = 0; i < n; i++) { const nx = q[(i + 1) % n]; ctx.quadraticCurveTo(q[i][0], q[i][1], (q[i][0] + nx[0]) / 2, (q[i][1] + nx[1]) / 2); }
      ctx.closePath();
    }
    ctx.lineJoin = 'round';
    if (org) {
      ctx.lineWidth = Math.max(4, rp * 0.1); ctx.strokeStyle = 'rgba(214,202,152,0.62)'; ctx.stroke();   // sandy shore
      anchor(wTex, org[0], org[1], S); ctx.fillStyle = wTex; ctx.fill();
      ctx.fillStyle = lk.type === 'glacial_lake' ? 'rgba(120,215,230,0.34)' : 'rgba(85,170,220,0.16)'; ctx.fill(); // lighter shallows, ripples still visible
      ctx.lineWidth = 1.5; ctx.strokeStyle = 'rgba(25,55,70,0.7)'; ctx.stroke();
    } else {
      ctx.fillStyle = lk.type === 'glacial_lake' ? '#7cc4e4' : '#3d86bd'; ctx.fill();
      ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(220,240,255,0.6)'; ctx.stroke();
    }
  }
}
// boats on bigger lakes and Tal Barahi on Phewa, drawn after the water (and before cities)
export function drawLakeSprites(ctx, polys, P, rp, vis) {
  const boats = spriteImage('spr_boats'), isl = spriteImage('spr_barahi');
  for (const lk of polys) {
    if (lk.area < 1.2 || lk.type === 'glacial_lake') continue;
    const inf = lakeInfo(lk);
    if (!vis((inf.x0 + inf.x1) / 2, (inf.y0 + inf.y1) / 2, 40)) continue;
    const nb = Math.min(inf.spots.length, lk.area > 3 ? 3 : 1);
    for (let k = 0; k < nb && boats; k++) {
      const [sx, sy] = P(inf.cx + (inf.spots[k][0] - inf.cx) * inf.f, inf.cy + (inf.spots[k][1] - inf.cy) * inf.f), w = rp * 0.36, h = w * boats.height / boats.width;
      ctx.drawImage(boats, sx - w / 2, sy - h / 2, w, h);
    }
    if (isl && /Phewa/i.test(lk.name || '') && inf.spots.length) {
      const q = inf.spots[Math.min(4, inf.spots.length - 1)], [sx, sy] = P(inf.cx + (q[0] - inf.cx) * inf.f, inf.cy + (q[1] - inf.cy) * inf.f), w = rp * 0.55, h = w * isl.height / isl.width;
      ctx.drawImage(isl, sx - w / 2, sy - h * 0.65, w, h);
    }
  }
}

// ---------------------------------------------------------------------------------------- neighbouring land (Tibet / India)
// unlabelled and dimmed by distance: it is only there to show Nepal is not floating in space
export function foreignTexture(f, R) {
  const cx = Math.floor(f.x / (R * 3.5)), cy = Math.floor(f.y / (R * 3.5)), u = h32(cx, cy, f.north ? 5 : 6);
  if (f.north) {
    if (f.ring <= 1) return pick(['tex_rock', 'tex_snow', 'tex_tundra'], u);
    if (f.ring === 2) return pick(['tex_tundra', 'tex_rock', 'tex_meadow'], u);
    return pick(['tex_desert', 'tex_meadow', 'tex_tundra', 'tex_desert'], u);
  }
  return pick(['tex_paddy', 'tex_paddy_gold', 'tex_farm', 'tex_terai_grass', 'tex_farm'], u);
}
function foreignSprite(f) {
  const v = h32(f.seed, 1, 9), w = h32(f.seed, 2, 9);
  if (f.north) {
    if (f.ring <= 2 && v < 0.4) return pick(['spr_peak_c', 'spr_ridge', 'spr_peak_b', 'spr_peak_e'], w);
    if (f.ring <= 5 && v < 0.55) return pick(['spr_rock_mtn', 'spr_desert_mtn_a', 'spr_desert_mtn_b', 'spr_desert_mtn_c', 'spr_rock_mtn_b'], w);
    return null;
  }
  if (f.ring <= 6 && v < 0.3) return pick(['spr_village_terai', 'spr_village_terai_b', 'spr_village_terai_c'], w);
  if (f.ring <= 4 && v > 0.96) return 'spr_town_terai';
  return null;
}
// blend neighbouring grounds of the foreign land, same idea as featherGrounds
export function featherForeign(ctx, fog, R, P, S, rp, dpr, vis) {
  const key = (x, y) => Math.round(x / (R * 0.5)) + ',' + Math.round(y / (R * 0.8660254));
  const map = new Map();
  for (const f of fog) map.set(key(f.x, f.y), f);
  const offs = [[1.5, 0.866], [1.5, -0.866], [-1.5, 0.866], [-1.5, -0.866], [0, 1.732], [0, -1.732]];
  const fr = rp * 1.4, n = Math.ceil(2 * fr * dpr);
  if (!tmpCv) tmpCv = document.createElement('canvas');
  if (tmpCv.width !== n) tmpCv.width = tmpCv.height = n;
  const tc = tmpCv.getContext('2d'), mask = featherMask(fr, rp, dpr), org = P(0, 0);
  for (const f of fog) {
    if (!vis(f.x, f.y)) continue;
    const name = foreignTexture(f, R);
    if (!offs.some((o) => { const g = map.get(key(f.x + o[0] * R, f.y + o[1] * R)); return g && foreignTexture(g, R) !== name; })) continue;
    const pat = texPattern(name);
    if (!pat) continue;
    const [sx, sy] = P(f.x, f.y);
    tc.setTransform(1, 0, 0, 1, 0, 0); tc.globalCompositeOperation = 'source-over'; tc.clearRect(0, 0, n, n);
    tc.setTransform(dpr, 0, 0, dpr, 0, 0);
    anchor(pat, org[0] - (sx - fr), org[1] - (sy - fr), S);
    tc.fillStyle = pat; tc.fillRect(0, 0, 2 * fr, 2 * fr);
    tc.setTransform(1, 0, 0, 1, 0, 0); tc.globalCompositeOperation = 'destination-in'; tc.drawImage(mask, 0, 0);
    ctx.drawImage(tmpCv, 0, 0, n, n, sx - fr, sy - fr, 2 * fr, 2 * fr);
  }
}
// smooth distance fog: a soft dark blob per hex (stronger the further from Nepal) instead of hard per-hex shading
export function fogOverlay(ctx, fog, P, rp, vis) {
  for (const f of fog) {
    if (!vis(f.x, f.y)) continue;
    const [sx, sy] = P(f.x, f.y), a = Math.min(0.62, 0.2 + f.ring * 0.055), r = rp * 1.3;
    const g = ctx.createRadialGradient(sx, sy, rp * 0.3, sx, sy, r);
    g.addColorStop(0, `rgba(22,30,44,${a})`); g.addColorStop(0.6, `rgba(22,30,44,${a * 0.85})`); g.addColorStop(1, 'rgba(22,30,44,0)');
    ctx.fillStyle = g; ctx.fillRect(sx - r, sy - r, 2 * r, 2 * r);
  }
}
export function drawForeignSprites(ctx, fog, P, rp, vis) {
  const list = [];
  for (const f of fog) {
    if (!vis(f.x, f.y)) continue;
    const name = foreignSprite(f);
    if (name) { const [sx, sy] = P(f.x, f.y); list.push([sy, sx, name, f.ring]); }
  }
  list.sort((a, b) => a[0] - b[0]);
  for (const [sy, sx, name, ring] of list) {
    const im = spriteImage(name);
    if (!im) continue;
    let w = rp * 1.35, h = w * (im.height / im.width);
    const maxH = rp * 1.7;
    if (h > maxH) { w *= maxH / h; h = maxH; }
    ctx.globalAlpha = Math.max(0.2, 0.8 - ring * 0.085);
    ctx.drawImage(im, sx - w / 2, sy + rp * 0.5 - h, w, h);
  }
  ctx.globalAlpha = 1;
}

// Lazy loading, in two stages. Nothing painted is fetched until the hex radius nears TILE_ZOOM; calling
// warmTiles(false) then buys only the small twins (546 kB for all 87 files), which arrive in one burst and paint the
// zoom-in at once. warmTiles(true), once the user is nearly there, also pulls the full-resolution art, textures
// ahead of sprites' small twins and the full sprites on idle. The lists come from art/manifest.json
// (written by tools/process_art.py).
let manifest = null, warmed = false, wantFull = false, fullStarted = false;

function loadFull() {
  if (fullStarted || !manifest) return;
  fullStarted = true;
  (manifest.tex || []).forEach((n) => loadImg('tex', n));
  const go = () => (manifest.sprites || []).forEach((n) => loadImg('sprites', n));
  if ('requestIdleCallback' in window) requestIdleCallback(go, { timeout: 2500 }); else setTimeout(go, 400);
}

export function warmTiles(full = true) {
  wantFull = wantFull || full;
  if (warmed) { if (wantFull) loadFull(); return; }
  warmed = true;
  fetch(`art/manifest.json?v=${ART_V}`).then((r) => r.json()).then((m) => {
    manifest = m;
    for (const kind of ['tex', 'sprites']) for (const n of m[kind + '_small'] || []) lodNames.add(kind + '/' + n);
    (m.tex_small || []).forEach((n) => loadImg('tex_small', n));
    (m.sprites_small || []).forEach((n) => loadImg('sprites_small', n));
    if (wantFull) loadFull();
  }).catch(() => { warmed = false; });
}
