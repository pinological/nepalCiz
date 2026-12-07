"""
nature_culture_download.py -- raw downloads for the nature & culture domain (re-runnable; skips existing files).

    python pipeline/nature_culture_download.py [osm] [wikidata]

Writes to data/raw/nature_culture/:
  osm_protected.json   protected areas (ways; relations without members)
  osm_protected_rel.json  protected-area relations with member geometry
                       (boundary=protected_area / national_park, leisure=nature_reserve), out geom
  osm_peaks.json       named natural=peak / volcano nodes in Nepal
  osm_worship.json     amenity=place_of_worship (nodes/ways/relations, centers) in Nepal
  osm_glaciers.json    natural=glacier ways/relations, out geom (Nepal bbox)
  osm_hiking.json      route=hiking / foot relations in Nepal, out geom
  osm_heritage.json    historic / tourism=attraction named features with heritage / wikidata tags (centers)
  wd_whs.json          Wikidata: items in Nepal with a World Heritage Site ID (P757) or WHS heritage designation
  wd_mountains.json    Wikidata: mountains in Nepal with elevation >= 6000 m
Downloaded files are data only; nothing in them is executed.
"""
import os, sys, time, requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "nature_culture")
UA = {"User-Agent": "nepal-civ-data-pipeline/0.1"}
AREA = 'area["ISO3166-1"="NP"][admin_level=2]->.np;'
BB = "(26.3,80.0,30.5,88.25)"
# Nepal runs NW-SE, so a union of 1-degree boxes avoids most of India/Tibet (results are clipped to Nepal later).
# Area filters (area["ISO3166-1"="NP"]) time out on public Overpass servers, so boxes are used instead.
BOXES = [(28.55, 80.0, 30.5, 81.0), (28.0, 81.0, 30.5, 82.0), (27.55, 82.0, 30.0, 83.0), (27.3, 83.0, 29.4, 84.0),
         (26.95, 84.0, 29.25, 85.0), (26.5, 85.0, 28.45, 86.0), (26.35, 86.0, 28.15, 87.0), (26.3, 87.0, 27.95, 88.25)]


def boxed(stmt):
    """Union of stmt over BOXES, stmt like 'node["natural"="peak"]'."""
    return "(" + "".join(f"{stmt}({a},{b},{c},{d});" for a, b, c, d in BOXES) + ")"


def overpass(q, name):
    out = os.path.join(RAW, name)
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return
    os.makedirs(RAW, exist_ok=True)
    for attempt in range(3):
        for ep in ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
                   "https://overpass.kumi.systems/api/interpreter"]:
            try:
                r = requests.post(ep, data={"data": q}, headers=UA, timeout=900)
                if r.status_code == 200 and b'"elements"' in r.content[:3000]:
                    open(out, "wb").write(r.content); print("ok", name, len(r.content)); return
                print("overpass", ep, r.status_code)
            except Exception as e:
                print("overpass", ep, e)
        time.sleep(30)
    print("FAILED", name)


def osm():
    overpass(f'[out:json][timeout:600];{AREA}(relation["boundary"~"protected_area|national_park"](area.np);'
             f'way["boundary"~"protected_area|national_park"](area.np);relation["leisure"="nature_reserve"](area.np);'
             f'way["leisure"="nature_reserve"](area.np););out tags geom;', "osm_protected.json")
    # 'out tags geom' drops relation members, so protected-area relations are fetched again with 'out geom'
    overpass(f'[out:json][timeout:600];{AREA}(relation["boundary"~"protected_area|national_park"](area.np);'
             f'relation["leisure"="nature_reserve"](area.np););out geom;', "osm_protected_rel.json")
    overpass(f'[out:json][timeout:300];' + boxed('node["natural"~"^(peak|volcano)$"]["name"]') + ';out;', "osm_peaks.json")
    overpass(f'[out:json][timeout:600];' + boxed('nwr["amenity"="place_of_worship"]') + ';out center;', "osm_worship.json")
    overpass(f'[out:json][timeout:900];(' + boxed('way["natural"="glacier"]') + ';' + boxed('relation["natural"="glacier"]') + ';);out geom;',
             "osm_glaciers.json")
    overpass(f'[out:json][timeout:600];' + boxed('relation["route"~"^(hiking|foot)$"]') + ';out geom;', "osm_hiking.json")
    overpass(f'[out:json][timeout:600];(' + boxed('nwr["heritage"]') + ';' + boxed('nwr["historic"]["name"]') + ';'
             + boxed('nwr["tourism"="attraction"]["name"]') + ';);out center;', "osm_heritage.json")


def sparql(q, name):
    out = os.path.join(RAW, name)
    if os.path.exists(out) and os.path.getsize(out) > 0:
        return
    r = requests.get("https://query.wikidata.org/sparql", params={"query": q, "format": "json"},
                     headers={**UA, "Accept": "application/sparql-results+json"}, timeout=300)
    print(name, r.status_code, len(r.content))
    if r.status_code == 200:
        open(out, "wb").write(r.content)


def wikidata():
    sparql("""SELECT ?item ?itemLabel ?whs ?coord ?designationLabel ?parent ?parentLabel WHERE {
      ?item wdt:P17 wd:Q837 .
      { ?item wdt:P757 ?whs } UNION { ?item wdt:P1435 ?designation . ?designation wdt:P279* wd:Q9259 }
      OPTIONAL { ?item wdt:P625 ?coord }
      OPTIONAL { ?item wdt:P361 ?parent }
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } }""", "wd_whs.json")
    sparql("""SELECT ?item ?itemLabel ?elev ?coord ?prom ?first WHERE {
      ?item wdt:P17 wd:Q837 ; wdt:P2044 ?elev ; wdt:P625 ?coord .
      FILTER(?elev >= 6000)
      OPTIONAL { ?item wdt:P2660 ?prom }
      OPTIONAL { ?item wdt:P1619 ?first }
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } }""", "wd_mountains.json")


if __name__ == "__main__":
    which = sys.argv[1:] or ["osm", "wikidata"]
    for w in which:
        globals()[w]()
