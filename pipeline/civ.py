"""
civ.py -- the Civ translation layer + web data packer for Nepal Civ.

Reads every team output (data/grid, data/layers, data/tables, data/points, data/sources) and writes compact
browser files to web/data/:

  world.json        hex grid as packed per-hex arrays (terrain, relief, cover, shade, admin indices, tile yields),
                    provinces (the 7 "civilizations"), districts, rivers, lakes, protected-area outlines
  lenses.json       ~28 map lenses: per-hex value arrays + ramp, domain, legend text, caveat
  cities.json       all 753 local levels (banners for the 293 urban ones): population, yields (real units),
                    city-type badge, capital flag, ranks
  cityview.json     City View detail per local level: citizens rows, city districts (LQ rule), economy,
                    buildings, faith, hazards, peers
  wonders.json      wonders chosen by published rules (rule text included)
  resources.json    tile resources placed from real data by published thresholds (rule text included)
  improvements.json roads / rail / trekking routes / transmission as hex links, plus map markers
  nation.json       national totals, yield definitions, province (civ) summaries, all rules
  advisors.json     pre-aggregated data for the 9 advisors
  explorer_{provinces,districts,munis}.json   column-oriented tables with every numeric column + field meta
  sources.json      merged source registry (data/sources/*.json)

Every formula / rule is documented in docs/CIV_RULES.md and repeated as text inside the data files.

Run:  python pipeline/civ.py         (~20 s; needs pandas, numpy, pyproj, shapely; reads only processed outputs,
                                     plus pipeline/lookup.py for point -> local level)
"""
import os, sys, json, math, re, glob
from collections import Counter, defaultdict

import numpy as np
import pandas as pd
from pyproj import Transformer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import lookup as L  # noqa: E402

D = lambda *p: os.path.join(ROOT, "data", *p)
OUT = os.path.join(ROOT, "web", "data")
os.makedirs(OUT, exist_ok=True)

R_KM = 8.0 / math.sqrt(3)  # hex circumradius in km (8 km flat-to-flat)
TF = Transformer.from_crs("EPSG:4326", L.GRID_CRS, always_xy=True)


def proj(lon, lat):
    x, y = TF.transform(lon, lat)
    return round(x / 1000, 2), round(y / 1000, 2)


def jload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def clean(v):
    """JSON-safe scalar: NaN/inf -> None, numpy -> python, floats rounded."""
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        if not math.isfinite(float(v)):
            return None
        f = float(v)
        if f == int(f) and abs(f) < 1e15:
            return int(f)
        a = abs(f)
        return round(f, 4 if a < 1 else 3 if a < 10 else 2 if a < 1e4 else 1 if a < 1e5 else 0)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, str):
        return v
    return v


def deep_clean(o):
    if isinstance(o, dict):
        return {k: deep_clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [deep_clean(v) for v in o]
    return clean(o)


def write(name, obj):
    p = os.path.join(OUT, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(deep_clean(obj), f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    print(f"  wrote web/data/{name:24s} {os.path.getsize(p)/1024:8.1f} kB")


def nice(v):
    """round a threshold to 2 significant digits"""
    if v <= 0:
        return 0
    e = 10 ** (math.floor(math.log10(v)) - 1)
    return int(round(v / e) * e) if v >= 10 else round(round(v / e) * e, 2)


def num(x):
    try:
        f = float(x)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


# ============================================================================ load
print("loading team outputs ...")
HEXES = L.load_hexes()
ADMIN = jload(D("grid", "admin.json"))
RIV = jload(D("grid", "rivers.json"))
LAY = {d: jload(D("layers", f"{d}.json")) for d in
       ["terrain", "people", "economy", "infrastructure", "nature_culture", "hazards"]}
PTS = {d: jload(D("points", f"{d}.json")) for d in
       ["people", "infrastructure", "nature_culture", "hazards"]}
PTS_ECON_PA = [p for p in jload(D("points", "economy.json")) if p["type"] == "protected_area_tourism"]
T = {}
for f in glob.glob(D("tables", "*.csv")):
    T[os.path.basename(f)[:-4]] = pd.read_csv(f)

N = len(HEXES)
HID = [h["id"] for h in HEXES]
HIDX = {h: i for i, h in enumerate(HID)}


def hv(domain, field, i, default=None):
    return LAY[domain]["hexes"].get(HID[i], {}).get(field, default)


def harr(domain, field, default=None):
    return [hv(domain, field, i, default) for i in range(N)]


PROV = ADMIN["provinces"]
DIST = ADMIN["districts"]
MUNIS = [m for m in ADMIN["munis"] if m["is_local_level"]]
PIDX = {p["province_code"]: i for i, p in enumerate(PROV)}
DIDX = {d["district_code"]: i for i, d in enumerate(DIST)}
DNAME = {d["district_code"]: d["name"] for d in DIST}

# ============================================================================ provinces = civilizations
# Seven of usaciv-style player colours; neighbours differ. Capitals: federal = Kathmandu; provincial capitals
# from the Government of Nepal designations (Lumbini: Deukhuri valley, Dang -> banner on Lamahi municipality,
# the valley's main town; Sudurpashchim: Godawari, Kailali).
CIV_COLORS = {"NP01": "#2f7fc1", "NP02": "#d4a017", "NP03": "#c0392b", "NP04": "#2e9e6b",
              "NP05": "#8e44ad", "NP06": "#d35400", "NP07": "#16a3a3"}
CAPITALS = {"NP01": ("Biratnagar", "Morang"), "NP02": ("Janakpur", "Dhanusa"), "NP03": ("Hetauda", "Makwanpur"),
            "NP04": ("Pokhara", "Kaski"), "NP05": ("Lamahi", "Dang"), "NP06": ("Birendranagar", "Surkhet"),
            "NP07": ("Godawari", "Kailali")}
CAPITAL_NOTE = {"NP05": "Provincial assembly declared Deukhuri (Dang) the capital on 6 Oct 2020; offices are still "
                        "largely in Butwal. Banner placed on Lamahi, the main town of the Deukhuri valley."}
CAP_MUNI = {pc: L.match_muni(n, d) for pc, (n, d) in CAPITALS.items()}
FEDERAL = "NP0327101"

# ============================================================================ hex geometry + terrain
print("hex terrain ...")
q = np.array([h["q"] for h in HEXES]); r = np.array([h["r"] for h in HEXES])
hx = 1.5 * R_KM * q
hy = math.sqrt(3) * R_KM * (r + q / 2)
elev = np.array([hv("terrain", "elev_mean", i, 0) or 0 for i in range(N)], float)
emax = np.array([hv("terrain", "elev_max", i, 0) or 0 for i in range(N)], float)
NB = [(1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1)]
QR = {(int(q[i]), int(r[i])): i for i in range(N)}


def nbr(i, k):
    return QR.get((int(q[i]) + NB[k][0], int(r[i]) + NB[k][1]), -1)


# hillshade: light from the north-west. slope proxy = elevation difference NW(2) - SE(5) neighbour and N(1)-S(4)
shade = np.zeros(N)
for i in range(N):
    a, b = nbr(i, 2), nbr(i, 5)
    c, d = nbr(i, 1), nbr(i, 4)
    ea = elev[a] if a >= 0 else elev[i]; eb = elev[b] if b >= 0 else elev[i]
    ec = elev[c] if c >= 0 else elev[i]; ed = elev[d] if d >= 0 else elev[i]
    g = ((eb - ea) * 0.7 + (ed - ec) * 0.5) / 16.0  # m per km over ~16 km
    shade[i] = max(-100, min(100, g * 0.9))

# cover class for painting (ids documented in world.tables.cover)
COVER = [  # id, name, colour
    (0, "Farmland (Terai)", "#c9bd5a"), (1, "Terraced hills", "#a8a64e"), (2, "Sal jungle", "#3f6b2e"),
    (3, "Hill forest", "#4c7a3a"), (4, "Conifer forest", "#2f5a3e"), (5, "Grassland / meadow", "#9fae5c"),
    (6, "Alpine tundra", "#a59a7a"), (7, "Trans-Himalayan desert", "#c2a77c"), (8, "Snow & ice", "#eef3f6"),
    (9, "Town", "#9b8f80"), (10, "Lake / river", "#3d82b5"), (11, "Shrubland", "#8a9a55"),
]
cover = np.zeros(N, int)
for i in range(N):
    t = LAY["terrain"]["hexes"].get(HID[i], {})
    ter, feat = t.get("terrain"), t.get("feature")
    tree, crop, built = t.get("lc_tree", 0) or 0, t.get("lc_crop", 0) or 0, t.get("lc_built", 0) or 0
    water, shrub, grass = t.get("lc_water", 0) or 0, t.get("lc_shrub", 0) or 0, t.get("lc_grass", 0) or 0
    e = elev[i]
    if water >= 0.5: c = 10
    elif built >= 0.22: c = 9
    elif ter == "Snow" or feat == "Glacier": c = 8
    elif ter == "Desert": c = 7
    elif ter == "Tundra": c = 6
    elif tree >= 0.4: c = 2 if e < 1000 else (4 if e >= 2600 else 3)
    elif crop >= 0.3: c = 0 if e < 400 else 1
    elif shrub > grass and shrub > 0.25: c = 11
    else: c = 5 if e < 3800 else 6
    cover[i] = c

RELIEF = {"Flat": 0, "Hills": 1, "Mountains": 3}
relief = np.zeros(N, int)
for i in range(N):
    rr = RELIEF.get(hv("terrain", "civ_relief", i), 0)
    if rr == 1 and (elev[i] >= 2500 or (hv("terrain", "relief_m", i, 0) or 0) >= 1800):
        rr = 2  # high hills / mountains still passable
    relief[i] = rr
FEATURES = ["", "Forest", "Jungle", "Glacier", "Floodplains", "Marsh", "Lake"]
feature = [FEATURES.index(hv("terrain", "feature", i) or "") if (hv("terrain", "feature", i) or "") in FEATURES else 0
           for i in range(N)]
river_mask = []
for i in range(N):
    m = 0
    for e in (hv("terrain", "river_edges", i) or []):
        m |= 1 << int(e)
    river_mask.append(m)

hex_prov = [PIDX.get(h["province_code"], -1) for h in HEXES]
hex_dist = [DIDX.get(h["district_code"], -1) for h in HEXES]

# ============================================================================ tables: national refs
pm = T["people_municipalities"].set_index("muni_code")
pdd = T["people_districts"].set_index("district_code")
em = T["economy_municipalities"].set_index("muni_code")
ed = T["economy_districts"].set_index("district_code")
ep = T["economy_provinces"].set_index("province_code")
im = T["infrastructure_municipalities"].set_index("muni_code")
idd = T["infrastructure_districts"].set_index("district_code")
nm = T["nature_culture_municipalities"].set_index("muni_code")
nd = T["nature_culture_districts"].set_index("district_code")
hm = T["hazards_municipalities"].set_index("muni_code")
hd = T["hazards_districts"].set_index("district_code")

SECT = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "RT"]
SECT_NAME = {"A": "Agriculture, forestry & fishing", "B": "Mining & quarrying", "C": "Manufacturing",
             "D": "Electricity & gas", "E": "Water & waste", "F": "Construction", "G": "Wholesale & retail trade",
             "H": "Transport & storage", "I": "Hotels & restaurants", "J": "Information & communication",
             "K": "Finance & insurance", "L": "Real estate", "M": "Professional & scientific",
             "N": "Administrative services", "O": "Public administration & defence", "P": "Education",
             "Q": "Health & social work", "RT": "Arts, other services & households"}
NAT_EMP = {s: float(em[f"emp_{s}"].sum()) for s in SECT}
NAT_EMPLOYED = float(em["employed_2021"].sum())
NAT_POP = float(pm["pop"].sum())

OCC = [("occ_manager", "Managers", "executive"), ("occ_professional", "Professionals", "scholar"),
       ("occ_technician", "Technicians", "engineer"), ("occ_clerical", "Clerks", "clerk"),
       ("occ_service", "Service & sales", "merchant"), ("occ_skill_agriculture", "Farmers", "farmer"),
       ("occ_craft", "Craft & trades", "artisan"), ("occ_plant", "Machine operators & drivers", "driver"),
       ("occ_elementary", "Labourers & porters", "labourer"), ("occ_armed", "Armed forces", "soldier")]
NAT_OCC = {k: float(em[k].sum()) for k, _, _ in OCC}

# ============================================================================ point -> local level
print("locating points in local levels ...")
POINT_MUNI = {}


def muni_of_point(p):
    key = p["id"]
    if key not in POINT_MUNI:
        try:
            POINT_MUNI[key] = L.muni_of(p["lon"], p["lat"])
        except Exception:
            POINT_MUNI[key] = None
        mcode = POINT_MUNI[key]
        if (mcode is None or mcode[6] == "5") and p.get("hex") in HIDX:
            # protected-area polygon (not a local level) or outside: use the hex's max-overlap local level
            POINT_MUNI[key] = HEXES[HIDX[p["hex"]]]["muni_code"]
    return POINT_MUNI[key]


INF = PTS["infrastructure"]
NC = PTS["nature_culture"]
# Everest: Himalayan Database lists 8,849 m (rounded); use the official 2020 Nepal-China survey height.
for p in NC:
    if p["type"] == "peak" and str(p["name"]).lower() == "everest":
        p["props"]["height_m"] = 8848.86
airports = [p for p in INF if p["type"] == "airport" and p["props"].get("operational")]
hydro = [p for p in INF if p["type"] == "hydro_plant"]
dryports = [p for p in INF if p["type"] == "dry_port" and "money" not in str(p["name"]).lower()]
borders = [p for p in INF if p["type"] == "border_crossing"]
univs = [p for p in INF if p["type"] == "university"]
for p in airports + hydro + dryports + borders + univs + NC:
    muni_of_point(p)

muni_pts = defaultdict(lambda: defaultdict(list))
for p in airports: muni_pts[POINT_MUNI[p["id"]]]["airport"].append(p)
for p in hydro:
    if p["props"].get("status") == "operating": muni_pts[POINT_MUNI[p["id"]]]["hydro"].append(p)
for p in dryports: muni_pts[POINT_MUNI[p["id"]]]["dryport"].append(p)
for p in borders: muni_pts[POINT_MUNI[p["id"]]]["border"].append(p)
for p in univs: muni_pts[POINT_MUNI[p["id"]]]["university"].append(p)
for p in NC: muni_pts[POINT_MUNI[p["id"]]][p["type"]].append(p)

# ============================================================================ yields
print("yields ...")
YIELDS = [
    {"id": "food", "name": "Food", "icon": "🌾", "color": "#7fbf3f", "unit": "t cereals / yr",
     "definition": "Cereal production (paddy, maize, wheat, millet, barley, buckwheat) in tonnes, MoALD Statistical "
                   "Information on Nepalese Agriculture 2021/22 (district tables).",
     "hex": "district cereal tonnes split over the district's hexes by cropland area (economy layer cereal_prod_t).",
     "city": "derived: district cereal tonnes x the local level's share of the district's agricultural workers "
             "(Census 2021, ISIC A).", "source": "moald_sina_2078_79"},
    {"id": "prod", "name": "Production", "icon": "⚙️", "color": "#d9823b", "unit": "workers",
     "definition": "Employed people in mining (B), manufacturing (C), electricity/gas (D), water/waste (E) and "
                   "construction (F), Census 2021 economic activity by industry.",
     "hex": "hex workers x (mining+manufacturing+energy+construction share), people layer (Census spread by WorldPop).",
     "city": "sum of Census 2021 workers in B, C, D, E, F (economy municipal table).", "source": "census2021_nso"},
    {"id": "gold", "name": "Gold", "icon": "💰", "color": "#f2c94c", "unit": "NPR million (GDP 2024/25)",
     "definition": "Gross value added at current prices. NSO provincial GDP 2024/25 by 18 ISIC sections, "
                   "split to districts and local levels by Census 2021 workers in each section (≈ derived).",
     "hex": "economy layer gdp_npr_m (district GDP spread by WorldPop / cropland).",
     "city": "derived: economy municipal table gva_est_excl_real_estate_npr_m (excludes real estate, which is "
             "split by population at district level only).", "source": "nso_national_accounts_2025_26"},
    {"id": "sci", "name": "Science", "icon": "🔬", "color": "#4fa3e0", "unit": "workers",
     "definition": "Employed people in information & communication (J), professional/scientific/technical (M) and "
                   "education (P), Census 2021. Teachers are most of Nepal's knowledge workforce.",
     "hex": "hex workers x (ICT+professional+education share).", "city": "Census workers J + M + P.",
     "source": "census2021_nso"},
    {"id": "cult", "name": "Culture", "icon": "🎭", "color": "#b07ce0", "unit": "workers",
     "definition": "Employed people in accommodation & food service (I) and arts, entertainment & recreation (R): "
                   "Nepal's tourism and heritage economy. Census 2021.",
     "hex": "hex workers x (hotels&food + arts&recreation share).",
     "city": "Census workers in I + workers x arts&recreation share (people municipal table).",
     "source": "census2021_nso"},
    {"id": "faith", "name": "Faith", "icon": "🙏", "color": "#e0a24f", "unit": "places of worship (OSM)",
     "definition": "Places of worship mapped in OpenStreetMap (amenity=place_of_worship). OSM completeness varies, "
                   "so this counts mapped sites, not faith.", "hex": "nature_culture layer worship_total.",
     "city": "nature_culture municipal table worship_total (local levels with none mapped = 0).",
     "source": "osm_worship"},
    {"id": "power", "name": "Power", "icon": "⚡", "color": "#e8d44d", "unit": "MW installed",
     "definition": "Installed capacity of operating hydropower and solar plants (Wikipedia list compiled from "
                   "NEA/DoED/IPPAN, located via OSM).", "hex": "infrastructure layer hydro_mw + solar_mw.",
     "city": "infrastructure municipal table hydro_mw.", "source": "wiki_power_stations_nepal"},
]

wk = np.array([hv("people", "workers", i, 0) or 0 for i in range(N)], float)


def pshare(i, fields):
    return sum((hv("people", f, i, 0) or 0) for f in fields) / 100.0


hy_real = {
    "food": [hv("economy", "cereal_prod_t", i, 0) or 0 for i in range(N)],
    "prod": [wk[i] * pshare(i, ["ind_mining_pct", "ind_manufacturing_pct", "ind_energy_pct", "ind_construction_pct"])
             for i in range(N)],
    "gold": [hv("economy", "gdp_npr_m", i, 0) or 0 for i in range(N)],
    "sci": [wk[i] * pshare(i, ["ind_ict_pct", "ind_professional_pct", "ind_education_pct"]) for i in range(N)],
    "cult": [wk[i] * pshare(i, ["ind_hotels_food_pct", "ind_arts_recreation_pct"]) for i in range(N)],
    "faith": [hv("nature_culture", "worship_total", i, 0) or 0 for i in range(N)],
    "power": [(hv("infrastructure", "hydro_mw", i, 0) or 0) + (hv("infrastructure", "solar_mw", i, 0) or 0)
              for i in range(N)],
}
# tile points: number of thresholds passed (thresholds = nice-rounded p50/p80/p95 of non-zero hex values)
TILE_RULES = {}
tile_pts = {}
for y in hy_real:
    v = np.array(hy_real[y], float)
    nz = v[v > 0]
    th = [nice(float(np.percentile(nz, p))) for p in (50, 80, 95)] if len(nz) else [1, 2, 3]
    if y == "faith": th = [3, 10, 30]
    if y == "power": th = [1, 25, 100]
    pts = np.zeros(N, int)
    for t in th:
        pts += (v >= t) & (v > 0)
    pts += (v > 0) & (pts == 0) & (y not in ("power",))  # any non-zero amount = at least 1
    TILE_RULES[y] = th
    tile_pts[y] = pts
# terrain base yields (foundation civ_food/civ_prod) add to food/production tiles
base_food = np.array([hv("terrain", "civ_food", i, 0) or 0 for i in range(N)])
base_prod = np.array([hv("terrain", "civ_prod", i, 0) or 0 for i in range(N)])
whs_hex = set(p["hex"] for p in NC if p["type"] == "world_heritage")
pil_hex = set(p["hex"] for p in NC if p["type"] == "pilgrimage_site")
tile = {
    "food": np.minimum(base_food + tile_pts["food"], 6),
    "prod": np.minimum(base_prod + tile_pts["prod"] + tile_pts["power"], 6),
    "gold": tile_pts["gold"],
    "sci": tile_pts["sci"],
    "cult": tile_pts["cult"] + np.array([2 if HID[i] in whs_hex else 0 for i in range(N)]),
    "faith": tile_pts["faith"] + np.array([2 if HID[i] in pil_hex else 0 for i in range(N)]),
}

# ============================================================================ lenses
print("lenses ...")
RAMPS = {
    "magma": ["#1b1035", "#4b2377", "#9a3b8a", "#e0645e", "#f9b24a", "#fff3a8"],
    "gold": ["#3a1c0b", "#7a4a12", "#b77d1e", "#e3b23c", "#f6e27f", "#fffbe0"],
    "ice": ["#0b1d3a", "#1d4477", "#2f6fae", "#5aa3d6", "#a6d4ef", "#eef8ff"],
    "indigo_gold": ["#1a1446", "#3b2f7a", "#6b4c9a", "#b7708a", "#e7a95e", "#fbe7a1"],
    "forest": ["#f2efd2", "#c9d99a", "#94bd6a", "#5d9a45", "#2f6f2f", "#163f1d"],
    "farm": ["#f4f1d4", "#e4dc95", "#c9c35a", "#9aa63c", "#6b8a2c", "#3e5e1c"],
    "snow": ["#2a2f38", "#4a5868", "#7890a6", "#a9c2d6", "#d6e6f1", "#ffffff"],
    "bad": ["#faebdd", "#f6b48f", "#f0745a", "#c8304f", "#7a1d55", "#2b0f3a"],
    "amber": ["#140d29", "#3d1f4f", "#7b2f52", "#c25042", "#ef8f3a", "#ffd86b"],
    "cyan": ["#08132b", "#0e3463", "#13618f", "#1a95b5", "#5fd0d6", "#d6fbf5"],
    "teal": ["#f3efe2", "#c4e3d7", "#86c8bb", "#4aa59c", "#227a78", "#0f4d52"],
    "div": ["#8c2d04", "#d9783b", "#f3e1c2", "#f3e1c2", "#4aa59c", "#0f4d52"],
    "plum": ["#fff0f3", "#f7bfd0", "#e98aae", "#c9568f", "#8d2f78", "#4a1450"],
    "green_red": ["#1d6b3a", "#5fa35a", "#c4d98a", "#f0d48a", "#e07a4a", "#a1262c"],
}
LENSES = []


def add_lens(id, group, name, values, unit, fmt, ramp, scale="lin", higher="neutral", desc="", note="", source="",
             domain=None, cats=None, icon=""):
    vals = [clean(v) if v is not None else None for v in values]
    if cats is None:
        nz = np.array([v for v in vals if v is not None and (scale != "log" or v > 0)], float)
        if domain is None:
            domain = [float(np.percentile(nz, 2)), float(np.percentile(nz, 98))] if len(nz) else [0, 1]
            if scale == "log": domain = [max(domain[0], 1e-3), max(domain[1], domain[0] * 10)]
        domain = [clean(domain[0]), clean(domain[1])]
    LENSES.append({"id": id, "group": group, "name": name, "icon": icon, "unit": unit, "format": fmt, "scale": scale,
                   "domain": domain, "ramp": RAMPS.get(ramp, ramp) if not cats else None, "higher_is": higher,
                   "description": desc, "note": note, "source": source, "categories": cats, "values": vals})


def cat_lens(id, group, name, raw, palette, desc, note, source, top=None, order=None):
    cnt = Counter(v for v in raw if v)
    names = order or [k for k, _ in cnt.most_common(top)]
    cats = [{"id": i, "name": n, "color": palette[i % len(palette)], "hexes": cnt.get(n, 0)} for i, n in
            enumerate(names)]
    if top and len(cnt) > len(names):
        cats.append({"id": len(cats), "name": "Other", "color": "#9a9285", "hexes": sum(
            c for k, c in cnt.items() if k not in names)})
    idx = {n: i for i, n in enumerate(names)}
    vals = [None if not v else idx.get(v, len(names)) for v in raw]
    add_lens(id, group, name, vals, "", "category", None, desc=desc, note=note, source=source, cats=cats)


PAL = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4", "#46f0f0", "#f032e6", "#bcf60c",
       "#fabebe", "#008080", "#e6beff", "#9a6324", "#800000", "#aaffc3"]
PE = LAY["people"]["fields"]


def pdesc(f):
    return PE[f]["description"]


cat_lens("belt", "Land", "Elevation belt", harr("terrain", "physio_zone"),
         ["#c9bd5a", "#8fa64a", "#5f8a46", "#8a7f72", "#e8eef2"],
         "Physiographic class from mean hex elevation (Copernicus GLO-90): Terai < 300 m, Siwalik 300-1,000 m, "
         "Hill 1,000-3,000 m, Mountain 3,000-5,000 m, Himal > 5,000 m.",
         "Classes from elevation, not the official district ecological belts.", "copernicus_glo90",
         order=["Terai", "Siwalik", "Hill", "Mountain", "Himal"])
add_lens("elevation", "Land", "Elevation", list(elev), "m", "int", "snow", desc="Mean elevation of the hex (Copernicus GLO-90 DEM).",
         source="copernicus_glo90", domain=[60, 6000])
add_lens("density", "People", "Population density", harr("people", "pop_density"), "people/km²", "int", "magma",
         "log", desc=pdesc("pop_density") + ". Census 2021 local-level counts placed within each local level by WorldPop 2021.",
         note="Within a local level, people are placed by WorldPop modelled weights.", source="nso_nphc2021")
add_lens("absentee", "People", "Living abroad", harr("people", "absentee_rate"), "per 100 residents", "num",
         "indigo_gold", desc="Absentees abroad per 100 residents (Census 2021 absentee population).",
         note="Counts people abroad, not money sent home. Remittance amounts are national only.",
         source="nso_nphc2021")
add_lens("sex_ratio", "People", "Men per 100 women", harr("people", "sex_ratio"), "males / 100 females", "num",
         "div", desc="Census 2021 sex ratio of residents.", note="Low ratios mostly show men working abroad.",
         source="nso_nphc2021", domain=[80, 120])
add_lens("growth", "People", "Growth 2011-21", harr("people", "growth_rate_2011_21"), "% per year", "num", "div",
         desc=pdesc("growth_rate_2011_21"), note="District-level official growth rates, area-weighted to hexes.",
         source="nso_nphc2021", domain=[-2, 4])
add_lens("median_age", "People", "Median age", harr("people", "median_age"), "years", "num", "teal",
         desc=pdesc("median_age"), source="nso_nphc2021")
cat_lens("caste", "People", "Largest caste / ethnic group", harr("people", "largest_caste"), PAL,
         "Largest of ~140 Census 2021 caste/ethnic groups in the hex (population-weighted from local levels).",
         "Census categories as published. The largest group is often a minority of the place.", "nso_nphc2021",
         top=12)
cat_lens("language", "People", "Main mother tongue", harr("people", "main_language"), PAL,
         "Largest mother tongue (Census 2021).", "Mother tongue, not language of daily use.", "nso_nphc2021", top=12)
cat_lens("religion", "Faith", "Largest religion", harr("people", "main_religion"),
         ["#e8742c", "#d9b52c", "#7a5ab5", "#2e8b57", "#3b6fb6", "#a0a0a0"],
         "Largest self-reported religion of residents (Census 2021).", "The tooltip shows all shares.",
         "nso_nphc2021", order=["Hindu", "Buddhist", "Kirat", "Muslim", "Christian"])
pop_arr = np.array(harr("people", "pop", 0), float)
ws = np.array(hy_real["faith"], float)
add_lens("faith_sites", "Faith", "Places of worship", [ws[i] / pop_arr[i] * 1e4 if pop_arr[i] >= 200 else None for i in range(N)],
         "per 10,000 people", "num", "indigo_gold", "log",
         desc="OSM places of worship per 10,000 residents (hexes with >= 200 residents).",
         note="Mapped sites only: OSM completeness varies by area.", source="osm_worship")
add_lens("literacy", "Knowledge", "Literacy", harr("people", "literacy_rate"), "%", "pct", "ice", higher="good",
         desc=pdesc("literacy_rate"), source="nso_nphc2021")
add_lens("internet", "Knowledge", "Internet at home", harr("people", "internet_pct"), "% of households", "pct",
         "plum", higher="good", desc=pdesc("internet_pct") + " (Census 2021).", source="nso_nphc2021")
amen = []
for i in range(N):
    vs = [hv("people", f, i) for f in ["electricity_pct", "lpg_cooking_pct", "internet_pct", "tv_pct", "fridge_pct"]]
    amen.append(None if any(v is None for v in vs) else sum(vs) / 5)
add_lens("amenities", "Prosperity", "Household amenities", amen, "index 0-100", "num", "green_red"[::1] and "teal",
         higher="good", desc="derived: equal-weight mean of household shares with electric lighting, LPG cooking, "
                             "internet, television and refrigerator (Census 2021).",
         note="Equal-weight index of five household facilities.", source="nso_nphc2021")
add_lens("gdp_density", "Prosperity", "Gold density (GDP)", harr("economy", "gdp_per_km2_npr_m"),
         "NPR million / km²", "num", "gold", "log", higher="good",
         desc=LAY["economy"]["fields"]["gdp_per_km2_npr_m"]["description"] + " " +
              LAY["economy"]["fields"]["gdp_npr_m"]["description"],
         note="≈ derived: district GDP is not published; provincial GDP split by workers.",
         source="nso_national_accounts_2025_26")
add_lens("gdp_pc", "Prosperity", "GDP per person (district)", harr("economy", "gdp_per_capita_npr"), "NPR", "int",
         "gold", higher="good", desc=LAY["economy"]["fields"]["gdp_per_capita_npr"]["description"],
         note="≈ derived district estimate.", source="nso_national_accounts_2025_26")
add_lens("hdi", "Prosperity", "Human Development Index (2011)", harr("economy", "hdi_2011"), "HDI", "num", "gold",
         higher="good", desc=LAY["economy"]["fields"]["hdi_2011"]["description"],
         note="Old: 2011 district values (NHDR 2014). Nawalparasi/Rukum copied to both halves.", source="nhdr_2014")
add_lens("farmland", "Land", "Cropland", harr("terrain", "lc_crop"), "share of hex", "pct01", "farm",
         desc="Share of ESA WorldCover 2021 pixels classed cropland. Tooltip shows estimated cereal tonnes.",
         note="Satellite land cover; narrow terraces may be missed.", source="esa_worldcover_2021", domain=[0, 0.9])
add_lens("forest", "Land", "Forest", harr("terrain", "lc_tree"), "share of hex", "pct01", "forest",
         desc="Share of ESA WorldCover 2021 pixels classed tree cover.", source="esa_worldcover_2021", domain=[0, 1])
add_lens("glaciers", "Land", "Snow & glaciers", harr("terrain", "lc_snow"), "share of hex", "pct01", "snow",
         desc="Share of ESA WorldCover 2021 snow & ice pixels; dangerous glacial lakes shown as markers.",
         note="Glaciers are retreating; inventory years differ.", source="esa_worldcover_2021", domain=[0, 1])
# hydro kernel: operating MW within ~15 km (hex + ring 1 + ring 2 weighted)
hmw = np.array(hy_real["power"], float)
ker = np.zeros(N)
for i in range(N):
    if hmw[i] <= 0: continue
    for j in range(N):
        d = math.hypot(hx[i] - hx[j], hy[i] - hy[j])
        if d <= 16: ker[j] += hmw[i] * (1 if d < 1 else 0.5)
add_lens("hydro", "Economy", "Hydropower", [k if k > 0 else 0 for k in ker], "MW within ~15 km", "num", "cyan",
         "log", desc="derived: operating hydro + solar MW in the hex plus half of the MW in hexes within 16 km.",
         note="Only plants with a map location (≈1,850 of 3,266 MW operating) are on the map.",
         source="wiki_power_stations_nepal", domain=[1, 500])
lod = np.array(harr("economy", "lodging", 0), float)
add_lens("tourism", "Economy", "Tourism (lodging)", [lod[i] if lod[i] > 0 else None for i in range(N)],
         "hotels & lodges (OSM)", "int", "amber", "log",
         desc="OSM tourism=hotel/guest_house/hostel/resort/alpine_hut in the hex. Tooltip adds protected-area visitors.",
         note="Mapped lodging only; homestays undercounted.", source="osm_overpass_economy")
add_lens("roads", "Daily life", "Road density", harr("infrastructure", "road_density"), "km road / km²", "num",
         "ice", "log", higher="good", desc=LAY["infrastructure"]["fields"]["road_density"]["description"],
         note="OSM roads; tracks included, trails excluded.", source="osm_geofabrik_nepal")
add_lens("access_city", "Daily life", "Hours to a city", harr("infrastructure", "tt_city_h"), "hours", "num", "plum",
         "log", higher="bad", desc=LAY["infrastructure"]["fields"]["tt_city_h"]["description"],
         note="derived: hex-graph travel model with assumed speeds, not surveyed travel.",
         source="osm_geofabrik_nepal", domain=[0.1, 30])
add_lens("access_hospital", "Daily life", "Hours to a hospital", harr("infrastructure", "tt_hospital_h"), "hours",
         "num", "bad", "log", higher="bad", desc=LAY["infrastructure"]["fields"]["tt_hospital_h"]["description"],
         note="derived model; hospitals as mapped in OSM.", source="osm_geofabrik_nepal", domain=[0.1, 20])
add_lens("quake2015", "Hazards", "2015 earthquake shaking", harr("hazards", "mmi_gorkha2015"), "MMI", "num", "amber",
         higher="bad", desc=LAY["hazards"]["fields"]["mmi_gorkha2015"]["description"],
         note="One event (25 Apr 2015, M7.8). Tooltip adds district deaths (MoHA).", source="usgs_shakemap",
         domain=[4, 9])
add_lens("landslide", "Hazards", "Landslide susceptibility", harr("hazards", "landslide_susc"), "class 1-5", "num",
         "bad", higher="bad", desc=LAY["hazards"]["fields"]["landslide_susc"]["description"],
         note="Model-based susceptibility, not recorded slides.", source="nasa_lhasa_susc", domain=[1, 5])
add_lens("flood", "Hazards", "Flood-prone land", harr("hazards", "flood_rp100_frac"), "share of hex", "pct01", "ice",
         higher="bad", desc=LAY["hazards"]["fields"]["flood_rp100_frac"]["description"],
         note="Modelled 1-in-100-year river flood; small rivers missing.", source="jrc_glofas_flood_hazard",
         domain=[0, 0.6])
add_lens("disasters", "Hazards", "Disaster incidents", [v if v else None for v in harr("hazards", "disaster_incidents")],
         "incidents 2011-2025", "int", "amber", "log", higher="bad",
         desc=LAY["hazards"]["fields"]["disaster_incidents"]["description"],
         note="A record is a reported incident (incl. structure fires), not a measure of damage.",
         source="bipad_incidents")
add_lens("hazard_score", "Hazards", "Natural hazard score", harr("hazards", "hazard_score"), "0-100", "num", "bad",
         higher="bad", desc=LAY["hazards"]["fields"]["hazard_score"]["description"], source="derived_hazards")
for y in YIELDS[:6]:
    add_lens("yield_" + y["id"], "Yields", f"{y['icon']} {y['name']} yield", [clean(v) if v > 0 else None for v in hy_real[y["id"]]],
             y["unit"], "int" if y["id"] != "gold" else "num", {"food": "farm", "prod": "amber", "gold": "gold",
             "sci": "ice", "cult": "plum", "faith": "indigo_gold"}[y["id"]], "log", higher="good",
             desc=y["definition"] + " Per hex: " + y["hex"], source=y["source"])
# fixed, readable domains for the long-tailed log lenses (p2 of near-zero spreads is unreadable)
DOMAIN_FIX = {"density": [1, 5000], "gdp_density": [0.1, 300], "yield_food": [100, 25000], "yield_prod": [5, 5000],
              "yield_gold": [10, 10000], "yield_sci": [2, 1000], "yield_cult": [1, 800], "faith_sites": [0.5, 100],
              "roads": [0.05, 5]}
for l in LENSES:
    if l["id"] in DOMAIN_FIX: l["domain"] = DOMAIN_FIX[l["id"]]
print(f"  {len(LENSES)} lenses")

# ============================================================================ cities (753 local levels)
print("cities ...")
TYPE_CLASS = {1: "metro", 2: "submetro", 3: "muni", 4: "rural"}
hex_muni_hexes = defaultdict(list)
for i, h in enumerate(HEXES):
    hex_muni_hexes[h["muni_code"]].append(i)

nat_cereal = float(ed["cereal_prod_t"].sum())
dist_empA = em.groupby("district_code")["emp_A"].sum()


def g(df, k, col, default=None):
    try:
        v = df.at[k, col]
    except KeyError:
        return default
    v = num(v) if not isinstance(v, str) else v
    return default if v is None else v


cities = []
for m in MUNIS:
    mc = m["muni_code"]
    tc = m["type_code"]
    lon = g(pm, mc, "pop_lon", m["lon"]); lat = g(pm, mc, "pop_lat", m["lat"])
    x, y = proj(lon, lat)
    hid = L.point_to_hex(lon, lat)
    if hid is None:
        hs = hex_muni_hexes.get(mc)
        hid = HID[hs[0]] if hs else L.point_to_hex(m["lon"], m["lat"])
    if hid not in HIDX:   # e.g. Samsi (Mahottari): too small to own a hex centre -> nearest hex centre
        hid = HID[min(range(N), key=lambda i: (HEXES[i]["lon"] - lon) ** 2 + (HEXES[i]["lat"] - lat) ** 2)]
    pop = g(pm, mc, "pop", 0)
    workers = g(em, mc, "employed_2021", 0) or 0
    dc = m["district_code"]
    # yields
    empA = g(em, mc, "emp_A", 0) or 0
    d_cer = g(ed, dc, "cereal_prod_t", None)
    dA = float(dist_empA.get(dc, 0))
    food = d_cer * empA / dA if (d_cer is not None and dA > 0) else None
    prod = sum(g(em, mc, f"emp_{s}", 0) or 0 for s in "BCDEF")
    sci = sum(g(em, mc, f"emp_{s}", 0) or 0 for s in "JMP")
    arts = (g(pm, mc, "workers", 0) or 0) * (g(pm, mc, "ind_arts_recreation_pct", 0) or 0) / 100
    cult = (g(em, mc, "emp_I", 0) or 0) + arts
    gold = g(em, mc, "gva_est_excl_real_estate_npr_m", None)
    faith = g(nm, mc, "worship_total", 0) or 0
    power = g(im, mc, "hydro_mw", 0) or 0
    cap = "federal" if mc == FEDERAL else ("provincial" if mc in CAP_MUNI.values() else None)
    cities.append({"id": mc, "name": m["name"], "type": m["type"], "class": TYPE_CLASS[tc], "urban": tc <= 3,
                   "d": DIDX[dc], "p": PIDX[m["province_code"]], "x": x, "y": y, "hex": HIDX.get(hid, -1),
                   "pop": pop, "hh": g(pm, mc, "households"), "area": m["area_km2"], "workers": workers,
                   "yields": {"food": food, "prod": prod, "gold": gold, "sci": sci, "cult": cult, "faith": faith,
                              "power": power}, "capital": cap})
cities.sort(key=lambda c: -(c["pop"] or 0))
for k, c in enumerate(cities):
    c["rank"] = k + 1
urb = [c for c in cities if c["urban"]]
for k, c in enumerate(urb):
    c["urank"] = k + 1
for y in YIELDS:
    order = sorted(cities, key=lambda c: -(c["yields"][y["id"]] or 0))
    for k, c in enumerate(order):
        c.setdefault("yrank", {})[y["id"]] = k + 1 if c["yields"][y["id"]] else None
CBYID = {c["id"]: c for c in cities}

# ---------------------------------------------------------------- city districts (LQ rule)
CD_RULE = ("A city district appears when the local level's Census 2021 workers in the district's industries have a "
           "location quotient LQ = (local share of workers) / (Nepal share) >= 1.25 AND at least 200 workers "
           "('broad'), or when one speciality section alone has LQ >= 3 with at least 100 workers ('specialty'). "
           "Districts marked 'needs' also require the listed real-world evidence in the local level. Districts are "
           "ranked by strength = workers - workers/LQ (workers above the national norm); at most 5 per local level.")
CD_TYPES = [
    {"id": "campus", "name": "Campus", "sections": ["J", "M", "P"], "nick": "College town", "icon": "📚",
     "subs": {"J": ("Software & IT", "Tech town"), "M": ("Professional & research", "Knowledge city"),
              "P": ("Schools & colleges", "College town")}},
    {"id": "commercial_hub", "name": "Commercial hub", "sections": ["K", "G"], "nick": "Market town", "icon": "💹",
     "subs": {"K": ("Banks & finance", "Finance city"), "G": ("Wholesale & retail markets", "Market town")}},
    {"id": "industrial_zone", "name": "Industrial zone", "sections": ["B", "C"], "nick": "Factory town", "icon": "🏭",
     "subs": {"B": ("Mines & quarries", "Mining town"), "C": ("Manufacturing", "Factory town")}},
    {"id": "tourism", "name": "Entertainment & tourism", "sections": ["I"], "nick": "Resort town", "icon": "🏨",
     "subs": {"I": ("Hotels, lodges & restaurants", "Resort town")}},
    {"id": "aerodrome", "name": "Aerodrome", "sections": ["H"], "nick": "Air hub", "icon": "✈️",
     "needs": "an operational CAAN airport in the local level", "subs": {"H": ("Transport & storage", "Air hub")}},
    {"id": "dry_port", "name": "Dry port", "sections": ["H"], "nick": "Trade town", "icon": "📦",
     "needs": "a dry port / customs office / OSM border control in the local level",
     "subs": {"H": ("Transport & storage", "Gateway town")}},
    {"id": "dam", "name": "Dam & aqueduct", "sections": ["D", "E"], "nick": "Power town", "icon": "💧",
     "alt": "or operating hydropower >= 25 MW in the local level (evidence alone qualifies)",
     "subs": {"D": ("Electricity", "Power town"), "E": ("Water & waste", "Utility town")}},
    {"id": "government_plaza", "name": "Government plaza", "sections": ["O"], "nick": "Government town", "icon": "🏛️",
     "alt": "federal capital -> 'Capital city'; provincial capital -> 'Province capital' (designation alone qualifies)",
     "subs": {"O": ("Public administration & defence", "Government town")}},
    {"id": "holy_site", "name": "Holy site", "sections": [], "nick": "Temple town", "icon": "🛕",
     "alt": "evidence only (Census sections do not separate religious organisations): a curated pilgrimage site or "
            "World Heritage religious monument in the local level, OR >= 5 mapped places of worship (OSM) and a rate "
            "per 10,000 people >= 2x Nepal's", "subs": {}},
    {"id": "encampment", "name": "Encampment", "sections": [], "nick": "Garrison town", "icon": "🛡️",
     "alt": "evidence only: Census 2021 armed-forces occupation (ISCO 0, by residence) with LQ >= 2.5 and >= 200 "
            "people. No bases, unit names or headcounts beyond that public table", "subs": {}},
]
nat_worship = float(nm["worship_total"].sum())
nat_worship_rate = nat_worship / NAT_POP * 1e4
nat_armed_share = NAT_OCC["occ_armed"] / sum(NAT_OCC.values())


def city_districts(c):
    mc = c["id"]
    emp_tot = g(em, mc, "employed_2021", 0) or 0
    out = []
    pts = muni_pts.get(mc, {})
    for t in CD_TYPES:
        e = {s: g(em, mc, f"emp_{s}", 0) or 0 for s in t["sections"]}
        emp = sum(e.values())
        lq = None
        if t["sections"] and emp_tot > 0:
            nat = sum(NAT_EMP[s] for s in t["sections"]) / NAT_EMPLOYED
            lq = (emp / emp_tot) / nat if nat > 0 else None
        kind = None; sub = None; evidence = []
        if lq and lq >= 1.25 and emp >= 200:
            kind = "broad"
        best_sub = None
        for s in t["sections"]:
            ns = NAT_EMP[s] / NAT_EMPLOYED
            sl = (e[s] / emp_tot) / ns if emp_tot and ns else 0
            if best_sub is None or sl > best_sub[1]:
                best_sub = (s, sl)
            if sl >= 3 and e[s] >= 100 and not kind:
                kind = "specialty"
        if best_sub:
            sub = {"section": best_sub[0], "name": t["subs"][best_sub[0]][0], "lq": round(best_sub[1], 2),
                   "nick": t["subs"][best_sub[0]][1]}
        tid = t["id"]
        if tid == "campus":
            for p in pts.get("university", []):
                en = p['props'].get('enrollment')
                evidence.append(f"{p['name']} HQ ({int(en):,} students)" if en else f"{p['name']} HQ (enrolment n/a)")
        if tid == "aerodrome":
            ap = pts.get("airport", [])
            if not ap: kind = None
            for p in ap:
                pax = p["props"].get("passengers")
                evidence.append(p["name"] + (f" ({int(pax):,} passengers 2024)" if pax else ""))
            if ap:
                sub = {"section": "H", "name": "International airport" if any(
                    (p["props"].get("category") or "").startswith("International") for p in ap) else "Domestic airport",
                       "lq": sub["lq"] if sub else None, "nick": "Air hub"}
        if tid == "dry_port":
            dp = pts.get("dryport", []) + pts.get("border", [])
            if not dp: kind = None
            names = sorted(set(str(p["name"]) for p in dp))
            if names: evidence.append(", ".join(names[:3]) + (f" +{len(names)-3}" if len(names) > 3 else ""))
        if tid == "dam":
            mw = sum(p["props"].get("capacity_mw") or 0 for p in pts.get("hydro", []))
            if mw >= 25:
                kind = kind or "evidence"
                big = sorted(pts["hydro"], key=lambda p: -(p["props"].get("capacity_mw") or 0))[:2]
                evidence.append(f"{mw:,.0f} MW hydro: " + ", ".join(f"{p['name']} {p['props']['capacity_mw']:g} MW" for p in big))
        if tid == "government_plaza" and c["capital"]:
            kind = kind or "evidence"
            evidence.append("Federal capital of Nepal" if c["capital"] == "federal" else
                            f"Capital of {PROV[c['p']]['name']} Province")
            sub = {"section": "O", "name": "Federal ministries" if c["capital"] == "federal" else "Provincial government",
                   "lq": sub["lq"] if sub else None, "nick": "Capital city" if c["capital"] == "federal" else "Province capital"}
        if tid == "holy_site":
            sites = [p["name"] for p in pts.get("pilgrimage_site", [])] + \
                    [p["name"] for p in pts.get("world_heritage", []) if p["props"].get("category") == "cultural"]
            w = g(nm, mc, "worship_total", 0) or 0
            rate = w / c["pop"] * 1e4 if c["pop"] else 0
            ratio = rate / nat_worship_rate if nat_worship_rate else 0
            lq = round(ratio, 2)
            emp = int(w)
            if sites or (w >= 5 and ratio >= 2):
                kind = "evidence"
                evidence.append((", ".join(sorted(set(sites))) + "; " if sites else "") +
                                f"{int(w)} mapped places of worship ({rate:.1f} per 10k, {ratio:.1f}x Nepal)")
                rel = {k: g(pm, mc, f"rel_{k}_pct", 0) or 0 for k in ["hindu", "buddhist", "muslim", "kirat", "christian"]}
                top = max(rel, key=rel.get)
                sub = {"section": None, "name": {"hindu": "Hindu temples", "buddhist": "Buddhist gompas & stupas",
                       "muslim": "Mosques", "kirat": "Kirat sites", "christian": "Churches"}[top], "lq": None,
                       "nick": "Pilgrim town" if sites else "Temple town"}
        if tid == "encampment":
            occ_tot = sum(g(em, mc, k, 0) or 0 for k, _, _ in OCC)
            a = g(em, mc, "occ_armed", 0) or 0
            lq = round((a / occ_tot) / nat_armed_share, 2) if occ_tot else None
            emp = int(a)
            if lq and lq >= 2.5 and a >= 200:
                kind = "evidence"
                evidence.append(f"{int(a):,} residents work in the armed forces (Census 2021), {lq:.1f}x Nepal's share")
                sub = {"section": None, "name": "Army / APF", "lq": None, "nick": "Garrison town"}
        if not kind:
            continue
        strength = emp - emp / lq if (lq and lq > 0 and t["sections"]) else (emp * 0.5 if kind == "evidence" else 0)
        if tid == "government_plaza" and c["capital"]:
            strength += 1e6 if c["capital"] == "federal" else 0
        if tid == "holy_site" and evidence and pts.get("pilgrimage_site"):
            strength += 500
        out.append({"id": tid, "name": t["name"], "icon": t["icon"], "kind": kind, "lq": round(lq, 2) if lq else None,
                    "workers": int(emp), "strength": round(strength), "sub": sub, "evidence": evidence,
                    "share": round(emp / emp_tot * 100, 1) if (emp_tot and t["sections"]) else None, "nick": t["nick"]})
    out.sort(key=lambda d: -d["strength"])
    gov = [d for d in out if d["id"] == "government_plaza"]
    out = out[:5]
    if c["capital"] and gov and gov[0] not in out:  # a capital always shows its Government plaza
        out = out[:4] + gov
    # badge
    badge = None
    for d in out:
        if d["lq"] and d["lq"] >= 5 and (d["share"] or 0) >= 3:
            badge = d["sub"]["nick"] if d["sub"] and (d["sub"].get("lq") or 0) >= 3 else d["nick"]
            break
    if not badge and out:
        d = out[0]
        badge = d["sub"]["nick"] if d["sub"] and (d["sub"].get("lq") or 0) >= 3 else d["nick"]
        if d["id"] == "government_plaza" and c["capital"] == "federal":
            badge = d["sub"]["nick"]
        elif d["id"] == "government_plaza" and not d["sub"]:
            badge = d["nick"]
    if not badge:
        agri = g(em, mc, "agri_employment_share_pct", None)
        badge = "Farming town" if (agri or 0) > 60 else "Diversified"
    return out, badge


for c in cities:
    c["districts"], c["badge"] = city_districts(c)
print("  badges:", Counter(c["badge"] for c in cities).most_common(14))

# ---------------------------------------------------------------- citizens


def largest_remainder(shares, n):
    tot = sum(shares)
    if tot <= 0:
        return [0] * len(shares)
    raw = [s / tot * n for s in shares]
    fl = [int(math.floor(v)) for v in raw]
    rem = n - sum(fl)
    order = sorted(range(len(raw)), key=lambda i: -(raw[i] - fl[i]))
    for i in order[:rem]:
        fl[i] += 1
    return fl


def row(id, label, unit, n, cats, total):
    """cats: list of (key,label,kind,count_or_share,nat_share)"""
    shares = [max(0.0, c[3] or 0) for c in cats]
    tot = sum(shares)
    figs = largest_remainder(shares, n)
    out = []
    for (k, lab, kind, v, nat), f in zip(cats, figs):
        s = (v or 0) / tot if tot else 0
        spec = None
        if nat is not None and (s >= 0.01 or nat >= 0.01):
            if nat > 0 and s / nat >= 1.5: spec = "+"
            elif nat > 0 and s / nat <= 0.67: spec = "-"
        out.append({"k": k, "label": lab, "fig": kind, "share": round(s, 4), "nat": round(nat, 4) if nat is not None else None,
                    "n": f, "spec": spec})
    each = total / n if total else None
    return {"id": id, "label": label, "unit": unit, "figures": n, "each": round(each) if each else None, "cats": out}


nat = {}
nat["occ"] = {k: v / sum(NAT_OCC.values()) for k, v in NAT_OCC.items()}
P_N = T["people_districts"]
pw = P_N["pop"]
natp = lambda col: float((P_N[col] * pw).sum() / pw.sum())
nat_abs = float(P_N["absentees_abroad"].sum())
ABS = [("abs_to_india_pct", "India"), ("abs_to_gulf_pct", "Gulf / Middle East"), ("abs_to_asean_pct", "Malaysia & ASEAN"),
       ("abs_to_oth_asia_pct", "Japan, Korea & other Asia"), ("abs_to_europe_pct", "Europe"),
       ("abs_to_n_america_pct", "North America"), ("abs_to_oceania_pct", "Australia & NZ")]
nat_abs_dest = {k: float((P_N[k] * P_N["absentees_abroad"]).sum() / nat_abs / 100) for k, _ in ABS}
REL = [("rel_hindu_pct", "Hindu"), ("rel_buddhist_pct", "Buddhist"), ("rel_muslim_pct", "Muslim"),
       ("rel_kirat_pct", "Kirat"), ("rel_christian_pct", "Christian")]
nat_rel = {k: natp(k) / 100 for k, _ in REL}
nat_age = {"child": natp("pct_age_0_14") / 100, "elder": natp("pct_age_65plus") / 100}
nat_lit = natp("literacy_rate") / 100
nat_home = NAT_POP / (NAT_POP + nat_abs)


def citizens(c):
    mc = c["id"]
    rows = []
    occ_tot = sum(g(em, mc, k, 0) or 0 for k, _, _ in OCC)
    if occ_tot > 0:
        rows.append(row("work", "Workforce", "workers", 20,
                        [(k, lab, fig, g(em, mc, k, 0) or 0, nat["occ"][k]) for k, lab, fig in OCC], occ_tot))
    p014 = g(pm, mc, "pct_age_0_14"); p65 = g(pm, mc, "pct_age_65plus")
    if p014 is not None and p65 is not None:
        rows.append(row("age", "Age", "people", 10, [
            ("child", "Children 0-14", "child", p014, nat_age["child"]),
            ("adult", "Working age 15-64", "adult", 100 - p014 - p65, 1 - nat_age["child"] - nat_age["elder"]),
            ("elder", "Elders 65+", "elder", p65, nat_age["elder"])], c["pop"]))
    lit = g(pm, mc, "literacy_rate")
    if lit is not None:
        rows.append(row("lit", "Literacy (5+)", "people 5+", 10, [
            ("literate", "Can read & write", "reader", lit, nat_lit),
            ("illiterate", "Cannot read & write", "unlettered", 100 - lit, 1 - nat_lit)], c["pop"]))
    absn = g(pm, mc, "absentees_abroad")
    if absn is not None and c["pop"]:
        tot = c["pop"] + absn
        cats = [("home", "At home", "home", c["pop"] / tot, nat_home)]
        for k, lab in ABS:
            sh = (g(pm, mc, k, 0) or 0) / 100 * absn / tot
            cats.append((k, lab, "away", sh, nat_abs_dest[k] * (1 - nat_home)))
        rows.append(row("away", "Home & abroad", "people", 10, cats, tot))
    if g(pm, mc, "rel_hindu_pct") is not None:
        cats = [(k, lab, "faith_" + lab.lower(), g(pm, mc, k, 0) or 0, nat_rel[k]) for k, lab in REL]
        other = max(0, 100 - sum(x[3] for x in cats))
        cats.append(("rel_other", "Other / Prakriti / Bon", "faith_other", other, max(0, 1 - sum(nat_rel.values()))))
        rows.append(row("faith", "Faith", "people", 10, cats, c["pop"]))
    ml = g(pm, mc, "main_language"); mlp = g(pm, mc, "main_language_pct"); nep = g(pm, mc, "nepali_mother_tongue_pct")
    if ml and mlp is not None:
        cats = [("lang_main", ml, "tongue", mlp, None)]
        if ml != "Nepali" and nep is not None:
            cats.append(("lang_nepali", "Nepali", "tongue2", nep, None))
        cats.append(("lang_other", "Other tongues", "tongue3", max(0, 100 - sum(x[3] for x in cats)), None))
        rows.append(row("tongue", "Mother tongue", "people", 10, cats, c["pop"]))
    # standout: strongest over-represented workforce category
    standout = None
    if rows and rows[0]["id"] == "work":
        best = None
        for cat in rows[0]["cats"]:
            if cat["spec"] == "+" and cat["nat"]:
                ratio = cat["share"] / cat["nat"]
                if not best or ratio > best[1]:
                    best = (cat, ratio)
        if best:
            cat, ratio = best
            standout = {"label": cat["label"], "fig": cat["fig"], "share": cat["share"], "nat": cat["nat"],
                        "ratio": round(ratio, 2),
                        "text": f"{cat['label']} are {cat['share']*100:.0f}% of workers here, {cat['nat']*100:.0f}% "
                                f"nationally: {ratio:.1f}x the national share."}
    return rows, standout


# ---------------------------------------------------------------- city view detail
print("city view ...")
BUILD = [("n_hospital", "Hospital", "🏥"), ("n_health_post", "Health post / clinic", "⚕️"), ("n_school", "School", "🏫"),
         ("n_college", "College", "🎓"), ("n_university", "University campus", "🏛️"), ("n_bank", "Bank", "🏦"),
         ("n_atm", "ATM", "💳"), ("n_fuel", "Fuel station", "⛽"), ("n_comm_tower", "Telecom tower", "📡")]
PEOPLE_STATS = ["pop", "households", "avg_hh_size", "sex_ratio", "median_age", "pct_age_0_14", "pct_age_65plus",
                "literacy_rate", "absentees_abroad", "absentee_rate", "absentee_hh_share", "abs_top_destination",
                "electricity_pct", "lpg_cooking_pct", "firewood_cooking_pct", "internet_pct", "smartphone_pct",
                "rcc_roof_pct", "cement_wall_pct", "mud_wall_pct", "pop_density", "urban_ward_pct",
                "main_language", "main_language_pct", "second_language", "largest_caste", "largest_caste_pct",
                "second_caste", "second_caste_pct", "ethnic_diversity", "language_diversity", "main_religion",
                "rel_hindu_pct", "rel_buddhist_pct", "rel_muslim_pct", "rel_kirat_pct", "rel_christian_pct",
                "specialty_industry", "specialty_lq", "top_occupation"]
cityview = {}
urban_pops = [(c["id"], c["pop"]) for c in cities]
for c in cities:
    mc = c["id"]
    rows, standout = citizens(c)
    st = {k: clean(g(pm, mc, k)) for k in PEOPLE_STATS}
    vs = [st.get(f) for f in ["electricity_pct", "lpg_cooking_pct", "internet_pct"]] + \
         [g(pm, mc, "tv_pct"), g(pm, mc, "fridge_pct")]
    st["amenities"] = round(sum(vs) / 5, 1) if all(v is not None for v in vs) else None
    st["growth_district"] = clean(g(pdd, DIST[c["d"]]["district_code"], "growth_rate_2011_21"))
    jobs = {s: g(em, mc, f"emp_{s}", 0) or 0 for s in SECT}
    lq = {s: clean(g(em, mc, f"lq_{s}")) for s in SECT}
    build = [{"k": k, "name": n, "icon": ic, "n": int(g(im, mc, k, 0) or 0)} for k, n, ic in BUILD]
    build.append({"k": "lodging", "name": "Hotel / lodge (OSM)", "icon": "🏨", "n": int(g(em, mc, "osm_lodging", 0) or 0)})
    pts = muni_pts.get(mc, {})
    works = []
    for p in pts.get("hydro", []): works.append({"type": "Hydropower", "name": p["name"], "value": f"{p['props'].get('capacity_mw'):g} MW"})
    for p in pts.get("airport", []): works.append({"type": "Airport", "name": p["name"], "value": (f"{int(p['props']['passengers']):,} pax" if p["props"].get("passengers") else p["props"].get("category") or "")})
    for p in pts.get("university", []): works.append({"type": "University HQ", "name": p["name"], "value": (f"{int(p['props']['enrollment']):,} students" if p['props'].get('enrollment') else "students n/a")})
    for p in pts.get("dryport", []): works.append({"type": "Dry port / customs", "name": str(p["name"]), "value": ""})
    for p in pts.get("protected_area", []): works.append({"type": "Protected area", "name": p["name"], "value": (f"{int(p['props']['visitors_2024']):,} foreign visitors 2024" if p['props'].get('visitors_2024') is not None else "visitors n/a")})
    for t in ["world_heritage", "world_heritage_tentative", "pilgrimage_site"]:
        for p in pts.get(t, []): works.append({"type": {"world_heritage": "World Heritage", "world_heritage_tentative": "UNESCO tentative", "pilgrimage_site": "Pilgrimage"}[t], "name": p["name"], "value": ""})
    for p in sorted(pts.get("peak", []), key=lambda p: -(p["props"].get("height_m") or 0))[:5]:
        works.append({"type": "Peak", "name": p["name"], "value": f"{p['props'].get('height_m'):,} m"})
    for p in pts.get("glacial_lake_pdgl", []): works.append({"type": "Dangerous glacial lake", "name": p["name"], "value": "Rank " + str(p["props"].get("rank"))})
    hz = {k: clean(g(hm, mc, k)) for k in ["incidents", "deaths", "injured", "houses_destroyed", "loss_npr_m",
                                           "incidents_flood", "incidents_landslide", "incidents_lightning", "incidents_fire",
                                           "deaths_flood", "deaths_landslide", "deaths_lightning", "deaths_fire"]}
    hs = hex_muni_hexes.get(mc, []) or ([c["hex"]] if c["hex"] >= 0 else [])
    mmis = [hv("hazards", "mmi_gorkha2015", i) for i in hs if hv("hazards", "mmi_gorkha2015", i) is not None]
    hz["mmi_gorkha2015_max"] = max(mmis) if mmis else None
    ls = [hv("hazards", "landslide_susc", i) for i in hs if hv("hazards", "landslide_susc", i) is not None]
    hz["landslide_susc"] = round(sum(ls) / len(ls), 2) if ls else None
    dc = DIST[c["d"]]["district_code"]
    hz["district_eq2015_deaths"] = clean(g(hd, dc, "eq2015_deaths"))
    hz["district_disaster_index"] = clean(g(hd, dc, "disaster_index"))
    worship = {k: int(g(nm, mc, f"worship_{k}", 0) or 0) for k in ["hindu", "buddhist", "muslim", "christian", "kirat", "other"]}
    same = [o for o in cities if o["urban"] == c["urban"] and o["id"] != mc and o["pop"]]
    peers = sorted(same, key=lambda o: abs(math.log(o["pop"] / c["pop"])) if c["pop"] else 0)[:5]
    cityview[mc] = {"stats": st, "citizens": rows, "standout": standout, "jobs": jobs, "lq": lq, "buildings": build,
                    "works": works, "hazards": hz, "worship": worship, "footprint": hs[:60],
                    "peers": [o["id"] for o in peers],
                    "unemployment": clean(g(em, mc, "unemployment_rate_pct")),
                    "employee_share": clean(g(em, mc, "employee_share_pct"))}

# ============================================================================ wonders
print("wonders ...")
WRULES = [
    {"id": "eight_thousander", "name": "Eight-thousanders",
     "text": "Every principal peak of 8,000 m or more on Nepal's border or inside it (Himalayan Database main peaks; "
             "subsidiary summits such as Lhotse Shar or Yalung Kang excluded), ranked by height.",
     "source": "himalayan_database"},
    {"id": "unesco", "name": "World Heritage",
     "text": "The World Heritage properties in Nepal (UNESCO: Kathmandu Valley 121, Sagarmatha NP 120, Chitwan NP 284, "
             "Lumbini 666). Kathmandu Valley is drawn as its seven monument zones.", "source": "wikidata_whs"},
    {"id": "protected_area", "name": "Great parks",
     "text": "The 6 most-visited other protected areas by foreign visitors in 2024 (NTS 2024 Table 5.5), excluding "
             "those a rule above already holds.", "source": "nts_2024"},
    {"id": "great_dam", "name": "Great dams",
     "text": "The 5 largest operating hydropower plants by installed capacity (Wikipedia list compiled from "
             "NEA/DoED), with a map location.", "source": "wiki_power_stations_nepal"},
    {"id": "university", "name": "Great universities",
     "text": "The 3 universities with the most enrolled students (all constituent and affiliated campuses counted at "
             "the central campus; UGC figures via Wikipedia).", "source": "wiki_universities_nepal"},
    {"id": "airport", "name": "Gateways to the sky",
     "text": "Every international airport with 2024 passenger figures (CAAN via Wikipedia), ranked by passengers.",
     "source": "wiki_airports_nepal"},
    {"id": "pilgrimage", "name": "Pilgrimage sites",
     "text": "Curated (curated: true): the nature_culture team's list of major pilgrimage sites not already covered "
             "by a rule above, at most one per district (the one with recorded visitors, else the first "
             "alphabetically), listed alphabetically.", "source": "osm_worship", "curated": True},
]
wonders = []
used_hex_names = set()


def add_w(rule, p, rank, kind, motif, metrics, desc="", curated=False, name=None):
    x, y = proj(p["lon"], p["lat"])
    nm_ = name or str(p["name"])
    key = nm_.lower().split(",")[0].replace(" temple", "").replace(" stupa", "").strip()
    if key in used_hex_names:
        return
    used_hex_names.add(key)
    wonders.append({"id": f"{rule}_{len([w for w in wonders if w['rule']==rule])+1}", "name": nm_, "rule": rule,
                    "rank": rank, "kind": kind, "motif": motif, "x": x, "y": y, "hex": HIDX.get(p.get("hex"), -1),
                    "district_code": p.get("district_code"), "muni_code": POINT_MUNI.get(p["id"]) or muni_of_point(p),
                    "metrics": metrics, "desc": desc, "curated": curated})


MAIN8 = ["Everest", "Kangchenjunga", "Lhotse", "Makalu", "Cho Oyu", "Dhaulagiri I", "Manaslu", "Annapurna I"]
pk = sorted([p for p in NC if p["type"] == "peak" and p["name"] in MAIN8], key=lambda p: -p["props"]["height_m"])
for k, p in enumerate(pk):
    pr = p["props"]
    add_w("eight_thousander", p, k + 1, "natural", "everest" if p["name"] == "Everest" else "peak",
          {"height_m": pr["height_m"], "summiters": pr.get("summiters"), "expeditions": pr.get("expeditions"),
           "deaths": pr.get("deaths"), "first_ascent": pr.get("first_ascent_year")},
          name="Sagarmatha (Everest)" if p["name"] == "Everest" else None)
for k, p in enumerate([p for p in NC if p["type"] == "world_heritage"]):
    pr = p["props"]
    nmx = p["name"]
    motif = "park" if pr.get("category") == "natural" else ("stupa" if any(s in nmx for s in ["Swayambhu", "Boudha", "Lumbini"])
                                                         else "pagoda")
    add_w("unesco", p, k + 1, pr.get("category"), motif, {"inscribed": pr.get("inscribed"), "visitors_2024": pr.get("visitors_2024")},
          desc=pr.get("property") or "")
held = {"Sagarmatha National Park", "Chitwan National Park"}
pas = sorted([p for p in NC if p["type"] == "protected_area" and p["name"] not in held],
             key=lambda p: -(p["props"].get("visitors_2024") or 0))[:6]
for k, p in enumerate(pas):
    add_w("protected_area", p, k + 1, "natural", "park", {"visitors_2024": p["props"].get("visitors_2024"),
          "established": p["props"].get("established"), "area_km2": p["props"].get("core_km2_polygon")}, desc=p["props"].get("type"))
hy_op = sorted([p for p in hydro if p["props"].get("status") == "operating"], key=lambda p: -p["props"]["capacity_mw"])[:5]
for k, p in enumerate(hy_op):
    add_w("great_dam", p, k + 1, "work", "dam", {"capacity_mw": p["props"]["capacity_mw"], "commissioned": p["props"].get("commissioned")},
          desc=p["props"].get("owner") or "")
for k, p in enumerate(sorted(univs, key=lambda p: -(p["props"].get("enrollment") or 0))[:3]):
    add_w("university", p, k + 1, "work", "campus", {"enrollment": p["props"].get("enrollment"), "established": p["props"].get("established")})
for k, p in enumerate(sorted([p for p in airports if p["props"].get("passengers")], key=lambda p: -p["props"]["passengers"])):
    add_w("airport", p, k + 1, "work", "airport", {"passengers_2024": p["props"]["passengers"]}, desc=p["props"].get("runway") or "")
pil = sorted([p for p in NC if p["type"] == "pilgrimage_site"], key=lambda p: p["name"])
seen_d = set()
for p in sorted(pil, key=lambda p: (0 if p["props"].get("visitors_2024") else 1, p["name"])):
    if p["district_code"] in seen_d or any(w["rule"] == "unesco" and w["hex"] == HIDX.get(p["hex"]) and w["kind"] == "cultural"
                                           and (w["name"].split()[0] in p["name"] or p["name"].split()[0] in w["name"] or "Lumbini" in p["name"])
                                           for w in wonders):
        continue
    before = len(wonders)
    add_w("pilgrimage", p, 0, "faith", "temple" if "hindu" in str(p["props"].get("religion")) else "stupa",
          {"visitors_2024": p["props"].get("visitors_2024"), "religion": p["props"].get("religion")}, curated=True)
    if len(wonders) > before:
        seen_d.add(p["district_code"])
pw_ = sorted([w for w in wonders if w["rule"] == "pilgrimage"], key=lambda w: w["name"])
for k, w in enumerate(pw_): w["rank"] = k + 1
print(f"  {len(wonders)} wonders:", Counter(w["rule"] for w in wonders))

# ============================================================================ resources
print("resources ...")
RTYPES = []
RITEMS = []


def rtype(id, name, icon, klass, rule, source, color):
    RTYPES.append({"id": id, "name": name, "icon": icon, "class": klass, "rule": rule, "source": source, "color": color})


def best_hex_in_district(dc, key):
    hs = [i for i in range(N) if HEXES[i]["district_code"] == dc]
    if not hs: return -1
    return max(hs, key=key)


def place_district_crop(rid, col, n_top, min_v, crop_key=lambda i: hv("terrain", "lc_crop", i, 0) or 0, unit="t"):
    d = ed[col].dropna().sort_values(ascending=False)
    k = 0
    for dc, v in d.items():
        if v < min_v or k >= n_top: break
        i = best_hex_in_district(dc, crop_key)
        if i < 0: continue
        RITEMS.append({"type": rid, "hex": i, "x": round(float(hx[i]), 2), "y": round(float(hy[i]), 2), "value": v, "unit": unit,
                       "name": f"{DNAME[dc]}: {v:,.0f} {unit}", "district_code": dc})
        k += 1


# rice: hexes with paddy >= p95 of non-zero hex paddy
pad = np.array(harr("economy", "paddy_prod_t", 0), float)
th_rice = nice(float(np.percentile(pad[pad > 0], 92)))
rtype("rice", "Rice", "🌾", "bonus", f"Hexes whose estimated paddy production is >= {th_rice:,} t (top ~8% of rice-growing "
      "hexes; district paddy split by cropland, MoALD 2021/22).", "moald_sina_2078_79", "#e9dc7a")
for i in np.where(pad >= th_rice)[0]:
    RITEMS.append({"type": "rice", "hex": int(i), "x": round(float(hx[i]), 2), "y": round(float(hy[i]), 2), "value": pad[i], "unit": "t",
                   "name": f"Paddy ≈ {pad[i]:,.0f} t", "district_code": HEXES[i]["district_code"]})
hill = lambda i: (hv("terrain", "lc_crop", i, 0) or 0) * (1 if elev[i] > 600 else 0.3)
CROPS = [("maize", "Maize", "🌽", "maize_prod_t", 10, "#f0c419", hill), ("wheat", "Wheat", "🌾", "wheat_prod_t", 6, "#d8b36a", None),
         ("millet", "Millet", "🌿", "millet_prod_t", 6, "#b59a52", hill), ("potato", "Potato", "🥔", "potato_prod_t", 6, "#b07d4f", hill),
         ("sugarcane", "Sugarcane", "🎋", "sugarcane_prod_t", 5, "#8fcf6a", None), ("tea", "Tea", "🍵", "tea_prod_t", 5, "#3e8e4f", hill),
         ("cardamom", "Cardamom", "🫚", "cardamom_prod_t", 5, "#6aa84f", hill), ("coffee", "Coffee", "☕", "coffee_prod_t", 4, "#6f4e37", hill),
         ("milk", "Dairy (milk)", "🥛", "milk_prod_t", 8, "#f4f1e8", None)]
for rid, name, icon, col, n_top, color, key in CROPS:
    klass = "luxury" if rid in ("tea", "cardamom", "coffee") else "bonus"
    rtype(rid, name, icon, klass, f"The {n_top} districts with the largest {name.lower()} production (MoALD 2021/22, "
          f"{col}); icon on the district hex with the most {'hill ' if key is hill else ''}cropland.",
          "moald_sina_2078_79", color)
    place_district_crop(rid, col, n_top, 1, key or (lambda i: hv("terrain", "lc_crop", i, 0) or 0))
for rid, name, icon, col, n_top, color in [("goats", "Goats & sheep", "🐐", "goat", 6, "#c8b89a"), ("buffalo", "Buffalo", "🐃", "buffalo", 6, "#5a5a5a")]:
    rtype(rid, name, icon, "bonus", f"The {n_top} districts with the most {col} (MoALD 2021/22 livestock census table); "
          "icon on the district's grassiest hex.", "moald_sina_2078_79", color)
    place_district_crop(rid, col, n_top, 1, lambda i: (hv("terrain", "lc_grass", i, 0) or 0) + (hv("terrain", "lc_shrub", i, 0) or 0), unit="head")
rtype("timber", "Sal timber", "🌲", "bonus", "In each district, the lowland (mean elevation < 1,000 m) hex with the highest tree "
      "cover, if tree cover >= 80% (ESA WorldCover 2021): the Terai/Siwalik sal-forest belt.", "esa_worldcover_2021", "#2f6b2f")
for dc in DNAME:
    i = best_hex_in_district(dc, lambda i: (hv("terrain", "lc_tree", i, 0) or 0) if elev[i] < 1000 else -1)
    if i >= 0 and elev[i] < 1000 and (hv("terrain", "lc_tree", i, 0) or 0) >= 0.8:
        RITEMS.append({"type": "timber", "hex": i, "x": round(float(hx[i]), 2), "y": round(float(hy[i]), 2), "value": hv("terrain", "lc_tree", i),
                       "unit": "tree share", "name": f"Tree cover {hv('terrain','lc_tree',i)*100:.0f}%", "district_code": dc})
rtype("hydro", "Hydropower (white gold)", "⚡", "strategic", "Hexes with >= 25 MW of operating hydropower (Wikipedia list from "
      "NEA/DoED, plants with a map location).", "wiki_power_stations_nepal", "#4fd1ff")
for i in range(N):
    v = hv("infrastructure", "hydro_mw", i, 0) or 0
    if v >= 25:
        RITEMS.append({"type": "hydro", "hex": i, "x": round(float(hx[i]), 2), "y": round(float(hy[i]), 2), "value": v, "unit": "MW",
                       "name": f"{v:,.0f} MW hydropower", "district_code": HEXES[i]["district_code"]})
rtype("glacier", "Glacier ice (fresh water)", "🧊", "strategic", "Hexes with >= 25 km² of glacier (OSM natural=glacier): the "
      "water towers that feed the rivers.", "osm_glaciers", "#dff3ff")
for i in range(N):
    v = hv("nature_culture", "glacier_km2", i, 0) or 0
    if v >= 25:
        RITEMS.append({"type": "glacier", "hex": i, "x": round(float(hx[i]), 2), "y": round(float(hy[i]), 2), "value": v, "unit": "km²",
                       "name": f"{v:,.0f} km² glacier", "district_code": HEXES[i]["district_code"]})
for rid, name, icon, col, th, color, src in [("tiger", "Bengal tiger", "🐅", "tigers_2026", 3, "#f39c12", "tiger_census"),
                                             ("rhino", "One-horned rhino", "🦏", "rhinos_2021", 10, "#8a8a8a", "rhino_count_2021")]:
    rtype(rid, name, icon, "luxury", f"Hexes whose share of the park's {col.split('_')[0]} count (spread over park hexes) is >= {th} "
          f"({col.replace('_', ' ')}).", src, color)
    for i in range(N):
        v = hv("nature_culture", col, i, 0) or 0
        if v >= th:
            RITEMS.append({"type": rid, "hex": i, "x": round(float(hx[i]), 2), "y": round(float(hy[i]), 2), "value": v, "unit": col.split("_")[0],
                           "name": f"≈ {v:.0f} {col.split('_')[0]}", "district_code": HEXES[i]["district_code"]})
print("  resources:", Counter(it["type"] for it in RITEMS))

# ============================================================================ improvements (hex links) + markers
print("improvements ...")


def links(pred, same=None, weight=None, max_deg=2):
    """Candidate links between neighbouring hexes that satisfy pred (and share `same`), thinned into chains:
    links are accepted strongest-first (weight = sum of both hexes' weights) only if both ends have degree
    < max_deg and the link closes no cycle (union-find). The result reads as roads/routes, not a mesh."""
    cand = []
    for i in range(N):
        if not pred(i): continue
        for k in (0, 1, 5):  # half the directions -> each link once
            j = nbr(i, k)
            if j < 0 or not pred(j): continue
            if same and same(i) != same(j): continue
            cand.append((-(weight(i) + weight(j)) if weight else 0, i, j))
    cand.sort()
    parent = list(range(N)); deg = [0] * N

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    out = []
    for _, i, j in cand:
        if deg[i] >= max_deg or deg[j] >= max_deg: continue
        ri, rj = find(i), find(j)
        if ri == rj: continue
        parent[ri] = rj; deg[i] += 1; deg[j] += 1
        out.append([i, j])
    return out


def norm_ref(v):
    if not v: return None
    m_ = re.match(r"NH0*(\d+)", str(v))
    return f"NH{int(m_.group(1)):02d}" if m_ else None


refs = [norm_ref(hv("infrastructure", "highway_ref", i)) for i in range(N)]
kmw = lambda i: (hv("infrastructure", "km_trunk", i, 0) or 0) + (hv("infrastructure", "km_primary", i, 0) or 0)
roads = links(lambda i: refs[i] is not None, lambda i: refs[i], kmw, max_deg=3)
# secondary road network: Classical Road hexes linked to neighbours that also have roads, kept sparse by
# requiring both hexes to have >= 3 km of primary/secondary/tertiary road
sec = lambda i: ((hv("infrastructure", "km_secondary", i, 0) or 0) + (hv("infrastructure", "km_tertiary", i, 0) or 0)
                 + (hv("infrastructure", "km_primary", i, 0) or 0)) >= 4 and refs[i] is None
roads2 = links(sec, None, lambda i: (hv("infrastructure", "km_secondary", i, 0) or 0) + (hv("infrastructure", "km_tertiary", i, 0) or 0))
rail = links(lambda i: (hv("infrastructure", "km_rail", i, 0) or 0) > 0.5, None, lambda i: hv("infrastructure", "km_rail", i, 0) or 0)
trek_names = [hv("nature_culture", "trek_route", i) for i in range(N)]
treks = links(lambda i: trek_names[i] is not None, lambda i: trek_names[i], lambda i: hv("nature_culture", "trek_km", i, 0) or 0)
power = links(lambda i: (hv("infrastructure", "tx_max_kv", i, 0) or 0) >= 132 and (hv("infrastructure", "km_power_line", i, 0) or 0) >= 3, None, lambda i: hv("infrastructure", "km_power_line", i, 0) or 0, max_deg=3)
MARK = []


def mark(p, kind, label, extra=None):
    x, y = proj(p["lon"], p["lat"])
    d = {"k": kind, "name": str(p["name"]) if p.get("name") == p.get("name") else kind, "x": x, "y": y,
         "hex": HIDX.get(p.get("hex"), -1), "label": label}
    if extra: d.update(extra)
    MARK.append(d)


for p in airports:
    intl = str(p["props"].get("category") or "").startswith("International")
    mark(p, "airport", ("International airport" if intl else "Domestic airport") +
         (f" · {int(p['props']['passengers']):,} passengers (2024)" if p["props"].get("passengers") else ""), {"major": intl})
for p in hydro:
    st = p["props"].get("status")
    mark(p, "hydro" if st == "operating" else "hydro_uc", f"{p['props'].get('capacity_mw'):g} MW hydropower ({st.replace('_', ' ')})",
         {"mw": p["props"].get("capacity_mw")})
for p in dryports: mark(p, "dryport", "Dry port / customs office")
for p in borders:
    if HIDX.get(p.get("hex"), -1) < 0:
        continue   # outside the hex grid (e.g. on the Indian side, or disputed Lipulekh)
    nm_ = str(p.get("name") or "").strip()
    if not nm_ or nm_.lower() in ("border", "nan", "none"):
        p = dict(p, name=f"Border control ({DNAME.get(p.get('district_code'), 'unnamed')})")
    elif nm_.lower() in ("border crossing", "border control", "border checkpoint", "customs"):
        p = dict(p, name=f"{nm_} ({DNAME.get(p.get('district_code'), 'unnamed')})")
    mark(p, "border", "Border control (OSM)")
for p in [p for p in NC if p["type"] == "peak"]:
    mark(p, "peak", f"{p['props'].get('height_m'):,} m · {p['props'].get('summiters') or 0:,} summiters (HDB)", {"h": p["props"].get("height_m")})
for p in [p for p in NC if p["type"] == "glacial_lake_pdgl" and p["props"].get("country") == "Nepal"]:
    mark(p, "glof", f"Potentially dangerous glacial lake, rank {p['props'].get('rank')} ({p['props'].get('basin')} basin)")
for p in [p for p in PTS["hazards"] if p["type"] in ("earthquake", "major_earthquake") and p["hex"]]:
    mark(p, "quake", f"M{p['props'].get('mag')} · {str(p['props'].get('time'))[:10]}", {"mag": p["props"].get("mag")})
print("  links:", len(roads), len(roads2), len(rail), len(treks), len(power), "markers", len(MARK))

# ============================================================================ world.json
print("world ...")
rivers = []
for rv in RIV["rivers"]:
    lines = []
    for ln in rv["lines"]:
        pts = [proj(a, b) for a, b in ln]
        # decimate to ~1.5 km spacing
        keep = [pts[0]]
        for pt in pts[1:]:
            if math.hypot(pt[0] - keep[-1][0], pt[1] - keep[-1][1]) >= 1.5: keep.append(pt)
        if keep[-1] != pts[-1]: keep.append(pts[-1])
        if len(keep) >= 2:
            lines.append([round(v, 1) for pt in keep for v in pt])
    rivers.append({"name": rv["name"], "len": rv["length_km_in_nepal"], "lines": lines})
lakes = []
for lk in RIV["lakes"]:
    x, y = proj(lk["lon"], lk["lat"])
    lakes.append({"name": lk["name"], "name_ne": lk.get("name_ne"), "type": lk["type"], "area": lk["area_km2"], "x": x, "y": y})
pa_geo = jload(D("points", "nature_culture_protected_areas.geojson"))
parks = []
for f in pa_geo["features"]:
    gm = f["geometry"]
    polys = gm["coordinates"] if gm["type"] == "MultiPolygon" else [gm["coordinates"]]
    rings = []
    for poly in polys:
        ring = poly[0]
        pts = [proj(a, b) for a, b in ring]
        keep = [pts[0]]
        for pt in pts[1:]:
            if math.hypot(pt[0] - keep[-1][0], pt[1] - keep[-1][1]) >= 1.0: keep.append(pt)
        if len(keep) >= 4: rings.append([round(v, 1) for pt in keep for v in pt])
    parks.append({"name": f["properties"]["name"], "type": f["properties"].get("type"), "rings": rings})

prov_out = []
for i, p in enumerate(PROV):
    pc = p["province_code"]
    x, y = proj(p["lon"], p["lat"])
    capc = CBYID.get(CAP_MUNI[pc])
    # civ "ability": the GVA section with the highest share relative to Nepal (provincial LQ on output)
    shares = {s: num(ep.at[pc, f"gva_{s}_share_pct"]) or 0 for s in SECT}
    natsh = {s: float(ep[f"gva_{s}_npr_m"].sum()) / float(ep[[f"gva_{t}_npr_m" for t in SECT]].sum().sum()) * 100 for s in SECT}
    # only sections worth >= 3% of provincial output can be the ability (avoids tiny-sector noise)
    ab = max([s_ for s_ in SECT if shares[s_] >= 3], key=lambda s: shares[s] / natsh[s] if natsh[s] else 0)
    prov_out.append({"code": pc, "name": p["name"], "name_ne": p.get("name_ne"), "color": CIV_COLORS[pc], "x": x, "y": y,
                     "area": p["area_km2"], "capital": capc["name"] if capc else None, "capital_id": CAP_MUNI[pc],
                     "capital_note": CAPITAL_NOTE.get(pc),
                     "ability": {"section": ab, "name": SECT_NAME[ab], "share": round(shares[ab], 1),
                                 "ratio": round(shares[ab] / natsh[ab], 2),
                                 "text": f"{SECT_NAME[ab]} is {shares[ab]:.1f}% of provincial output, "
                                         f"{shares[ab]/natsh[ab]:.1f}x its share of Nepal's GDP (NSO 2024/25)."}})
dist_out = []
for d in DIST:
    x, y = proj(d["lon"], d["lat"])
    dist_out.append({"code": d["district_code"], "name": d["name"], "p": PIDX[d["province_code"]], "x": x, "y": y, "area": d["area_km2"]})

hex_muni_city = [cities.index(CBYID[h["muni_code"]]) if h["muni_code"] in CBYID else -1 for h in HEXES]
world = {
    "version": 1, "grid": {"R": R_KM, "orientation": "flat", "proj": L.GRID_CRS,
                           "axial": "x = 1.5 R q, y = sqrt(3) R (r + q/2), km, y north"},
    "n": N, "q": q.tolist(), "r": r.tolist(),
    "prov": hex_prov, "dist": hex_dist, "city": hex_muni_city,
    "elev": [int(v) for v in elev], "emax": [int(v) for v in emax], "shade": [int(v) for v in shade],
    "relief": relief.tolist(), "cover": cover.tolist(), "feature": feature, "river": river_mask,
    "area": [round(h["area_km2"], 1) for h in HEXES],
    "pa": [round(((hv("nature_culture", "pa_core_frac", i, 0) or 0)) * 100) for i in range(N)],
    "pa_name": [hv("nature_culture", "pa_name", i) for i in range(N)],
    "pop": [int(round(v)) for v in pop_arr],
    "rel": [hv("people", "main_religion", i) for i in range(N)],
    "tile": {k: v.tolist() for k, v in tile.items()},
    "yreal": {k: [clean(x) for x in v] for k, v in hy_real.items()},
    "physio": harr("terrain", "physio_zone"), "river_name": harr("terrain", "river_name"),
    "tables": {"cover": [{"id": a, "name": b, "color": c} for a, b, c in COVER],
               "relief": ["Flat", "Hills", "High hills", "Mountains (impassable)"], "feature": FEATURES},
    "provinces": prov_out, "districts": dist_out, "rivers": rivers, "lakes": lakes, "parks": parks,
}
write("world.json", world)
write("lenses.json", {"groups": ["People", "Prosperity", "Knowledge", "Daily life", "Faith", "Economy", "Yields", "Hazards", "Land"],
                      "lenses": LENSES})
write("cities.json", {"rule": CD_RULE, "types": [{k: v for k, v in t.items() if k != "subs"} for t in CD_TYPES], "cities": cities})
# compact the City View file: row/category labels + national shares go into a shared schema
CV_SCHEMA = {"rows": {}, "buildings": [{"k": k, "name": n, "icon": ic} for k, n, ic in BUILD] +
             [{"k": "lodging", "name": "Hotel / lodge (OSM)", "icon": "🏨"}], "sections": SECT, "sector_names": SECT_NAME}
for mc, v in cityview.items():
    rows = []
    for rw in v["citizens"]:
        sch = CV_SCHEMA["rows"].setdefault(rw["id"], {"label": rw["label"], "unit": rw["unit"], "figures": rw["figures"],
                                                       "cats": [{"k": c["k"], "label": c["label"], "fig": c["fig"], "nat": c["nat"]} for c in rw["cats"]]})
        cr = {"id": rw["id"], "each": rw["each"], "s": [c["share"] for c in rw["cats"]], "n": [c["n"] for c in rw["cats"]],
              "sp": "".join(c["spec"] or "." for c in rw["cats"])}
        if rw["id"] == "tongue":
            cr["labels"] = [c["label"] for c in rw["cats"]]
            cr["figs"] = [c["fig"] for c in rw["cats"]]   # 2 or 3 categories, so the schema's cats do not apply
        rows.append(cr)
    v["citizens"] = rows
    v["buildings"] = [b["n"] for b in v["buildings"]]
    v["jobs"] = [v["jobs"][s_] for s_ in SECT]
    v["lq"] = [v["lq"][s_] for s_ in SECT]
    v["stats"] = {k: x for k, x in v["stats"].items() if x is not None}
    v["hazards"] = {k: x for k, x in v["hazards"].items() if x is not None}
write("cityview.json", {"schema": CV_SCHEMA, "cities": cityview})
write("wonders.json", {"rules": WRULES, "wonders": wonders})
write("resources.json", {"types": RTYPES, "items": RITEMS})
write("improvements.json", {"roads": roads, "roads2": roads2, "rail": rail, "treks": treks, "power": power,
                            "trek_names": sorted(set(t for t in trek_names if t)), "markers": MARK,
                            "rules": {"roads": "Links between neighbouring hexes that carry the same national highway (OSM ref NHxx, "
                                                "highway with the most km in the hex).",
                                      "roads2": "Links between neighbouring hexes that each have >= 4 km of primary/secondary/tertiary road "
                                                "and no national highway ref.",
                                      "rail": "Links between neighbouring hexes with > 0.5 km of operating railway (OSM).",
                                      "treks": "Links between neighbouring hexes whose longest OSM hiking route is the same.",
                                      "power": "Links between neighbouring hexes with >= 3 km of OSM power line of >= 132 kV."}})

# ============================================================================ nation + advisors
print("nation + advisors ...")
nat_y = {y["id"]: sum((c["yields"][y["id"]] or 0) for c in cities) for y in YIELDS}
nat_y["gold"] = float(ep["gdp_2024_25_npr_m"].sum())
nat_y["food"] = nat_cereal
nat_y["power"] = float(idd["hydro_mw"].sum() + idd["solar_mw"].fillna(0).sum())
prov_stats = []
for i, p in enumerate(PROV):
    pc = p["province_code"]
    cs = [c for c in cities if c["p"] == i]
    ds = [d for d in DIST if d["province_code"] == pc]
    dcs = [d["district_code"] for d in ds]
    prov_stats.append({
        "code": pc, "pop": float(pdd.loc[dcs, "pop"].sum()), "pop_local_levels": sum(c["pop"] or 0 for c in cs), "cities": len([c for c in cs if c["urban"]]),
        "locals": len(cs), "districts": len(ds),
        "yields": {"food": float(ed.loc[dcs, "cereal_prod_t"].sum()), "prod": sum(c["yields"]["prod"] for c in cs),
                   "gold": num(ep.at[pc, "gdp_2024_25_npr_m"]), "sci": sum(c["yields"]["sci"] for c in cs),
                   "cult": sum(c["yields"]["cult"] for c in cs), "faith": sum(c["yields"]["faith"] for c in cs),
                   "power": float(idd.loc[dcs, "hydro_mw"].sum() + idd.loc[dcs, "solar_mw"].fillna(0).sum())},
        "gdp_pc": num(ep.at[pc, "gdp_per_capita_npr"]), "mpi_headcount": num(ep.at[pc, "mpi_headcount_pct"]),
        "nlss_pc_income": num(ep.at[pc, "nlss_pc_income_mean_npr"]), "gdp_growth": num(ep.at[pc, "gdp_growth_nominal_pct"]),
        "absentees": float(pdd.loc[dcs, "absentees_abroad"].sum()), "wonders": len([w for w in wonders if (w["district_code"] or "")[:4] == pc]),
    })
nation = {
    "name": "Nepal", "turn": 2021, "turn_label": "Census 2021 · GDP 2024/25",
    "population": float(pdd["pop"].sum()), "population_local_levels": NAT_POP, "households": float(pm["households"].sum()), "absentees_abroad": nat_abs,
    "workers": NAT_EMPLOYED, "area_km2": sum(d["area_km2"] for d in DIST),
    "literacy": natp("literacy_rate"), "yields_total": nat_y, "yields": YIELDS, "tile_rules": TILE_RULES,
    "tile_rule_text": "Tile yield points (drawn on hexes at close zoom): for each yield, +1 for every threshold the hex's "
                      "real value passes; thresholds are the p50 / p80 / p95 of non-zero hex values rounded to 2 "
                      "significant digits (faith 3/10/30 sites; power 1/25/100 MW). Food and Production add the "
                      "foundation's illustrative terrain base yields (civ_food, civ_prod); Production adds power points; "
                      "Culture +2 on World Heritage hexes; Faith +2 on pilgrimage hexes. Capped at 6.",
    "sectors": SECT_NAME, "nat_emp": NAT_EMP, "occupations": [{"k": k, "label": l, "fig": f, "n": NAT_OCC[k]} for k, l, f in OCC],
    "provinces": prov_stats, "city_district_rule": CD_RULE, "wonder_rules": WRULES,
    "absentee_destinations": [{"k": k, "label": lab, "share": nat_abs_dest[k]} for k, lab in ABS],
    "religion": [{"k": k, "label": lab, "share": nat_rel[k]} for k, lab in REL],
}
write("nation.json", nation)

# advisors: pre-aggregated lists
def top(df, col, n=15, asc=False, name="district_name", extra=None):
    d = df[[col]].copy()
    d = d.dropna().sort_values(col, ascending=asc).head(n)
    return [{"code": k, "name": DNAME.get(k, k), "v": clean(v)} for k, v in d[col].items()]


ad = {}
ad["gdp_sectors"] = [{"s": s, "name": SECT_NAME[s], "v": float(ep[f"gva_{s}_npr_m"].sum())} for s in SECT]
ad["gdp_top_districts"] = top(ed, "gdp_est_npr_m", 15)
ad["gdppc_top_districts"] = top(ed, "gdp_est_per_capita_npr", 10)
ad["gdppc_bottom_districts"] = top(ed, "gdp_est_per_capita_npr", 10, asc=True)
ad["absentee_top_districts"] = top(pdd, "absentee_rate", 15)
ad["absentee_hh_top"] = top(pdd, "absentee_hh_share", 10)
ad["literacy_top"] = top(pdd, "literacy_rate", 10); ad["literacy_bottom"] = top(pdd, "literacy_rate", 10, asc=True)
ad["internet_top"] = top(pdd, "internet_pct", 10)
ad["universities"] = [{"name": p["name"], "v": p["props"].get("enrollment"), "hex": HIDX.get(p["hex"], -1)} for p in
                      sorted(univs, key=lambda p: -(p["props"].get("enrollment") or 0))]
ad["pa_visitors"] = [{"name": p["name"], "v": p["props"].get("visitors_2024"), "v2019": p["props"].get("visitors_2019"),
                      "hex": HIDX.get(p["hex"], -1)} for p in sorted([p for p in NC if p["type"] == "protected_area"],
                                                                     key=lambda p: -(p["props"].get("visitors_2024") or 0))]
ad["pa_series"] = [{"name": p["name"], "series": {k[-4:]: v for k, v in p["props"].items() if k.startswith("foreign_visitors_")}}
                   for p in PTS_ECON_PA]
ad["lodging_top"] = top(ed, "osm_lodging", 10)
ad["worship_by_religion"] = {k: int(nd[f"worship_{k}"].sum()) for k in ["hindu", "buddhist", "muslim", "christian", "kirat", "other"]}
ad["worship_top"] = top(nd, "worship_total", 10)
ad["pilgrimage"] = [{"name": p["name"], "religion": p["props"].get("religion"), "v": p["props"].get("visitors_2024"),
                     "hex": HIDX.get(p["hex"], -1)} for p in pil]
ad["border_crossings_by_district"] = top(idd, "n_border_crossings", 12)
ad["armed_top"] = [{"code": k, "name": DNAME.get(k), "v": clean(v)} for k, v in
                   (ed["occ_armed"] / ed["occ_total"] * 100).dropna().sort_values(ascending=False).head(12).items()]
ad["dryports"] = [{"name": str(p["name"]), "hex": HIDX.get(p["hex"], -1), "district": DNAME.get(p["district_code"])} for p in dryports]
ad["airports"] = [{"name": p["name"], "v": p["props"].get("passengers"), "cat": p["props"].get("category"), "hex": HIDX.get(p["hex"], -1)}
                  for p in sorted(airports, key=lambda p: -(p["props"].get("passengers") or 0))]
ad["crops_nat"] = [{"k": c, "name": c.replace("_prod_t", "").replace("_", " ").title(), "v": float(ed[c].sum())} for c in
                   ["paddy_prod_t", "maize_prod_t", "wheat_prod_t", "millet_prod_t", "potato_prod_t", "sugarcane_prod_t",
                    "veg_prod_t", "milk_prod_t", "oilseed_prod_t", "tea_prod_t", "cardamom_prod_t", "coffee_prod_t"]]
ad["cereal_top"] = top(ed, "cereal_prod_t", 12)
ad["agri_share_top"] = top(ed, "agri_employment_share_pct", 10)
ad["livestock_nat"] = {k: float(ed[k].sum()) for k in ["cattle", "buffalo", "goat", "sheep", "pig", "fowl"]}
ad["eq2015_deaths"] = top(hd, "eq2015_deaths", 14)
ad["eq2015_deaths_total"] = float(pd.to_numeric(hd["eq2015_deaths"], errors="coerce").sum())
ad["eq2015_houses"] = top(hd, "eq2015_houses_destroyed", 10)
ad["disaster_index"] = top(hd, "disaster_index", 12)
ad["deaths_by_hazard"] = {k: float(hd[f"deaths_{k}"].sum()) for k in ["flood", "landslide", "lightning", "fire", "storm", "cold", "avalanche", "other_natural"]}
ad["incidents_by_hazard"] = {k: float(hd[f"incidents_{k}"].sum()) for k in ["flood", "landslide", "lightning", "fire", "storm", "cold", "avalanche", "other_natural"]}
ad["glof"] = [{"name": p["name"], "rank": p["props"].get("rank"), "basin": p["props"].get("basin"), "hex": HIDX.get(p["hex"], -1)}
              for p in NC if p["type"] == "glacial_lake_pdgl" and p["props"].get("country") == "Nepal"]
ad["hydro_plants"] = [{"name": p["name"], "v": p["props"].get("capacity_mw"), "status": p["props"].get("status"),
                       "hex": HIDX.get(p["hex"], -1), "year": p["props"].get("commissioned")} for p in
                      sorted(hydro, key=lambda p: -(p["props"].get("capacity_mw") or 0))]
ad["hydro_by_district"] = top(idd, "hydro_mw", 12)
ad["hydro_uc_by_district"] = top(idd, "hydro_mw_uc", 10)
ad["hydro_total"] = {"operating": float(idd["hydro_mw"].sum()), "construction": float(idd["hydro_mw_uc"].sum()),
                     "solar": float(idd["solar_mw"].fillna(0).sum()), "lines_km": float(idd["km_power_line"].sum())}
ad["electricity_bottom"] = top(pdd, "electricity_pct", 10, asc=True)
ad["roads_nat"] = {k: float(idd[k].sum()) for k in ["km_trunk", "km_primary", "km_secondary", "km_tertiary", "km_local", "km_track", "km_trail", "km_rail"]}
ad["tt_city_worst"] = top(idd, "tt_city_h_mean", 10)
ad["growth_top"] = top(pdd, "growth_rate_2011_21", 10); ad["growth_bottom"] = top(pdd, "growth_rate_2011_21", 10, asc=True)
ad["sex_ratio_bottom"] = top(pdd, "sex_ratio", 10, asc=True)
write("advisors.json", ad)

# ============================================================================ explorer
print("explorer ...")
FIELD_META = {}
for dom, lay in LAY.items():
    for k, v in lay["fields"].items():
        FIELD_META.setdefault(k, dict(v, domain=dom))
TABLE_SRC = {"people": "nso_nphc2021", "economy": "census2021_nso", "infrastructure": "osm_geofabrik_nepal",
             "nature_culture": "osm_worship", "hazards": "bipad_incidents"}


def auto_meta(col, dom):
    if col in FIELD_META:
        m = FIELD_META[col]
        return {"label": m.get("label") or col, "unit": m.get("unit") or "", "description": m.get("description") or "",
                "source": m.get("source_id") or TABLE_SRC.get(dom)}
    m_ = re.match(r"(emp|lq|gva)_([A-Z]+)(_npr_m|_share_pct)?$", col)
    if m_:
        k, s, suf = m_.groups()
        nmx = SECT_NAME.get(s, s)
        if k == "emp": return {"label": f"Workers: {nmx}", "unit": "workers", "description": f"Census 2021 employed persons in ISIC {s} ({nmx}).", "source": "census2021_nso"}
        if k == "lq": return {"label": f"LQ: {nmx}", "unit": "ratio", "description": f"Location quotient of workers in ISIC {s} vs Nepal.", "source": "census2021_nso"}
        if suf == "_share_pct": return {"label": f"GVA share: {nmx}", "unit": "%", "description": f"Share of provincial GVA in ISIC {s} (NSO).", "source": "nso_national_accounts_2025_26"}
        return {"label": f"GVA: {nmx}", "unit": "NPR million", "description": f"derived (districts) / NSO (provinces): gross value added in ISIC {s}, 2024/25.", "source": "nso_national_accounts_2025_26"}
    lab = col.replace("_npr_m", " (NPR m)").replace("_pct", " %").replace("_km2", " km²").replace("_npr", " (NPR)").replace("_usd", " (USD)").replace("_", " ")
    WORDS = {"gdp": "GDP", "est": "est.", "osm": "OSM", "hh": "households", "pc": "per capita", "mpi": "MPI",
             "nlss": "NLSS", "pa": "protected-area", "nhdr": "NHDR", "hdi": "HDI", "lq": "LQ", "tt": "travel time",
             "eq2015": "earthquake 2015", "eq2023": "earthquake 2023", "km": "km", "mw": "MW", "uc": "under construction",
             "pdgl": "dangerous glacial lakes", "glof": "GLOF", "mmi": "MMI", "nepal": "Nepal"}
    lab = " ".join(WORDS.get(wd, wd) for wd in lab.split(" "))
    lab = lab[0].upper() + lab[1:]
    unit = "NPR million" if col.endswith("_npr_m") else "%" if col.endswith("_pct") else "km²" if col.endswith("km2") else ""
    desc = {"economy": "Economy table (NSO / Census 2021 / MoALD / OSM; 'est' columns are derived).",
            "people": "Census 2021 (NSO).", "infrastructure": "OSM Geofabrik + Wikipedia lists.",
            "nature_culture": "OSM / Himalayan Database / NTS 2024 / surveys.", "hazards": "BIPAD / MoHA / USGS / NASA / JRC."}[dom]
    if "osm_" in col: desc = "OpenStreetMap count (completeness varies)."
    return {"label": lab, "unit": unit, "description": desc, "source": TABLE_SRC.get(dom)}


def pack_level(frames, key, names, parent):
    cols = []; seen = set(); data = {}
    base = None
    for dom, df in frames:
        df = df.copy()
        df.index = df.index.astype(str)
        for col in df.columns:
            if dom == "economy" and col.startswith("civ_"):
                continue   # older city-district columns from economy.py; cities.json (civ.py rule) is authoritative
            if col in seen or col in ("district_name", "muni_name", "province_name", "census_name", "province_code",
                                      "district_code", "muni_type", "type", "pop_lon", "pop_lat", "lon", "lat"):
                continue
            s = df[col]
            isnum = pd.api.types.is_numeric_dtype(s)
            if not isnum:
                if s.dropna().map(lambda v: isinstance(v, str)).all() and s.nunique() < 200 and col not in ("pa_names", "highest_peak", "peaks", "unesco_whs", "unesco_tentative", "pilgrimage_sites", "unesco_whs_components", "unesco_tentative_sites"):
                    pass
                else:
                    continue
            seen.add(col)
            meta = auto_meta(col, dom)
            meta.update({"key": col, "type": "num" if isnum else "cat", "domain_table": dom})
            cols.append(meta)
            data[col] = s
    keys = list(names.keys())
    columns = []
    for m in cols:
        s = data[m["key"]]
        columns.append([clean(s.get(k)) if k in s.index else None for k in keys])
    return {"fields": cols, "keys": keys, "names": [names[k] for k in keys], "parent": [parent.get(k) for k in keys],
            "columns": columns}


def idx(df, k):
    return df.set_index(k)


# yields as explorer columns
yd_d = pd.DataFrame(index=[d["district_code"] for d in DIST])
yd_m = pd.DataFrame(index=[c["id"] for c in cities])
for y in YIELDS:
    yd_m[f"yield_{y['id']}"] = [c["yields"][y["id"]] for c in yd_m.index.map(CBYID)]
    dsum = defaultdict(float)
    for c in cities: dsum[DIST[c["d"]]["district_code"]] += c["yields"][y["id"]] or 0
    yd_d[f"yield_{y['id']}"] = [dsum[k] for k in yd_d.index]
yd_d["yield_food"] = ed["cereal_prod_t"].reindex(yd_d.index)
yd_d["yield_gold"] = ed["gdp_est_npr_m"].reindex(yd_d.index)
yd_d["yield_power"] = (idd["hydro_mw"] + idd["solar_mw"].fillna(0)).reindex(yd_d.index)
yd_m["n_city_districts"] = [len(CBYID[k]["districts"]) for k in yd_m.index]
yd_m["city_badge"] = [CBYID[k]["badge"] for k in yd_m.index]
for y in YIELDS:
    FIELD_META[f"yield_{y['id']}"] = {"label": f"{y['icon']} {y['name']} yield", "unit": y["unit"],
                                      "description": y["definition"] + " Local level: " + y["city"], "source_id": y["source"]}
FIELD_META["n_city_districts"] = {"label": "City districts", "unit": "count", "description": CD_RULE, "source_id": "census2021_nso"}
FIELD_META["city_badge"] = {"label": "City type (badge)", "unit": "", "description": "Strongest city district's nickname (see CIV_RULES.md).", "source_id": "census2021_nso"}

dnames = {d["district_code"]: d["name"] for d in DIST}
dparent = {d["district_code"]: d["province_code"] for d in DIST}
ex_d = pack_level([("economy", yd_d), ("people", T["people_districts"].set_index("district_code")),
                   ("economy", T["economy_districts"].set_index("district_code")),
                   ("infrastructure", T["infrastructure_districts"].set_index("district_code")),
                   ("nature_culture", T["nature_culture_districts"].set_index("district_code")),
                   ("hazards", T["hazards_districts"].set_index("district_code"))], "district_code", dnames, dparent)
mnames = {c["id"]: c["name"] for c in cities}
mparent = {c["id"]: DIST[c["d"]]["district_code"] for c in cities}
ex_m = pack_level([("economy", yd_m), ("people", T["people_municipalities"].set_index("muni_code")),
                   ("economy", T["economy_municipalities"].set_index("muni_code")),
                   ("infrastructure", T["infrastructure_municipalities"].set_index("muni_code")),
                   ("nature_culture", T["nature_culture_municipalities"].set_index("muni_code")),
                   ("hazards", T["hazards_municipalities"].set_index("muni_code"))], "muni_code", mnames, mparent)
# provinces: NSO provincial table + district roll-ups (sums for counts, population-weighted means for rates)
pnames = {p["province_code"]: p["name"] for p in PROV}
ex_p = pack_level([("economy", T["economy_provinces"].set_index("province_code"))], "province_code", pnames, {})
dk = ex_d["keys"]; dpop = dict(zip(T["people_districts"]["district_code"], T["people_districts"]["pop"]))
have = set(f["key"] for f in ex_p["fields"])
RATE = re.compile(r"(pct|rate|ratio|median|share|density|index|hdi|mean|susc|frac|^lq_|_lq|per_|avg_|diversity|_h$|mmi|maxmag|_rank|per100k|per_capita|per_km2|_kg_)")
for f, colv in zip(ex_d["fields"], ex_d["columns"]):
    if f["type"] != "num" or f["key"] in have: continue
    rate = bool(RATE.search(f["key"]))
    out = []
    for pc in ex_p["keys"]:
        vs = [(colv[j], dpop.get(dk[j], 0)) for j in range(len(dk)) if dparent[dk[j]] == pc and colv[j] is not None]
        if not vs: out.append(None); continue
        if rate:
            w = sum(b for _, b in vs)
            out.append(clean(sum(a * b for a, b in vs) / w) if w else None)
        else:
            out.append(clean(sum(a for a, _ in vs)))
    m = dict(f)
    m["description"] = ("≈ population-weighted mean of districts. " if rate else "Sum of districts. ") + f["description"]
    m["rollup"] = "wmean" if rate else "sum"
    ex_p["fields"].append(m); ex_p["columns"].append(out)
write("explorer_provinces.json", ex_p)
write("explorer_districts.json", ex_d)
write("explorer_munis.json", ex_m)

# ============================================================================ sources
src = []
seen = set()
for f in sorted(glob.glob(D("sources", "*.json"))):
    dom = os.path.basename(f)[:-5]
    for s in jload(f):
        if s["id"] in seen: continue
        seen.add(s["id"]); s = dict(s); s["domain"] = dom
        src.append(s)
src.append({"id": "derived_civ", "name": "Nepal Civ translation layer (pipeline/civ.py)", "publisher": "this project",
            "url": "docs/CIV_RULES.md", "license": "MIT", "year": 2026, "domain": "civ",
            "notes": "Yields, city districts, badges, citizens, wonders, resources and tile points derived by published rules."})
src.append({"id": "usaciv", "name": "usaciv (USA as a strategy-game map) - design reference", "publisher": "Andrej Karpathy",
            "url": "https://karpathy.ai/usaciv/", "license": "MIT", "year": 2025, "domain": "reference",
            "notes": "Concept and conventions (lenses, City View, advisors, Explorer). No code or assets copied verbatim."})
write("sources.json", src)

# ============================================================================ checks
print("checks ...")
used = set(l["source"] for l in LENSES) | set(y["source"] for y in YIELDS) | set(r["source"] for r in RTYPES) | set(w["source"] for w in WRULES)
missing = [u for u in used if u and u not in seen]
print("  source ids missing from registry:", missing or "none")
print("  cities:", len(cities), "urban:", len(urb), "with hex:", sum(1 for c in cities if c["hex"] >= 0))
print("  population sum:", f"{sum(c['pop'] or 0 for c in cities):,.0f}", "(census 29,164,578)")
tot = sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT))
print(f"  total web/data: {tot/1e6:.2f} MB")
