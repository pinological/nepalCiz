// art.js - procedural, original map art drawn in code: terrain colours, relief & cover glyphs, city tiles,
// banners and icon medallions. No game assets are used.
import { hex2rgb, rgb2css, mix, shadeRgb, rng } from './util.js';
import { drawIcon } from './icons.js';

export const COVER_RGB = {};
export function initArt(world) {
  for (const c of world.tables.cover) COVER_RGB[c.id] = hex2rgb(c.color);
}

const GREY_ROCK = hex2rgb('#8d8478');
const SNOW = hex2rgb('#f4f7fa');

// base terrain colour of hex i (array rgb)
export function terrainColor(w, i) {
  const cov = w.cover[i];
  let c = COVER_RGB[cov] || [120, 120, 120];
  const e = w.elev[i];
  if (cov !== 8 && cov !== 10 && e > 2200) c = mix(c, GREY_ROCK, Math.min(0.45, (e - 2200) / 6000));
  if (cov !== 8 && w.emax[i] > 5800) c = mix(c, SNOW, 0.18);
  const r = rng(i * 7 + 3)();
  const k = w.shade[i] / 100 * 0.42 + (r - 0.5) * 0.06;
  return shadeRgb(c, k);
}

// ---------------------------------------------------------------- glyphs (sx,sy screen centre; rp = hex radius px)
export function drawGlyphs(ctx, w, i, sx, sy, rp) {
  const rand = rng(i * 31 + 17);
  const cov = w.cover[i], rel = w.relief[i];
  const u = rp / 10;
  if (rel >= 2) {
    mountains(ctx, sx, sy, rp, rand, rel === 3, w.emax[i] > 5200 || cov === 8, cov);
  } else if (rel === 1 && cov !== 2 && cov !== 3 && cov !== 4) {
    hills(ctx, sx, sy, rp, rand, cov);
  }
  if (rel < 3) {
    if (cov === 2 || cov === 3 || cov === 4) trees(ctx, sx, sy, rp, rand, cov, rel);
    else if (cov === 1) terraces(ctx, sx, sy, rp, rand);
    else if (cov === 0) fields(ctx, sx, sy, rp, rand);
    else if (cov === 7) desert(ctx, sx, sy, rp, rand);
    else if (cov === 9) houses(ctx, sx, sy, rp * 0.75, rand, 4);
    else if (cov === 11 && rp > 12) shrubs(ctx, sx, sy, rp, rand);
  }
  if (w.feature[i] === 4 && rp > 9) marsh(ctx, sx, sy, rp, rand); // floodplains
  if (rp > 30 && w.rel && w.rel[i] && cov !== 8 && w.pop[i] > 3000) shrine(ctx, sx + rp * 0.42, sy + rp * 0.36, u, w.rel[i]);
}

function mountains(ctx, sx, sy, rp, rand, high, snow, cov) {
  const n = high ? 3 : 2;
  const base = sy + rp * 0.45;
  const pts = high ? [[-0.42, 0.62], [0.05, 0.85], [0.45, 0.6]] : [[-0.3, 0.5], [0.28, 0.42]];
  for (let k = 0; k < n; k++) {
    const [ox, hh] = pts[k];
    const h = rp * hh * (0.85 + rand() * 0.3);
    const wdt = rp * (high ? 0.42 : 0.36);
    const x = sx + ox * rp, top = base - h;
    // body: light flank + dark flank
    ctx.beginPath(); ctx.moveTo(x - wdt, base); ctx.lineTo(x, top); ctx.lineTo(x, base); ctx.closePath();
    ctx.fillStyle = high ? '#a89f94' : '#9a8f76'; ctx.fill();
    ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x + wdt, base); ctx.lineTo(x, base); ctx.closePath();
    ctx.fillStyle = high ? '#6f6a66' : '#6e6450'; ctx.fill();
    if (snow || high) {
      const sh = h * (high ? 0.45 : 0.3);
      ctx.beginPath(); ctx.moveTo(x, top);
      ctx.lineTo(x - wdt * sh / h, top + sh); ctx.lineTo(x - wdt * sh / h * 0.3, top + sh * 0.78);
      ctx.lineTo(x + wdt * sh / h * 0.2, top + sh * 0.95); ctx.lineTo(x + wdt * sh / h, top + sh); ctx.closePath();
      ctx.fillStyle = '#f7fbff'; ctx.fill();
    }
    ctx.strokeStyle = 'rgba(40,34,30,0.55)'; ctx.lineWidth = Math.max(0.6, rp / 26);
    ctx.beginPath(); ctx.moveTo(x - wdt, base); ctx.lineTo(x, top); ctx.lineTo(x + wdt, base); ctx.stroke();
  }
}

function hills(ctx, sx, sy, rp, rand, cov) {
  ctx.strokeStyle = 'rgba(60,50,30,0.5)'; ctx.lineWidth = Math.max(0.7, rp / 18);
  const fill = cov === 6 ? 'rgba(150,140,110,0.55)' : 'rgba(110,120,60,0.4)';
  for (const [ox, oy, s] of [[-0.35, 0.15, 0.32], [0.2, -0.05, 0.36], [0.35, 0.42, 0.26]]) {
    const x = sx + ox * rp, y = sy + oy * rp, r = s * rp * (0.85 + rand() * 0.3);
    ctx.beginPath(); ctx.arc(x, y + r * 0.35, r, Math.PI * 1.08, Math.PI * 1.92); ctx.fillStyle = fill; ctx.fill(); ctx.stroke();
  }
}

function trees(ctx, sx, sy, rp, rand, cov, rel) {
  const n = rp > 26 ? 7 : rp > 14 ? 5 : 3;
  const col = cov === 4 ? ['#1f4a30', '#2d6140'] : cov === 2 ? ['#2d5a22', '#4a7d33'] : ['#355f2a', '#5b8a3c'];
  for (let k = 0; k < n; k++) {
    const a = rand() * Math.PI * 2, d = Math.sqrt(rand()) * rp * 0.58;
    const x = sx + Math.cos(a) * d, y = sy + Math.sin(a) * d * 0.8 + (rel ? rp * 0.15 : 0);
    const s = rp * (0.13 + rand() * 0.05);
    if (cov === 4) { // conifer
      ctx.fillStyle = col[0];
      ctx.beginPath(); ctx.moveTo(x, y - s * 2); ctx.lineTo(x - s, y + s * 0.6); ctx.lineTo(x + s, y + s * 0.6); ctx.closePath(); ctx.fill();
    } else {
      ctx.fillStyle = '#4a3a22'; ctx.fillRect(x - s * 0.12, y, s * 0.24, s * 0.7);
      ctx.fillStyle = col[0]; ctx.beginPath(); ctx.arc(x, y - s * 0.2, s, 0, 7); ctx.fill();
      ctx.fillStyle = col[1]; ctx.beginPath(); ctx.arc(x - s * 0.3, y - s * 0.5, s * 0.5, 0, 7); ctx.fill();
    }
  }
}

function terraces(ctx, sx, sy, rp, rand) {
  ctx.strokeStyle = 'rgba(95,90,30,0.55)'; ctx.lineWidth = Math.max(0.6, rp / 30);
  const cx = sx + (rand() - 0.5) * rp * 0.3, cy = sy + rp * 0.9;
  for (let k = 0; k < 5; k++) {
    const r = rp * (0.45 + k * 0.17);
    ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * 1.22, Math.PI * 1.78); ctx.stroke();
  }
  ctx.strokeStyle = 'rgba(210,205,120,0.45)';
  for (let k = 0; k < 4; k++) {
    const r = rp * (0.53 + k * 0.17);
    ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * 1.25, Math.PI * 1.75); ctx.stroke();
  }
}

function fields(ctx, sx, sy, rp, rand) {
  ctx.save();
  ctx.translate(sx, sy); ctx.rotate((rand() - 0.5) * 0.6);
  const cols = ['rgba(120,140,40,0.35)', 'rgba(220,200,90,0.35)', 'rgba(150,170,60,0.3)'];
  const s = rp * 0.36;
  for (let a = -1; a <= 0; a++) for (let b = -1; b <= 0; b++) {
    ctx.fillStyle = cols[(a + b + 4 + Math.floor(rand() * 3)) % 3];
    ctx.fillRect(a * s * 1.05, b * s * 0.85, s, s * 0.8);
  }
  ctx.strokeStyle = 'rgba(90,80,30,0.35)'; ctx.lineWidth = Math.max(0.5, rp / 40);
  for (let k = -3; k <= 3; k++) { ctx.beginPath(); ctx.moveTo(-s * 1.05, k * s * 0.24); ctx.lineTo(s * 1.05, k * s * 0.24); ctx.stroke(); }
  ctx.restore();
}

function desert(ctx, sx, sy, rp, rand) {
  ctx.fillStyle = 'rgba(120,90,60,0.45)';
  for (let k = 0; k < 9; k++) {
    const a = rand() * 7, d = rand() * rp * 0.6;
    ctx.fillRect(sx + Math.cos(a) * d, sy + Math.sin(a) * d, rp / 18 + 0.5, rp / 18 + 0.5);
  }
  ctx.strokeStyle = 'rgba(150,110,70,0.5)'; ctx.lineWidth = Math.max(0.6, rp / 28);
  ctx.beginPath(); ctx.moveTo(sx - rp * 0.5, sy + rp * 0.2); ctx.quadraticCurveTo(sx - rp * 0.1, sy - rp * 0.05, sx + rp * 0.5, sy + rp * 0.25); ctx.stroke();
}

function shrubs(ctx, sx, sy, rp, rand) {
  ctx.fillStyle = 'rgba(80,100,50,0.6)';
  for (let k = 0; k < 6; k++) {
    const a = rand() * 7, d = rand() * rp * 0.6;
    ctx.beginPath(); ctx.arc(sx + Math.cos(a) * d, sy + Math.sin(a) * d, rp * 0.07, 0, 7); ctx.fill();
  }
}

function marsh(ctx, sx, sy, rp, rand) {
  ctx.strokeStyle = 'rgba(60,120,170,0.55)'; ctx.lineWidth = Math.max(0.6, rp / 30);
  for (let k = 0; k < 3; k++) {
    const y = sy + (k - 1) * rp * 0.22 + rp * 0.25;
    ctx.beginPath(); ctx.moveTo(sx - rp * 0.4, y);
    ctx.bezierCurveTo(sx - rp * 0.15, y - rp * 0.08, sx + rp * 0.1, y + rp * 0.08, sx + rp * 0.4, y); ctx.stroke();
  }
}

export function houses(ctx, sx, sy, rp, rand, n) {
  for (let k = 0; k < n; k++) {
    const a = rand() * 7, d = Math.sqrt(rand()) * rp * 0.55;
    const x = sx + Math.cos(a) * d, y = sy + Math.sin(a) * d * 0.7;
    const s = rp * 0.16;
    ctx.fillStyle = rand() < 0.5 ? '#c96f4a' : '#b5583a'; // Newar brick
    ctx.fillRect(x - s * 0.6, y - s * 0.5, s * 1.2, s);
    ctx.fillStyle = '#5a3a2a';
    ctx.beginPath(); ctx.moveTo(x - s * 0.75, y - s * 0.45); ctx.lineTo(x, y - s * 1.05); ctx.lineTo(x + s * 0.75, y - s * 0.45); ctx.closePath(); ctx.fill();
  }
}

// tiny faith marker: stupa (Buddhist), shikhara (Hindu), other
function shrine(ctx, x, y, u, rel) {
  ctx.save(); ctx.globalAlpha = 0.85;
  if (rel === 'Buddhist') {
    ctx.fillStyle = '#f2efe6'; ctx.beginPath(); ctx.arc(x, y, u * 1.1, Math.PI, 0); ctx.fill();
    ctx.fillStyle = '#d4a52a'; ctx.fillRect(x - u * 0.25, y - u * 2.4, u * 0.5, u * 1.4);
    // prayer flags
    const cols = ['#2d6fd8', '#f2f2f2', '#d8342d', '#2da84a', '#f2c12d'];
    for (let k = 0; k < 5; k++) { ctx.fillStyle = cols[k]; ctx.fillRect(x + u * (0.6 + k * 0.45), y - u * (2.1 - k * 0.25), u * 0.35, u * 0.35); }
  } else if (rel === 'Hindu') {
    ctx.fillStyle = '#e9d6b0';
    ctx.beginPath(); ctx.moveTo(x - u, y); ctx.lineTo(x - u * 0.5, y - u * 2.2); ctx.lineTo(x, y - u * 2.8); ctx.lineTo(x + u * 0.5, y - u * 2.2); ctx.lineTo(x + u, y); ctx.closePath(); ctx.fill();
    ctx.fillStyle = '#c0392b'; ctx.fillRect(x - u * 0.1, y - u * 3.6, u * 0.2, u * 0.8);
  } else {
    ctx.fillStyle = '#ddd'; ctx.fillRect(x - u * 0.6, y - u * 1.4, u * 1.2, u * 1.4);
  }
  ctx.restore();
}

// ---------------------------------------------------------------- city tile (in cache): clustered brick houses,
// a pagoda for capitals
export function drawCityTile(ctx, c, sx, sy, rp, color) {
  const rand = rng(c.rank * 13 + 5);
  const pop = c.pop || 0;
  if (rp < 6) {
    ctx.fillStyle = color; ctx.strokeStyle = '#1b1a17'; ctx.lineWidth = 1;
    const r = Math.max(1.6, Math.min(4, Math.log10(pop) - 2.6));
    ctx.beginPath(); ctx.arc(sx, sy, r, 0, 7); ctx.fill(); ctx.stroke();
    return;
  }
  const n = pop > 400000 ? 11 : pop > 150000 ? 8 : pop > 50000 ? 6 : 4;
  // street ring
  ctx.fillStyle = 'rgba(80,70,60,0.35)';
  ctx.beginPath(); ctx.ellipse(sx, sy + rp * 0.08, rp * 0.62, rp * 0.45, 0, 0, 7); ctx.fill();
  houses(ctx, sx, sy, rp * 0.95, rand, n);
  if (c.capital || pop > 250000) pagoda(ctx, sx, sy - rp * 0.05, rp / 10, c.capital === 'federal');
}

export function pagoda(ctx, x, y, u, big) {
  const tiers = big ? 3 : 2;
  ctx.fillStyle = '#6b2b1d'; ctx.fillRect(x - u * 1.3, y - u * 0.6, u * 2.6, u * 1.6);
  let yy = y - u * 0.6, w = u * 2.6;
  for (let t = 0; t < tiers; t++) {
    ctx.fillStyle = '#3d2a1f';
    ctx.beginPath(); ctx.moveTo(x - w * 0.75, yy); ctx.lineTo(x, yy - u * 1.1); ctx.lineTo(x + w * 0.75, yy); ctx.closePath(); ctx.fill();
    ctx.fillStyle = '#7c3524'; ctx.fillRect(x - w * 0.32, yy - u * 1.4, w * 0.64, u * 0.5);
    yy -= u * 1.1; w *= 0.7;
  }
  ctx.fillStyle = '#e8b830'; ctx.beginPath(); ctx.arc(x, yy - u * 0.25, u * 0.35, 0, 7); ctx.fill();
}

// ---------------------------------------------------------------- medallion icon (wonders, resources)
export function medallion(ctx, x, y, r, emoji, ring = '#d4a64a', fill = '#2a2218', glow = false) {
  if (glow) {
    ctx.save(); ctx.shadowColor = 'rgba(255,215,120,0.85)'; ctx.shadowBlur = r * 1.2;
  }
  ctx.beginPath(); ctx.arc(x, y, r, 0, 7);
  ctx.fillStyle = fill; ctx.fill();
  ctx.lineWidth = Math.max(1.2, r * 0.18); ctx.strokeStyle = ring; ctx.stroke();
  if (glow) ctx.restore();
  if (drawIcon(ctx, emoji, x, y, r * 1.55)) return;
  ctx.font = `${Math.round(r * 1.15)}px "Segoe UI Emoji","Apple Color Emoji","Noto Color Emoji",sans-serif`;
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(emoji, x, y + r * 0.06);
}

export const WONDER_EMOJI = {
  everest: '🏔️', peak: '🏔️', park: '🏞️', pagoda: '🛕', stupa: '☸️', temple: '🛕', dam: '🌊', campus: '🎓', airport: '✈️',
};

// ---------------------------------------------------------------- banner (screen space)
export function measureBanner(ctx, c, compact) {
  ctx.font = compact ? '600 10px Cinzel, Georgia, serif' : '700 11.5px Cinzel, Georgia, serif';
  const nameW = ctx.measureText(c.name.toUpperCase()).width;
  ctx.font = '700 10px system-ui, sans-serif';
  const popTxt = fmtPop(c.pop);
  const popW = ctx.measureText(popTxt).width + 10;
  return { w: (compact ? 0 : popW) + nameW + (compact ? 10 : 16) + (c.capital ? 10 : 0), h: compact ? 14 : 19, popW, popTxt };
}

export function fmtPop(p) {
  if (p >= 1e6) return (p / 1e6).toFixed(1) + 'M';
  if (p >= 1e4) return Math.round(p / 1e3) + 'K';
  if (p >= 1e3) return (p / 1e3).toFixed(1) + 'K';
  return String(p);
}

export function drawBanner(ctx, c, x, y, m, color, state, compact) {
  const { w, h, popW, popTxt } = m;
  const x0 = Math.round(x - w / 2), y0 = Math.round(y - h - 6);
  ctx.save();
  ctx.shadowColor = 'rgba(0,0,0,0.5)'; ctx.shadowBlur = 4; ctx.shadowOffsetY = 1;
  roundRect(ctx, x0, y0, w, h, 4);
  ctx.fillStyle = state === 'sel' ? 'rgba(48,36,18,0.97)' : 'rgba(24,30,42,0.92)'; ctx.fill();
  ctx.shadowColor = 'transparent';
  ctx.lineWidth = state ? 2 : 1.2; ctx.strokeStyle = state === 'sel' ? '#ffd96b' : state === 'hov' ? '#f3d38a' : '#b8913f'; ctx.stroke();
  let tx = x0 + 6;
  if (!compact) {
    roundRect(ctx, x0 + 1.5, y0 + 1.5, popW, h - 3, 3);
    ctx.fillStyle = color; ctx.fill();
    ctx.font = '700 10px system-ui, sans-serif'; ctx.fillStyle = '#fff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(popTxt, x0 + 1.5 + popW / 2, y0 + h / 2 + 0.5);
    tx = x0 + popW + 7;
  }
  if (c.capital) {
    ctx.fillStyle = '#ffd25a'; ctx.font = '10px system-ui'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    ctx.fillText(c.capital === 'federal' ? '★' : '☆', tx - 1, y0 + h / 2 + 0.5); tx += 10;
  }
  ctx.font = compact ? '600 10px Cinzel, Georgia, serif' : '700 11.5px Cinzel, Georgia, serif';
  ctx.fillStyle = '#f5ecd2'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
  ctx.fillText(c.name.toUpperCase(), tx, y0 + h / 2 + 1);
  // pointer
  ctx.beginPath(); ctx.moveTo(x - 4, y0 + h); ctx.lineTo(x, y0 + h + 5); ctx.lineTo(x + 4, y0 + h); ctx.closePath();
  ctx.fillStyle = state ? '#ffd96b' : '#b8913f'; ctx.fill();
  ctx.restore();
  return { x: x0, y: y0, w, h: h + 6 };
}

export function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.lineTo(x + w - r, y); ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r); ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h); ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r); ctx.quadraticCurveTo(x, y, x + r, y); ctx.closePath();
}

export { rgb2css };
