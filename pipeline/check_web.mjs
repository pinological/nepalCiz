// check_web.mjs - self-test for the static site (Node 18+, no dependencies).
//   node pipeline/check_web.mjs                 -> checks files on disk
//   node pipeline/check_web.mjs http://localhost:8765   -> also fetches every file over HTTP
// Checks: every web/js/*.js parses (node --check), every web/data/*.json parses, and the data contract holds
// (per-hex arrays have n entries, 753 cities with a hex, rule texts present, lens values sized, source ids known,
// total data size). Exit code 1 on any failure.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', 'web');
const base = process.argv[2];
let fails = 0, notes = 0;
const ok = (m) => console.log('PASS', m);
const fail = (m) => { fails++; console.log('FAIL', m); };
const note = (m) => { notes++; console.log('NOTE', m); };

// 1. JS syntax
for (const f of readdirSync(join(ROOT, 'js')).filter((f) => f.endsWith('.js'))) {
  try { execFileSync(process.execPath, ['--check', join(ROOT, 'js', f)], { stdio: 'pipe' }); ok(`js/${f} parses`); }
  catch (e) { fail(`js/${f}: ${e.stderr?.toString().split('\n').slice(0, 4).join(' ')}`); }
}

// 2. JSON parse
const D = {};
let total = 0;
for (const f of readdirSync(join(ROOT, 'data')).filter((f) => f.endsWith('.json'))) {
  const p = join(ROOT, 'data', f);
  total += statSync(p).size;
  try { D[f.replace('.json', '')] = JSON.parse(readFileSync(p, 'utf8')); ok(`data/${f} parses (${(statSync(p).size / 1024).toFixed(0)} kB)`); }
  catch (e) { fail(`data/${f}: ${e.message}`); }
}
(total < 10e6 ? ok : fail)(`total web/data ${(total / 1e6).toFixed(2)} MB (< 10 MB budget)`);

// 3. contract
const W = D.world;
if (W) {
  const n = W.n;
  for (const k of ['q', 'r', 'prov', 'dist', 'city', 'elev', 'emax', 'shade', 'relief', 'cover', 'feature', 'river', 'area', 'pa', 'pop']) {
    (W[k]?.length === n ? ok : fail)(`world.${k} has ${n} entries`);
  }
  for (const [k, v] of Object.entries(W.tile)) (v.length === n ? ok : fail)(`world.tile.${k} sized`);
  (W.provinces.length === 7 ? ok : fail)('7 provinces (civilizations)');
  (W.districts.length === 77 ? ok : fail)('77 districts');
  const popSum = W.pop.reduce((a, b) => a + b, 0);
  (Math.abs(popSum - 29164578) < 5000 ? ok : fail)(`hex population ${popSum.toLocaleString()} ≈ census 29,164,578`);
  for (const L of D.lenses?.lenses || []) {
    if (L.values.length !== n) fail(`lens ${L.id} values sized ${L.values.length}`);
    if (!L.description) fail(`lens ${L.id} lacks description`);
  }
  ok(`${D.lenses?.lenses.length} lenses sized and described`);
}
const C = D.cities?.cities || [];
(C.length === 753 ? ok : fail)(`753 local levels (cities): ${C.length}`);
(C.filter((c) => c.urban).length === 293 ? ok : fail)('293 urban local levels get banners');
const noHex = C.filter((c) => !(c.hex >= 0)).length;
(noHex <= 2 ? ok : fail)(`cities without a hex: ${noHex}`);
const cvMissing = C.filter((c) => !D.cityview?.cities?.[c.id]).length;
(cvMissing === 0 ? ok : fail)(`City View detail for every city (missing ${cvMissing})`);
(D.cities?.rule?.length > 50 ? ok : fail)('city-district rule text present');
(D.wonders?.rules?.every((r) => r.text?.length > 30) ? ok : fail)(`wonder rules have text (${D.wonders?.wonders.length} wonders)`);
(D.resources?.types?.every((t) => t.rule?.length > 20) ? ok : fail)(`resource rules have text (${D.resources?.items.length} items)`);
const sids = new Set((D.sources || []).map((s) => s.id));
const used = new Set([...(D.lenses?.lenses || []).map((l) => l.source), ...(D.nation?.yields || []).map((y) => y.source), ...(D.resources?.types || []).map((t) => t.source), ...(D.wonders?.rules || []).map((r) => r.source)]);
const unknown = [...used].filter((s) => s && !sids.has(s));
(unknown.length === 0 ? ok : fail)(`every source id used is in sources.json (${sids.size} sources)${unknown.length ? ': ' + unknown : ''}`);
for (const lvl of ['explorer_provinces', 'explorer_districts', 'explorer_munis']) {
  const E = D[lvl]; if (!E) { fail(lvl + ' missing'); continue; }
  const bad = E.columns.filter((c) => c.length !== E.keys.length).length;
  (bad === 0 ? ok : fail)(`${lvl}: ${E.keys.length} rows × ${E.fields.length} columns, all columns sized`);
}
if (D.explorer_districts?.keys.length !== 77) fail('explorer_districts should have 77 rows');
if (D.explorer_munis?.keys.length !== 753) fail('explorer_munis should have 753 rows');

// 4. HTTP
if (base) {
  const files = ['index.html', 'css/style.css', ...readdirSync(join(ROOT, 'js')).map((f) => 'js/' + f), ...readdirSync(join(ROOT, 'data')).map((f) => 'data/' + f)];
  for (const f of files) {
    try {
      const r = await fetch(`${base}/${f}`);
      const body = await r.arrayBuffer();
      (r.ok && body.byteLength > 0 ? ok : fail)(`GET /${f} -> ${r.status} (${body.byteLength} B, ${r.headers.get('content-type')})`);
      if (f.endsWith('.js') && !/javascript/.test(r.headers.get('content-type') || '')) note(`${f} served as ${r.headers.get('content-type')} (ES modules need a JavaScript MIME type)`);
    } catch (e) { fail(`GET /${f}: ${e.message}`); }
  }
}
console.log(`\n${fails ? 'FAILED' : 'ALL PASSED'}: ${fails} failure(s), ${notes} note(s)`);
process.exit(fails ? 1 : 0);
