"""
nature_culture.py -- Nepal Civ "nature & culture" domain: protected areas, wonders, peaks, glaciers,
glacial lakes, faith sites, trekking routes, wildlife.

Run (after pipeline/nature_culture_download.py):
    python pipeline/nature_culture.py            (~1-2 min)

Inputs (data/raw/nature_culture/, all treated as data only):
  osm_protected.json   OSM protected areas (boundary=protected_area|national_park, leisure=nature_reserve)
  osm_glaciers.json    OSM natural=glacier polygons
  osm_peaks.json       OSM named natural=peak nodes (coordinates for Himalayan Database peaks)
  osm_worship.json     OSM amenity=place_of_worship (religion tag)
  osm_hiking.json      OSM route=hiking|foot relations
  osm_heritage.json    OSM named historic / attraction features (coordinates for pilgrimage sites)
  wd_whs.json          Wikidata World Heritage items in Nepal (P757 ids + coordinates)
  wd_mountains.json    Wikidata mountains >= 6000 m in Nepal (fallback peak coordinates)
  himaldb/peaks.DBF, himaldb/exped.DBF   The Himalayan Database (expeditions, summiters, deaths, 1905-2025)
  nts2024.pdf          Nepal Tourism Statistics 2024 (MoCTCA): Table 5.5 (PA foreign visitors, p.47),
                       Table 5.2 (restricted-area trekkers, p.44), Tables 6.1-6.3 (Pashupati, Lumbini, p.61-62)
  icimod_gl2020.txt    text of ICIMOD/UNDP 2020 glacial lake inventory (Table 5.6, 47 PDGLs, p.32-34)
Small published tables (tourism tables read from the rendered PDF pages, wildlife censuses, UNESCO
tentative list) are transcribed below with page/URL citations and checked against their printed totals.

Outputs:
  data/layers/nature_culture.json            per-hex fields (see FIELDS)
  data/tables/nature_culture_districts.csv   77 districts
  data/tables/nature_culture_municipalities.csv   per local level (worship counts, PA share, wonders)
  data/tables/nature_culture_protected_areas.csv  one row per protected area (visitors, wildlife, area)
  data/points/nature_culture.json            wonders, peaks, PDGLs, pilgrimage sites, protected areas
  data/sources/nature_culture.json
"""
import os, sys, json, re, math, collections, csv
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from shapely.geometry import Polygon, LineString, Point, MultiPolygon
from shapely.ops import polygonize, unary_union, linemerge

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookup as L

ROOT = L.ROOT
RAW = os.path.join(ROOT, "data", "raw", "nature_culture")
CRS = L.GRID_CRS
HEX_AREA = 55.43

# ---------------------------------------------------------------- transcribed reference tables
# Nepal's protected-area system (DNPWC). est = year established in current category (earlier status in note).
# key -> (official name, type, est, regex matching OSM names, NTS Table 5.5 row label)
PAS = {
    "chitwan":      ("Chitwan National Park", "National Park", 1973, r"chitwan|chitawan", "Chitwan National Park"),
    "bardiya":      ("Bardiya National Park", "National Park", 1988, r"bardi", "Bardiya National Park"),
    "langtang":     ("Langtang National Park", "National Park", 1976, r"langtang", "Langtang National Park"),
    "sagarmatha":   ("Sagarmatha National Park", "National Park", 1976, r"sagarmatha|everest", "Sagarmatha National Park"),
    "rara":         ("Rara National Park", "National Park", 1976, r"\brara\b", "Rara National Park"),
    "shey_phoksundo": ("Shey Phoksundo National Park", "National Park", 1984, r"phoksundo|she[y]? ?phok", "SheyPhoksundo National Park"),
    "khaptad":      ("Khaptad National Park", "National Park", 1984, r"khaptad", "Khaptad National Park"),
    "makalu_barun": ("Makalu Barun National Park", "National Park", 1991, r"makalu", "Makalu Barun National Park"),
    "shivapuri_nagarjun": ("Shivapuri Nagarjun National Park", "National Park", 2002, r"shivapuri|nagarjun", "ShivapuriNagarjun  National Park"),
    "banke":        ("Banke National Park", "National Park", 2010, r"\bbanke\b", "Banke National Park"),
    "parsa":        ("Parsa National Park", "National Park", 2017, r"\bparsa\b", "Parsa Wildlife Reserve"),
    "shuklaphanta": ("Shuklaphanta National Park", "National Park", 2017, r"sh?ukla ?ph?anta|suklaphanta", "Shukla Phata Wildlife Reserve"),
    "koshi_tappu":  ("Koshi Tappu Wildlife Reserve", "Wildlife Reserve", 1976, r"ko[s]?hi ?tappu", "KoshiTappu Wildlife Reserve"),
    "dhorpatan":    ("Dhorpatan Hunting Reserve", "Hunting Reserve", 1987, r"dhorpatan", "Dhorpatan Hunting Reserve"),
    "annapurna":    ("Annapurna Conservation Area", "Conservation Area", 1992, r"annapurna", "Annapurna Conservation Area"),
    "kanchenjunga": ("Kangchenjunga Conservation Area", "Conservation Area", 1997, r"ka[n]?(g)?chen?junga|kanchanjunga", "Kanchanjunga Conservation Area"),
    "manaslu":      ("Manaslu Conservation Area", "Conservation Area", 1998, r"manaslu", "Manaslu Conservation Area"),
    "krishnasar":   ("Blackbuck (Krishnasar) Conservation Area", "Conservation Area", 2009, r"krishnasar|blackbuck|black buck", "Krishnasar Conservation ARea"),
    "api_nampa":    ("Api Nampa Conservation Area", "Conservation Area", 2010, r"api ?nampa", "ApinappaConsersation Area"),
    "gaurishankar": ("Gaurishankar Conservation Area", "Conservation Area", 2010, r"gauri ?shankar", "Gaurishanker Conservation Area"),
}
NE_NAMES = {"खप्तड": "Khaptad National Park"}  # OSM features with only a Nepali name
PA_NOTES = {"parsa": "Wildlife Reserve 1984, upgraded to National Park 2017",
            "shuklaphanta": "Wildlife Reserve 1976, upgraded to National Park 2017",
            "bardiya": "Royal Karnali Wildlife Reserve 1976, National Park 1988"}

# Nepal Tourism Statistics 2024, Table 5.5 "Number of foreign visitors visited to national parks & conservation
# areas, 2016-2024" (p.47, source DNPWC). Columns 2019, 2022, 2023, 2024. Transcribed from the rendered page.
NTS_PA_VISITORS = {  # key: (2019, 2022, 2023, 2024)
    "chitwan": (142486, 34787, 101759, 126905), "bardiya": (8260, 3395, 7904, 8574),
    "langtang": (12132, 2498, 7614, 11180), "sagarmatha": (58030, 21210, 52499, 49372),
    "rara": (421, 99, 274, 277), "shey_phoksundo": (578, 123, 533, 496), "khaptad": (67, 22, 80, 57),
    "makalu_barun": (2057, 516, 385, 1111), "shivapuri_nagarjun": (12496, 5325, 11207, 12679),
    "banke": (12, 5, 14, 38), "shuklaphanta": (329, 150, 261, 217), "koshi_tappu": (388, 126, 255, 335),
    "parsa": (15, 8, 86, 68), "dhorpatan": (424, 64, 94, 119), "krishnasar": (37, 12, 50, 68),
    "api_nampa": (38, 16, 18, 23), "kanchenjunga": (806, 146, 868, 1290), "annapurna": (181746, 5452, 107880, 240141),
    "manaslu": (7655, 1642, 8413, 10082), "gaurishankar": (2528, 12, 684, 1625),
}
NTS_PA_TOTALS = (429764, 75608, 300875, 464653)  # printed "Total" row

# Tiger census 2022 (DNPWC/DFSC, released 29 Jul 2022) and 2026 (DNPWC, released 29 Jul 2026); rhino count 2021 (DNPWC).
TIGERS_2022 = {"chitwan": 128, "bardiya": 125, "parsa": 41, "banke": 25, "shuklaphanta": 36}       # total 355
TIGERS_2026 = {"chitwan": 145, "bardiya": 112, "parsa": 71, "banke": 51, "shuklaphanta": 50}       # total 429
RHINOS_2021 = {"chitwan": 694, "bardiya": 38, "shuklaphanta": 17, "parsa": 3}                     # total 752

# NTS 2024 Table 5.2 (p.44, Department of Immigration): trekkers in restricted areas, 2024 (2019 in brackets).
RESTRICTED_TREKKERS = [  # (area, district name, 2019, 2024)
    ("Upper Mustang", "Mustang", 3739, 5614), ("Lower Dolpa", "Dolpa", 1263, 1348), ("Upper Dolpa", "Dolpa", 1530, 657),
    ("Humla", "Humla", 8670, 1045), ("Manaslu", "Gorkha", 6070, 12810), ("Kanchanjunga", "Taplejung", 911, 1902),
    ("Tsum Valley", "Gorkha", 1393, 2567), ("Nar Phu", "Manang", 1066, 1925)]   # + "Others" 437 / 1026; totals 24079 / 28894

# UNESCO tentative list for Nepal (whc.unesco.org/en/statesparties/np, via en.wikipedia "List of World Heritage Sites
# in Nepal"): (name, year listed, municipality used for location, district)
TENTATIVE = [
    ("Early medieval architectural complex of Panauti", 1996, "Panauti", "Kavrepalanchok"),
    ("Tilaurakot, archaeological remains of ancient Shakya kingdom", 1996, "Kapilbastu", "Kapilbastu"),
    ("Cave architecture of Muktinath Valley of Mustang", 1996, "Barhagaun Muktikshetra", "Mustang"),
    ("Medieval palace complex of Gorkha", 1996, "Gorkha", "Gorkha"),
    ("Ramagrama, the relic stupa of Lord Buddha", 1996, "Ramgram", "Nawalparasi West"),
    ("Khokana, vernacular village and mustard-oil seed heritage", 1996, "Lalitpur", "Lalitpur"),  # Khokana: Karyabinayak merged into Lalitpur Metropolitan City in 2017
    ("Medieval earthen walled city of Lo Manthang", 2008, "Lomanthang", "Mustang"),
    ("Vajrayogini and early settlement of Sankhu", 2008, "Shankharapur", "Kathmandu"),
    ("Medieval settlement of Kirtipur", 2008, "Kirtipur", "Kathmandu"),
    ("Rishikesh complex of Ruru Kshetra", 2008, "Rurukshetra", "Gulmi"),
    ("Nuwakot palace complex", 2008, "Bidur", "Nuwakot"),
    ("Janaki Mandir", 2008, "Janakpurdham", "Dhanusa"),
    ("Medieval town of Tansen", 2008, "Tansen", "Palpa"),
    ("Sinja Valley", 2008, "Sinja", "Jumla"),
    ("Bhurti temple complex of Dailekh", 2008, "Narayan", "Dailekh"),
]

# Major pilgrimage / faith sites: (id, name, religion, OSM name regex, fallback lon, lat from OSM/Wikipedia, visitors note)
PILGRIMAGE = [
    ("pashupatinath", "Pashupatinath Temple", "hindu", r"pashupatinath", 85.3486, 27.7105),
    ("lumbini_mayadevi", "Maya Devi Temple, Lumbini", "buddhist", r"maya ?devi", 83.2760, 27.4696),
    ("muktinath", "Muktinath Temple", "hindu;buddhist", r"muktinath", 83.8717, 28.8167),
    ("janaki_mandir", "Janaki Mandir", "hindu", r"janaki ?mandir|janaki temple", 85.9244, 26.7307),
    ("gosaikunda", "Gosaikunda", "hindu;buddhist", r"gosaikunda|gosainkunda", 85.4150, 28.0820),
    ("manakamana", "Manakamana Temple", "hindu", r"manakamana", 84.5839, 27.9046),
    ("halesi", "Halesi Mahadev (Maratika)", "hindu;buddhist", r"halesi", 86.6206, 27.1889),
    ("pathibhara", "Pathibhara Devi Temple", "hindu", r"pathibhara|pathivara", 87.7724, 27.4310),
    ("swayambhunath", "Swayambhunath", "buddhist", r"swayambhu", 85.2903, 27.7149),
    ("boudhanath", "Boudhanath Stupa", "buddhist", r"bouddha|boudha|baudha", 85.3620, 27.7215),
    ("changu_narayan", "Changu Narayan Temple", "hindu", r"changu ?narayan", 85.4278, 27.7164),
    ("dakshinkali", "Dakshinkali Temple", "hindu", r"dakshin ?kali", 85.2647, 27.6094),
    ("budhanilkantha", "Budhanilkantha Temple", "hindu", r"budhanilkantha|budanilkantha", 85.3626, 27.7790),
    ("barahakshetra", "Barahakshetra Temple", "hindu", r"baraha ?(k)?(s)?(c)?h?(h)?etra|varaha", 87.1640, 26.8710),
    ("devghat", "Devghat Dham", "hindu", r"devghat|deoghat", 84.4300, 27.7380),
    ("gadhimai", "Gadhimai Temple", "hindu", r"gadhimai", 85.0042, 27.0436),
    ("swargadwari", "Swargadwari", "hindu", r"swargadwari", 82.4290, 28.0280),
    ("kalinchowk", "Kalinchowk Bhagwati", "hindu", r"kalinchowk|kalinchok", 86.0240, 27.7640),
    ("tengboche", "Tengboche Monastery", "buddhist", r"tengboche|thyangboche", 86.7639, 27.8363),
    ("ridi", "Rishikesh Temple, Ridi", "hindu", r"rishikesh|ridi", 83.4380, 27.9450),
]
# NTS 2024 Table 6.1 (Pashupati Area Development Trust; visitors excl. Indian citizens) and Tables 6.2+6.3
# (Lumbini Development Trust; Indian + third-country visitors). Nepali domestic visitors are not counted.
PILGRIM_VISITORS = {
    "pashupatinath": {"visitors_2019": 171937, "visitors_2023": 118531, "visitors_2024": 136139,
                      "visitors_note": "foreign visitors excluding Indian citizens (NTS 2024 Table 6.1)"},
    "lumbini_mayadevi": {"visitors_2019": 204825 + 173083, "visitors_2023": 260010 + 85232, "visitors_2024": 286561 + 106120,
                         "visitors_note": "Indian + third-country visitors, excludes Nepali (NTS 2024 Tables 6.2, 6.3)"},
}

RELIGIONS = ["hindu", "buddhist", "muslim", "christian", "kirat", "other"]


# ---------------------------------------------------------------- helpers
def jload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def osm_elements(name):
    p = os.path.join(RAW, name)
    if not os.path.exists(p):
        print("  ! missing", name); return []
    return jload(p)["elements"]


def way_line(geom):
    return [(g["lon"], g["lat"]) for g in geom if g]


def osm_polygon(el):
    """Polygon for an OSM way (closed) or multipolygon relation from 'out geom'."""
    try:
        if el["type"] == "way":
            pts = way_line(el.get("geometry", []))
            if len(pts) >= 4 and pts[0] == pts[-1]:
                return shapely.make_valid(Polygon(pts))
            return None
        outer, inner = [], []
        for m in el.get("members", []):
            if m.get("type") != "way" or not m.get("geometry"):
                continue
            ln = way_line(m["geometry"])
            if len(ln) < 2:
                continue
            (inner if m.get("role") == "inner" else outer).append(LineString(ln))
        if not outer:
            return None
        po = unary_union(list(polygonize(unary_union(outer))))
        if inner:
            pi = unary_union(list(polygonize(unary_union(inner))))
            po = po.difference(pi)
        return None if po.is_empty else shapely.make_valid(po)
    except Exception as e:
        print("  polygon fail", el.get("id"), e)
        return None


def to_proj(gdf):
    return gdf.set_crs("EPSG:4326", allow_override=True).to_crs(CRS)


def r2(x, n=2):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n)


def hexes_proj():
    g = gpd.read_parquet(os.path.join(ROOT, "data", "grid", "_hexes_proj.parquet"))
    return g.set_crs(CRS, allow_override=True)


def nepal_proj():
    g = gpd.read_file(os.path.join(ROOT, "data", "raw", "foundation", "hdx", "shp", "npl_admin0.shp"))
    return g.to_crs(CRS).geometry.union_all()


def overlay_area(hexg, polys, key):
    """km2 of polys (projected GeoDataFrame with column key) per (hex id, key)."""
    if len(polys) == 0:
        return pd.DataFrame(columns=["id", key, "km2"])
    ov = gpd.overlay(hexg[["id", "geometry"]], polys[[key, "geometry"]], how="intersection", keep_geom_type=True)
    ov["km2"] = ov.geometry.area / 1e6
    return ov.groupby(["id", key], as_index=False)["km2"].sum()


def district_overlay(polys, key):
    d = gpd.read_file(os.path.join(ROOT, "data", "raw", "foundation", "hdx", "shp", "npl_admin2.shp"))[["adm2_pcode", "geometry"]]
    d = d.rename(columns={"adm2_pcode": "district_code"}).to_crs(CRS)
    d["geometry"] = d.geometry.make_valid()
    ov = gpd.overlay(d, polys[[key, "geometry"]], how="intersection", keep_geom_type=True)
    ov["km2"] = ov.geometry.area / 1e6
    return ov.groupby(["district_code", key], as_index=False)["km2"].sum()


# ---------------------------------------------------------------- 1. protected areas
def protected_areas(nepal):
    rel = {e["id"]: e for e in osm_elements("osm_protected_rel.json") if e["type"] == "relation"}
    els = [rel.get(e["id"], e) if e["type"] == "relation" else e for e in osm_elements("osm_protected.json")]
    els += [e for i, e in rel.items() if i not in {x["id"] for x in els}]
    rows = []
    for el in els:
        t = el.get("tags", {})
        nm = t.get("name:en") or t.get("name") or ""
        for ne, en in NE_NAMES.items():
            if ne in nm:
                nm = en
        low = nm.lower()
        key = None
        for k, v in PAS.items():
            if re.search(v[3], low):
                key = k; break
        if key is None:
            continue
        # Annapurna/Makalu etc. also match peaks-named features; require a PA-ish word
        if not re.search(r"park|reserve|conservation|protected|buffer|area|sanctuary|wildlife", low) or                 re.search(r"dudhwa|tiger reserve|wls|heritage|community forest", low):
            continue
        g = osm_polygon(el)
        if g is None:
            continue
        buffer = "buffer" in low
        rows.append({"pa_key": key, "zone": "buffer" if buffer else "core", "osm": f"{el['type']}/{el['id']}", "name": nm, "geometry": g})
    # fallback for parks missing from the OSM extract: HDX COD-AB protected-area polygons (type 5 units)
    have = {r["pa_key"] for r in rows}
    d3 = gpd.read_file(os.path.join(ROOT, "data", "raw", "foundation", "hdx", "shp", "npl_admin3.shp"))
    pa3 = d3[d3.adm3_pcode.str[6] == "5"]
    for k in PAS:
        if k in have:
            continue
        sel = pa3[pa3.adm3_name.str.lower().str.contains(PAS[k][3], regex=True)]
        if len(sel):
            print(f"  {k}: not in OSM extract, using HDX COD-AB protected-area polygon ({len(sel)} parts)")
            rows.append({"pa_key": k, "zone": "core", "osm": "hdx", "name": PAS[k][0],
                         "geometry": shapely.make_valid(sel.to_crs("EPSG:4326").geometry.union_all())})
    if not rows:
        return None
    g = to_proj(gpd.GeoDataFrame(rows, geometry="geometry"))
    g["geometry"] = g.geometry.make_valid().intersection(nepal)
    g = g[~g.geometry.is_empty]
    g = g[g.geometry.area > 1e6]  # >= 1 km2
    # keep the largest feature per (pa, zone) family: union all pieces (duplicates of the same park merge)
    g = g.dissolve(by=["pa_key", "zone"], as_index=False)
    # Conservation areas and the protected core: buffer zone must not overlap core
    core = g[g.zone == "core"].set_index("pa_key")
    for i, r in g[g.zone == "buffer"].iterrows():
        if r.pa_key in core.index:
            g.at[i, "geometry"] = r.geometry.difference(core.loc[r.pa_key].geometry)
    g["area_km2"] = g.geometry.area / 1e6
    return g


# ---------------------------------------------------------------- 2. peaks
def norm_name(s):
    s = (s or "").lower()
    s = re.sub(r"\b(himal|peak|mount|mt\.?|main|shikhar|chuli)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    s = re.sub(r" i$", " 1", s)
    return s


def peaks():
    from dbfread import DBF
    hdb = os.path.join(RAW, "himaldb")
    pk = {r["PEAKID"]: r for r in DBF(os.path.join(hdb, "peaks.DBF"), ignore_missing_memofile=True)}
    agg = collections.defaultdict(lambda: dict(expeditions=0, summiters=0, deaths=0, successful=0, last_year=0))
    for e in DBF(os.path.join(hdb, "exped.DBF"), ignore_missing_memofile=True):
        a = agg[e["PEAKID"]]
        a["expeditions"] += 1
        a["summiters"] += (e["SMTMEMBERS"] or 0) + (e["SMTHIRED"] or 0)
        a["deaths"] += (e["MDEATHS"] or 0) + (e["HDEATHS"] or 0)
        a["successful"] += int(any([e["SUCCESS1"], e["SUCCESS2"], e["SUCCESS3"], e["SUCCESS4"]]))
        a["last_year"] = max(a["last_year"], int(e["YEAR"] or 0))
    # coordinate candidates: OSM peaks + Wikidata mountains
    cands = []
    for el in osm_elements("osm_peaks.json"):
        t = el.get("tags", {})
        try:
            ele = float(re.sub(r"[^0-9.]", "", t.get("ele", "")) or "nan")
        except ValueError:
            ele = float("nan")
        for nk in ("name:en", "name", "alt_name", "old_name", "int_name"):
            if t.get(nk):
                for part in t[nk].split(";"):
                    cands.append(dict(n=norm_name(part), ele=ele, lon=el["lon"], lat=el["lat"], src="osm"))
    wd = jload(os.path.join(RAW, "wd_mountains.json"))["results"]["bindings"]
    for b in wd:
        m = re.match(r"Point\(([-0-9.]+) ([-0-9.]+)\)", b["coord"]["value"])
        cands.append(dict(n=norm_name(b["itemLabel"]["value"]), ele=float(b["elev"]["value"]),
                          lon=float(m.group(1)), lat=float(m.group(2)), src="wikidata"))
    byname = collections.defaultdict(list)
    for c in cands:
        if c["n"]:
            byname[c["n"]].append(c)
    out, unmatched = [], []
    for pid, p in pk.items():
        a = agg.get(pid, dict(expeditions=0, summiters=0, deaths=0, successful=0, last_year=0))
        h = p["HEIGHTM"] or 0
        if h < 7000 and a["summiters"] < 30:
            continue  # keep all >=7000 m peaks plus popular lower peaks (Ama Dablam, Island Peak...)
        best = None
        for nm in [p["PKNAME"], p["PKNAME2"]] + re.split(r"[,/]", p["PKNAME2"] or ""):
            n = norm_name(nm)
            for c in byname.get(n, []):
                de = abs(c["ele"] - h) if not math.isnan(c["ele"]) else 150
                if de <= 250 and (best is None or de < best[0] or (de == best[0] and c["src"] == "osm")):
                    best = (de, c)
        if best is None:
            # fallback: "Dhaulagiri I" is just "Dhaulagiri" in OSM/Wikidata; strip a trailing "I"/"Main" and require
            # the height to agree within 50 m so sub-summits (II, III...) can never be picked up.
            n = re.sub(r" (i|1)$", "", norm_name(p["PKNAME"]))
            for c in byname.get(n, []):
                de = abs(c["ele"] - h) if not math.isnan(c["ele"]) else 999
                if de <= 50 and (best is None or de < best[0]):
                    best = (de, c)
        if best is None:
            unmatched.append(f"{pid} {p['PKNAME']} {h}")
            continue
        c = best[1]
        hid = L.point_to_hex(c["lon"], c["lat"])
        if hid is None:
            unmatched.append(f"{pid} {p['PKNAME']} {h} (outside grid)")
            continue
        out.append(dict(id=f"peak_{pid.lower()}", name=p["PKNAME"], type="peak", lon=round(c["lon"], 5), lat=round(c["lat"], 5),
                        hex=hid, props=dict(height_m=h, hdb_peak_id=pid, alt_names=p["PKNAME2"] or None,
                                            himal=p["LOCATION"] or None, first_ascent_year=int(p["PYEAR"]) if (p["PYEAR"] or "").strip().isdigit() else None,
                                            climbed=p["PSTATUS"] == 2, open_for_climbing=bool(p["OPEN"]),
                                            eight_thousander=h >= 8000, coord_source=c["src"], **a)))
    print(f"  peaks: {len(out)} located, {len(unmatched)} unmatched")
    return out, unmatched


# ---------------------------------------------------------------- 3. glacial lakes (ICIMOD 2020)
def pdgls():
    txt = open(os.path.join(RAW, "icimod_gl2020.txt"), encoding="utf-8").read()
    a = txt.find("TABLE 5.6"); b = txt.find("=====PAGE 45", a)
    tab = txt[a:b]
    ids = []
    for m in re.finditer(r"GL(\d{6})E(\d{5})N", tab):
        if m.group(0) not in ids:
            ids.append(m.group(0))
    names = {"GL087092E27798N": "Lower Barun", "GL086958E27755N": "Chamlang", "GL086957E27783N": "Hongu 2",
             "GL086935E27838N": "Hongu 1", "GL086925E27898N": "Imja Tsho", "GL086612E27779N": "Lumding",
             "GL086476E27861N": "Tsho Rolpa", "GL085870E28360N": "Ganxico", "GL085838E28322N": "Lumichimi",
             "GL084485E28488N": "Thulagi (Dona)"}   # names as printed under the IDs in Table 5.6
    out = []
    for i, gid in enumerate(ids):
        # segment: from the row's own "<n> GLid" line (or first mention) to the next row's id
        num = i + 1
        own = re.search(rf"(^|\n){num} (?:{gid} )?(III|II|I) ", tab)
        start = own.start() if own else tab.find(gid)
        nxt = tab.find(ids[i + 1], start + 1) if i + 1 < len(ids) else len(tab)
        seg = tab[start: max(nxt, start + 20)]
        rank = re.search(r"\b(III|II|I)\b", seg).group(1)
        country = re.findall(r"\b(Nepal|China|India)\b", seg)
        basin = re.search(r"\b(Tamor|Arun|Dudh|Tama|Sun|Trishuli|Marsyangdi|Mugu|Kali)\b (?:Nepal|China|India)", seg)
        lon = int(gid[2:8]) / 1000; lat = int(gid[9:14]) / 1000
        out.append(dict(id=gid, name=names.get(gid, f"Glacial lake {gid}"), rank=rank, country=country[0] if country else None,
                        basin=basin.group(1) if basin else None, lon=lon, lat=lat))
    cnt = collections.Counter(o["country"] for o in out); rk = collections.Counter(o["rank"] for o in out)
    print(f"  PDGLs: {len(out)} {dict(cnt)} ranks {dict(rk)} (report: 47 = Nepal 21, China 25, India 1; ranks I 31, II 12, III 4)")
    return out


# ---------------------------------------------------------------- 4. faith sites
def religion_of(t):
    r = (t.get("religion") or "").lower()
    if r in ("hindu", "hinduism"): return "hindu"
    if r in ("buddhist", "buddhism"): return "buddhist"
    if r in ("muslim", "islam"): return "muslim"
    if r in ("christian", "christianity"): return "christian"
    if r in ("kirati", "kirat", "kiranti", "mundhum", "kirant"): return "kirat"
    nm = (t.get("name:en") or t.get("name") or "").lower()
    if re.search(r"gompa|gumba|monaster|stupa|chaitya|vihar|bihar|chorten", nm): return "buddhist"
    if re.search(r"mandir|temple|devi|mahadev|shiva|than\b|thaan|deurali|bhagwati|narayan|ganesh|krishna|ram ", nm): return "hindu"
    if re.search(r"masjid|mosque|madrasa", nm): return "muslim"
    if re.search(r"church|chapel|mandali|isai", nm): return "christian"
    if re.search(r"manghim|mangkhim|kirat", nm): return "kirat"
    return "other"


def worship():
    rows = []
    for el in osm_elements("osm_worship.json"):
        t = el.get("tags", {})
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        if lon is None:
            continue
        rows.append(dict(lon=lon, lat=lat, rel=religion_of(t), religion_tagged=bool(t.get("religion")),
                         name=t.get("name:en") or t.get("name")))
    df = pd.DataFrame(rows)
    print(f"  worship: {len(df)} OSM places of worship, {df.religion_tagged.mean():.0%} with religion tag")
    return df


def pilgrimage_sites(worship_df):
    """Locate curated pilgrimage sites in OSM (worship + heritage extracts). The approximate lon/lat in PILGRIMAGE
    is only a search anchor: the OSM feature whose name matches and lies within 15 km is used; otherwise the
    site is dropped (never placed at the anchor)."""
    feats = []
    for el in osm_elements("osm_heritage.json") + osm_elements("osm_worship.json"):
        t = el.get("tags", {})
        lon = el.get("lon") or (el.get("center") or {}).get("lon"); lat = el.get("lat") or (el.get("center") or {}).get("lat")
        nm = " ".join(filter(None, [t.get("name:en"), t.get("name"), t.get("alt_name")])).lower()
        if lon is not None and nm:
            feats.append((nm, lon, lat, t.get("wikidata")))
    out = []
    for pid, name, rel, rx, flon, flat in PILGRIMAGE:
        best = None
        for nm, lon, lat, wdq in feats:
            if re.search(rx, nm):
                d = math.hypot((lon - flon) * math.cos(math.radians(flat)), lat - flat) * 111
                if d < 15 and (best is None or d < best[0]):
                    best = (d, lon, lat)
        if best is None:
            print("  ! pilgrimage site not found in OSM, dropped:", name); continue
        out.append(dict(id=f"faith_{pid}", name=name, type="pilgrimage_site", lon=round(best[1], 5), lat=round(best[2], 5),
                        props=dict(religion=rel, **PILGRIM_VISITORS.get(pid, {}))))
    return out


# ---------------------------------------------------------------- 5. trekking routes
def hiking_routes(nepal):
    rows = []
    for el in osm_elements("osm_hiking.json"):
        t = el.get("tags", {})
        lines = [LineString(way_line(m["geometry"])) for m in el.get("members", [])
                 if m.get("type") == "way" and m.get("geometry") and len(m["geometry"]) >= 2]
        if not lines:
            continue
        rows.append(dict(route=t.get("name:en") or t.get("name") or f"route {el['id']}", geometry=shapely.MultiLineString(lines)))
    if not rows:
        return None
    g = to_proj(gpd.GeoDataFrame(rows, geometry="geometry"))
    g["geometry"] = g.geometry.intersection(nepal)
    g = g[~g.geometry.is_empty]
    g["km"] = g.geometry.length / 1000
    return g


# ---------------------------------------------------------------- main
def main():
    hexes = L.load_hexes()
    hidx = L.hex_index()
    hexg = hexes_proj()
    nepal = nepal_proj()
    dists = L.districts()
    dist_area = dict(zip(dists.district_code, dists.area_km2))
    layer = collections.defaultdict(dict)
    fields = {}
    points = []
    dtab = pd.DataFrame({"district_code": dists.district_code, "district_name": dists.name}).set_index("district_code")

    def F(name, label, unit, desc, src):
        fields[name] = dict(label=label, unit=unit, description=desc, source_id=src)

    # ---- protected areas
    print("protected areas")
    pa = protected_areas(nepal)
    pa_rows = []
    if pa is not None:
        found = set(pa.pa_key)
        missing = [k for k in PAS if k not in found]
        print(f"  {len(found)}/{len(PAS)} PAs with OSM polygons; missing: {missing}")
        core = pa[pa.zone == "core"]; buf = pa[pa.zone == "buffer"]
        ov_core = overlay_area(hexg, core, "pa_key"); ov_buf = overlay_area(hexg, buf, "pa_key")
        core_area = dict(zip(core.pa_key, core.area_km2))
        hex_area = dict(zip(hexg.id, hexg.area_km2))
        tot_core = ov_core.groupby("id").km2.sum(); tot_buf = ov_buf.groupby("id").km2.sum()
        for hid, v in tot_core.items():
            layer[hid]["pa_core_frac"] = r2(min(1, v / max(hex_area[hid], 1e-6)), 3)
        for hid, v in tot_buf.items():
            layer[hid]["pa_buffer_frac"] = r2(min(1, v / max(hex_area[hid], 1e-6)), 3)
        dom = ov_core.sort_values("km2", ascending=False).drop_duplicates("id")
        for _, r in dom.iterrows():
            if r.km2 / hex_area[r.id] >= 0.1:
                layer[r.id]["pa_name"] = PAS[r.pa_key][0]; layer[r.id]["pa_type"] = PAS[r.pa_key][1]
        # visitors and wildlife spread over core area (derived)
        for _, r in ov_core.iterrows():
            share = r.km2 / core_area[r.pa_key]
            v = NTS_PA_VISITORS.get(r.pa_key)
            if v:
                layer[r.id]["pa_visitors_2024"] = layer[r.id].get("pa_visitors_2024", 0) + v[3] * share
            for fld, src in (("tigers_2022", TIGERS_2022), ("tigers_2026", TIGERS_2026), ("rhinos_2021", RHINOS_2021)):
                if r.pa_key in src:
                    layer[r.id][fld] = layer[r.id].get(fld, 0) + src[r.pa_key] * share
        for hid in layer:
            for fld in ("pa_visitors_2024", "tigers_2022", "tigers_2026", "rhinos_2021"):
                if fld in layer[hid]:
                    layer[hid][fld] = r2(layer[hid][fld], 1)
        F("pa_core_frac", "Protected area (core)", "fraction", "Share of the hex's Nepal area inside a national park, wildlife/hunting reserve or conservation area (OSM polygons, buffer zones excluded)", "osm_protected_areas")
        F("pa_buffer_frac", "PA buffer zone", "fraction", "Share of the hex inside a protected-area buffer zone (OSM polygons)", "osm_protected_areas")
        F("pa_name", "Protected area", "", "Protected area covering the largest part of the hex (>=10% of the hex)", "osm_protected_areas")
        F("pa_type", "Protected-area type", "", "National Park / Wildlife Reserve / Hunting Reserve / Conservation Area", "osm_protected_areas")
        F("pa_visitors_2024", "PA foreign visitors 2024", "visitors", "derived: foreign visitors to the protected area in 2024 (NTS 2024 Table 5.5, DNPWC) spread over the park's core area in proportion to area", "nts_2024")
        F("tigers_2022", "Tigers (2022)", "tigers", "derived: park tiger count from the 2022 national tiger survey (355 total) spread over the park core area", "tiger_census")
        F("tigers_2026", "Tigers (2026)", "tigers", "derived: park tiger count from the 2026 national tiger survey (429 total) spread over the park core area", "tiger_census")
        F("rhinos_2021", "Rhinos (2021)", "rhinos", "derived: park one-horned rhino count from the National Rhino Count 2021 (752 total) spread over the park core area", "rhino_count_2021")
        # district table
        dov_c = district_overlay(core, "pa_key"); dov_b = district_overlay(buf, "pa_key")
        dtab["pa_core_km2"] = dov_c.groupby("district_code").km2.sum().round(1)
        dtab["pa_buffer_km2"] = dov_b.groupby("district_code").km2.sum().round(1)
        dtab[["pa_core_km2", "pa_buffer_km2"]] = dtab[["pa_core_km2", "pa_buffer_km2"]].fillna(0)
        dtab["pa_core_share"] = (dtab.pa_core_km2 / pd.Series(dist_area)).round(3)
        dtab["pa_names"] = dov_c[dov_c.km2 > 1].sort_values("km2", ascending=False).groupby("district_code").pa_key.apply(
            lambda s: "; ".join(PAS[k][0] for k in s))
        for fld, src in (("pa_visitors_2024", {k: v[3] for k, v in NTS_PA_VISITORS.items()}), ("tigers_2022", TIGERS_2022),
                         ("tigers_2026", TIGERS_2026), ("rhinos_2021", RHINOS_2021)):
            s = dov_c.assign(v=lambda d: [src.get(k, 0) * km / core_area[k] for k, km in zip(d.pa_key, d.km2)]).groupby("district_code").v.sum()
            dtab[fld] = s.round(1)
            dtab[fld] = dtab[fld].fillna(0)
        # PA points + table
        for k, (nm, typ, est, _, _) in PAS.items():
            v = NTS_PA_VISITORS.get(k, (None,) * 4)
            row = dict(pa_key=k, name=nm, type=typ, established=est, note=PA_NOTES.get(k, ""),
                       polygon_source=("HDX COD-AB" if (core[core.pa_key == k].osm == "hdx").any() else "OSM") if k in core_area else None,
                       core_km2_polygon=r2(core_area.get(k), 1),
                       buffer_km2_osm=r2(float(buf[buf.pa_key == k].area_km2.sum()), 1) if k in set(buf.pa_key) else None,
                       visitors_2019=v[0], visitors_2022=v[1], visitors_2023=v[2], visitors_2024=v[3],
                       tigers_2022=TIGERS_2022.get(k), tigers_2026=TIGERS_2026.get(k), rhinos_2021=RHINOS_2021.get(k),
                       unesco_whs=k in ("chitwan", "sagarmatha"))
            if k in core_area:
                c = core[core.pa_key == k].geometry.iloc[0].representative_point()
                lon, lat = gpd.GeoSeries([c], crs=CRS).to_crs("EPSG:4326").iloc[0].coords[0]
                row["lon"], row["lat"] = round(lon, 4), round(lat, 4)
                row["districts"] = "; ".join(dov_c[(dov_c.pa_key == k) & (dov_c.km2 > 1)].sort_values("km2", ascending=False).district_code)
                points.append(dict(id=f"pa_{k}", name=nm, type="protected_area", lon=row["lon"], lat=row["lat"],
                                   props={kk: vv for kk, vv in row.items() if kk not in ("lon", "lat", "name", "pa_key")}))
            pa_rows.append(row)
        pa_web = core[["pa_key", "geometry"]].copy()
        pa_web["geometry"] = pa_web.geometry.simplify(300)
        pa_web = pa_web.to_crs("EPSG:4326")
        pa_web["name"] = [PAS[k][0] for k in pa_web.pa_key]; pa_web["type"] = [PAS[k][1] for k in pa_web.pa_key]
        pa_web.to_file(os.path.join(ROOT, "data", "points", "nature_culture_protected_areas.geojson"), driver="GeoJSON",
                       COORDINATE_PRECISION=4)
    os.makedirs(os.path.join(ROOT, "data", "tables"), exist_ok=True)
    pd.DataFrame(pa_rows).to_csv(os.path.join(ROOT, "data", "tables", "nature_culture_protected_areas.csv"), index=False)
    # validation of transcribed visitor table
    for j, yr in enumerate((2019, 2022, 2023, 2024)):
        s = sum(v[j] for v in NTS_PA_VISITORS.values())
        print(f"  NTS Table 5.5 {yr}: sum {s} vs printed total {NTS_PA_TOTALS[j]} {'OK' if s == NTS_PA_TOTALS[j] else 'MISMATCH'}")

    # ---- UNESCO world heritage
    print("world heritage")
    wd = jload(os.path.join(RAW, "wd_whs.json"))["results"]["bindings"]
    whs = {}
    for b in wd:
        if "whs" not in b:
            continue
        wid = b["whs"]["value"]
        if wid in ("121", "121bis") or not re.match(r"^(120|284|666|121bis-\d+)$", wid):
            continue
        m = re.match(r"Point\(([-0-9.]+) ([-0-9.]+)\)", b["coord"]["value"])
        whs[wid] = dict(name=b["itemLabel"]["value"], lon=float(m.group(1)), lat=float(m.group(2)), q=b["item"]["value"].rsplit("/", 1)[1])
    WHS_META = {"120": ("Sagarmatha National Park", 1979, "natural", "sagarmatha"),
                "284": ("Chitwan National Park", 1984, "natural", "chitwan"),
                "666": ("Lumbini, the Birthplace of the Lord Buddha", 1997, "cultural", None)}
    for wid, w in sorted(whs.items()):
        prop, yr, kind, pak = WHS_META.get(wid, ("Kathmandu Valley", 1979, "cultural", None))
        nm = "Kathmandu Durbar Square (Hanuman Dhoka)" if w["name"] == "Basantapur Durbar Square" else w["name"]
        lon, lat = w["lon"], w["lat"]
        if pak and pa is not None and pak in set(pa.pa_key):  # use park interior point
            p = next(x for x in points if x["id"] == f"pa_{pak}"); lon, lat = p["lon"], p["lat"]
        points.append(dict(id=f"whs_{wid.replace('-', '_')}", name=nm, type="world_heritage", lon=round(lon, 5), lat=round(lat, 5),
                           props=dict(whs_id=wid, property=prop, inscribed=yr, category=kind, wikidata=w["q"],
                                      **({"visitors_2024": PILGRIM_VISITORS["lumbini_mayadevi"]["visitors_2024"],
                                          "visitors_note": PILGRIM_VISITORS["lumbini_mayadevi"]["visitors_note"]} if wid == "666" else {}),
                                      **({"visitors_2024": PILGRIM_VISITORS["pashupatinath"]["visitors_2024"],
                                          "visitors_note": PILGRIM_VISITORS["pashupatinath"]["visitors_note"]} if wid == "121bis-006" else {}),
                                      **({"visitors_2024": NTS_PA_VISITORS[pak][3], "visitors_note": "foreign visitors (NTS 2024 Table 5.5)"} if pak else {}))))
    print(f"  {len(whs)} WHS components (expect 10: 7 Kathmandu Valley monument zones + Lumbini + Chitwan + Sagarmatha)")
    for nm, yr, muni, dist in TENTATIVE:
        mc = L.match_muni(muni, dist)
        if mc is None:
            print("  ! tentative muni unmatched:", muni, dist); continue
        m = L.munis().set_index("muni_code").loc[mc]
        points.append(dict(id="whs_tentative_" + re.sub(r"[^a-z0-9]+", "_", nm.lower())[:40].strip("_"), name=nm,
                           type="world_heritage_tentative", lon=round(float(m.lon), 4), lat=round(float(m.lat), 4),
                           props=dict(year_listed=yr, location="derived: centroid of the local level containing the site", muni_code=mc)))

    # ---- pilgrimage sites
    print("faith")
    wdf = worship()
    points += pilgrimage_sites(wdf)
    wdf["hex"] = [L.point_to_hex(a, b) for a, b in zip(wdf.lon, wdf.lat)]
    wdf = wdf[wdf.hex.notna()]
    cnt = wdf.groupby(["hex", "rel"]).size().unstack(fill_value=0)
    for r in RELIGIONS:
        if r not in cnt:
            cnt[r] = 0
    cnt["total"] = cnt[RELIGIONS].sum(axis=1)
    for hid, row in cnt.iterrows():
        for r in RELIGIONS:
            if row[r]:
                layer[hid][f"worship_{r}"] = int(row[r])
        layer[hid]["worship_total"] = int(row["total"])
        top = row[RELIGIONS].idxmax()
        layer[hid]["faith_main"] = top
    for r in RELIGIONS:
        F(f"worship_{r}", f"{r.title()} places of worship", "count",
          f"OSM amenity=place_of_worship with religion={r}" + (" (or untagged with a clearly " + r + " name, e.g. mandir/gompa/masjid/church)" if r != "other" else " (other or unknown religion)"), "osm_worship")
    F("worship_total", "Places of worship", "count", "All OSM amenity=place_of_worship features in the hex (OSM coverage is uneven: urban areas are mapped far better)", "osm_worship")
    F("faith_main", "Main faith (by sites)", "", "Religion with the most mapped places of worship in the hex", "osm_worship")
    # districts / munis via spatial join
    pts = gpd.GeoDataFrame(wdf, geometry=gpd.points_from_xy(wdf.lon, wdf.lat), crs="EPSG:4326")
    d2, _ = L._polys(2); d3, _ = L._polys(3)
    j2 = gpd.sjoin(pts, d2.set_crs("EPSG:4326", allow_override=True), how="left", predicate="within")
    j3 = gpd.sjoin(pts, d3.set_crs("EPSG:4326", allow_override=True), how="left", predicate="within")
    dc = j2.groupby(["code", "rel"]).size().unstack(fill_value=0)
    mc = j3.groupby(["code", "rel"]).size().unstack(fill_value=0)
    for r in RELIGIONS:
        dtab[f"worship_{r}"] = dc.get(r, pd.Series(dtype=int)).reindex(dtab.index).fillna(0).astype(int)
    dtab["worship_total"] = dtab[[f"worship_{r}" for r in RELIGIONS]].sum(axis=1)

    # ---- peaks
    print("peaks")
    pk, unmatched = peaks()
    points += pk
    for p in pk:
        h = layer[p["hex"]]; pr = p["props"]
        if pr["height_m"] > h.get("peak_max_m", 0):
            h["peak_max_m"] = pr["height_m"]; h["peak_name"] = p["name"]
        if pr["height_m"] >= 7000:
            h["peaks_7000"] = h.get("peaks_7000", 0) + 1
        if pr["height_m"] >= 8000:
            h["peaks_8000"] = h.get("peaks_8000", 0) + 1
        h["summits_total"] = h.get("summits_total", 0) + pr["summiters"]
        h["expeditions_total"] = h.get("expeditions_total", 0) + pr["expeditions"]
        h["climbing_deaths"] = h.get("climbing_deaths", 0) + pr["deaths"]
    F("peak_max_m", "Highest named peak", "m", "Height (Himalayan Database) of the highest peak >=7000 m or popular climbing peak located in the hex", "himalayan_database")
    F("peak_name", "Peak", "", "Name of that peak (Himalayan Database name; coordinates from OSM / Wikidata)", "himalayan_database")
    F("peaks_7000", "Peaks >= 7000 m", "count", "Himalayan Database peaks of 7000 m or more located in the hex (incl. subsidiary summits listed separately in the database)", "himalayan_database")
    F("peaks_8000", "Peaks >= 8000 m", "count", "Himalayan Database peaks of 8000 m or more in the hex", "himalayan_database")
    F("summits_total", "Summits (all time)", "persons", "Total summiters (members + hired staff) on the hex's peaks, all expeditions 1905-2025 in the Himalayan Database (both Nepal and Tibet sides for border peaks)", "himalayan_database")
    F("expeditions_total", "Expeditions (all time)", "expeditions", "Expeditions recorded on the hex's peaks in the Himalayan Database", "himalayan_database")
    F("climbing_deaths", "Climbing deaths", "persons", "Member + hired deaths on the hex's peaks recorded in the Himalayan Database", "himalayan_database")
    for p in pk:
        p["district_code"] = L.district_of(p["lon"], p["lat"])
    pkdf = pd.DataFrame([dict(d=p["district_code"], h=p["props"]["height_m"], n=p["name"], s=p["props"]["summiters"]) for p in pk])
    pkdf = pkdf[pkdf.d.notna()]
    dtab["peaks_7000"] = pkdf[pkdf.h >= 7000].groupby("d").size().reindex(dtab.index).fillna(0).astype(int)
    dtab["peaks_8000"] = pkdf[pkdf.h >= 8000].groupby("d").size().reindex(dtab.index).fillna(0).astype(int)
    top = pkdf.sort_values("h", ascending=False).drop_duplicates("d").set_index("d")
    dtab["highest_peak"] = top.n.reindex(dtab.index); dtab["highest_peak_m"] = top.h.reindex(dtab.index)
    dtab["summits_total"] = pkdf.groupby("d").s.sum().reindex(dtab.index).fillna(0).astype(int)

    # ---- glaciers
    print("glaciers")
    rows = []
    for el in osm_elements("osm_glaciers.json"):
        g = osm_polygon(el)
        if g is not None:
            rows.append(dict(k="glacier", geometry=g))
    if rows:
        gg = to_proj(gpd.GeoDataFrame(rows, geometry="geometry"))
        gg["geometry"] = gg.geometry.make_valid()
        gl = gpd.GeoDataFrame({"k": ["glacier"]}, geometry=[unary_union(list(gg.geometry)).intersection(nepal)], crs=CRS)
        tot = float(gl.area.sum() / 1e6)
        print(f"  OSM glacier area in Nepal: {tot:.0f} km2 (ICIMOD 2014: 3,902 km2 in 2010)")
        ov = overlay_area(hexg, gl, "k")
        for _, r in ov.iterrows():
            layer[r.id]["glacier_km2"] = r2(r.km2, 2)
            layer[r.id]["glacier_frac"] = r2(r.km2 / max(hidx[r.id]["area_km2"], 1e-6), 3)
        dg = district_overlay(gl, "k")
        dtab["glacier_km2"] = dg.groupby("district_code").km2.sum().reindex(dtab.index).fillna(0).round(1)
        F("glacier_km2", "Glacier area", "km2", f"Area of OSM natural=glacier polygons in the hex (Nepal total {tot:.0f} km2; ICIMOD 2014 inventory: 3,902 km2)", "osm_glaciers")
        F("glacier_frac", "Glacier cover", "fraction", "glacier_km2 / hex area in Nepal", "osm_glaciers")

    # ---- glacial lakes
    print("glacial lakes")
    pdgl_d = collections.Counter()
    for g in pdgls():
        hid = L.point_to_hex(g["lon"], g["lat"])
        dc_ = L.district_of(g["lon"], g["lat"]) if g["country"] == "Nepal" else None
        points.append(dict(id=f"pdgl_{g['id'].lower()}", name=g["name"], type="glacial_lake_pdgl", lon=g["lon"], lat=g["lat"],
                           hex=hid, district_code=dc_, props=dict(rank=g["rank"], country=g["country"], basin=g["basin"], icimod_id=g["id"])))
        if hid and g["country"] == "Nepal":
            h = layer[hid]
            h["pdgl_count"] = h.get("pdgl_count", 0) + 1
            rk = {"I": 1, "II": 2, "III": 3}[g["rank"]]
            h["pdgl_rank"] = min(h.get("pdgl_rank", 9), rk)
            if dc_:
                pdgl_d[dc_] += 1
    dtab["pdgl_count"] = pd.Series(pdgl_d, dtype=float).reindex(dtab.index).fillna(0).astype(int)
    F("pdgl_count", "Dangerous glacial lakes", "count", "Potentially dangerous glacial lakes in Nepal in the hex (ICIMOD/UNDP 2020 inventory, Table 5.6; 21 in Nepal)", "icimod_glacial_lakes_2020")
    F("pdgl_rank", "Glacial lake hazard rank", "rank", "Highest hazard rank of those lakes (1 = Rank I, most dangerous)", "icimod_glacial_lakes_2020")

    # ---- trekking routes
    print("trekking")
    tr = hiking_routes(nepal)
    if tr is not None:
        print(f"  {len(tr)} hiking/foot route relations, {tr.km.sum():.0f} km in Nepal")
        tr["route_id"] = range(len(tr))
        ov = gpd.overlay(hexg[["id", "geometry"]], tr[["route_id", "route", "geometry"]], how="intersection", keep_geom_type=False)
        ov = ov[ov.geom_type.str.contains("Line")]
        ov["km"] = ov.geometry.length / 1000
        for hid, grp in ov.groupby("id"):
            layer[hid]["trek_km"] = r2(grp.km.sum(), 1)
            layer[hid]["trek_route"] = grp.sort_values("km", ascending=False).route.iloc[0]
            layer[hid]["trek_routes_n"] = int(grp.route_id.nunique())
        F("trek_km", "Trekking trail length", "km", "Length of OSM route=hiking/foot relations inside the hex (overlapping routes counted once per route)", "osm_hiking_routes")
        F("trek_route", "Trekking route", "", "Longest OSM hiking route through the hex", "osm_hiking_routes")
        F("trek_routes_n", "Trekking routes", "count", "Number of distinct OSM hiking/foot routes crossing the hex", "osm_hiking_routes")
        dto = district_overlay(tr.assign(geometry=tr.geometry.buffer(1)), "route_id")  # thin buffer -> length ~ area/2m
        dtab["trek_km"] = (dto.groupby("district_code").km2.sum() * 1e6 / 2 / 1000).reindex(dtab.index).fillna(0).round(1)
    rt = collections.defaultdict(lambda: [0, 0])
    for area, dist, y19, y24 in RESTRICTED_TREKKERS:
        c = L.match_district(dist); rt[c][0] += y19; rt[c][1] += y24
    dtab["restricted_trekkers_2019"] = pd.Series({k: v[0] for k, v in rt.items()}).reindex(dtab.index).fillna(0).astype(int)
    dtab["restricted_trekkers_2024"] = pd.Series({k: v[1] for k, v in rt.items()}).reindex(dtab.index).fillna(0).astype(int)

    # ---- assign hex/district to points, wonder flags per hex
    for p in points:
        if p.get("hex") is None:
            p["hex"] = L.point_to_hex(p["lon"], p["lat"])
        if "district_code" not in p:
            p["district_code"] = L.district_of(p["lon"], p["lat"])
    for p in points:
        if p["type"] in ("world_heritage", "world_heritage_tentative", "pilgrimage_site") and p["hex"]:
            h = layer[p["hex"]]
            key = {"world_heritage": "unesco_whs", "world_heritage_tentative": "unesco_tentative", "pilgrimage_site": "pilgrimage_site"}[p["type"]]
            h[key] = (h[key] + "; " if key in h else "") + p["name"]
    # Chitwan / Sagarmatha WHS = whole park
    if pa is not None:
        dom_any = ov_core[ov_core.pa_key.isin(["chitwan", "sagarmatha"])]
        for _, r in dom_any.iterrows():
            if r.km2 / hex_area[r.id] >= 0.25:
                nm = PAS[r.pa_key][0]
                if nm not in layer[r.id].get("unesco_whs", ""):
                    layer[r.id]["unesco_whs"] = (layer[r.id]["unesco_whs"] + "; " if "unesco_whs" in layer[r.id] else "") + nm
    F("unesco_whs", "UNESCO World Heritage", "", "World Heritage component(s) in the hex: 7 Kathmandu Valley monument zones, Lumbini (Wikidata P757 coordinates), and hexes >=25% inside Chitwan / Sagarmatha National Parks", "wikidata_whs")
    F("unesco_tentative", "UNESCO tentative list", "", "UNESCO tentative-list site in the hex (located at its local level centroid)", "unesco_tentative")
    F("pilgrimage_site", "Pilgrimage site", "", "Major pilgrimage site(s) in the hex (curated list; located on the matching OSM feature)", "osm_worship")
    dpts = pd.DataFrame([dict(d=p["district_code"], t=p["type"]) for p in points if p["district_code"]])
    dtab["unesco_whs_components"] = dpts[dpts.t == "world_heritage"].groupby("d").size().reindex(dtab.index).fillna(0).astype(int)
    dtab["unesco_tentative_sites"] = dpts[dpts.t == "world_heritage_tentative"].groupby("d").size().reindex(dtab.index).fillna(0).astype(int)
    dtab["pilgrimage_sites"] = dpts[dpts.t == "pilgrimage_site"].groupby("d").size().reindex(dtab.index).fillna(0).astype(int)

    # ---- Civ yields (illustrative)
    for hid, h in layer.items():
        faith = 0.0
        faith += min(2.0, math.log1p(h.get("worship_total", 0)) / 2)
        faith += 2 * ("pilgrimage_site" in h) + 2 * ("unesco_whs" in h and h.get("pa_name") is None)
        culture = 3 * ("unesco_whs" in h) + 1 * ("unesco_tentative" in h)
        appeal = 2 * h.get("pa_core_frac", 0) + 1 * h.get("pa_buffer_frac", 0) + 2 * h.get("glacier_frac", 0) \
            + (1 if h.get("peak_max_m", 0) >= 7000 else 0) + (1 if h.get("peaks_8000") else 0) + min(1, h.get("trek_km", 0) / 10)
        if faith: h["civ_faith"] = r2(faith, 1)
        if culture: h["civ_culture"] = culture
        if appeal: h["civ_appeal"] = r2(appeal, 1)
    F("civ_faith", "Faith yield", "yield", "derived: illustrative Civ yield = min(2, ln(1+places of worship)/2) + 2 if a major pilgrimage site + 2 if a cultural World Heritage component", "osm_worship")
    F("civ_culture", "Culture yield", "yield", "derived: illustrative Civ yield = 3 per World Heritage hex + 1 per tentative-list site", "wikidata_whs")
    F("civ_appeal", "Appeal / tourism", "score", "derived: illustrative natural-wonder appeal = 2*PA core share + PA buffer share + 2*glacier share + 1 (peak >=7000 m) + 1 (8000er) + trekking km/10 (max 1)", "osm_protected_areas")

    # ---- write
    src_ids = sorted({f["source_id"] for f in fields.values()})
    out = {"source_ids": src_ids, "fields": fields,
           "hexes": {hid: {k: v for k, v in h.items() if v is not None} for hid, h in layer.items() if hid in hidx}}
    with open(os.path.join(ROOT, "data", "layers", "nature_culture.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    dtab.reset_index().to_csv(os.path.join(ROOT, "data", "tables", "nature_culture_districts.csv"), index=False)
    # municipalities: worship counts + points
    mt = pd.DataFrame(index=sorted(set(mc.index)))
    for r in RELIGIONS:
        mt[f"worship_{r}"] = mc.get(r, pd.Series(dtype=int)).reindex(mt.index).fillna(0).astype(int)
    mt["worship_total"] = mt.sum(axis=1)
    for p in points:
        p["muni_code"] = p["props"].get("muni_code") or (L.muni_of(p["lon"], p["lat"]) if p["district_code"] else None)
    mpts = pd.DataFrame([dict(m=p["muni_code"], t=p["type"], n=p["name"]) for p in points if p.get("muni_code")])
    for t, col in (("world_heritage", "unesco_whs"), ("world_heritage_tentative", "unesco_tentative"), ("pilgrimage_site", "pilgrimage_sites"), ("peak", "peaks")):
        mt[col] = mpts[mpts.t == t].groupby("m").n.apply("; ".join).reindex(mt.index)
    mt.index.name = "muni_code"
    mt.reset_index().to_csv(os.path.join(ROOT, "data", "tables", "nature_culture_municipalities.csv"), index=False)
    for p in points:
        p.pop("muni_code", None)
        p["props"] = {k: v for k, v in p["props"].items() if v is not None}
    pts_out = [dict(id=p["id"], name=p["name"], type=p["type"], lon=p["lon"], lat=p["lat"], hex=p["hex"],
                    district_code=p["district_code"], props=p["props"]) for p in points]
    with open(os.path.join(ROOT, "data", "points", "nature_culture.json"), "w", encoding="utf-8") as f:
        json.dump(pts_out, f, ensure_ascii=False, separators=(",", ":"), default=lambda o: o.item() if hasattr(o, "item") else str(o))
    write_sources()

    # ---- validation
    print("validation")
    print(f"  hexes with data: {len(out['hexes'])} / {len(hexes)}; fields: {len(fields)}")
    print(f"  district rows: {len(dtab)} (missing codes: {set(dists.district_code) - set(dtab.index)})")
    print("  worship total:", int(dtab.worship_total.sum()), {r: int(dtab[f'worship_{r}'].sum()) for r in RELIGIONS})
    print("  tigers 2022 sum (hex):", round(sum(h.get("tigers_2022", 0) for h in layer.values())),
          "rhinos:", round(sum(h.get("rhinos_2021", 0) for h in layer.values())))
    print("  PA core km2:", round(dtab.pa_core_km2.sum()), "buffer km2:", round(dtab.pa_buffer_km2.sum()),
          "(DNPWC: PAs cover ~34,419 km2 = 23.39% of Nepal incl. buffer zones)")
    print("  points by type:", dict(collections.Counter(p["type"] for p in pts_out)))
    print("  unmatched peaks:", unmatched[:40])


def write_sources():
    src = [
        dict(id="osm_protected_areas", name="OpenStreetMap protected areas (boundary=protected_area/national_park, leisure=nature_reserve)", publisher="OpenStreetMap contributors (Overpass API)", url="https://www.openstreetmap.org/", license="ODbL 1.0", year=2026, notes="Polygons matched by name to the 20 DNPWC protected areas; buffer zones by 'Buffer' in name. Areas computed in LAEA, clipped to Nepal."),
        dict(id="osm_glaciers", name="OpenStreetMap glaciers (natural=glacier)", publisher="OpenStreetMap contributors", url="https://www.openstreetmap.org/", license="ODbL 1.0", year=2026, notes="Clipped to Nepal; RGI/ICIMOD inventories need registration so OSM used; compare ICIMOD 2014 total 3,902 km2."),
        dict(id="osm_worship", name="OpenStreetMap places of worship (amenity=place_of_worship)", publisher="OpenStreetMap contributors", url="https://www.openstreetmap.org/", license="ODbL 1.0", year=2026, notes="religion tag; untagged features classified by name keywords (mandir, gompa, masjid, church...). Pilgrimage site coordinates from OSM where a matching name lies within 5 km of the reference location."),
        dict(id="osm_hiking_routes", name="OpenStreetMap hiking routes (route=hiking/foot relations)", publisher="OpenStreetMap contributors", url="https://www.openstreetmap.org/", license="ODbL 1.0", year=2026, notes="Includes Great Himalaya Trail segments, Annapurna Circuit, Everest Base Camp, Langtang, Manaslu etc. where mapped."),
        dict(id="osm_peaks", name="OpenStreetMap peaks (natural=peak)", publisher="OpenStreetMap contributors", url="https://www.openstreetmap.org/", license="ODbL 1.0", year=2026, notes="Coordinates for Himalayan Database peaks (matched by name, height within 250 m)."),
        dict(id="himalayan_database", name="The Himalayan Database (peaks, expeditions)", publisher="The Himalayan Database (Elizabeth Hawley archive), himalayandatabase.com", url="https://www.himalayandatabase.com/downloads.html", license="Free download; cite The Himalayan Database", year=2025, notes="peaks.DBF + exped.DBF read with dbfread; summiters = SMTMEMBERS + SMTHIRED; deaths = MDEATHS + HDEATHS; expeditions through 2025. Covers Nepal peaks and border peaks (incl. Tibet-side expeditions)."),
        dict(id="wikidata_whs", name="Wikidata: World Heritage Site components in Nepal (P757) and mountains >=6000 m", publisher="Wikidata", url="https://query.wikidata.org/", license="CC0", year=2026, notes="Kathmandu Valley 121bis-001..007, Lumbini 666, Chitwan 284, Sagarmatha 120 with coordinates; mountain coordinates are a fallback for peak locations."),
        dict(id="unesco_tentative", name="UNESCO World Heritage tentative list - Nepal (15 sites)", publisher="UNESCO World Heritage Centre", url="https://whc.unesco.org/en/statesparties/np", license="UNESCO website terms", year=2019, notes="transcribed: list as reproduced on en.wikipedia.org/wiki/List_of_World_Heritage_Sites_in_Nepal (whc.unesco.org blocked automated access). Located at the local level containing the site (derived)."),
        dict(id="nts_2024", name="Nepal Tourism Statistics 2024", publisher="Ministry of Culture, Tourism and Civil Aviation, Government of Nepal", url="https://giwmscdnone.gov.np/media/pdf_upload/Nepal%20tourism%20statistics%202024_gdm4eag.pdf", license="Government publication", year=2025, notes="transcribed: Table 5.5 foreign visitors to national parks & conservation areas 2016-2024 (p.47, from DNPWC; column sums verified against the printed totals); Table 5.2 restricted-area trekkers (p.44, Dept of Immigration); Tables 6.1-6.3 Pashupati (excl. Indians) and Lumbini (Indian + third-country) visitors (p.61-62). Nepali domestic visitors are not included."),
        dict(id="tiger_census", name="Status of Tigers and Prey in Nepal 2022 and 2026 (national tiger surveys)", publisher="DNPWC & Department of Forests and Soil Conservation, Government of Nepal", url="https://kathmandupost.com/national/2022/07/29/nepal-s-tiger-population-reaches-355 ; https://iucn.org/node/47474", license="Government statistic", year=2026, notes="transcribed: 2022 - Chitwan 128, Bardiya 125, Parsa 41, Banke 25, Shuklaphanta 36 (355); 2026 - Chitwan 145, Bardiya 112, Parsa 71, Banke 51, Shuklaphanta 50 (429)."),
        dict(id="rhino_count_2021", name="National Rhino Count 2021", publisher="DNPWC / NTNC, Government of Nepal", url="https://www.ntnc.org.np/news/752-one-horned-rhinos-nepal-determined-national-rhino-count-2021", license="Government statistic", year=2021, notes="transcribed: Chitwan 694, Bardiya 38, Shuklaphanta 17, Parsa 3 (752). The 2026 count had not been completed at build time."),
        dict(id="icimod_glacial_lakes_2020", name="Inventory of glacial lakes and identification of potentially dangerous glacial lakes in the Koshi, Gandaki, and Karnali river basins of Nepal, the Tibet Autonomous Region of China, and India", publisher="ICIMOD and UNDP (2020)", url="https://nepal.un.org/sites/default/files/2020-10/Inventory_Glacial_Lakes_2020_Full2.pdf", license="CC BY-NC-ND 4.0", year=2020, notes="Table 5.6 (47 PDGLs) parsed from the PDF text; lake coordinates decoded from the GLxxxxxxEyyyyyN lake IDs."),
    ]
    with open(os.path.join(ROOT, "data", "sources", "nature_culture.json"), "w", encoding="utf-8") as f:
        json.dump(src, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
