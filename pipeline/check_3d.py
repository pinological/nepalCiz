"""check_3d.py - headless browser checks for the 3D page (web/3d/): the 2D City View / advisors / Explorer running inside it.

Serves nothing itself: expects the web/ folder on http://127.0.0.1:8765 (python D:/AI Stuff/cloudflared/serve.py 8765 web).
Checks (desktop 1400x850 then phone 412x800): no console errors / no HTTP >= 400 (catches wrong art paths), all 9 advisors + Explorer render,
City View for an urban city (Kathmandu), another (Birgunj) and a RURAL local level (Samsi) with every tab, an advisor list row moves the camera,
a marker tap and a land click open City View, search works, the Explorer paints a lens on the 3D terrain, and on the phone the panels sit below the bar.
Run: python pipeline/check_3d.py        (software WebGL, so allow a couple of minutes)
"""
import json, os, sys
from playwright.sync_api import sync_playwright

URL = os.environ.get("URL3D", "http://127.0.0.1:8765/3d/")
SHOTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "screens")
os.makedirs(SHOTS, exist_ok=True)
fails = []


def out(s):
    sys.stdout.buffer.write((s + "\n").encode("utf-8", "replace"))
    sys.stdout.flush()


def check(ok, msg):
    out(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])

    def open_page(vp, **kw):
        ctx = b.new_context(viewport=vp, **kw)
        pg = ctx.new_page()
        errs, bad = [], []
        pg.on("pageerror", lambda e: errs.append("PAGEERROR " + str(e)[:200]))
        pg.on("console", lambda m: errs.append(m.type + ": " + m.text[:160]) if m.type == "error" else None)
        pg.on("response", lambda r: bad.append("%d %s" % (r.status, r.url[-70:])) if r.status >= 400 else None)
        pg.on("requestfailed", lambda r: bad.append("FAILED " + r.url[-70:]))
        pg.goto(URL, wait_until="load", timeout=120000)
        pg.wait_for_function("!document.querySelector('#loading')", timeout=90000)
        pg.wait_for_timeout(1500)
        return pg, errs, bad

    # ------------------------------------------------------------------ desktop
    pg, errs, bad = open_page({"width": 1400, "height": 850})
    check(pg.evaluate("!!window.__app && window.__app.cities.length") == 753, "app adapter has all 753 local levels (not just the 293 urban)")

    pg.click("#t-adv"); pg.wait_for_timeout(500)
    n = pg.evaluate("document.querySelectorAll('#dock .adv').length")
    check(n == 10, f"council lists 9 advisors + the Explorer ({n})")
    check(pg.evaluate("document.querySelector('#dock .adv img.pt') !== null"), "advisor portraits are images (art paths resolve from /3d/)")

    for adv in ["economy", "foreign", "agriculture", "energy", "science", "culture", "faith", "military", "hazards", "explorer"]:
        r = pg.evaluate("""async (id) => { await window.__app.openAdvisor(id); await new Promise(r => setTimeout(r, 500));
            const t = document.querySelector('#dock .dock-body').textContent; return [t.length, /NaN|undefined/.test(t)]; }""", adv)
        check(r[0] > 200 and not r[1], f"advisor {adv} renders ({r[0]} chars{', has NaN/undefined' if r[1] else ''})")
    pg.screenshot(path=os.path.join(SHOTS, "v3d_advisor_desktop.png"))

    # an advisor list row flies the camera and outlines hexes
    pg.evaluate("window.__app.openAdvisor('culture')"); pg.wait_for_timeout(900)
    before = pg.evaluate("window.__nepal3d.controls.target.toArray().map(v => Math.round(v))")
    clicked = pg.evaluate("""(() => { const row = document.querySelector('#dock .bl-row, #dock .barrow, #dock [class*=row]'); if (!row) return 'no row'; row.click(); return 'ok'; })()""")
    pg.wait_for_timeout(2500)
    after = pg.evaluate("window.__nepal3d.controls.target.toArray().map(v => Math.round(v))")
    check(clicked == "ok" and before != after, f"clicking an advisor list row moves the camera ({before} -> {after}; {clicked})")
    pg.evaluate("window.__app.closeDock()"); pg.wait_for_timeout(300)

    # City View: urban, urban, rural; every tab
    for label, finder in [("Kathmandu", "c.name === 'Kathmandu'"), ("Birgunj", "c.name === 'Birgunj'"),
                          ("Samsi (rural)", "c.name === 'Samsi'")]:
        info = pg.evaluate("""async (finder) => { const A = window.__app; const c = A.cities.find(c => eval(finder)); if (!c) return 'no city';
            await A.openCity(c.id, false); await new Promise(r => setTimeout(r, 1200));
            const tabs = [...document.querySelectorAll('#panel .tabs button')]; const seen = [];
            for (const t of tabs) { t.click(); await new Promise(r => setTimeout(r, 60)); seen.push(document.querySelector('#panel .tabpane').textContent.length); }
            tabs[0]?.click(); await new Promise(r => setTimeout(r, 60));
            const t = document.querySelector('#panel').textContent;
            return {hex: c.hex, tabs: seen, nan: /NaN|undefined/.test(t), highlight: window.__nepal3d.scene.children.some(o => o.isLineSegments && o.visible && o.geometry.attributes.position && o.geometry.attributes.position.count > 0)}; }""", finder)
        ok = isinstance(info, dict) and len(info["tabs"]) >= 7 and min(info["tabs"]) > 0 and not info["nan"] and info["highlight"]
        check(ok, f"City View {label}: {info}")
    pg.screenshot(path=os.path.join(SHOTS, "v3d_cityview_desktop.png"))
    pg.evaluate("window.__app.closePanel()")

    # tapping a city marker opens its City View
    pos = pg.evaluate("""(() => { const a = window.__nepal3d; const p = a.pts.find(q => q.name === 'Pokhara'); a.host.flyTo(p.x, p.y, 120, 0); return null; })()""")
    pg.wait_for_timeout(1500)
    xy = pg.evaluate("""(() => { const a = window.__nepal3d; const p = a.pts.find(q => q.name === 'Pokhara'); const T = a.camera.position.constructor;
        const v = new T(p.x, p.wy, -p.y).project(a.camera); return [(v.x * 0.5 + 0.5) * innerWidth, (-v.y * 0.5 + 0.5) * innerHeight]; })()""")
    pg.mouse.click(xy[0], xy[1]); pg.wait_for_timeout(2500)
    h2 = pg.evaluate("document.querySelector('#panel.open h2')?.textContent || ''")
    check("Pokhara" in h2, f"tapping the Pokhara marker opens its City View (panel title '{h2}')")
    pg.evaluate("window.__app.closePanel()"); pg.wait_for_timeout(300)

    # clicking bare land shows the place card with City View / District buttons
    pg.mouse.click(700, 520); pg.wait_for_timeout(1200)
    card = pg.evaluate("[getComputedStyle(document.querySelector('#card')).display, document.querySelectorAll('#card .acts button').length, document.querySelector('#card h3')?.textContent]")
    check(card[0] == "block" and card[1] >= 1, f"land click opens the place card with action buttons ({card})")
    if card[1] >= 1:
        pg.click("#card [data-act=city]"); pg.wait_for_timeout(2000)
        check(pg.evaluate("document.querySelector('#panel').classList.contains('open')"), "card 'City View' button opens the panel")
    pg.evaluate("window.__app.closePanel()"); pg.wait_for_timeout(400)

    # the card's District button -> district panel, camera frames the district
    pg.mouse.click(700, 520); pg.wait_for_timeout(1000)
    t0 = pg.evaluate("window.__nepal3d.controls.target.toArray().map(v => Math.round(v))")
    if pg.evaluate("!!document.querySelector('#card [data-act=district]')"):
        pg.click("#card [data-act=district]"); pg.wait_for_timeout(2800)
        d = pg.evaluate("""(() => { const sel = window.__app.selection && window.__app.selection.district; const p = document.querySelector('#panel');
            return {open: p.classList.contains('open'), h2: p.querySelector('h2')?.textContent, want: sel && sel.name, nan: /NaN|undefined/.test(p.textContent), len: p.textContent.length,
                    target: window.__nepal3d.controls.target.toArray().map(v => Math.round(v))}; })()""")
        check(d["open"] and d["h2"] == d["want"] and not d["nan"] and d["len"] > 300 and d["target"] != t0, f"card District button opens the district panel and frames it ({d['h2']}, {d['len']} chars, camera {t0} -> {d['target']})")
    else:
        check(False, "card has a District button")
    pg.evaluate("window.__app.closePanel()")

    # search
    pg.fill("#q", "Biratn"); pg.wait_for_timeout(400)
    hits = pg.evaluate("document.querySelectorAll('#qres button').length")
    check(hits >= 1, f"search finds Biratnagar ({hits} results)")
    if hits:
        pg.click("#qres button"); pg.wait_for_timeout(2000)
        check("Biratnagar" in pg.evaluate("document.querySelector('#panel h2')?.textContent || ''"), "search result opens that City View")
    pg.evaluate("window.__app.closePanel()")

    # Explorer -> a custom lens on the 3D terrain
    pg.evaluate("window.__app.openAdvisor('explorer')"); pg.wait_for_timeout(1500)
    btn = pg.evaluate("""(() => { const b = [...document.querySelectorAll('#dock button')].find(x => /Show on the map|Map X/.test(x.title + x.textContent) || x.title === 'Show on the map'); if (!b) return false; b.click(); return true; })()""")
    pg.wait_for_timeout(2000)
    sel = pg.evaluate("[document.querySelector('#lens').value, getComputedStyle(document.querySelector('#legend')).display]")
    check(btn and sel[0] == "__custom" and sel[1] == "block", f"Explorer 'show on the map' paints a custom lens on the 3D terrain ({btn}, {sel})")

    check(not bad, f"no HTTP errors / failed requests on desktop ({bad[:4]})")
    check(not errs, f"no console / page errors on desktop ({errs[:4]})")
    pg.context.close()

    # ------------------------------------------------------------------ phone
    pg, errs, bad = open_page({"width": 412, "height": 800}, device_scale_factor=2, is_mobile=True, has_touch=True)
    pg.click("#t-adv"); pg.wait_for_timeout(500)
    pg.evaluate("window.__app.openAdvisor('economy')"); pg.wait_for_timeout(1200)
    top = pg.evaluate("[document.querySelector('#bar').getBoundingClientRect().bottom, document.querySelector('#dock').getBoundingClientRect().top]")
    check(top[1] >= top[0] - 1, f"phone: the advisor dock sits below the header ({top})")
    pg.screenshot(path=os.path.join(SHOTS, "v3d_advisor_phone.png"))
    pg.evaluate("window.__app.openCity(window.__app.cities.find(c => c.name === 'Kathmandu').id, true)"); pg.wait_for_timeout(2000)
    ptop = pg.evaluate("[document.querySelector('#bar').getBoundingClientRect().bottom, document.querySelector('#panel').getBoundingClientRect().top, document.querySelector('#panel').classList.contains('open')]")
    check(ptop[2] and ptop[1] >= ptop[0] - 1, f"phone: City View panel opens below the header ({ptop})")
    pg.screenshot(path=os.path.join(SHOTS, "v3d_cityview_phone.png"))
    check(not bad, f"no HTTP errors on phone ({bad[:3]})")
    check(not errs, f"no console / page errors on phone ({errs[:3]})")
    b.close()

out(f"\n{len(fails)} failures")
sys.exit(1 if fails else 0)
