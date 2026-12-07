"""
infrastructure_download.py -- fetch raw inputs for the infrastructure domain.

    python pipeline/infrastructure_download.py

Downloads (re-runnable; skips files that already exist unless --force):
  data/raw/infrastructure/osm/nepal-latest.osm.pbf     Geofabrik Nepal extract (~400 MB, ODbL)
  data/raw/infrastructure/wiki/<page>.json             Wikipedia parse-API HTML of list pages:
        List_of_power_stations_in_Nepal  (hydro / solar / thermal plants, capacity MW, location)
        List_of_airports_in_Nepal        (airports, ICAO/IATA, coordinates, passengers for intl.)
        List_of_universities_in_Nepal    (universities, location, student enrollment)
Raw files are untrusted data: they are only parsed (pbf via pyosmium, HTML via pandas.read_html).
"""
import os, sys, json, requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "infrastructure")
UA = {"User-Agent": "NepalCivDataPipeline/0.1 (open-data research)"}
PBF_URL = "https://download.geofabrik.de/asia/nepal/nepal-latest.osm.pbf"
WIKI_PAGES = ["List_of_power_stations_in_Nepal", "List_of_airports_in_Nepal",
              "List_of_universities_in_Nepal"]


def get(url, path, stream=False, force=False):
    if os.path.exists(path) and os.path.getsize(path) > 0 and not force:
        print("exists", path); return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with requests.get(url, headers=UA, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    os.replace(tmp, path)
    print("saved", path, os.path.getsize(path))


def main():
    force = "--force" in sys.argv
    get(PBF_URL, os.path.join(RAW, "osm", "nepal-latest.osm.pbf"), force=force)
    for p in WIKI_PAGES:
        url = ("https://en.wikipedia.org/w/api.php?action=parse&prop=text|revid&format=json"
               f"&formatversion=2&redirects=1&page={p}")
        get(url, os.path.join(RAW, "wiki", p + ".json"), force=force)


if __name__ == "__main__":
    main()
