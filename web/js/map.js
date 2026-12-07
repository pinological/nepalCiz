// map.js - the hex map: camera, cached static layer, overlays, banners, hit testing and input.
// World units are km in the LAEA plane (x east, y north). Screen: sx = (x-cx)*s + W/2, sy = -(y-cy)*s + H/2.
import { hex2rgb, rgb2css, mix, rampColor, rng, debounce } from './util.js';
import { drawIcon } from './icons.js';
import { TILE_ZOOM, terrainTexture, texPattern, anchor, buildSprites, drawSprites, featherGrounds, drawLakePolys, drawLakeSprites, warmTiles, foreignTexture, drawForeignSprites, featherForeign, fogOverlay } from './tiles.js';
import { initArt, terrainColor, drawGlyphs, drawCityTile, medallion, WONDER_EMOJI, measureBanner, drawBanner } from './art.js';

const SQ3 = Math.sqrt(3);
const NB = [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]];
const NODATA = [92, 96, 104];
const ZERO_RGB = [150, 146, 138];   // log lenses: exactly zero (e.g. no hydropower) is neutral, not the lowest ramp colour

// one visibility rule for drawing and for picking, so nothing invisible is clickable and nothing visible is dead
export function markerShown(mk, rp, L) {
  if (mk.k === 'quake') return !!(L && L.group === 'Hazards') && !(rp < 5 && mk.mag < 6);
  if (mk.k === 'peak') return rp >= 14 || (rp > 7 && mk.h >= 7500);
  if (mk.k === 'border' || mk.k === 'hydro_uc') return rp >= 12;
  if (mk.k === 'hydro') return rp >= 9 || (mk.mw || 0) >= 50;
  if (mk.k === 'airport' && !mk.major) return rp >= 7;
  return true;
}
export function wonderShown(wd, rp) {
  const major = wd.rule === 'eight_thousander' || wd.rule === 'unesco' || wd.rank === 1;
  return rp >= 4 || (wd.rule === 'eight_thousander' && wd.rank === 1) || (major && rp >= 2.5 && wd.rule !== 'unesco');
}

export class HexMap {
  constructor(canvas, app) {
    this.cv = canvas; this.ctx = canvas.getContext('2d');
    this.app = app;
    const w = this.w = app.world;
    initArt(w);
    this.R = w.grid.R;
    this.n = w.n;
    this.hx = new Float32Array(this.n); this.hy = new Float32Array(this.n);
    this.qr = new Map();
    let minx = 1e9, maxx = -1e9, miny = 1e9, maxy = -1e9;
    for (let i = 0; i < this.n; i++) {
      const q = w.q[i], r = w.r[i];
      this.hx[i] = 1.5 * this.R * q; this.hy[i] = SQ3 * this.R * (r + q / 2);
      this.qr.set(q + ',' + r, i);
      minx = Math.min(minx, this.hx[i]); maxx = Math.max(maxx, this.hx[i]);
      miny = Math.min(miny, this.hy[i]); maxy = Math.max(maxy, this.hy[i]);
    }
    this.bounds = { minx: minx - this.R, maxx: maxx + this.R, miny: miny - this.R, maxy: maxy + this.R };
    this.cam = { cx: (minx + maxx) / 2, cy: (miny + maxy) / 2, s: 1 };
    this.dpr = Math.min(2, window.devicePixelRatio || 1);
    this.cache = null;
    this.cacheCv = null; // offscreen layer, kept between rebuilds
    this.lastBuild = 0;  // ms the last offscreen rebuild took
    this.hover = -1; this.hoverCity = null; this.hoverItem = null;
    this.highlight = null; // {hexes:Set, color, label}
    this.banners = [];
    this.dirty = true;
    this._prepEdges();
    this._prepFog();
    this._prepItems();
    this.resize();
    this.home();
    this._bindInput();
    this.rebuildSoon = debounce(() => { this.cache = null; this.draw(); }, 140);
    this.touched = false;
    window.addEventListener('resize', () => { this.resize(); if (!this.touched) this.home(); else { const old = this.homeScale; this.homeScale = this.fitScale(this.bounds, 12); if (old > 0) this.cam.s *= this.homeScale / old; this.cache = null; this.draw(); } });
  }

  // ------------------------------------------------------------------ geometry
  nbr(i, k) {
    const v = this.qr.get((this.w.q[i] + NB[k][0]) + ',' + (this.w.r[i] + NB[k][1]));
    return v == null ? -1 : v;
  }
  hexAt(x, y) {
    const R = this.R;
    const qf = (2 / 3 * x) / R, rf = (-1 / 3 * x + SQ3 / 3 * y) / R, sf = -qf - rf;
    let q = Math.round(qf), r = Math.round(rf); const s = Math.round(sf);
    const dq = Math.abs(q - qf), dr = Math.abs(r - rf), ds = Math.abs(s - sf);
    if (dq > dr && dq > ds) q = -r - s; else if (dr > ds) r = -q - s;
    const v = this.qr.get(q + ',' + r);
    return v == null ? -1 : v;
  }
  toScreen(x, y) { const c = this.cam; return [(x - c.cx) * c.s + this.W / 2, -(y - c.cy) * c.s + this.H / 2]; }
  toWorld(sx, sy) { const c = this.cam; return [(sx - this.W / 2) / c.s + c.cx, -(sy - this.H / 2) / c.s + c.cy]; }
  get rpx() { return this.R * this.cam.s; }

  _prepEdges() {
    const w = this.w;
    this.provEdges = []; this.distEdges = []; this.natEdges = [];
    for (let i = 0; i < this.n; i++) {
      for (let k = 0; k < 6; k++) {
        const j = this.nbr(i, k);
        if (j < 0) this.natEdges.push([i, k]);
        else if (w.prov[j] !== w.prov[i]) this.provEdges.push([i, k]);
        else if (j > i && w.dist[j] !== w.dist[i]) this.distEdges.push([i, k]);
      }
    }
  }

  _prepFog() {
    // foreign land around Nepal: BFS 7 rings out; south of Nepal's column = Indo-Gangetic plain, north = Tibet
    const w = this.w; const seen = new Set(this.qr.keys());
    let frontier = [...this.qr.keys()].map((k) => k.split(',').map(Number));
    const colR = new Map();
    for (let i = 0; i < this.n; i++) {
      const q = w.q[i], r = w.r[i] + w.q[i] / 2; // vertical position in column
      const c = colR.get(q) || [1e9, -1e9]; c[0] = Math.min(c[0], r); c[1] = Math.max(c[1], r); colR.set(q, c);
    }
    const qs = [...colR.keys()].sort((a, b) => a - b);
    this.fog = [];
    for (let ring = 1; ring <= 9; ring++) {
      const next = [];
      for (const [q, r] of frontier) for (const [dq, dr] of NB) {
        const k = (q + dq) + ',' + (r + dr);
        if (seen.has(k)) continue; seen.add(k);
        const qq = q + dq, rr = r + dr;
        let cq = qq; if (!colR.has(cq)) cq = qq < qs[0] ? qs[0] : qs[qs.length - 1];
        const [lo, hi] = colR.get(cq);
        const pos = rr + qq / 2;
        const north = pos > (lo + hi) / 2;
        this.fog.push({ x: 1.5 * this.R * qq, y: SQ3 * this.R * (rr + qq / 2), north, ring, seed: (qq * 73856093) ^ (rr * 19349663) });
        next.push([qq, rr]);
      }
      frontier = next;
    }
  }

  _prepItems() {
    const a = this.app;
    // wonders: spread several in one hex around its centre
    const byHex = new Map();
    for (const wd of a.wonders.wonders) { const k = wd.hex; if (!byHex.has(k)) byHex.set(k, []); byHex.get(k).push(wd); }
    for (const [hexI, list] of byHex) {
      list.forEach((wd, k) => {
        if (list.length === 1 || hexI < 0) { wd.px = wd.x; wd.py = wd.y; return; }
        const ang = (k / list.length) * Math.PI * 2 + 0.5;
        wd.px = this.hx[hexI] + Math.cos(ang) * this.R * 0.55; wd.py = this.hy[hexI] + Math.sin(ang) * this.R * 0.55;
      });
    }
    const rc = new Map();
    for (const it of a.resources.items) {
      const k = rc.get(it.hex) || 0; rc.set(it.hex, k + 1);
      it.px = it.x + this.R * (0.42 - k * 0.42); it.py = it.y - this.R * 0.48;
    }
    this.rtype = Object.fromEntries(a.resources.types.map((t) => [t.id, t]));
    this.provColor = a.world.provinces.map((p) => p.color);
    this.provRgb = this.provColor.map(hex2rgb);
  }

  // ------------------------------------------------------------------ camera
  resize() {
    const r = this.cv.getBoundingClientRect();
    this.W = Math.max(1, r.width); this.H = Math.max(1, r.height);
    this.cv.width = Math.round(this.W * this.dpr); this.cv.height = Math.round(this.H * this.dpr);
    this.cache = null;
  }
  fitScale(b, pad = 30) {
    const ins = this.app.insets ? this.app.insets() : { l: 0, r: 0, t: 0, b: 0 };
    const w = Math.max(60, this.W - ins.l - ins.r - pad * 2), h = Math.max(60, this.H - ins.t - ins.b - pad * 2);
    return Math.min(w / (b.maxx - b.minx), h / (b.maxy - b.miny));
  }
  home(animate = false) {
    const b = this.bounds;
    if (this.W < 100 || this.H < 100) {   // canvas not laid out yet: fit later, never write a bogus camera
      requestAnimationFrame(() => { this.resize?.(); if (this.W >= 100 && this.H >= 100 && !this.touched) this.home(animate); });
      return;
    }
    let s = this.fitScale(b, 12);
    let cx = (b.minx + b.maxx) / 2, cy = (b.miny + b.maxy) / 2;
    if (this.W < 600 && this.W < this.H) { // portrait phone: start on Kathmandu valley + Pokhara
      cx = 40; cy = -60; s = this.W / 260;
    }
    this.homeScale = this.fitScale(b, 12);
    const ins = this.app.insets ? this.app.insets() : { l: 0, r: 0, t: 0, b: 0 };
    cx -= (ins.l - ins.r) / 2 / s; cy -= (ins.b - ins.t) / 2 / s;
    if (animate) this.flyTo(cx, cy, s); else { this.cam = { cx, cy, s }; this.cache = null; this.draw(); this.app.onCamera?.(); }
  }
  clampCam() {
    const c = this.cam, b = this.bounds;
    c.s = Math.max(this.homeScale * 0.6, Math.min(c.s, 160));
    c.cx = Math.max(b.minx, Math.min(b.maxx, c.cx));   // keep the view centre over Nepal
    c.cy = Math.max(b.miny, Math.min(b.maxy, c.cy));
  }
  zoomAt(sx, sy, f) {
    const [wx, wy] = this.toWorld(sx, sy);
    this.cam.s *= f; this.clampCam(); this.touched = true;
    const [nx, ny] = this.toWorld(sx, sy);
    this.cam.cx += wx - nx; this.cam.cy += wy - ny;
    this.draw(); this.rebuildSoon(); this.app.onCamera?.();
  }
  flyTo(x, y, s, dur = 650) {
    const ins = this.app.insets ? this.app.insets() : { l: 0, r: 0, t: 0, b: 0 };
    s = s || this.cam.s;
    s = Math.max(this.homeScale * 0.6, Math.min(s, 160));
    // centre within the free area (not under the docks)
    const tx = x - (ins.l - ins.r) / 2 / s, ty = y - (ins.b - ins.t) / 2 / s;
    const c0 = { ...this.cam }, t0 = performance.now();
    this.touched = true;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) dur = 0;
    cancelAnimationFrame(this._fly);
    const step = (now) => {
      const t = dur ? Math.min(1, (now - t0) / dur) : 1;
      const e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      // zoom in log space, dip out a little for long flights
      const ls = Math.log(c0.s) + (Math.log(s) - Math.log(c0.s)) * e;
      const dist = Math.hypot(tx - c0.cx, ty - c0.cy) * Math.min(c0.s, s) / this.W;
      const dip = Math.min(1.2, dist * 0.6) * Math.sin(Math.PI * e);
      this.cam = { cx: c0.cx + (tx - c0.cx) * e, cy: c0.cy + (ty - c0.cy) * e, s: Math.exp(ls - dip) };
      this.draw();
      if (t < 1) this._fly = requestAnimationFrame(step); else { this.cache = null; this.draw(); this.app.onCamera?.(); }
    };
    this._fly = requestAnimationFrame(step);
  }
  frameHexes(list, maxS = 40) {
    if (!list.length) return;
    let a = 1e9, b = -1e9, c = 1e9, d = -1e9;
    for (const i of list) { a = Math.min(a, this.hx[i]); b = Math.max(b, this.hx[i]); c = Math.min(c, this.hy[i]); d = Math.max(d, this.hy[i]); }
    const s = Math.min(maxS, this.fitScale({ minx: a - this.R * 2, maxx: b + this.R * 2, miny: c - this.R * 2, maxy: d + this.R * 2 }, 40));
    this.flyTo((a + b) / 2, (c + d) / 2, s);
  }

  // ------------------------------------------------------------------ colours
  hexRgb(i) {
    const L = this.app.lens;
    if (!L) return terrainColor(this.w, i);
    const v = L.values[i];
    let c;
    if (v == null) c = NODATA;
    else if (L.format === 'category') {
      const cat = L.categories[v];
      c = cat ? cat._rgb || (cat._rgb = hex2rgb(cat.color)) : NODATA;
      if (L._iso != null && v !== L._iso) c = mix(c, [40, 44, 52], 0.8);
    } else {
      const t = L._t(v);
      c = (L.scale === 'log' && v <= 0) ? ZERO_RGB : rampColor(L._ramp, t);
      if (L._band && (v < L._band[0] || v > L._band[1])) c = mix(mix(c, [128, 128, 128], 0.9), [40, 44, 52], 0.66);
    }
    const k = this.w.shade[i] / 100 * 0.22;
    return k >= 0 ? mix(c, [255, 252, 240], k * 0.6) : mix(c, [10, 10, 20], -k);
  }

  // ------------------------------------------------------------------ drawing
  draw() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => { this._raf = null; this._draw(); });
  }

  _cacheValid() {
    const c = this.cache; if (!c) return false;
    if (c.key !== this.app.cacheKey()) return false;
    const cam = this.cam;
    // view rect in cache px
    const ox = (cam.cx - c.cx) * c.s, oy = -(cam.cy - c.cy) * c.s;
    const sc = cam.s / c.s;
    if (sc > 1.6 || sc < 0.45) return false;
    const halfW = this.W / 2 / sc, halfH = this.H / 2 / sc;
    return Math.abs(ox) + halfW <= c.w / 2 + 1 && Math.abs(oy) + halfH <= c.h / 2 + 1;
  }

  _draw() {
    const ctx = this.ctx, dpr = this.dpr;
    if (!this._cacheValid()) this._buildCache();
    const c = this.cache, cam = this.cam;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = '#1a2230'; ctx.fillRect(0, 0, this.cv.width, this.cv.height);
    const sc = cam.s / c.s;
    // cache centre (c.cx,c.cy) at cache px (c.w/2,c.h/2)
    const [scx, scy] = this.toScreen(c.cx, c.cy);
    ctx.setTransform(dpr * sc, 0, 0, dpr * sc, dpr * (scx - c.w / 2 * sc), dpr * (scy - c.h / 2 * sc));
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(c.canvas, 0, 0, c.w, c.h);
    if (Math.abs(sc - 1) > 0.02) this.rebuildSoon();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this._drawOverlay(ctx);
    this._drawBanners(ctx);
  }

  _buildCache() {
    const started = performance.now();
    const cam = this.cam, m = Math.max(this.W, this.H) * 0.35;
    const w = Math.ceil(this.W + 2 * m), h = Math.ceil(this.H + 2 * m);
    // reuse the offscreen canvas across rebuilds: a fresh one is allocated and initialised for every redraw otherwise,
    // which is expensive exactly when it matters most (art arriving in a burst while the user zooms)
    let cv = this.cache?.canvas || this.cacheCv;
    const dpr = this.dpr;
    if (!cv || cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv = document.createElement('canvas'); cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    }
    this.cacheCv = cv;
    const ctx = cv.getContext('2d');
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const S = cam.s, cx = cam.cx, cy = cam.cy;
    const P = (x, y) => [(x - cx) * S + w / 2, -(y - cy) * S + h / 2];
    const rp = this.R * S;
    const vis = (x, y, pad = rp * 2) => { const [sx, sy] = P(x, y); return sx > -pad && sx < w + pad && sy > -pad && sy < h + pad; };
    const hexPath = (sx, sy, r) => {
      ctx.moveTo(sx + r, sy);
      for (let k = 1; k < 6; k++) ctx.lineTo(sx + r * Math.cos(k * Math.PI / 3), sy - r * Math.sin(k * Math.PI / 3));
      ctx.closePath();
    };
    const app = this.app, W = this.w, L = app.lens, T = app.toggles;

    // background gradient + foreign fog
    const g = ctx.createLinearGradient(0, 0, 0, h);
    g.addColorStop(0, '#26303e'); g.addColorStop(1, '#1a2230');
    ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
    const tilesOn = !L && rp >= TILE_ZOOM;
    for (const f of this.fog) {
      if (!vis(f.x, f.y)) continue;
      const [sx, sy] = P(f.x, f.y);
      const r = rng(f.seed)();
      const base = f.north ? [150, 132, 104] : [118, 136, 92];
      const col = mix(base, [26, 34, 48], Math.min(0.85, 0.25 + f.ring * 0.08 + r * 0.06));
      ctx.beginPath(); hexPath(sx, sy, rp + 0.6); ctx.fillStyle = rgb2css(col); ctx.fill();
      if (rp > 9 && !tilesOn && f.north && f.ring <= 3 && r < 0.5) { // distant Tibetan ranges (flat map)
        ctx.globalAlpha = 0.35; ctx.fillStyle = '#d8d2c6';
        ctx.beginPath(); ctx.moveTo(sx - rp * 0.5, sy + rp * 0.3); ctx.lineTo(sx, sy - rp * 0.35); ctx.lineTo(sx + rp * 0.5, sy + rp * 0.3); ctx.fill();
        ctx.globalAlpha = 1;
      }
    }
    if (tilesOn) { // close zoom: the neighbours get painted ground too (Tibetan plateau north, Indo-Gangetic plain south), fogged by distance, no labels
      const [ox, oy] = P(0, 0), groups = new Map();
      for (const f of this.fog) { if (!vis(f.x, f.y)) continue; const n = foreignTexture(f, this.R); if (!groups.has(n)) groups.set(n, []); groups.get(n).push(f); }
      for (const [n, list] of groups) {
        const pat = texPattern(n);
        if (!pat) continue;
        anchor(pat, ox, oy, S);
        ctx.beginPath();
        for (const f of list) { const [sx, sy] = P(f.x, f.y); hexPath(sx, sy, rp * 1.012); }
        ctx.fillStyle = pat; ctx.fill();
      }
      featherForeign(ctx, this.fog, this.R, P, S, rp, dpr, vis);
      fogOverlay(ctx, this.fog, P, rp, vis);
      drawForeignSprites(ctx, this.fog, P, rp, vis);
    }
    // hex fills
    const visIdx = [];
    for (let i = 0; i < this.n; i++) {
      if (!vis(this.hx[i], this.hy[i])) continue;
      visIdx.push(i);
      const [sx, sy] = P(this.hx[i], this.hy[i]);
      ctx.beginPath(); hexPath(sx, sy, rp + 0.5);
      ctx.fillStyle = rgb2css(this.hexRgb(i)); ctx.fill();
    }
    // painted ground when zoomed in (terrain view): seamless textures anchored in world space, so same-ground hexes flow together
    const useTiles = !L && rp >= TILE_ZOOM;
    // lazy: near the threshold fetch the small twins, once almost there the full-resolution art as well
    if (!L && rp >= TILE_ZOOM * 0.55) warmTiles(rp >= TILE_ZOOM * 0.9);
    if (useTiles) {
      const [ox, oy] = P(0, 0);
      const groups = new Map();
      for (const i of visIdx) { const n = terrainTexture(W, i); if (!groups.has(n)) groups.set(n, []); groups.get(n).push(i); }
      for (const [n, list] of groups) {
        const pat = texPattern(n);
        if (!pat) continue;
        anchor(pat, ox, oy, S);
        ctx.beginPath();
        for (const i of list) { const [sx, sy] = P(this.hx[i], this.hy[i]); hexPath(sx, sy, rp * 1.012); }
        ctx.fillStyle = pat; ctx.fill();
      }
      const texCache = new Map();
      const texOf = (i) => { let n = texCache.get(i); if (n === undefined) { n = terrainTexture(W, i); texCache.set(i, n); } return n; };
      featherGrounds(ctx, W, visIdx, texOf, P, S, rp, dpr, this.hx, this.hy);
    }
    // subtle hex grid at close zoom
    if (rp > 14) {
      ctx.strokeStyle = L ? 'rgba(0,0,0,0.18)' : (useTiles ? 'rgba(40,35,20,0.07)' : 'rgba(40,35,20,0.16)'); ctx.lineWidth = 0.7;
      ctx.beginPath();
      for (const i of visIdx) { const [sx, sy] = P(this.hx[i], this.hy[i]); hexPath(sx, sy, rp); }
      ctx.stroke();
    }
    // protected land wash (terrain view)
    if (!L && T.parks && !useTiles) {
      ctx.save();
      for (const pk of W.parks) {
        ctx.beginPath();
        for (const ring of pk.rings) {
          for (let k = 0; k < ring.length; k += 2) { const [sx, sy] = P(ring[k], ring[k + 1]); k ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy); }
          ctx.closePath();
        }
        ctx.fillStyle = 'rgba(120,200,110,0.13)'; ctx.fill();
        ctx.setLineDash([3, 3]); ctx.lineWidth = rp > 8 ? 1.4 : 0.8; ctx.strokeStyle = 'rgba(170,235,150,0.65)'; ctx.stroke();
      }
      ctx.restore();
    }
    // glyphs
    if (!L && rp >= 6.5 && !useTiles) for (const i of visIdx) { const [sx, sy] = P(this.hx[i], this.hy[i]); drawGlyphs(ctx, W, i, sx, sy, rp); }
    // rivers
    if (T.rivers) {
      const k = Math.max(0.45, Math.min(2.6, rp / 9));
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      const wTex = useTiles ? texPattern('tex_water') : null;
      if (wTex) { // painted river: smoothed course, sandy banks, textured water brightened toward the shallows, light core
        anchor(wTex, ...P(0, 0), S);
        const trace = (ln) => { // curve through the points (two light smoothing passes + quadratic splines) so it meanders instead of zig-zagging
          let q = [];
          for (let j = 0; j < ln.length; j += 2) q.push(P(ln[j], ln[j + 1]));
          for (let pass = 0; pass < 2; pass++) q = q.map((p, i) => (i === 0 || i === q.length - 1) ? p : [(q[i - 1][0] + 2 * p[0] + q[i + 1][0]) / 4, (q[i - 1][1] + 2 * p[1] + q[i + 1][1]) / 4]);
          ctx.beginPath(); ctx.moveTo(q[0][0], q[0][1]);
          for (let i = 1; i < q.length - 1; i++) ctx.quadraticCurveTo(q[i][0], q[i][1], (q[i][0] + q[i + 1][0]) / 2, (q[i][1] + q[i + 1][1]) / 2);
          ctx.lineTo(q[q.length - 1][0], q[q.length - 1][1]);
        };
        const LAYERS = [ // [style, extra width, width factor]
          ['rgba(206,192,146,0.55)', 4.5, 1], ['rgba(25,55,70,0.5)', 1.6, 1], [wTex, 0, 1], ['rgba(80,165,215,0.30)', 0, 1], ['rgba(232,247,255,0.35)', 0, 0.22],
        ];
        for (const [style, extra, f] of LAYERS) {
          ctx.strokeStyle = style;
          for (const rv of W.rivers) {
            const wd = rp * (0.07 + Math.min(0.16, rv.len / 1800));
            ctx.lineWidth = wd * f + extra;
            for (const ln of rv.lines) if (ln.length >= 6) { trace(ln); ctx.stroke(); }
          }
        }
      } else for (const pass of [0, 1]) {
        for (const rv of W.rivers) {
          const wd = (0.55 + Math.min(2.6, rv.len / 140)) * k;
          if (rp < 3 && rv.len < 120) continue;
          ctx.strokeStyle = pass ? (L ? 'rgba(170,215,255,0.7)' : '#5fa8dc') : 'rgba(20,50,90,0.55)';
          ctx.lineWidth = pass ? wd : wd + 1.6;
          for (const ln of rv.lines) {
            ctx.beginPath();
            for (let j = 0; j < ln.length; j += 2) { const [sx, sy] = P(ln[j], ln[j + 1]); j ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy); }
            ctx.stroke();
          }
        }
      }
      // lakes: real OSM outlines once loaded, else the old ellipses
      if (this.lakePoly === undefined && rp >= 6) { // lazy: the outlines are only needed once lakes are big enough to see
        this.lakePoly = null;
        fetch('data/lakes_poly.json').then((r) => r.json()).then((j) => { this.lakePoly = j; this.cache = null; this.draw(); }).catch(() => { this.lakePoly = false; });
      }
      if (this.lakePoly) { drawLakePolys(ctx, this.lakePoly, P, S, rp, wTex, useTiles, vis); if (useTiles) drawLakeSprites(ctx, this.lakePoly, P, rp, vis); }
      else for (const lk of W.lakes) {
        if (!vis(lk.x, lk.y)) continue;
        const r = wTex ? Math.max(rp * 0.3, Math.sqrt(lk.area / Math.PI) * S * 2.2) : Math.max(1.5, Math.sqrt(lk.area / Math.PI) * S * 1.15);
        if (r < 1.6 && rp < 8) continue;
        const [sx, sy] = P(lk.x, lk.y);
        ctx.beginPath(); ctx.ellipse(sx, sy, r * 1.25, r * 0.8, 0.3, 0, 7);
        if (wTex) { // painted lake: sandy shore, textured water brightened toward the shallows, thin dark waterline
          ctx.lineWidth = Math.max(5, rp * 0.1); ctx.strokeStyle = 'rgba(216,205,158,0.6)'; ctx.stroke();
          anchor(wTex, ...P(0, 0), S); ctx.fillStyle = wTex; ctx.fill();
          ctx.fillStyle = lk.type === 'glacial_lake' ? 'rgba(120,215,230,0.42)' : 'rgba(80,165,215,0.32)'; ctx.fill();
          ctx.lineWidth = 1.4; ctx.strokeStyle = 'rgba(25,55,70,0.65)'; ctx.stroke();
        } else {
          ctx.fillStyle = lk.type === 'glacial_lake' ? '#7cc4e4' : '#3d86bd'; ctx.fill();
          ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(220,240,255,0.6)'; ctx.stroke();
        }
      }
    }
    // improvements
    const im = app.improvements;
    const link = (list, style, lw, dash, casing) => {
      if (!list) return;
      ctx.save(); ctx.lineCap = 'round'; ctx.setLineDash(dash || []);
      if (casing) {
        ctx.strokeStyle = casing; ctx.lineWidth = lw + 2; ctx.beginPath();
        for (const [a, b] of list) { const [x1, y1] = P(this.hx[a], this.hy[a]); const [x2, y2] = P(this.hx[b], this.hy[b]); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); }
        ctx.stroke();
      }
      ctx.strokeStyle = style; ctx.lineWidth = lw; ctx.beginPath();
      for (const [a, b] of list) {
        if (!vis(this.hx[a], this.hy[a], w) ) continue;
        const [x1, y1] = P(this.hx[a], this.hy[a]); const [x2, y2] = P(this.hx[b], this.hy[b]); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
      }
      ctx.stroke(); ctx.restore();
    };
    const lk = Math.max(0.6, Math.min(3, rp / 8));
    if (im) {
      if (T.power) link(im.power, 'rgba(255,220,80,0.75)', lk * 0.6, [4, 3]);
      if (T.roads && rp > 7) link(im.roads2, 'rgba(225,200,150,0.75)', lk * 0.6);
      if (T.roads) link(im.roads, '#e6c27a', lk * 1.1, null, 'rgba(60,40,20,0.6)');
      if (T.rail) link(im.rail, '#2b2b2b', lk * 1.2, [5, 3], 'rgba(240,240,230,0.8)');
      if (T.treks) link(im.treks, 'rgba(255,245,215,0.9)', lk * 0.7, [1.5, 3.5]);
    }
    // borders: district dashed, province thick coloured band inside, national outline
    const edge = (i, k, inset) => {
      const [sx, sy] = P(this.hx[i], this.hy[i]);
      const r = rp - inset;
      const a0 = k * Math.PI / 3, a1 = (k + 1) * Math.PI / 3;
      ctx.moveTo(sx + r * Math.cos(a0), sy - r * Math.sin(a0)); ctx.lineTo(sx + r * Math.cos(a1), sy - r * Math.sin(a1));
    };
    if (T.districts && rp > 2.5) {
      ctx.save(); ctx.setLineDash(rp > 8 ? [4, 3] : [2, 2]); ctx.lineWidth = rp > 8 ? 1.1 : 0.7;
      ctx.strokeStyle = L ? 'rgba(255,255,255,0.45)' : 'rgba(40,30,20,0.55)'; ctx.beginPath();
      for (const [i, k] of this.distEdges) if (vis(this.hx[i], this.hy[i])) edge(i, k, 0);
      ctx.stroke(); ctx.restore();
    }
    const band = Math.max(1.5, Math.min(5, rp * 0.16));
    for (const list of [this.provEdges, this.natEdges]) {
      for (let p = 0; p < 7; p++) {
        ctx.beginPath();
        for (const [i, k] of list) if (W.prov[i] === p && vis(this.hx[i], this.hy[i])) edge(i, k, band / 2);
        ctx.lineWidth = band; ctx.strokeStyle = this.provColor[p]; ctx.globalAlpha = 0.9; ctx.stroke(); ctx.globalAlpha = 1;
      }
    }
    ctx.beginPath(); for (const [i, k] of this.natEdges) if (vis(this.hx[i], this.hy[i])) edge(i, k, 0);
    ctx.lineWidth = Math.max(1.2, band * 0.45); ctx.strokeStyle = '#f0d58a'; ctx.stroke();
    ctx.beginPath(); for (const [i, k] of this.provEdges) if (vis(this.hx[i], this.hy[i])) edge(i, k, 0);
    ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(20,16,10,0.75)'; ctx.stroke();

    // city tiles / painted sprites
    if (useTiles) {
      if (!this.sprites) this.sprites = buildSprites(app, W, this.hx, this.hy);
      drawSprites(ctx, this.sprites, this.hx, this.hy, P, rp, vis);
    } else if (!L || rp > 10) {
      for (const c of app.cities) {
        if (!c.urban && rp < 16) continue;
        if (!vis(c.x, c.y)) continue;
        const [sx, sy] = P(c.x, c.y);
        drawCityTile(ctx, c, sx, sy, rp, this.provColor[c.p]);
      }
    }
    // markers
    if (T.markers) {
      for (const mk of im?.markers || []) {
        if (!markerShown(mk, rp, L)) continue;
        if (!vis(mk.x, mk.y)) continue;
        const [sx, sy] = P(mk.x, mk.y);
        drawMarker(ctx, mk, sx, sy, rp);
      }
    }
    // resources
    if (T.resources && rp >= 8) {
      for (const it of app.resources.items) {
        if (!vis(it.px, it.py)) continue;
        const t = this.rtype[it.type];
        const [sx, sy] = P(it.px, it.py);
        const ring = t.class === 'strategic' ? '#7fd3ff' : t.class === 'luxury' ? '#e7a0ff' : '#cfe28a';
        medallion(ctx, sx, sy, Math.min(11, rp * 0.24), t.icon, ring, 'rgba(30,26,20,0.88)');
      }
    }
    // wonders
    if (T.wonders) {
      for (const wd of app.wonders.wonders) {
        if (!wonderShown(wd, rp)) continue;
        if (!vis(wd.px, wd.py)) continue;
        const [sx, sy] = P(wd.px, wd.py);
        const r = Math.max(7, Math.min(15, rp * 0.36)) * (wd.rank === 1 && wd.rule === 'eight_thousander' ? 1.25 : 1);
        medallion(ctx, sx, sy, r, WONDER_EMOJI[wd.motif] || '★', '#f0c75e', 'rgba(70,30,20,0.92)', true);
        if (rp > 22) {
          ctx.font = '600 10px Cinzel, Georgia, serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
          ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(15,12,8,0.85)'; ctx.strokeText(wd.name, sx, sy + r + 2);
          ctx.fillStyle = '#ffe7a6'; ctx.fillText(wd.name, sx, sy + r + 2);
        }
      }
    }
    // tile yields
    if (T.yields && rp >= 30) {
      const Y = [['food', '#7fbf3f'], ['prod', '#d9823b'], ['gold', '#f2c94c'], ['sci', '#4fa3e0'], ['cult', '#b07ce0'], ['faith', '#e0a24f']];
      for (const i of visIdx) {
        const [sx, sy] = P(this.hx[i], this.hy[i]);
        let x = sx - rp * 0.55; const y = sy + rp * 0.62;
        for (const [k, col] of Y) {
          const v = W.tile[k][i]; if (!v) continue;
          ctx.beginPath(); ctx.arc(x, y, rp * 0.085, 0, 7); ctx.fillStyle = col; ctx.fill();
          ctx.lineWidth = 1; ctx.strokeStyle = '#1b1a17'; ctx.stroke();
          ctx.font = `700 ${Math.round(rp * 0.12)}px system-ui`; ctx.fillStyle = '#111'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
          ctx.fillText(v, x, y + 0.5);
          x += rp * 0.22;
        }
      }
    }
    // district names at mid zoom
    if (T.labels && rp > 3.2 && rp < 26) {
      ctx.font = `600 ${rp > 10 ? 12 : 10}px Cinzel, Georgia, serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      for (const d of W.districts) {
        if (!vis(d.x, d.y)) continue;
        const [sx, sy] = P(d.x, d.y);
        ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(10,10,10,0.55)'; ctx.strokeText(d.name, sx, sy + rp * 0.9);
        ctx.fillStyle = 'rgba(255,248,225,0.85)'; ctx.fillText(d.name, sx, sy + rp * 0.9);
      }
    }
    if (T.labels && rp <= 3.2) {
      ctx.font = '700 13px Cinzel, Georgia, serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      W.provinces.forEach((p, k) => {
        const [sx, sy] = P(p.x, p.y);
        ctx.lineWidth = 4; ctx.strokeStyle = 'rgba(10,10,10,0.6)'; ctx.strokeText(p.name.toUpperCase(), sx, sy + 26);
        ctx.fillStyle = this.provColor[k]; ctx.fillText(p.name.toUpperCase(), sx, sy + 26);
      });
    }
    this.cache = { canvas: cv, w, h, cx, cy, s: S, key: app.cacheKey() };
    this.cacheCv = cv;
    this.lastBuild = performance.now() - started; // read by main.js to pace art-triggered redraws
  }

  // ------------------------------------------------------------------ overlays
  _hexPathW(path, i, scale = 1) {
    const R = this.R * scale, x = this.hx[i], y = this.hy[i];
    path.moveTo(x + R, y);
    for (let k = 1; k < 6; k++) path.lineTo(x + R * Math.cos(k * Math.PI / 3), y + R * Math.sin(k * Math.PI / 3));
    path.closePath();
  }
  setHighlight(hexes, opts = {}) {
    if (!hexes || !hexes.length) { this.highlight = null; this.draw(); return; }
    const set = new Set(hexes);
    const inP = new Path2D(), outP = new Path2D();
    for (let i = 0; i < this.n; i++) this._hexPathW(set.has(i) ? inP : outP, i, 1.01);
    // outline edges
    const edges = new Path2D();
    for (const i of set) for (let k = 0; k < 6; k++) {
      const j = this.nbr(i, k);
      if (j >= 0 && set.has(j)) continue;
      const a0 = k * Math.PI / 3, a1 = (k + 1) * Math.PI / 3;
      edges.moveTo(this.hx[i] + this.R * Math.cos(a0), this.hy[i] + this.R * Math.sin(a0));
      edges.lineTo(this.hx[i] + this.R * Math.cos(a1), this.hy[i] + this.R * Math.sin(a1));
    }
    this.highlight = { set, inP, outP, edges, color: opts.color || '#ffd96b', dim: opts.dim !== false, t0: performance.now() };
    this.draw();
  }
  setMarks(points) { this.marks = points; this.draw(); } // [{x,y,r,color}] bubbles from advisors/explorer

  _worldTransform(ctx) {
    const c = this.cam, d = this.dpr;
    ctx.setTransform(d * c.s, 0, 0, -d * c.s, d * (this.W / 2 - c.cx * c.s), d * (this.H / 2 + c.cy * c.s));
  }

  _drawOverlay(ctx) {
    const hl = this.highlight;
    if (hl) {
      ctx.save(); this._worldTransform(ctx);
      if (hl.dim) { ctx.fillStyle = 'rgba(8,10,18,0.55)'; ctx.fill(hl.outP); }
      ctx.lineWidth = 2.6 / this.cam.s; ctx.strokeStyle = 'rgba(0,0,0,0.7)'; ctx.stroke(hl.edges);
      ctx.lineWidth = 1.6 / this.cam.s; ctx.strokeStyle = hl.color; ctx.stroke(hl.edges);
      ctx.restore();
    }
    if (this.marks) {
      for (const m of this.marks) {
        const [sx, sy] = this.toScreen(m.x, m.y);
        ctx.beginPath(); ctx.arc(sx, sy, m.r || 6, 0, 7);
        ctx.fillStyle = m.fill || 'rgba(255,217,107,0.35)'; ctx.fill();
        ctx.lineWidth = 1.5; ctx.strokeStyle = m.color || '#ffd96b'; ctx.stroke();
      }
    }
    const sel = this.app.selection;
    const outline = (i, col, lw) => {
      const p = new Path2D(); this._hexPathW(p, i);
      ctx.save(); this._worldTransform(ctx);
      ctx.lineWidth = (lw + 2) / this.cam.s; ctx.strokeStyle = 'rgba(0,0,0,0.6)'; ctx.stroke(p);
      ctx.lineWidth = lw / this.cam.s; ctx.strokeStyle = col; ctx.stroke(p); ctx.restore();
    };
    if (sel && sel.hex != null && sel.hex >= 0) outline(sel.hex, '#ffffff', 2.4);
    if (this.hover >= 0) outline(this.hover, 'rgba(255,235,170,0.95)', 1.6);
  }

  _drawBanners(ctx) {
    const app = this.app, rp = this.rpx;
    this.banners = [];
    if (!app.toggles.banners) return;
    const sel = app.selection?.city, hov = this.hoverCity;
    let minPop = rp < 2.6 ? 300000 : rp < 4 ? 150000 : rp < 7 ? 60000 : rp < 12 ? 25000 : rp < 22 ? 0 : 0;
    const budget = Math.round(this.W * this.H / (rp < 6 ? 9000 : 5200));
    const cand = [];
    if (sel) cand.push(sel); if (hov && hov !== sel) cand.push(hov);
    for (const c of app.cities) {
      if (c === sel || c === hov) continue;
      if (c.urban ? c.pop < minPop : rp < 22) continue;
      if (!c.urban && c.pop < 0) continue;
      cand.push(c);
      if (cand.length > budget * 3) break;
    }
    const placed = [];
    let count = 0;
    for (const c of cand) {
      const [sx, sy] = this.toScreen(c.x, c.y);
      if (sx < -80 || sx > this.W + 80 || sy < -40 || sy > this.H + 60) continue;
      const compact = !c.urban || (rp < 3.2 && c !== sel && c !== hov && !c.capital && c.pop < 200000);
      const m = measureBanner(ctx, c, compact);
      const box = { x: sx - m.w / 2 - 2, y: sy - m.h - 8, w: m.w + 4, h: m.h + 8 };
      if (c !== sel && c !== hov && placed.some((b) => b.x < box.x + box.w && box.x < b.x + b.w && b.y < box.y + box.h && box.y < b.y + b.h)) continue;
      placed.push(box);
      const st = c === sel ? 'sel' : c === hov ? 'hov' : null;
      const yAnchor = sy - Math.min(10, rp * 0.3);
      const r = drawBanner(ctx, c, sx, yAnchor, m, this.provColor[c.p], st, compact);
      this.banners.push({ c, ...r });
      if (++count > budget) break;
    }
  }

  // ------------------------------------------------------------------ hit testing
  pick(sx, sy) {
    for (let k = this.banners.length - 1; k >= 0; k--) {
      const b = this.banners[k];
      if (sx >= b.x && sx <= b.x + b.w && sy >= b.y && sy <= b.y + b.h) return { kind: 'city', city: b.c };
    }
    const rp = this.rpx, T = this.app.toggles;
    if (T.wonders) for (const wd of this.app.wonders.wonders) {
      const [x, y] = this.toScreen(wd.px, wd.py);
      if (wonderShown(wd, rp) && Math.hypot(x - sx, y - sy) < Math.max(8, Math.min(15, rp * 0.36))) return { kind: 'wonder', item: wd };
    }
    if (T.resources && rp >= 8) for (const it of this.app.resources.items) {
      const [x, y] = this.toScreen(it.px, it.py);
      if (Math.hypot(x - sx, y - sy) < Math.min(11, rp * 0.24) + 1) return { kind: 'resource', item: it };
    }
    if (T.markers) for (const mk of this.app.improvements?.markers || []) {
      if (mk.k === 'quake' || !markerShown(mk, rp, this.app.lens)) continue;
      const [x, y] = this.toScreen(mk.x, mk.y);
      if (Math.hypot(x - sx, y - sy) < 6) return { kind: 'marker', item: mk };
    }
    const [wx, wy] = this.toWorld(sx, sy);
    const i = this.hexAt(wx, wy);
    return i >= 0 ? { kind: 'hex', hex: i } : null;
  }

  // ------------------------------------------------------------------ input
  _bindInput() {
    const cv = this.cv;
    const ptrs = new Map();
    let drag = null, moved = 0, pinch = null, lastTap = 0;
    cv.addEventListener('pointerdown', (e) => {
      cv.setPointerCapture(e.pointerId); this.touched = true;
      ptrs.set(e.pointerId, [e.offsetX, e.offsetY]);
      moved = 0;
      if (ptrs.size === 1) drag = { x: e.offsetX, y: e.offsetY, cx: this.cam.cx, cy: this.cam.cy };
      if (ptrs.size === 2) {
        const [a, b] = [...ptrs.values()];
        pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), s: this.cam.s, mx: (a[0] + b[0]) / 2, my: (a[1] + b[1]) / 2, cam: { ...this.cam } };
        drag = null;
      }
    });
    cv.addEventListener('pointermove', (e) => {
      if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, [e.offsetX, e.offsetY]);
      if (pinch && ptrs.size === 2) {
        const [a, b] = [...ptrs.values()];
        const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
        this.cam = { ...pinch.cam };
        const [wx, wy] = this.toWorld(pinch.mx, pinch.my);
        this.cam.s = pinch.s * d / pinch.d; this.clampCam();
        this.cam.cx = wx - (mx - this.W / 2) / this.cam.s; this.cam.cy = wy + (my - this.H / 2) / this.cam.s;
        moved += 10; this.draw(); return;
      }
      if (drag) {
        const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
        moved = Math.max(moved, Math.hypot(dx, dy));
        if (moved > 4) {
          this.cam.cx = drag.cx - dx / this.cam.s; this.cam.cy = drag.cy + dy / this.cam.s; this.clampCam();
          cv.style.cursor = 'grabbing'; this.draw();
        }
        return;
      }
      if (e.pointerType === 'mouse') this._hoverAt(e.offsetX, e.offsetY, e.clientX, e.clientY);
    });
    const up = (e) => {
      const wasDrag = moved > 4;
      ptrs.delete(e.pointerId);
      if (ptrs.size < 2) pinch = null;
      if (ptrs.size === 0) {
        cv.style.cursor = '';
        if (drag && !wasDrag && e.type === 'pointerup') {
          const now = performance.now();
          if (now - lastTap < 300) { this.zoomAt(e.offsetX, e.offsetY, 2); lastTap = 0; }
          else { lastTap = now; const p = this.pick(e.offsetX, e.offsetY); this.app.onPick(p, e); }
        }
        if (wasDrag) { this.rebuildSoon(); this.app.onCamera?.(); }
        drag = null;
      }
    };
    cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
    cv.addEventListener('pointerleave', () => { if (this.hover >= 0 || this.hoverCity) { this.hover = -1; this.hoverCity = null; this.app.onHover(null); this.draw(); } });
    cv.addEventListener('wheel', (e) => {
      e.preventDefault();
      const f = Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0018));
      this.zoomAt(e.offsetX, e.offsetY, f);
    }, { passive: false });
    cv.addEventListener('dblclick', (e) => e.preventDefault());
  }

  _hoverAt(sx, sy, cx, cy) {
    const p = this.pick(sx, sy);
    const hex = p?.kind === 'hex' ? p.hex : (() => { const [wx, wy] = this.toWorld(sx, sy); return this.hexAt(wx, wy); })();
    const city = p?.kind === 'city' ? p.city : null;
    if (hex !== this.hover || city !== this.hoverCity || p?.item !== this.hoverItem) {
      this.hover = hex; this.hoverCity = city; this.hoverItem = p?.item;
      this.draw();
    }
    this.app.onHover(p, cx, cy, hex);
  }
}

function drawMarker(ctx, mk, sx, sy, rp) {
  ctx.save();
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  switch (mk.k) {
    case 'airport': {
      const r = mk.major ? 8 : 5.5;
      ctx.beginPath(); ctx.arc(sx, sy, r, 0, 7); ctx.fillStyle = mk.major ? '#1f3a5c' : 'rgba(31,58,92,0.85)'; ctx.fill();
      ctx.lineWidth = 1.2; ctx.strokeStyle = '#cfe3ff'; ctx.stroke();
      if (!drawIcon(ctx, 'airport', sx, sy, r * 1.5)) { ctx.fillStyle = '#fff'; ctx.font = `${Math.round(r * 1.3)}px system-ui`; ctx.fillText('✈', sx, sy + 0.5); }
      break;
    }
    case 'hydro': case 'hydro_uc': {
      const r = Math.max(3.5, Math.min(9, 2 + Math.sqrt(mk.mw || 1) * 0.45));
      ctx.beginPath(); ctx.moveTo(sx, sy - r); ctx.lineTo(sx + r, sy); ctx.lineTo(sx, sy + r); ctx.lineTo(sx - r, sy); ctx.closePath();
      ctx.fillStyle = mk.k === 'hydro' ? '#1aa6d8' : 'rgba(26,166,216,0.25)'; ctx.fill();
      ctx.lineWidth = 1.2; ctx.strokeStyle = mk.k === 'hydro' ? '#e9fbff' : '#7fd3ff';
      if (mk.k === 'hydro_uc') ctx.setLineDash([2, 2]);
      ctx.stroke();
      break;
    }
    case 'dryport':
      ctx.fillStyle = '#8b5a2b'; ctx.strokeStyle = '#f3d9a8'; ctx.lineWidth = 1.2;
      ctx.fillRect(sx - 5, sy - 4, 10, 8); ctx.strokeRect(sx - 5, sy - 4, 10, 8); break;
    case 'border':
      ctx.fillStyle = '#c0392b'; ctx.beginPath(); ctx.arc(sx, sy, 2.6, 0, 7); ctx.fill(); break;
    case 'peak': {
      ctx.fillStyle = '#fff'; ctx.strokeStyle = '#2a2a2a'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(sx, sy - 5); ctx.lineTo(sx + 4.5, sy + 3); ctx.lineTo(sx - 4.5, sy + 3); ctx.closePath(); ctx.fill(); ctx.stroke();
      if (rp > 20 && (mk.h >= 7800 || rp > 42)) {
        ctx.font = '600 10px system-ui'; ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(0,0,0,0.7)';
        const t = `${mk.name} ${mk.h ? (mk.h / 1000).toFixed(2) + 'k' : ''}`;
        ctx.strokeText(t, sx, sy + 11); ctx.fillStyle = '#fff'; ctx.fillText(t, sx, sy + 11);
      }
      break;
    }
    case 'glof':
      ctx.beginPath(); ctx.arc(sx, sy, 4, 0, 7); ctx.fillStyle = '#9fe3ff'; ctx.fill();
      ctx.lineWidth = 1.5; ctx.strokeStyle = '#e0453a'; ctx.stroke(); break;
    case 'quake': {
      const r = Math.max(2, (mk.mag - 4.5) * 3.2);
      ctx.beginPath(); ctx.arc(sx, sy, r, 0, 7); ctx.fillStyle = 'rgba(255,90,60,0.25)'; ctx.fill();
      ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(255,200,160,0.9)'; ctx.stroke(); break;
    }
  }
  ctx.restore();
}
