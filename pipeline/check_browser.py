"""check_browser.py - headless end-to-end check of the Nepal Civ web app (Playwright + installed Chrome/Edge).

    python pipeline/check_browser.py [port]      (serves web/ itself on the port, default 8799)

Loads the app at desktop (1400x900) and phone (375x812) size and checks: no console errors / page errors,
every lens renders (legend opens, no exception), yield report popover visible, Explorer table + scatter,
City View with every tab (incl. 3-category mother tongue), advisors, phone advisor->panel not covered,
bad #at= hash is clamped. Saves docs/screens/final_desktop.png and final_mobile.png. Exit 1 on failure.
"""
import sys, os, threading, functools, http.server, socketserver, json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
SHOTS = os.path.join(ROOT, "docs", "screens")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8799

fails = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", PORT), functools.partial(Quiet, directory=WEB))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def launch(p):
    for ch in ("chrome", "msedge", None):
        try:
            return p.chromium.launch(channel=ch, headless=True) if ch else p.chromium.launch(headless=True)
        except Exception as e:
            print("  (browser channel", ch, "unavailable:", str(e).splitlines()[0], ")")
    raise SystemExit("no headless browser available")


def run():
    from playwright.sync_api import sync_playwright
    httpd = serve()
    url = f"http://127.0.0.1:{PORT}/"
    os.makedirs(SHOTS, exist_ok=True)
    with sync_playwright() as p:
        br = launch(p)
        # ---------------------------------------------------------------- desktop
        errs = []
        pg = br.new_page(viewport={"width": 1400, "height": 900})
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(url)
        pg.wait_for_function("window.__app && window.__app.cities && window.__app.map && window.__app.map.cam", timeout=60000)
        pg.wait_for_timeout(1500)
        cam = pg.evaluate("({...window.__app.map.cam, b: window.__app.map.bounds})")
        check(cam["b"]["minx"] <= cam["cx"] <= cam["b"]["maxx"] and cam["b"]["miny"] <= cam["cy"] <= cam["b"]["maxy"], f"desktop home camera over Nepal ({cam['cx']:.0f},{cam['cy']:.0f})")
        # lenses
        res = pg.evaluate("""async () => {
          const A = window.__app, out = [];
          for (const L of A.lensData.lenses) {
            try { A.setLens(L.id); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
              const lg = document.querySelector('#legend');
              out.push([L.id, lg.classList.contains('open') && lg.textContent.length > 10, /NaN|undefined/.test(lg.textContent)]); }
            catch (e) { out.push([L.id, false, String(e)]); }
          }
          A.setLens(null); return out; }""")
        bad = [r for r in res if not r[1] or r[2]]
        check(len(res) >= 30 and not bad, f"{len(res)} lenses render with a legend" + (f" (bad: {bad})" if bad else ""))
        # hydro legend zero swatch
        pg.evaluate("window.__app.setLens('hydro')")
        z = pg.evaluate("document.querySelector('#legend .lg-zero')?.textContent || ''")
        check("hexes" in z, f"hydro legend has a zero swatch ({z.strip()[:60]})")
        pg.evaluate("window.__app.setLens(null)")
        # yield report popover visible
        pg.click("#stats .stat >> nth=3")
        pg.wait_for_timeout(200)
        vis = pg.evaluate("""(() => { const b = document.querySelector('#yieldpop'); if (!b) return 'missing';
            const r = b.getBoundingClientRect(); const top = document.elementFromPoint(r.left + r.width/2, r.top + 40);
            return getComputedStyle(b).position + ' ' + (b.contains(top) ? 'ontop' : 'covered') + ' ' + Math.round(r.width); })()""")
        check(vis.startswith("fixed ontop"), f"yield report popover is visible ({vis})")
        pg.mouse.click(60, 860)
        pg.wait_for_timeout(150)
        check(pg.evaluate("!document.querySelector('#yieldpop')"), "yield report closes on outside click")
        # stats chips fit
        fit = pg.evaluate("(() => { const s = document.querySelector('#stats'); return [s.scrollWidth, s.clientWidth]; })()")
        check(fit[0] <= fit[1] + 2, f"all stat chips fit at 1400 px ({fit[0]} <= {fit[1]})")
        # explorer
        pg.evaluate("window.__app.openAdvisor('explorer')")
        pg.wait_for_timeout(1500)
        ex = pg.evaluate("[document.querySelectorAll('#dock tr').length, document.querySelectorAll('#dock svg circle').length]")
        check(ex[0] > 20 and ex[1] > 20, f"Explorer table rows {ex[0]}, scatter points {ex[1]}")
        txt = pg.evaluate("document.querySelector('#dock').textContent")
        check("Entertainment Complex" not in txt, "Explorer has no stale economy civ_* district columns")
        # advisors
        for adv in ["economy", "foreign", "agriculture", "energy", "science", "culture", "faith", "military", "hazards"]:
            ok = pg.evaluate(f"""async () => {{ try {{ await window.__app.openAdvisor('{adv}'); return document.querySelector('#dock .dock-body').textContent.length; }} catch (e) {{ return String(e); }} }}""")
            check(isinstance(ok, int) and ok > 200, f"advisor {adv} renders ({ok if isinstance(ok, int) else ok[:80]} chars)")
        pg.evaluate("window.__app.closeDock()")
        # city view: Kathmandu + Birgunj (3 tongue categories) + Samsi (formerly no hex)
        for name in ["Kathmandu", "Birgunj", "Samsi"]:
            info = pg.evaluate(f"""async () => {{
              const A = window.__app; const c = A.cities.find(c => c.name.startsWith('{name}'));
              if (!c) return 'no city'; await A.openCity(c.id, false); await new Promise(r => setTimeout(r, 900));
              const tabs = [...document.querySelectorAll('#panel .tabs button')]; const seen = [];
              for (const t of tabs) {{ t.click(); await new Promise(r => setTimeout(r, 60)); seen.push(document.querySelector('#panel .tabpane').textContent.length); }}
              tabs[0]?.click(); await new Promise(r => setTimeout(r, 60));
              const t = document.querySelector('#panel').textContent;
              return {{hex: c.hex, tabs: seen, nan: /NaN|undefined/.test(t), zeroStud: /\\(0 students\\)/.test(t), other: /Other tongues/.test(t)}}; }}""")
            check(isinstance(info, dict) and info["hex"] >= 0 and len(info["tabs"]) >= 7 and min(info["tabs"]) > 0 and not info["nan"] and not info["zeroStud"],
                  f"City View {name}: {info}")
            if name == "Birgunj":
                check(info["other"], "Birgunj mother tongue shows 'Other tongues'")
        pg.evaluate("window.__app.setLens('density')")
        pg.evaluate("window.__app.closePanel()")
        pg.evaluate("window.__app.map.home()")
        pg.wait_for_timeout(1200)
        pg.screenshot(path=os.path.join(SHOTS, "final_desktop.png"))
        check(not errs, f"desktop: no console errors ({errs[:3]})")
        pg.close()
        # ---------------------------------------------------------------- bad hash is clamped
        pg = br.new_page(viewport={"width": 1400, "height": 900})
        pg.goto(url + "#at=3.5,-387.0,0.00")
        pg.wait_for_function("window.__app && window.__app.map && window.__app.map.cam", timeout=60000)
        pg.wait_for_timeout(1200)
        cam = pg.evaluate("({...window.__app.map.cam, b: window.__app.map.bounds})")
        check(cam["b"]["miny"] <= cam["cy"] <= cam["b"]["maxy"], f"bad #at= hash clamped (cy {cam['cy']:.0f}, bounds {cam['b']['miny']:.0f}..{cam['b']['maxy']:.0f})")
        pg.close()
        # ---------------------------------------------------------------- phone
        errs = []
        ctx = br.new_context(viewport={"width": 375, "height": 812}, is_mobile=True, has_touch=True, device_scale_factor=2)
        pg = ctx.new_page()
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(url)
        pg.wait_for_function("window.__app && window.__app.cities && window.__app.map && window.__app.map.cam", timeout=60000)
        pg.wait_for_timeout(1500)
        lb = pg.evaluate("""(() => { const b = [...document.querySelectorAll('#lensdock .ldbtn')].find(x => x.textContent.includes('Lenses'));
            const r = b.getBoundingClientRect(); return [r.left, r.right, innerWidth]; })()""")
        check(lb[0] >= 0 and lb[1] <= lb[2], f"phone: Lenses button on screen ({lb})")
        pg.screenshot(path=os.path.join(SHOTS, "final_mobile.png"))
        pg.evaluate("window.__app.openAdvisor('economy')")
        pg.wait_for_timeout(1200)
        pg.evaluate("window.__app.openCity(window.__app.cities[0].id, true)")
        pg.wait_for_timeout(1200)
        cov = pg.evaluate("""(() => { const p = document.querySelector('#panel'); const r = p.getBoundingClientRect();
            const t = document.elementFromPoint(r.left + r.width/2, r.top + 60); return p.classList.contains('open') && p.contains(t); })()""")
        check(cov, "phone: panel opened from an advisor is not covered by the dock")
        pg.screenshot(path=os.path.join(SHOTS, "final_mobile_cityview.png"))
        check(not errs, f"phone: no console errors ({errs[:3]})")
        br.close()
    httpd.shutdown()
    print(f"\n{len(fails)} failures")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    run()
