// icons.js - swaps every emoji for a painted icon (art/icons/<name>.webp), in the DOM and on the canvas.
// If an image is missing the original emoji is shown again, so the app never breaks.

// bump when art files change: URLs are cached for a year (see vercel.json)
export const ART_V = '8';
const ART = new URL('../art/', import.meta.url).href; // works from / and from /3d/

export const EMOJI_ICON = {
  '🏳': 'flag', '👥': 'population', '🧭': 'compass', '💰': 'gold', '✈': 'airport', '🌾': 'food', '⚡': 'energy',
  '🔬': 'science', '🏛': 'temple', '🙏': 'faith', '🛡': 'shield', '⛰': 'mountain', '🏔': 'mountain', '🏞': 'park',
  '🛕': 'temple', '☸': 'dharma', '🌊': 'water', '🎓': 'campus', '📜': 'scroll', '🗺': 'map', '🔍': 'search',
  '⚠': 'warning', '🏙': 'city', '⚙': 'production', '🎭': 'culture',
  '💧': 'water', '🏨': 'hotel', '📚': 'literacy', '🏭': 'industry', '💹': 'gold', '📦': 'trade', '🏫': 'campus',
  '⚕': 'health', '🏥': 'health', '⛽': 'energy', '💳': 'gold', '🏦': 'bank', '📡': 'telecom', '🌿': 'forest',
  '🦏': 'park', '🐃': 'buffalo', '🐐': 'goat', '🌲': 'timber', '🐅': 'tiger', '🫚': 'cardamom', '☕': 'tea',
  '🍵': 'tea', '🥛': 'milk', '🧊': 'glacier', '🌽': 'maize', '🎋': 'forest', '🥔': 'potato',
};
const FALLBACK = { hotel: 'tourism', bank: 'gold', telecom: 'science', buffalo: 'agriculture', goat: 'yak', tiger: 'park', milk: 'yak' };

const KEYS = Object.keys(EMOJI_ICON);
const RE = new RegExp('(' + KEYS.join('|') + ')️?', 'g');
const TEST = new RegExp('(' + KEYS.join('|') + ')');
const url = (n) => `${ART}icons/${n}.webp?v=${ART_V}`;
const missing = new Set();

function mkImg(ch) {
  const name = EMOJI_ICON[ch];
  if (missing.has(name)) return document.createTextNode(ch);
  const im = document.createElement('img');
  im.className = 'ic'; im.alt = ''; im.draggable = false; im.decoding = 'async';
  im.src = url(name);
  im.onerror = () => {
    const fb = FALLBACK[name];
    if (fb && !im.dataset.fb) { im.dataset.fb = 1; im.src = url(fb); return; }
    missing.add(name); im.replaceWith(document.createTextNode(ch));
  };
  return im;
}

function swapText(node) {
  const s = node.nodeValue;
  RE.lastIndex = 0;
  if (!TEST.test(s)) return;
  RE.lastIndex = 0;
  let any = false, mm;
  while ((mm = RE.exec(s))) if (!missing.has(EMOJI_ICON[mm[1]])) { any = true; break; }
  if (!any) return; // every emoji here is known-missing: leave the text alone (replacing it would re-trigger the observer forever)
  const frag = document.createDocumentFragment();
  let last = 0, m;
  RE.lastIndex = 0;
  while ((m = RE.exec(s))) {
    if (m.index > last) frag.appendChild(document.createTextNode(s.slice(last, m.index)));
    frag.appendChild(mkImg(m[1]));
    last = m.index + m[0].length;
  }
  if (last < s.length) frag.appendChild(document.createTextNode(s.slice(last)));
  node.replaceWith(frag);
}

const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'INPUT', 'OPTION', 'SELECT', 'CANVAS']);
export function replaceEmoji(root) {
  if (!root) return;
  if (root.nodeType === 3) { if (root.parentNode && !SKIP.has(root.parentNode.nodeName)) swapText(root); return; }
  if (root.nodeType !== 1 || SKIP.has(root.nodeName)) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (SKIP.has(n.parentNode.nodeName) || !TEST.test(n.nodeValue) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
  });
  const list = [];
  while (w.nextNode()) list.push(w.currentNode);
  list.forEach(swapText);
}

export function installEmojiReplacer() {
  replaceEmoji(document.body);
  let queued = new Set(), raf = 0;
  const flush = () => { raf = 0; const q = queued; queued = new Set(); q.forEach((n) => n.isConnected && replaceEmoji(n)); };
  new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === 'characterData') queued.add(m.target);
      else m.addedNodes.forEach((n) => { if (n.nodeType === 1 || n.nodeType === 3) queued.add(n); });
    }
    if (queued.size && !raf) raf = requestAnimationFrame(flush);
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
}

// ---- canvas ---------------------------------------------------------------------------------
const imgs = new Map();
let onLoad = null;
export function setIconRedraw(fn) { onLoad = fn; }
export function notifyArtLoaded() { if (onLoad) onLoad(); }
const norm = (e) => String(e).replace(/️/g, '');

// returns a loaded <img> for an emoji (or icon name) or null while loading / missing
export function iconImage(key) {
  const k = norm(key);
  const name = EMOJI_ICON[k] || (k in FALLBACK || /^[a-z_]+$/.test(k) ? k : null);
  if (!name) return null;
  let rec = imgs.get(name);
  if (!rec) {
    const im = new Image();
    rec = { im, ok: false, bad: false };
    im.onload = () => { rec.ok = true; if (onLoad) onLoad(); };
    im.onerror = () => {
      const fb = FALLBACK[name];
      if (fb && !rec.fb) { rec.fb = true; im.src = url(fb); } else rec.bad = true;
    };
    im.src = url(name);
    imgs.set(name, rec);
  }
  return rec.ok ? rec.im : null;
}
export function drawIcon(ctx, key, x, y, size) {
  const im = iconImage(key);
  if (!im) return false;
  ctx.drawImage(im, x - size / 2, y - size / 2, size, size);
  return true;
}

// ---- advisor portraits ------------------------------------------------------------------------
const PORTRAIT = { economy: 'adv_economic', foreign: 'adv_foreign', agriculture: 'adv_agriculture', energy: 'adv_energy', science: 'adv_science', culture: 'adv_culture', faith: 'adv_faith', military: 'adv_military', hazards: 'adv_disaster', explorer: 'adv_explorer' };
export function portraitEmb(id, emblem, big) {
  const span = document.createElement('span');
  span.className = 'emb' + (big ? ' big' : '');
  const name = PORTRAIT[id];
  if (!name) { span.textContent = emblem; return span; }
  const im = document.createElement('img');
  im.className = 'pt'; im.alt = ''; im.decoding = 'async'; im.loading = 'lazy'; im.src = `${ART}portraits/${name}.webp?v=${ART_V}`;
  im.onerror = () => { span.classList.remove('portrait'); span.textContent = emblem; };
  span.classList.add('portrait'); span.appendChild(im);
  return span;
}

// ---- wonder scenes ----------------------------------------------------------------------------
const SCENES = [
  ['Sagarmatha National', 'wonder_sagarmatha_np'], ['Sagarmatha', 'wonder_everest'], ['Lhotse', 'wonder_everest'], ['Cho Oyu', 'wonder_everest'],
  ['Kangchenjunga', 'wonder_kangchenjunga'], ['Makalu', 'wonder_kangchenjunga'], ['Annapurna', 'wonder_annapurna'], ['Dhaulagiri', 'wonder_annapurna'],
  ['Manaslu', 'wonder_annapurna'], ['Kathmandu Durbar', 'wonder_kathmandu_durbar'], ['Patan', 'wonder_patan'], ['Bhaktapur', 'wonder_bhaktapur'],
  ['Swayambhunath', 'wonder_swayambhu'], ['Boudhanath', 'wonder_boudhanath'], ['Pashupatinath', 'wonder_pashupatinath'],
  ['Changu Narayan', 'wonder_changunarayan'], ['Chitwan', 'wonder_chitwan'], ['Bardiya', 'wonder_chitwan'], ['Lumbini', 'wonder_lumbini'],
  ['Janaki', 'wonder_janakpur'], ['Muktinath', 'wonder_muktinath'], ['Tamakoshi', 'wonder_tamakoshi'], ['Rara', 'wonder_rara'],
  ['Tilicho', 'wonder_tilicho'], ['Gosaikunda', 'wonder_gosaikunda'], ['Tribhuvan University', 'wonder_university'],
];
export function sceneImg(w) {
  const hit = SCENES.find(([k]) => (w.name || '').includes(k));
  const name = hit ? hit[1] : w.motif === 'dam' ? 'wonder_tamakoshi' : w.motif === 'campus' ? 'wonder_university' : 'wonder_generic';
  const im = document.createElement('img');
  im.className = 'scene'; im.alt = ''; im.loading = 'lazy'; im.src = `${ART}scenes/${name}.webp?v=${ART_V}`;
  im.onerror = () => im.remove();
  return im;
}
