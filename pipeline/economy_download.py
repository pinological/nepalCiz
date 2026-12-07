"""
economy_download.py -- fetch raw inputs for the Economy domain.

Idempotent (skips files already present). Everything lands in data/raw/economy/.

  * NSO "National Accounts Statistics of Nepal 2025/26" PDF (provincial GDP by ISIC section, Annex II)
  * NSO Census 2021 results API (censusapi.cbs.gov.np, the backend of censusresults.nsonepal.gov.np):
      - /economic for nation, 77 districts and 753 local levels (employed persons by ISIC industry,
        occupation, employment status, institutional sector, activity status)
      - /map district values: population, absentee-abroad households, internet, smartphone ...
      - area code list (district + local-level ids used by the API), scraped from the site's JS bundle
  * NHDR 2014 district tables via OpenNepal (archived on the Wayback Machine): district GVA by sector
    (2011, Rs million), per-capita income, labour productivity; district HDI 2011
  * NLSS-IV 2022/23 province household/per-capita income (NSO open data portal, archived copy)
  * OPHI Global MPI subnational results (HDX)
  * MoALD "Statistical Information on Nepalese Agriculture 2078/79 (2021/22)" PDF (archived copy)
  * MoCTCA "Nepal Tourism Statistics 2023" PDF (archived copy) -- protected-area visitor counts
  * WorldPop 2021 constrained population, 1 km (R2025A) -- hex weights for derived per-hex GDP
  * OSM via Overpass: banks, ATMs, money transfer, hotels/guest houses/resorts, industrial landuse,
    protected-area centres

Usage:  python pipeline/economy_download.py
"""
import os, re, json, time
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "economy")
UA = {"User-Agent": "nepal-civ-data-pipeline/0.1"}
WB = "http://web.archive.org/web/{ts}id_/{url}"
CENSUS_API = "https://censusapi.cbs.gov.np/api/v1"


def fetch(url, path, timeout=600, alt=None, kind=None):
    """Download url -> path. alt = list of fallback urls. kind='pdf' checks the magic bytes."""
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return True
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for u in [url] + list(alt or []):
        try:
            r = requests.get(u, headers=UA, stream=True, timeout=timeout)
        except Exception as e:
            print("  !", e.__class__.__name__, u); continue
        if r.status_code != 200:
            print("  !", r.status_code, u); continue
        tmp = path + ".part"
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        with open(tmp, "rb") as f:
            head = f.read(8)
        if kind == "pdf" and not head.startswith(b"%PDF"):
            print("  ! not a pdf", u); os.remove(tmp); continue
        if kind == "csv" and head.lstrip().startswith(b"<"):
            print("  ! html instead of csv", u); os.remove(tmp); continue
        os.replace(tmp, path)
        print("  ok", os.path.basename(path))
        return True
    return False


# ------------------------------------------------------------------ documents / tables
def documents():
    na = "https://giwmscdnone.gov.np/media/pdf_upload/National%20Accounts%20Statistics%20of%20Nepal%202025_26_oszafcl.pdf"
    fetch(na, os.path.join(RAW, "nso_national_accounts_2025_26.pdf"), kind="pdf")

    sina = "https://moald.gov.np/wp-content/uploads/2023/08/Statistical-Information-on-Nepalese-Agriculture-2078-79-2021-22.pdf"
    fetch(sina, os.path.join(RAW, "sina_2078_79.pdf"), kind="pdf", alt=[WB.format(ts="2024", url=sina)])

    nts = "https://www.tourism.gov.np//files/statistics/29.pdf"
    fetch(nts, os.path.join(RAW, "nts_2023.pdf"), kind="pdf", alt=[WB.format(ts="20240814090701", url=nts)])

    opn = "http://data.opennepal.net/sites/default/files/resources/"
    for f, out in [("Distict%20wise%20per%20capita%20income.csv", "opn_pcgni_2014.csv"),
                   ("District%20wise%20HDI_2011.csv", "opn_hdi_2011.csv"),
                   ("Labour%20Productivity%202014_1.csv", "opn_labprod_2014.csv")]:
        fetch(opn + f, os.path.join(RAW, out), kind="csv", timeout=90,
              alt=[WB.format(ts="2020", url=opn + f)])

    nlss = ("https://data.nsonepal.gov.np/dataset/b6c3c19b-4b15-44bf-8653-1571e76dad14/resource/"
            "9125dd56-bcf4-453c-959c-ace0c608b158/download/"
            "12.1.3-nominal-household-income-and-per-capita-income-rs.-in-province.csv")
    fetch(nlss, os.path.join(RAW, "nlss4_province_income.csv"), kind="csv", timeout=60,
          alt=[WB.format(ts="2024", url=nlss)])

    fetch("https://data.humdata.org/dataset/42b16840-3a56-4a20-9314-7aa171f1136c/resource/"
          "45b18fbb-ab0d-4f54-ae23-c078f1eccf25/download/subnational-results-mpi.xlsx",
          os.path.join(RAW, "subnational_mpi.xlsx"))

    fetch("https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A/2021/NPL/v1/1km_ua/constrained/"
          "npl_pop_2021_CN_1km_R2025A_UA_v1.tif", os.path.join(RAW, "worldpop_npl_2021_1km.tif"))


# ------------------------------------------------------------------ census 2021 API
def census_codes():
    """Scrape the district / local-level id list the census site uses (embedded in its JS bundle)."""
    out = os.path.join(RAW, "census2021_area_codes.json")
    if os.path.exists(out):
        return json.load(open(out, encoding="utf-8"))
    base = "https://censusresults.nsonepal.gov.np"
    html = requests.get(base + "/population", headers=UA, timeout=60).text
    js = ""
    for c in sorted(set(re.findall(r'/_next/static/[^"]*\.js', html))):
        js += requests.get(base + c, headers=UA, timeout=60).text
    munis = re.findall(r'\{district:"(\d+)",value:"(\d+)",label:"([^"]+)",no_of_wards:(\d+)\}', js)
    dists = re.findall(r'\{label:"([^"]+)",value:"(\d+)",province:"(\d)"\}', js)
    res = {"source": base, "districts": [dict(name=a, id=int(b), province=int(c)) for a, b, c in dists],
           "munis": [dict(district=int(a), id=int(b), name=c, wards=int(w)) for a, b, c, w in munis]}
    assert len(res["districts"]) == 77 and len(res["munis"]) == 753, (len(res["districts"]), len(res["munis"]))
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    return res


def api_get(path, params, out):
    if os.path.exists(out):
        return True
    for k in range(4):
        try:
            r = requests.get(CENSUS_API + path, params=params, headers=UA, timeout=60)
            if r.status_code == 200 and r.json().get("success"):
                json.dump(r.json()["data"], open(out, "w", encoding="utf-8"), ensure_ascii=False)
                return True
            print("  !", r.status_code, path, params)
        except Exception as e:
            print("  !", e.__class__.__name__, path, params)
        time.sleep(2 * (k + 1))
    return False


def census():
    codes = census_codes()
    d = os.path.join(RAW, "census_api")
    os.makedirs(d, exist_ok=True)
    api_get("/economic", {}, os.path.join(d, "economic_nation.json"))
    prov_of = {x["id"]: x["province"] for x in codes["districts"]}
    for x in codes["districts"]:
        api_get("/economic", {"province": x["province"], "district": x["id"]},
                os.path.join(d, f"economic_d{x['id']:02d}.json"))
    md = os.path.join(d, "muni")
    os.makedirs(md, exist_ok=True)
    for m in codes["munis"]:
        api_get("/economic", {"province": prov_of[m["district"]], "district": m["district"], "municipality": m["id"]},
                os.path.join(md, f"economic_d{m['district']:02d}_m{m['id']:02d}.json"))
    maps = [("population", t) for t in ["pop_size", "average_household", "pop_literacy_rate"]] + \
           [("household", t) for t in ["absent_abroad_household", "absent_abroad_male", "absent_abroad_female",
                                        "absent_country_household", "internet", "mobile_phone2", "owned", "rented"]]
    for cat, typ in maps:
        api_get("/map", {"level": "district", "category": cat, "type": typ}, os.path.join(d, f"map_{cat}_{typ}.json"))
    print("census api done")


# ------------------------------------------------------------------ OSM
def overpass(q, out):
    if os.path.exists(out):
        return True
    for ep in ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
               "https://overpass.kumi.systems/api/interpreter"]:
        for k in range(2):
            try:
                r = requests.post(ep, data={"data": q}, headers=UA, timeout=900)
                if r.status_code == 200 and r.text.lstrip().startswith("{"):
                    open(out, "w", encoding="utf-8").write(r.text)
                    print("  ok", os.path.basename(out))
                    return True
                print("  overpass", ep, r.status_code)
            except Exception as e:
                print("  overpass", ep, e.__class__.__name__)
            time.sleep(10)
    return False


def osm():
    d = os.path.join(RAW, "osm")
    os.makedirs(d, exist_ok=True)
    area = 'area["ISO3166-1"="NP"][admin_level=2]->.np;'
    overpass(f'[out:json][timeout:600];{area}('
             f'nwr["amenity"~"^(bank|atm|bureau_de_change|money_transfer)$"](area.np);'
             f'nwr["office"="financial"](area.np););out center tags;', os.path.join(d, "finance.json"))
    overpass(f'[out:json][timeout:600];{area}('
             f'nwr["tourism"~"^(hotel|guest_house|hostel|resort|motel|alpine_hut|apartment)$"](area.np););out center tags;',
             os.path.join(d, "lodging.json"))
    overpass(f'[out:json][timeout:600];{area}(way["landuse"="industrial"](area.np);relation["landuse"="industrial"](area.np););'
             f'out center tags bb;', os.path.join(d, "industrial.json"))
    overpass(f'[out:json][timeout:600];{area}(nwr["amenity"="marketplace"](area.np);nwr["shop"="mall"](area.np);'
             f'nwr["shop"="department_store"](area.np);nwr["shop"="supermarket"](area.np););out center tags;',
             os.path.join(d, "markets.json"))
    overpass(f'[out:json][timeout:600];{area}(relation["boundary"~"^(national_park|protected_area)$"](area.np);'
             f'way["boundary"~"^(national_park|protected_area)$"](area.np););out center tags;',
             os.path.join(d, "protected_areas.json"))


if __name__ == "__main__":
    os.makedirs(RAW, exist_ok=True)
    documents()
    census()
    osm()
