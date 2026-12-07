"""
hazards_download.py -- fetch raw hazard data for the Nepal Civ "hazards" domain.

    python pipeline/hazards_download.py [bipad|usgs|shakemap|hdx|lhasa|jrc|all]

Writes into data/raw/hazards/ (all downloaded content is treated as untrusted data):
  bipad/incidents.jsonl.gz   BIPAD Portal incident API (Govt of Nepal, MoHA/NDRRMA), compacted:
                             id, title, incidentOn, hazard id, point, ward centroid, BIPAD municipality id,
                             and the main loss counters.
  bipad/hazards.json         BIPAD hazard type list.
  usgs/comcat_m4.5.csv       USGS ComCat events M>=4.5 in 79.5-88.8E, 25.8-31.0N, 1900-today.
  usgs/shakemap_<id>.xml.zip USGS ShakeMap grid.xml for Gorkha 2015 (us20002926), Dolakha aftershock
                             M7.3 (us20002ejl) and Jajarkot 2023 (looked up from ComCat).
  (other sources are fetched by their own functions; see hazards.py for processing)
Re-runnable: existing files are kept unless --force.
"""
import os, sys, json, gzip, time, io
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "hazards")
FORCE = "--force" in sys.argv
S = requests.Session()
S.headers["User-Agent"] = "nepal-civ-data-pipeline/0.1"

LOSS_KEYS = ["peopleDeathCount", "peopleMissingCount", "peopleInjuredCount", "peopleAffectedCount",
             "familyAffectedCount", "familyRelocatedCount", "livestockDestroyedCount",
             "infrastructureDestroyedHouseCount", "infrastructureAffectedHouseCount",
             "infrastructureEconomicLoss", "agricultureEconomicLoss", "estimatedLoss"]


def get(url, tries=6, timeout=180, **kw):
    for i in range(tries):
        try:
            r = S.get(url, timeout=timeout, **kw)
            if r.status_code == 200:
                return r
            print("  HTTP", r.status_code, url[:120])
        except Exception as e:
            print("  err", e, url[:120])
        time.sleep(3 * (i + 1))
    raise RuntimeError("failed: " + url)


def bipad():
    d = os.path.join(RAW, "bipad"); os.makedirs(d, exist_ok=True)
    out = os.path.join(d, "incidents.jsonl.gz")
    hz = get("https://bipadportal.gov.np/api/v1/hazard/?format=json&limit=200").json()["results"]
    json.dump([{k: h.get(k) for k in ("id", "title", "titleNe", "type")} for h in hz],
              open(os.path.join(d, "hazards.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    if os.path.exists(out) and not FORCE:
        print("bipad: exists"); return
    tmp = out + ".part"
    n, off, LIM = 0, 0, 1000
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        while True:
            url = ("https://bipadportal.gov.np/api/v1/incident/?format=json&limit=%d&offset=%d"
                   "&expand=loss,wards&fields=id,title,point,incident_on,hazard,loss,wards&ordering=id") % (LIM, off)
            res = get(url).json().get("results", [])
            if not res:
                break
            for r in res:
                loss = r.get("loss") or {}
                if not isinstance(loss, dict): loss = {}
                w = (r.get("wards") or [])
                w0 = w[0] if w and isinstance(w[0], dict) else {}
                rec = {"id": r["id"], "title": r.get("title"), "on": r.get("incidentOn"), "hz": r.get("hazard"),
                       "pt": (r.get("point") or {}).get("coordinates"),
                       "wc": (w0.get("centroid") or {}).get("coordinates"), "bm": w0.get("municipality"),
                       "loss": {k: loss.get(k) for k in LOSS_KEYS if loss.get(k)}}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n"); n += 1
            off += LIM
            print("  bipad offset", off, "records", n, "last id", res[-1]["id"], flush=True)
            if len(res) < LIM:
                break
    os.replace(tmp, out); print("bipad: wrote", n)


COMCAT = "https://earthquake.usgs.gov/fdsnws/event/1/query"


def usgs():
    d = os.path.join(RAW, "usgs"); os.makedirs(d, exist_ok=True)
    out = os.path.join(d, "comcat_m4.5.csv")
    if not os.path.exists(out) or FORCE:
        r = get(COMCAT, params=dict(format="csv", minlatitude=25.8, maxlatitude=31.0, minlongitude=79.5,
                                    maxlongitude=88.8, minmagnitude=4.5, starttime="1900-01-01", orderby="time-asc"))
        open(out, "wb").write(r.content); print("comcat rows", r.text.count("\n") - 1)


SHAKE = {"gorkha2015": "us20002926", "dolakha2015": "us20002ejl", "jajarkot2023": None}


def shakemap():
    d = os.path.join(RAW, "usgs"); os.makedirs(d, exist_ok=True)
    if SHAKE["jajarkot2023"] is None:
        r = get(COMCAT, params=dict(format="geojson", starttime="2023-11-03", endtime="2023-11-04",
                                    minlatitude=28, maxlatitude=29.5, minlongitude=81.5, maxlongitude=83, minmagnitude=5)).json()
        SHAKE["jajarkot2023"] = r["features"][0]["id"]; print("jajarkot id", SHAKE["jajarkot2023"])
    meta = {}
    for key, eid in SHAKE.items():
        out = os.path.join(d, "shakemap_%s.xml.zip" % key)
        det = get(COMCAT, params=dict(eventid=eid, format="geojson")).json()
        p = det["properties"]
        meta[key] = {"eventid": eid, "mag": p["mag"], "time": p["time"], "place": p["place"],
                     "lon": det["geometry"]["coordinates"][0], "lat": det["geometry"]["coordinates"][1],
                     "depth_km": det["geometry"]["coordinates"][2], "url": p["url"]}
        if os.path.exists(out) and not FORCE:
            continue
        sm = det["properties"]["products"]["shakemap"][0]["contents"]
        k = next((k for k in sm if k.endswith("grid.xml.zip")), None) or next(k for k in sm if k.endswith("grid.xml"))
        r = get(sm[k]["url"])
        if k.endswith(".zip"):
            open(out, "wb").write(r.content)
        else:
            import zipfile
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("grid.xml", r.content)
        print("shakemap", key, eid, len(r.content))
    json.dump(meta, open(os.path.join(d, "shakemap_events.json"), "w"), indent=1)


if __name__ == "__main__":
    what = [a for a in sys.argv[1:] if not a.startswith("--")] or ["all"]
    fns = {"bipad": bipad, "usgs": usgs, "shakemap": shakemap}
    for w in (fns if "all" in what else what):
        fns[w]()
