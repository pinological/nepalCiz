// viewer.js - Nepal Civ 3D: a real-relief terrain drawn on the GPU (height map -> vertex shader), the 2D map's lenses draped on top,
// cities / wonders as markers with place names, click the land for details.
// Data: ../data/*.json (shared with the 2D map) + data/height.png, data/color.webp, data/meta.json (made by pipeline/terrain3d.py).
import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';
import { hex2rgb, rampColor } from '../js/util.js';
import { initUI } from './app3d.js';

const $ = (s) => document.querySelector(s);
const touch = matchMedia('(pointer: coarse)').matches;
const bar = $('#ld-fill'), msg = $('#ld-msg');
const step = (t, p) => { msg.textContent = t; bar.style.width = p + '%'; };
const fail = (t) => { msg.textContent = t; msg.style.color = '#ffb4a8'; throw new Error(t); };

// ------------------------------------------------------------------------------------------------ load
step('Reading the map data…', 8);
const J = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(u + ' ' + r.status); return r.json(); });
const loadImg = (u) => new Promise((res, rej) => { const im = new Image(); im.onload = () => res(im); im.onerror = () => rej(new Error('missing ' + u)); im.src = u; });
let meta, W, lensData, citiesData, wonders, resources, nation;
try {
  [meta, W, lensData, citiesData, wonders, resources, nation] = await Promise.all([J('data/meta.json'), J('../data/world.json'), J('../data/lenses.json'), J('../data/cities.json'), J('../data/wonders.json'), J('../data/resources.json'), J('../data/nation.json')]);
} catch (e) { fail('3D terrain files not found yet (' + e.message + '). Run pipeline/terrain3d.py'); }
step('Elevation…', 30);
let heightImg, colorImg;
try { [heightImg, colorImg] = await Promise.all([loadImg('data/height.png'), loadImg('data/color.webp')]); } catch (e) { fail(e.message); }
step('Shaping the mountains…', 60);

const { xmin, xmax, ymin, ymax, heightW: HW, heightH: HH, hMin, hMax } = meta;
const KMX = xmax - xmin, KMY = ymax - ymin;

// CPU copy of the height map (for markers, picking, selection outline): metres
const HM = (() => {
  const cv = document.createElement('canvas'); cv.width = HW; cv.height = HH;
  const cx = cv.getContext('2d', { willReadFrequently: true }); cx.drawImage(heightImg, 0, 0);
  const d = cx.getImageData(0, 0, HW, HH).data, out = new Float32Array(HW * HH), k = (hMax - hMin) / 65535;
  for (let i = 0; i < out.length; i++) out[i] = (d[i * 4] * 256 + d[i * 4 + 1]) * k + hMin;
  return out;
})();
// terrain height in km at world km (x east, y north), bilinear
function heightKm(x, y) {
  const fx = Math.min(HW - 1.001, Math.max(0, (x - xmin) / KMX * HW - 0.5)), fy = Math.min(HH - 1.001, Math.max(0, (ymax - y) / KMY * HH - 0.5));
  const i = Math.floor(fx), j = Math.floor(fy), tx = fx - i, ty = fy - j, o = j * HW + i;
  return ((HM[o] * (1 - tx) + HM[o + 1] * tx) * (1 - ty) + (HM[o + HW] * (1 - tx) + HM[o + HW + 1] * tx) * ty) / 1000;
}

// ------------------------------------------------------------------------------------------------ hex grid maths (same as the 2D map)
const R = W.grid.R, SQ3 = Math.sqrt(3), N = W.n;
const hx = new Float32Array(N), hy = new Float32Array(N);
const hexKey = (q, r) => q * 100000 + r;
const qrMap = new Map();
for (let i = 0; i < N; i++) { hx[i] = 1.5 * R * W.q[i]; hy[i] = SQ3 * R * (W.r[i] + W.q[i] / 2); qrMap.set(hexKey(W.q[i], W.r[i]), i); }
function hexAt(x, y) {
  const q = x / (1.5 * R), r = y / (SQ3 * R) - q / 2, s = -q - r;
  let rq = Math.round(q), rr = Math.round(r), rs = Math.round(s);
  const dq = Math.abs(rq - q), dr = Math.abs(rr - r), ds = Math.abs(rs - s);
  if (dq > dr && dq > ds) rq = -rr - rs; else if (dr > ds) rr = -rq - rs;
  const i = qrMap.get(hexKey(rq, rr));
  return i == null ? -1 : i;
}
let cx0 = 0, cy0 = 0; for (let i = 0; i < N; i++) { cx0 += hx[i]; cy0 += hy[i]; } cx0 /= N; cy0 /= N;

// ------------------------------------------------------------------------------------------------ renderer / camera
const canvas = $('#gl');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance', alpha: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, touch ? 1.5 : 1.75));
renderer.setClearColor(0x000000, 0);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, innerWidth / innerHeight, 0.4, 5000);
const target0 = new THREE.Vector3(cx0, 0.5, -cy0), portrait = innerWidth / innerHeight < 1,
  // landscape: from the south, tilted; portrait: from the west looking east, so Nepal's long axis runs up the screen
  cam0 = target0.clone().add(portrait ? new THREE.Vector3(-760, 820, 0) : new THREE.Vector3(0, 560, 560));
camera.position.copy(cam0);
const controls = new OrbitControls(camera, canvas);
Object.assign(controls, { enableDamping: true, dampingFactor: 0.09, minDistance: 5, maxDistance: 1600, maxPolarAngle: 1.45, screenSpacePanning: false, zoomToCursor: true, rotateSpeed: 0.7, autoRotateSpeed: 0.45 });
controls.target.copy(target0);
let dirty = true; const need = () => { dirty = true; };
controls.addEventListener('change', need);

// ------------------------------------------------------------------------------------------------ terrain
const mkTex = (img, { nearest = false, mip = true } = {}) => {
  const t = new THREE.Texture(img);
  t.flipY = false; t.colorSpace = THREE.NoColorSpace; t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping;
  if (nearest) { t.minFilter = t.magFilter = THREE.NearestFilter; t.generateMipmaps = false; }
  else { t.minFilter = mip ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; t.magFilter = THREE.LinearFilter; t.anisotropy = renderer.capabilities.getMaxAnisotropy(); }
  t.needsUpdate = true; return t;
};
const heightTex = mkTex(heightImg, { nearest: true }), colorTex = mkTex(colorImg);

// overlay canvas: lens colours, hex grid and borders, in the same extent as the terrain
const OW = touch ? 2048 : 3072, OH = Math.round(OW * KMY / KMX);
const overlay = document.createElement('canvas'); overlay.width = OW; overlay.height = OH;
const octx = overlay.getContext('2d');
const lensTex = new THREE.CanvasTexture(overlay);
lensTex.flipY = false; lensTex.colorSpace = THREE.NoColorSpace; lensTex.anisotropy = renderer.capabilities.getMaxAnisotropy();

const VE0 = 2.2;
const uniforms = {
  uHeight: { value: heightTex }, uColor: { value: colorTex }, uLens: { value: lensTex },
  uTexel: { value: new THREE.Vector2(1 / HW, 1 / HH) }, uKm: { value: new THREE.Vector2(KMX, KMY) },
  uVE: { value: VE0 }, uHMin: { value: hMin }, uHMax: { value: hMax },
  uSun: { value: new THREE.Vector3(-0.5, 0.72, -0.48).normalize() }, uFogColor: { value: new THREE.Color(0xb9c9d6) }, uFogK: { value: 1 / 1700 }, uLensK: { value: 0.78 },
};
const vert = `
uniform sampler2D uHeight; uniform vec2 uTexel, uKm; uniform float uVE, uHMin, uHMax;
varying vec2 vUv; varying vec3 vWorld; varying vec3 vN; varying float vH;
float H(vec2 uv) { vec3 c = texture2D(uHeight, uv).rgb * 255.0; return ((c.r * 256.0 + c.g) / 65535.0 * (uHMax - uHMin) + uHMin) * 0.001; }
void main() {
  vUv = uv;
  float h = H(uv);
  float hl = H(uv - vec2(uTexel.x, 0.0)), hr = H(uv + vec2(uTexel.x, 0.0)), hu = H(uv - vec2(0.0, uTexel.y)), hd = H(uv + vec2(0.0, uTexel.y));
  float kx = uKm.x * uTexel.x * 2.0, kz = uKm.y * uTexel.y * 2.0;
  vN = normalize(vec3(-(hr - hl) / kx * uVE, 1.0, -(hd - hu) / kz * uVE));
  vH = h;
  vec3 p = vec3(position.x, h * uVE, position.z);
  vWorld = p;
  gl_Position = projectionMatrix * viewMatrix * vec4(p, 1.0);
}`;
const frag = `
uniform sampler2D uColor, uLens; uniform vec3 uSun, uFogColor; uniform float uFogK, uLensK;
varying vec2 vUv; varying vec3 vWorld; varying vec3 vN; varying float vH;
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float vnoise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f); return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y); }
void main() {
  vec3 base = texture2D(uColor, vUv).rgb;
  vec3 g = base;
  vec4 l = texture2D(uLens, vUv);
  g = mix(g, l.rgb / max(l.a, 0.001), clamp(l.a * uLensK, 0.0, 1.0) * step(0.004, l.a));
  float d = distance(cameraPosition, vWorld);
  float wm = smoothstep(0.05, 0.13, base.b - max(base.r, base.g * 0.92));          // blue-dominant ground = water
  vec3 n = normalize(vN);
  float near = 1.0 - smoothstep(25.0, 150.0, d);                                   // fine detail only when close
  vec2 wp = vWorld.xz;
  float det = 0.5 * vnoise(wp * 3.0) + 0.3 * vnoise(wp * 9.0) + 0.2 * vnoise(wp * 27.0);
  n = normalize(n + near * 0.30 * vec3(vnoise(wp * 7.0 + 1.7) - 0.5, 0.0, vnoise(wp * 7.0 + 9.3) - 0.5) * (1.0 - wm));
  g *= 1.0 + (det - 0.5) * 0.36 * near * (1.0 - wm);
  n = normalize(mix(n, vec3(0.0, 1.0, 0.0), wm));                                   // lakes are flat
  float diff = max(dot(n, uSun), 0.0);
  float light = 0.34 + 0.82 * diff + 0.10 * n.y;
  vec3 c = g * light;
  vec3 V = normalize(cameraPosition - vWorld);
  float spec = pow(max(dot(reflect(-uSun, n), V), 0.0), 55.0);
  c += vec3(1.0, 0.95, 0.82) * spec * 0.6 * wm;                                     // sun glint on water
  c = mix(c, c * vec3(0.78, 0.9, 1.04), wm * 0.5);
  float f = 1.0 - exp(-pow(d * uFogK, 1.5));
  c = mix(c, uFogColor, clamp(f, 0.0, 0.92));
  float e = min(min(vUv.x, 1.0 - vUv.x), min(vUv.y, 1.0 - vUv.y));
  c = mix(uFogColor, c, smoothstep(0.0, 0.09, e)); // dissolve into the haze at the map edge instead of a hard slab
  gl_FragColor = vec4(c, 1.0);
}`;
const terrainMat = new THREE.ShaderMaterial({ uniforms, vertexShader: vert, fragmentShader: frag });
const step_ = touch ? 3 : 2;
const nx = Math.floor((HW - 1) / step_), ny = Math.floor((HH - 1) / step_);
{
  const pos = new Float32Array((nx + 1) * (ny + 1) * 3), uv = new Float32Array((nx + 1) * (ny + 1) * 2), idx = new Uint32Array(nx * ny * 6);
  let p = 0, q = 0;
  for (let j = 0; j <= ny; j++) {
    const row = Math.min(HH - 1, j * step_), v = (row + 0.5) / HH, yw = ymax - v * KMY;
    for (let i = 0; i <= nx; i++) {
      const col = Math.min(HW - 1, i * step_), u = (col + 0.5) / HW;
      pos[p++] = xmin + u * KMX; pos[p++] = 0; pos[p++] = -yw; uv[q++] = u; uv[q++] = v;
    }
  }
  let k = 0;
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const a = j * (nx + 1) + i, b = a + 1, c = a + nx + 1, d = c + 1;
    idx[k++] = a; idx[k++] = c; idx[k++] = b; idx[k++] = b; idx[k++] = c; idx[k++] = d;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3)); geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); geo.setIndex(new THREE.BufferAttribute(idx, 1));
  geo.boundingSphere = new THREE.Sphere(new THREE.Vector3((xmin + xmax) / 2, 10, -(ymin + ymax) / 2), Math.hypot(KMX, KMY));
  const mesh = new THREE.Mesh(geo, terrainMat); mesh.frustumCulled = false; scene.add(mesh);
}
step('Painting the land…', 80);

// ------------------------------------------------------------------------------------------------ overlay: lens + grid + borders
const lensById = new Map(lensData.lenses.map((l) => [l.id, l]));
const NODATA = [92, 96, 104], ZERO = [58, 62, 72];
function prep(L) {
  if (L._ready) return L; L._ready = true;
  if (L.format === 'category') return L;
  L._ramp = (L.ramp || []).map(hex2rgb);
  const [a, b] = L.domain;
  if (L.scale === 'log') { const la = Math.log(Math.max(a, 1e-6)), lb = Math.log(Math.max(b, a * 1.0001, 1e-6)); L._t = (v) => (v <= 0 ? 0 : (Math.log(v) - la) / (lb - la)); }
  else L._t = (v) => (v - a) / ((b - a) || 1);
  return L;
}
function lensRgb(L, i) {
  const v = L.values[i];
  if (v == null) return NODATA;
  if (L.format === 'category') { const c = L.categories[v]; return c ? (c._rgb || (c._rgb = hex2rgb(c.color))) : NODATA; }
  return (L.scale === 'log' && v <= 0) ? ZERO : rampColor(L._ramp, L._t(v));
}
// national / province border segments (world km), found from missing / different neighbours
const natSeg = [], provSeg = [];
for (let i = 0; i < N; i++) {
  for (let k = 0; k < 6; k++) {
    const a0 = k * Math.PI / 3, a1 = (k + 1) * Math.PI / 3, am = a0 + Math.PI / 6;
    const j = hexAt(hx[i] + SQ3 * R * Math.cos(am), hy[i] + SQ3 * R * Math.sin(am));
    const seg = [hx[i] + R * Math.cos(a0), hy[i] + R * Math.sin(a0), hx[i] + R * Math.cos(a1), hy[i] + R * Math.sin(a1)];
    if (j < 0) natSeg.push(seg); else if (j > i && W.prov[j] !== W.prov[i]) provSeg.push(seg);
  }
}
const toPx = (x, y) => [(x - xmin) / KMX * OW, (ymax - y) / KMY * OH];
const state = { lens: null, borders: true, grid: false, labels: true };
function drawOverlay() {
  octx.clearRect(0, 0, OW, OH);
  const L = state.lens;
  if (L) {
    for (let i = 0; i < N; i++) {
      const c = lensRgb(L, i);
      octx.fillStyle = `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`;
      octx.beginPath();
      for (let k = 0; k < 6; k++) { const a = k * Math.PI / 3, [px, py] = toPx(hx[i] + R * 1.01 * Math.cos(a), hy[i] + R * 1.01 * Math.sin(a)); k ? octx.lineTo(px, py) : octx.moveTo(px, py); }
      octx.closePath(); octx.fill();
    }
  }
  if (state.grid) {
    octx.strokeStyle = L ? 'rgba(0,0,0,0.28)' : 'rgba(255,255,255,0.22)'; octx.lineWidth = 0.7; octx.beginPath();
    for (let i = 0; i < N; i++) for (let k = 0; k < 6; k++) { const a = k * Math.PI / 3, [px, py] = toPx(hx[i] + R * Math.cos(a), hy[i] + R * Math.sin(a)); k ? octx.lineTo(px, py) : octx.moveTo(px, py); }
    octx.stroke();
  }
  if (state.borders) {
    const line = (segs, style, w) => { octx.strokeStyle = style; octx.lineWidth = w; octx.beginPath(); for (const s of segs) { const [a, b] = toPx(s[0], s[1]), [c, d] = toPx(s[2], s[3]); octx.moveTo(a, b); octx.lineTo(c, d); } octx.stroke(); };
    octx.lineCap = 'round';
    line(provSeg, 'rgba(255,255,255,0.55)', 1.4);
    line(natSeg, 'rgba(8,10,16,0.5)', 3.4);
    line(natSeg, 'rgba(255,214,120,0.95)', 1.7);
  }
  lensTex.needsUpdate = true; need();
}

// ------------------------------------------------------------------------------------------------ lens picker + legend
const sel = $('#lens'), legend = $('#legend');
{
  sel.appendChild(new Option('Terrain (no lens)', ''));
  const groups = new Map();
  for (const l of lensData.lenses) { if (!groups.has(l.group)) { const g = document.createElement('optgroup'); g.label = l.group; groups.set(l.group, g); sel.appendChild(g); } groups.get(l.group).appendChild(new Option(l.name.replace(/^[^A-Za-z0-9]+/, ''), l.id)); }
}
const fmt = (v) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString('en-US') : Math.abs(v) >= 10 ? (Math.round(v * 10) / 10).toString() : (Math.round(v * 100) / 100).toString());
function renderLegend() {
  const L = state.lens;
  if (!L) { legend.style.display = 'none'; return; }
  let h = `<h4>${L.name.replace(/^[^A-Za-z0-9]+/, '')}</h4>`;
  if (L.format === 'category') h += '<div class="cats">' + L.categories.slice(0, 12).map((c) => `<span style="background:${c.color}"></span>${c.name}`.replace('</span>', '</span>')).map((s) => `<div>${s}</div>`).join('') + '</div>';
  else h += `<div class="ramp" style="background:linear-gradient(90deg,${(L.ramp || []).join(',')})"></div><div class="rl"><span>${fmt(L.domain[0])}</span><span>${L.unit || ''}${L.scale === 'log' ? ' (log)' : ''}</span><span>${fmt(L.domain[1])}</span></div>`;
  if (L.description) h += `<p>${L.description.slice(0, 160)}${L.description.length > 160 ? '…' : ''}</p>`;
  legend.innerHTML = h; legend.style.display = 'block';
}
function setLens(id, custom) {
  state.lens = custom ? prep(custom) : id ? prep(lensById.get(id)) : null;
  // keep the picker in step; a custom (Explorer) lens gets its own temporary entry
  let opt = sel.querySelector('option[data-custom]');
  if (custom) {
    if (!opt) { opt = new Option('', '__custom'); opt.dataset.custom = '1'; sel.insertBefore(opt, sel.children[1]); }
    opt.textContent = 'Explorer: ' + custom.name; sel.value = '__custom';
  } else { if (opt) opt.remove(); sel.value = id || ''; }
  renderLegend(); drawOverlay(); history.replaceState(null, '', '#' + (id && !custom ? 'lens=' + id : ''));
}
sel.onchange = () => (sel.value === '__custom' ? setLens(null, state.lens) : setLens(sel.value));
$('#strength').oninput = (e) => { uniforms.uLensK.value = e.target.value / 100; need(); };
$('#vex').oninput = (e) => { setVE(e.target.value / 10); };
const toggle = (id, key, after) => { const b = $(id); b.onclick = () => { state[key] = !state[key]; b.classList.toggle('on', state[key]); after(); }; };
toggle('#t-borders', 'borders', drawOverlay); toggle('#t-grid', 'grid', drawOverlay);
toggle('#t-labels', 'labels', () => { labelLayer.style.display = state.labels ? '' : 'none'; need(); });
$('#t-spin').onclick = (e) => { controls.autoRotate = !controls.autoRotate; e.currentTarget.classList.toggle('on', controls.autoRotate); need(); };
$('#reset').onclick = () => { camera.position.copy(cam0); controls.target.copy(target0); controls.update(); need(); };

// ------------------------------------------------------------------------------------------------ markers (cities, wonders) + labels
const labelLayer = $('#labels');
const allCities = citiesData.cities;                 // all 753, original order: W.city[hex] indexes into this
const cities = allCities.filter((c) => c.urban);   // markers and labels
const pts = []; // {x, y, name, kind, pop, size, rgb, pri}
for (const c of cities) {
  const pc = W.provinces[c.p]?.color || '#ffffff', rgb = hex2rgb(pc);
  pts.push({ id: c.id, x: c.x, y: c.y, name: c.name, kind: 'city', pop: c.pop, size: 5 + 9 * Math.sqrt(c.pop / 862400), rgb, pri: c.pop + (c.capital ? 1e7 : 0), cap: !!c.capital, hex: c.hex });
}
const HERITAGE = ['Boudhanath', 'Durbar', 'Lumbini', 'Swayambhunath', 'Pashupatinath', 'Janaki', 'Chitwan', 'Sagarmatha National', 'Muktinath', 'Changu', 'Rara', 'Tsho'];
for (const w of wonders.wonders) {
  const peak = w.rule === 'eight_thousander' || w.motif === 'everest' || w.motif === 'peak';
  if (!peak && !HERITAGE.some((h) => w.name.includes(h)) && w.rule !== 'unesco') continue;
  pts.push({ x: w.x, y: w.y, name: w.name.replace(/ \(.*\)/, ''), kind: peak ? 'peak' : 'wonder', pop: 0, size: peak ? 8 : 8, rgb: peak ? [236, 244, 255] : [255, 206, 90], pri: peak ? 2e6 : 1e6 });
}
for (const lk of W.lakes) if (lk.area >= 1.5) pts.push({ x: lk.x, y: lk.y, name: lk.name.replace(/ (Lake|Tal)$/, ''), kind: 'lake', pop: 0, size: 0, rgb: [150, 205, 235], pri: 5e5 });
const pg = new THREE.BufferGeometry();
const ppos = new Float32Array(pts.length * 3), psize = new Float32Array(pts.length), pcol = new Float32Array(pts.length * 3);
pts.forEach((p, i) => { psize[i] = p.size; pcol.set([p.rgb[0] / 255, p.rgb[1] / 255, p.rgb[2] / 255], i * 3); });
pg.setAttribute('position', new THREE.BufferAttribute(ppos, 3)); pg.setAttribute('aSize', new THREE.BufferAttribute(psize, 1)); pg.setAttribute('aColor', new THREE.BufferAttribute(pcol, 3));
pg.boundingSphere = new THREE.Sphere(new THREE.Vector3((xmin + xmax) / 2, 0, -(ymin + ymax) / 2), 2000);
const pmat = new THREE.ShaderMaterial({
  uniforms: { uPx: { value: renderer.getPixelRatio() } },
  vertexShader: 'attribute float aSize; attribute vec3 aColor; uniform float uPx; varying vec3 vC; void main(){ vC=aColor; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0); gl_PointSize=aSize*uPx; }',
  fragmentShader: 'varying vec3 vC; void main(){ vec2 p=gl_PointCoord-0.5; float d=length(p); if(d>0.5) discard; float ring=smoothstep(0.32,0.4,d); gl_FragColor=vec4(mix(vC,vec3(0.04,0.05,0.08),ring),1.0); }',
});
const points = new THREE.Points(pg, pmat); points.frustumCulled = false; scene.add(points);
function placeMarkers() { // y follows the terrain and the exaggeration
  const ve = uniforms.uVE.value;
  pts.forEach((p, i) => { ppos[i * 3] = p.x; ppos[i * 3 + 1] = heightKm(p.x, p.y) * ve + 0.9; ppos[i * 3 + 2] = -p.y; p.wy = ppos[i * 3 + 1]; });
  pg.attributes.position.needsUpdate = true;
}
function setVE(v) { uniforms.uVE.value = v; $('#vexv').textContent = v.toFixed(1); placeMarkers(); if (sel.pos != null) drawSel(sel.pos); buildHighlight(); buildMarks(); need(); }

const POOL = 90, pool = [];
for (let i = 0; i < POOL; i++) { const d = document.createElement('div'); d.className = 'lb'; d.style.display = 'none'; labelLayer.appendChild(d); pool.push(d); }
const tmp = new THREE.Vector3(); let lastLabel = 0;
function hidden(p) { // is the terrain between the camera and this marker? (a few samples along the line of sight)
  const c = camera.position, ve = uniforms.uVE.value;
  for (let k = 1; k <= 18; k++) {
    const t = k / 19, x = c.x + (p.x - c.x) * t, z = c.z + (-p.y - c.z) * t, y = c.y + (p.wy - c.y) * t;
    if (y < heightKm(x, -z) * ve - 0.15) return true;
  }
  return false;
}
function updateLabels(force) {
  const now = performance.now();
  if (!force && now - lastLabel < 80) return; lastLabel = now;
  if (!state.labels) return;
  const dist = camera.position.distanceTo(controls.target), w = innerWidth, h = innerHeight;
  const popMin = dist > 650 ? 250000 : dist > 420 ? 100000 : dist > 250 ? 50000 : dist > 140 ? 25000 : 0;
  const cand = [];
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i];
    if (p.kind === 'city' && p.pop < popMin) continue;
    if (p.kind === 'wonder' && dist > 260) continue;
    if (p.kind === 'peak' && dist > 520) continue;
    if (p.kind === 'lake' && dist > 200) continue;
    if (hidden(p)) continue;
    tmp.set(p.x, p.wy, -p.y).project(camera);
    if (tmp.z > 1 || tmp.x < -1.05 || tmp.x > 1.05 || tmp.y < -1.05 || tmp.y > 1.05) continue;
    cand.push([p, (tmp.x * 0.5 + 0.5) * w, (-tmp.y * 0.5 + 0.5) * h]);
  }
  cand.sort((a, b) => b[0].pri - a[0].pri);
  const placed = []; let n = 0;
  for (const [p, sx, sy] of cand) {
    if (n >= POOL) break;
    const bw = p.name.length * 7 + 16, bx0 = sx - bw / 2, bx1 = sx + bw / 2, by0 = sy - 24, by1 = sy - 8;
    if (placed.some((r) => bx0 < r[2] && bx1 > r[0] && by0 < r[3] && by1 > r[1])) continue;
    placed.push([bx0, by0, bx1, by1]);
    const d = pool[n++];
    d.className = 'lb ' + p.kind;
    d.innerHTML = p.kind === 'lake' ? p.name + ' ~' : p.kind === 'city' ? `<b>${p.cap ? '★ ' : ''}${p.name}</b>` : p.name;
    d.style.display = ''; d.style.transform = `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px) translate(-50%, -135%)`;
  }
  for (; n < POOL; n++) pool[n].style.display = 'none';
}

// ------------------------------------------------------------------------------------------------ highlight outlines, marks, camera fly-to
// The advisors / City View ask for these (hover a list row = outline those hexes, click = fly there). They are 3D lines draped on the
// terrain (edges that border a hex outside the set), so a hover never re-uploads the big overlay texture.
const hiMat = new THREE.LineBasicMaterial({ color: 0xffd96b, transparent: true, opacity: 0.96 });
const hiLines = new THREE.LineSegments(new THREE.BufferGeometry(), hiMat); hiLines.frustumCulled = false; hiLines.visible = false; scene.add(hiLines);
let hiState = null;
function buildHighlight() {
  if (!hiState) { hiLines.visible = false; need(); return; }
  const { set, color } = hiState, ve = uniforms.uVE.value, v = [], sub = set.size > 120 ? 2 : 6;
  hiMat.color.set(color);
  const pt = (x, y, o) => [x + o, heightKm(x, y) * ve + 0.7, -y + o];
  for (const i of set) for (let k = 0; k < 6; k++) {
    const a0 = k * Math.PI / 3, a1 = a0 + Math.PI / 3, am = a0 + Math.PI / 6;
    const j = hexAt(hx[i] + SQ3 * R * Math.cos(am), hy[i] + SQ3 * R * Math.sin(am));
    if (j >= 0 && set.has(j)) continue;   // inner edge
    for (let q = 0; q < sub; q++) {
      const t0 = q / sub, t1 = (q + 1) / sub;
      const x0 = hx[i] + R * (Math.cos(a0) * (1 - t0) + Math.cos(a1) * t0), y0 = hy[i] + R * (Math.sin(a0) * (1 - t0) + Math.sin(a1) * t0);
      const x1 = hx[i] + R * (Math.cos(a0) * (1 - t1) + Math.cos(a1) * t1), y1 = hy[i] + R * (Math.sin(a0) * (1 - t1) + Math.sin(a1) * t1);
      for (const o of [0, 0.16, -0.16]) v.push(...pt(x0, y0, o), ...pt(x1, y1, o)); // three offset copies: a line that reads at any zoom
    }
  }
  hiLines.geometry.dispose(); hiLines.geometry = new THREE.BufferGeometry();
  hiLines.geometry.setAttribute('position', new THREE.Float32BufferAttribute(v, 3));
  hiLines.visible = v.length > 0; need();
}
function highlight(hexes, opts = {}) { hiState = hexes && hexes.length ? { set: new Set(hexes), color: opts.color || '#ffd96b' } : null; buildHighlight(); }

const markMat = new THREE.LineBasicMaterial({ color: 0xff8a3d });
const markLines = new THREE.LineSegments(new THREE.BufferGeometry(), markMat); markLines.frustumCulled = false; markLines.visible = false; scene.add(markLines);
let markList = null;
function buildMarks() {
  if (!markList || !markList.length) { markLines.visible = false; need(); return; }
  const ve = uniforms.uVE.value, v = [], n = 36;
  for (const m of markList) for (let k = 0; k < n; k++) {
    const a0 = k / n * Math.PI * 2, a1 = (k + 1) / n * Math.PI * 2, r = 7;
    const x0 = m.x + r * Math.cos(a0), y0 = m.y + r * Math.sin(a0), x1 = m.x + r * Math.cos(a1), y1 = m.y + r * Math.sin(a1);
    for (const o of [0, 0.2]) v.push(x0 + o, heightKm(x0, y0) * ve + 1.0, -y0 + o, x1 + o, heightKm(x1, y1) * ve + 1.0, -y1 + o);
  }
  markLines.geometry.dispose(); markLines.geometry = new THREE.BufferGeometry();
  markLines.geometry.setAttribute('position', new THREE.Float32BufferAttribute(v, 3)); markLines.visible = true; need();
}
function marks(list) { markList = list; buildMarks(); }

let tween = null;
function flyTo(x, y, dist, dur = 900) {
  const ve = uniforms.uVE.value, tgt = new THREE.Vector3(x, heightKm(x, y) * ve, -y);
  const off = camera.position.clone().sub(controls.target), d0 = off.length();
  const az = Math.atan2(off.x, off.z), el = Math.min(1.0, Math.max(0.5, Math.asin(Math.max(-1, Math.min(1, off.y / d0)))));
  const d1 = Math.max(controls.minDistance, Math.min(dist, d0));
  const to = tgt.clone().add(new THREE.Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)).multiplyScalar(d1));
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) dur = 0;
  tween = { t0: performance.now(), dur, p0: camera.position.clone(), p1: to, g0: controls.target.clone(), g1: tgt };
  need();
}
function frameHexes(hexes, pad = 0) {
  if (!hexes || !hexes.length) return;
  let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
  for (const i of hexes) { x0 = Math.min(x0, hx[i]); x1 = Math.max(x1, hx[i]); y0 = Math.min(y0, hy[i]); y1 = Math.max(y1, hy[i]); }
  const ext = Math.max(x1 - x0, y1 - y0) + 2 * R + pad;
  flyTo((x0 + x1) / 2, (y0 + y1) / 2, Math.max(45, Math.min(700, ext * 1.7 + 30)));
}

// ------------------------------------------------------------------------------------------------ picking + selection outline
const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
function pick(ev) {
  const r = canvas.getBoundingClientRect();
  ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const o = ray.ray.origin, d = ray.ray.direction, ve = uniforms.uVE.value;
  let t = 0, prev = 0, hit = null;
  for (let it = 0; it < 4000 && t < 4000; it++) {
    const x = o.x + d.x * t, z = o.z + d.z * t, y = o.y + d.y * t;
    if (x < xmin - 50 || x > xmax + 50 || -z < ymin - 50 || -z > ymax + 50) { if (d.y > -0.001 && t > 50) break; }
    else if (y <= heightKm(x, -z) * ve) { let a = prev, b = t; for (let k = 0; k < 14; k++) { const m = (a + b) / 2; (o.y + d.y * m <= heightKm(o.x + d.x * m, -(o.z + d.z * m)) * ve) ? (b = m) : (a = m); } hit = b; break; }
    prev = t; t += Math.max(0.25, t * 0.004);
  }
  return hit == null ? null : { x: o.x + d.x * hit, y: -(o.z + d.z * hit) };
}
const selLine = new THREE.LineLoop(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0xffd36a })); selLine.frustumCulled = false; scene.add(selLine);
function drawSel(i) {
  const ve = uniforms.uVE.value, v = [];
  for (let k = 0; k < 6; k++) for (let s = 0; s < 8; s++) {
    const a0 = k * Math.PI / 3, a1 = (k + 1) * Math.PI / 3, t = s / 8;
    const x = hx[i] + R * (Math.cos(a0) * (1 - t) + Math.cos(a1) * t), y = hy[i] + R * (Math.sin(a0) * (1 - t) + Math.sin(a1) * t);
    v.push(x, heightKm(x, y) * ve + 0.5, -y);
  }
  selLine.geometry.setAttribute('position', new THREE.Float32BufferAttribute(v, 3)); selLine.visible = true; sel.pos = i; need();
}
const card = $('#card');
function hideCard() { card.style.display = 'none'; selLine.visible = false; need(); }
function showCard(i, wx, wy) {
  const di = W.districts[W.dist[i]], dist = di?.name, prov = W.provinces[W.prov[i]]?.name, cov = W.tables.cover.find((c) => c.id === W.cover[i])?.name;
  const mun = allCities[W.city[i]], L = state.lens;   // the local level this hex belongs to (all 753, urban or rural)
  let lensRow = '';
  if (L) { const v = L.values[i]; lensRow = `<dt>${L.name.replace(/^[^A-Za-z0-9]+/, '')}</dt><dd>${v == null ? '–' : L.format === 'category' ? (L.categories[v]?.name ?? '–') : fmt(v) + ' ' + (L.unit || '')}</dd>`; }
  card.innerHTML = `<button class="cx" aria-label="Close">×</button><h3>${mun ? mun.name : (dist || 'Nepal')}</h3><div class="sub">${[mun?.type, dist && dist + ' district', prov && prov + ' Province'].filter(Boolean).join(' · ')}</div>
  <dl><dt>Ground here</dt><dd>${Math.round(heightKm(wx, wy) * 1000).toLocaleString('en-US')} m</dd><dt>Hex mean / highest</dt><dd>${Math.round(W.elev[i]).toLocaleString('en-US')} / ${Math.round(W.emax[i]).toLocaleString('en-US')} m</dd>
  <dt>Land cover</dt><dd>${cov || '–'}</dd><dt>People (hex)</dt><dd>≈ ${Math.round(W.pop[i]).toLocaleString('en-US')}</dd>${mun ? `<dt>Local level population</dt><dd>${mun.pop.toLocaleString('en-US')}</dd>` : ''}${lensRow}</dl>
  <div class="acts">${mun ? '<button data-act="city">City View</button>' : ''}${di ? '<button data-act="district">District</button>' : ''}</div>`;
  card.style.display = 'block';
  card.querySelector('.cx').onclick = hideCard;
  card.querySelector('[data-act=city]')?.addEventListener('click', () => { hideCard(); ui.openCity(mun.id); });
  card.querySelector('[data-act=district]')?.addEventListener('click', () => { hideCard(); ui.openDistrict(di.code); });
}
// the city marker nearest to a screen point (a tap on a marker opens its City View directly)
function markerAt(sx, sy) {
  let best = null, bd = 1e9;
  for (const p of pts) {
    if (p.kind !== 'city' || hidden(p)) continue;
    tmp.set(p.x, p.wy, -p.y).project(camera);
    if (tmp.z > 1) continue;
    const d = Math.hypot((tmp.x * 0.5 + 0.5) * innerWidth - sx, (-tmp.y * 0.5 + 0.5) * innerHeight - sy);
    if (d < Math.max(11, p.size * 0.9) && d < bd) { bd = d; best = p; }
  }
  return best;
}
{
  let d0 = null;
  canvas.addEventListener('pointerdown', (e) => { d0 = { x: e.clientX, y: e.clientY, t: performance.now() }; $('#hint').classList.add('off'); });
  canvas.addEventListener('pointerup', (e) => {
    if (!d0 || Math.hypot(e.clientX - d0.x, e.clientY - d0.y) > 6 || performance.now() - d0.t > 500) return;
    const m = markerAt(e.clientX, e.clientY);
    if (m) { hideCard(); ui.openCity(m.id); return; }
    const p = pick(e); if (!p) return;
    const i = hexAt(p.x, p.y); if (i < 0) { hideCard(); return; }
    if (ui.onMapClick && ui.onMapClick(i)) return;   // an open Explorer wants the click first, as in 2D
    drawSel(i); showCard(i, p.x, p.y);
  });
}

// ------------------------------------------------------------------------------------------------ run
addEventListener('resize', () => { renderer.setSize(innerWidth, innerHeight, false); camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix(); need(); });
renderer.setSize(innerWidth, innerHeight, false); camera.aspect = innerWidth / innerHeight; camera.updateProjectionMatrix();
placeMarkers(); drawOverlay();
const host = {
  W, hx, hy, cities: allCities, cityRule: citiesData.rule, cityTypes: citiesData.types, wonders, resources, nation, lensById,
  setLens, highlight, marks, flyTo, frame: frameHexes, camScale: () => 190 / camera.position.distanceTo(controls.target),
};
const uiApp = initUI(host);
const ui = { openCity: (id) => uiApp.openCity(id), openDistrict: (code) => uiApp.openDistrict(code), get onMapClick() { return uiApp.onMapClick; } };
{ // the 2D panels start just under the header, whose height changes with the screen width
  const barEl = $('#bar'), setH = () => document.documentElement.style.setProperty('--barh', barEl.offsetHeight + 'px');
  new ResizeObserver(setH).observe(barEl); setH();
}
{
  const m = /lens=([\w-]+)/.exec(location.hash); if (m && lensById.has(m[1])) { sel.value = m[1]; setLens(m[1]); }
}
// keep the camera target inside the map
const lo = new THREE.Vector3(xmin, 0, -ymax), hi = new THREE.Vector3(xmax, 12, -ymin);
function frame() {
  requestAnimationFrame(frame);
  if (tween) { // camera fly-to
    const k = tween.dur <= 0 ? 1 : Math.min(1, (performance.now() - tween.t0) / tween.dur), e = k * k * (3 - 2 * k);
    controls.target.lerpVectors(tween.g0, tween.g1, e); camera.position.lerpVectors(tween.p0, tween.p1, e);
    if (k >= 1) tween = null; dirty = true;
  }
  const moved = controls.update();
  controls.target.clamp(lo, hi);
  if (moved || dirty) { dirty = false; renderer.render(scene, camera); updateLabels(); }
}
frame();
window.__nepal3d = { scene, camera, controls, uniforms, hexAt, heightKm, state, setLens, pts, W, renderer, HM, ui: uiApp, host };
step('Ready', 100);
setTimeout(() => { $('#loading').classList.add('done'); setTimeout(() => $('#loading').remove(), 800); updateLabels(true); }, 350);
