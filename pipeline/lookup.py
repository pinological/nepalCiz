"""
lookup.py -- shared join helpers for Nepal Civ pipeline scripts.

    import sys; sys.path.insert(0, "pipeline"); import lookup as L
    L.load_hexes()                      -> list of hex dicts (data/grid/hexes.json)
    L.hex_index()                       -> {hex_id: hex dict}
    L.point_to_hex(lon, lat)            -> hex id "q_r" or None (exact hex math, no geometry needed)
    L.district_of(lon, lat)             -> district_code or None  (point-in-polygon on full-res HDX boundaries)
    L.muni_of(lon, lat)                 -> muni_code or None (local levels and protected-area polygons)
    L.locate(lon, lat)                  -> dict(hex, district_code, province_code, muni_code)
    L.match_district(name)              -> district_code or None   (handles spelling variants / old names)
    L.match_province(name)              -> province_code or None
    L.match_muni(name, district=None)   -> muni_code or None  (district = code or name narrows search)
    L.admin()                           -> admin.json dict; L.districts(), L.munis() -> DataFrames

Hex math must stay in sync with foundation_grid.py (flat-top, LAEA, 8 km flat-to-flat).
"""
import os, json, math, re, difflib, unicodedata
from functools import lru_cache

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GRID = os.path.join(ROOT, "data", "grid")
GRID_CRS = "+proj=laea +lat_0=28.3 +lon_0=84.1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
HEX_R = 8000.0 / math.sqrt(3)


# ------------------------------------------------------------------ hexes
@lru_cache(None)
def _hexes():
    with open(os.path.join(GRID, "hexes.json"), encoding="utf-8") as f:
        return json.load(f)


def load_hexes():
    return _hexes()


@lru_cache(None)
def hex_index():
    return {h["id"]: h for h in _hexes()}


@lru_cache(None)
def _tf():
    from pyproj import Transformer
    return Transformer.from_crs("EPSG:4326", GRID_CRS, always_xy=True)


def lonlat_to_xy(lon, lat):
    return _tf().transform(lon, lat)


def xy_to_axial(x, y):
    """Fractional -> rounded axial (q, r) for flat-top hexes."""
    qf = (2.0 / 3.0 * x) / HEX_R
    rf = (-1.0 / 3.0 * x + math.sqrt(3) / 3.0 * y) / HEX_R
    sf = -qf - rf
    q, r, s = round(qf), round(rf), round(sf)
    dq, dr, ds = abs(q - qf), abs(r - rf), abs(s - sf)
    if dq > dr and dq > ds: q = -r - s
    elif dr > ds: r = -q - s
    return int(q), int(r)


def point_to_hex(lon, lat, strict=True):
    """Hex id containing the point; None if that hex is not part of the grid (strict) else id anyway."""
    q, r = xy_to_axial(*lonlat_to_xy(lon, lat))
    hid = f"{q}_{r}"
    return hid if (not strict or hid in hex_index()) else None


def hex_neighbors(hid):
    q, r = map(int, hid.split("_"))
    # edge index i (0=NE,1=N,2=NW,3=SW,4=S,5=SE)
    return [f"{q+dq}_{r+dr}" for dq, dr in [(1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1)]]


# ------------------------------------------------------------------ admin
@lru_cache(None)
def admin():
    with open(os.path.join(GRID, "admin.json"), encoding="utf-8") as f:
        return json.load(f)


def districts():
    import pandas as pd
    return pd.DataFrame(admin()["districts"])


def munis():
    import pandas as pd
    return pd.DataFrame(admin()["munis"])


@lru_cache(None)
def _polys(level):
    """Full-resolution polygons if raw HDX files exist, else the simplified web files."""
    import geopandas as gpd
    raw = os.path.join(ROOT, "data", "raw", "foundation", "hdx", "shp", f"npl_admin{level}.shp")
    if os.path.exists(raw):
        g = gpd.read_file(raw)
        code = {2: "adm2_pcode", 3: "adm3_pcode"}[level]
        g = g[[code, "geometry"]].rename(columns={code: "code"})
    elif level == 2:
        g = gpd.read_file(os.path.join(GRID, "admin_simplified.geojson"))
        g = g[g.level == "district"][["district_code", "geometry"]].rename(columns={"district_code": "code"})
    else:
        g = gpd.read_file(os.path.join(GRID, "munis_simplified.geojson"))[["muni_code", "geometry"]].rename(columns={"muni_code": "code"})
    g["geometry"] = g.geometry.make_valid()
    return g, g.sindex


def _pip(level, lon, lat, nearest_km=2.0):
    from shapely.geometry import Point
    g, idx = _polys(level)
    p = Point(lon, lat)
    hits = list(idx.query(p, predicate="intersects"))
    if hits:
        return g.code.iloc[hits[0]]
    # tolerance for points just outside the border (simplification / GPS error)
    near = idx.nearest(p, return_all=False)
    j = int(near[1][0])
    if g.geometry.iloc[j].distance(p) * 111 <= nearest_km:
        return g.code.iloc[j]
    return None


def district_of(lon, lat):
    return _pip(2, lon, lat)


def muni_of(lon, lat):
    return _pip(3, lon, lat)


def province_of_district(dcode):
    return dcode[:4] if dcode else None


def locate(lon, lat):
    d = district_of(lon, lat)
    return dict(hex=point_to_hex(lon, lat), district_code=d, province_code=province_of_district(d), muni_code=muni_of(lon, lat))


# ------------------------------------------------------------------ name matching
def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", lambda m: " " + m.group(0)[1:-1] + " ", s)
    s = re.sub(r"\b(district|jilla|zilla|rural municipality|gaunpalika|gaun palika|rm|municipality|nagarpalika|"
               r"nagar palika|sub[- ]?metropolitan city|sub[- ]?metropolitan|metropolitan city|metropolitan|"
               r"mahanagarpalika|upamahanagarpalika|city|mun|n\.?p\.?|ga\.?pa\.?|province|pradesh)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", "", s)
    # common transliteration variance
    s = s.replace("chh", "ch").replace("aa", "a").replace("ee", "i").replace("oo", "u").replace("w", "v").replace("bh", "b")
    return s


DISTRICT_ALIASES = {
    # HDX name : variants
    "Kavrepalanchok": ["Kavre", "Kabhre", "Kabhrepalanchok", "Kavrepalanchowk", "Kabhrepalanchowk"],
    "Nawalparasi East": ["Nawalpur", "Nawalparasi (Bardaghat Susta East)", "Nawalparasi Bardaghat Susta East",
                         "Bardaghat Susta East", "Nawalparasi Purba", "Nawalparasi (East)", "East Nawalparasi", "Nawalparasi_E"],
    "Nawalparasi West": ["Parasi", "Nawalparasi (Bardaghat Susta West)", "Nawalparasi Bardaghat Susta West",
                         "Bardaghat Susta West", "Nawalparasi Paschim", "Nawalparasi (West)", "West Nawalparasi", "Nawalparasi_W"],
    "Rukum East": ["Eastern Rukum", "Rukum (East)", "Rukum Purba", "Rukum (East Part)", "Purbi Rukum", "Rukum_E"],
    "Rukum West": ["Western Rukum", "Rukum (West)", "Rukum Paschim", "Rukum (West Part)", "Paschim Rukum", "Rukum_W"],
    "Tanahu": ["Tanahun"],
    "Sindhupalchok": ["Sindhupalchowk", "Sindhupalchock"],
    "Dhanusa": ["Dhanusha"],
    "Kapilbastu": ["Kapilvastu"],
    "Makwanpur": ["Makawanpur", "Makwanpur"],
    "Chitawan": ["Chitwan"],
    "Terhathum": ["Tehrathum", "Terhathum"],
    "Sankhuwasabha": ["Sankhuwasava", "Sankhuwa Sabha"],
    "Ilam": ["Illam"],
    "Udayapur": ["Udaypur"],
    "Okhaldhunga": ["Okhaldunga"],
    "Solukhumbu": ["Solu Khumbu", "Solu-Khumbu"],
    "Dang": ["Dang Deukhuri", "Dang-Deukhuri"],
    "Darchula": ["Darchaula"],
    "Arghakhanchi": ["Arghakanchi"],
    "Ramechhap": ["Ramechap"],
    "Dolakha": ["Dolkha"],
    "Syangja": ["Syanja", "Syangjha"],
    "Kanchanpur": ["Kanchenpur"],
    "Panchthar": ["Panchather"],
    "Lalitpur": ["Patan"],
    "Bhaktapur": ["Bhaktpur"],
    "Rupandehi": ["Rupendehi"],
    "Bardiya": ["Bardia"],
    "Mahottari": ["Mohottari"],
    "Sunsari": ["Sunsary"],
    "Achham": ["Accham", "Acham"],
    "Baitadi": ["Baitari"],
}
PROVINCE_ALIASES = {
    "NP01": ["Koshi", "Province 1", "Province No. 1", "Province No 1", "P1", "Koshi Province", "Kosi"],
    "NP02": ["Madhesh", "Madhesh Province", "Province 2", "Province No. 2", "P2", "Madhes"],
    "NP03": ["Bagmati", "Bagmati Province", "Province 3", "Province No. 3", "P3"],
    "NP04": ["Gandaki", "Gandaki Province", "Province 4", "Province No. 4", "P4"],
    "NP05": ["Lumbini", "Lumbini Province", "Province 5", "Province No. 5", "P5"],
    "NP06": ["Karnali", "Karnali Province", "Province 6", "Province No. 6", "P6"],
    "NP07": ["Sudurpashchim", "Sudur Paschim", "Sudurpaschim", "Far-Western", "Far Western", "Province 7", "Province No. 7", "P7"],
}


@lru_cache(None)
def _district_table():
    t = {}
    for d in admin()["districts"]:
        t[norm(d["name"])] = d["district_code"]
        t[norm(d["district_code"])] = d["district_code"]
    byname = {d["name"]: d["district_code"] for d in admin()["districts"]}
    for k, vs in DISTRICT_ALIASES.items():
        for v in vs:
            t[norm(v)] = byname[k]
    return t


def match_district(name, cutoff=0.82):
    """District code for a name (English, any common spelling). Old 75-district 'Nawalparasi'/'Rukum'
    are ambiguous and return None (caller must split)."""
    if name is None:
        return None
    s = str(name).strip()
    if re.fullmatch(r"NP\d{4}", s.upper()):
        return s.upper()
    n = norm(s)
    t = _district_table()
    if n in t:
        return t[n]
    if n in (norm("Nawalparasi"), norm("Rukum")):
        return None
    m = difflib.get_close_matches(n, list(t), n=1, cutoff=cutoff)
    return t[m[0]] if m else None


def match_province(name):
    if name is None:
        return None
    s = str(name).strip()
    if re.fullmatch(r"NP0\d", s.upper()):
        return s.upper()
    n = norm(s)
    for code, vs in PROVINCE_ALIASES.items():
        if n in {norm(v) for v in vs} or n == norm(code):
            return code
    if re.fullmatch(r"\d", n):
        return f"NP0{n}"
    tbl = {norm(v): c for c, vs in PROVINCE_ALIASES.items() for v in vs}
    m = difflib.get_close_matches(n, list(tbl), n=1, cutoff=0.8)
    return tbl[m[0]] if m else None


@lru_cache(None)
def _muni_table():
    by_d = {}
    for m in admin()["munis"]:
        by_d.setdefault(m["district_code"], []).append((norm(m["name"].replace(" (protected area)", "")), m["muni_code"], m["type_code"]))
    return by_d


MUNI_ALIASES = {  # official-name variants -> HDX name (normalised by norm())
    "janakpur": "janakpurdham", "budhanilkantha": "budhanilkhantha", "kathmandu": "kathmandu",
    "lalitpur": "lalitpur",  # note: "Patan" is a real municipality in Baitadi, so no Patan->Lalitpur alias
}

_TYPE_HINTS = [(r"sub[- ]?metropolitan|upamahanagar", 2), (r"metropolitan|mahanagar", 1),
               (r"rural|gaun|gapa", 4), (r"municipality|nagarpalika|\bnp\b", 3)]


def match_muni(name, district=None, cutoff=0.8, local_only=True):
    """Muni code for a local-level name. district (code or name) strongly recommended: many names repeat.
    A type word in the name (e.g. 'Rural Municipality') is used to break ties."""
    if name is None:
        return None
    s = str(name).strip()
    if re.fullmatch(r"NP\d{7}", s.upper()):
        return s.upper()
    tcode = None
    for pat, c in _TYPE_HINTS:
        if re.search(pat, s, re.I):
            tcode = c; break
    n = norm(s)
    n = MUNI_ALIASES.get(n, n)
    tbl = _muni_table()
    if district is not None:
        dc = district if re.fullmatch(r"NP\d{4}", str(district)) else match_district(district)
        cands = tbl.get(dc, [])
    else:
        cands = [x for v in tbl.values() for x in v]
    if local_only:
        cands = [c for c in cands if c[2] != 5]
    exact = [c for c in cands if c[0] == n]
    if tcode and len(exact) > 1:
        exact = [c for c in exact if c[2] == tcode] or exact
    if exact:
        return exact[0][1] if (len(exact) == 1 or district is not None) else None
    names = [c[0] for c in cands]
    m = difflib.get_close_matches(n, names, n=3, cutoff=cutoff)
    if not m:
        return None
    hits = [c for c in cands if c[0] == m[0]]
    if tcode and len(hits) > 1:
        hits = [c for c in hits if c[2] == tcode] or hits
    return hits[0][1] if len(hits) == 1 or district is not None else None


if __name__ == "__main__":
    print(len(load_hexes()), "hexes")
    print("Kathmandu Durbar Sq:", locate(85.3073, 27.7043))
    print("Everest:", locate(86.9250, 27.9881))
    for n in ["Kavre", "Nawalpur", "Parasi", "Rukum (East)", "Tanahun", "Sindhupalchowk", "Dhanusha", "Kapilvastu",
              "Makawanpur", "Chitwan", "Tehrathum", "Sankhuwasabha", "Illam", "Dang Deukhuri", "Nawalparasi"]:
        print(f"  {n!r:22} -> {match_district(n)}")
    print("provinces:", [match_province(x) for x in ["Province No. 1", "Madhesh", "Sudurpaschim", "Far-Western", "5"]])
    print("munis:", match_muni("Budhanilkantha Municipality", "Kathmandu"), match_muni("Pokhara Metropolitan City"),
          match_muni("Janakpur Sub-Metropolitan City", "Dhanusha"), match_muni("Bharatpur"), match_muni("Itahari", "Sunsari"))
