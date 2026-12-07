"""
infrastructure.py -- build the "infrastructure" domain for Nepal Civ.

    python pipeline/infrastructure_download.py   # pbf + Wikipedia list pages -> data/raw/infrastructure/
    python pipeline/infrastructure_osm.py        # pbf -> data/raw/infrastructure/cache/ (~3-6 min)
    python pipeline/infrastructure.py            # this script (~1-2 min)

Outputs
  data/layers/infrastructure.json               per-hex fields (see FIELDS below)
  data/tables/infrastructure_districts.csv      77 districts
  data/tables/infrastructure_municipalities.csv 753 local levels (+22 protected-area polygons)
  data/points/infrastructure.json               named points: airport, airstrip, hospital, university,
                                                college, hydro_plant, solar_plant, thermal_plant, substation,
                                                border_crossing, dry_port, rail_station
  data/sources/infrastructure.json

Method notes
  * Line lengths: each OSM way is cut into node-to-node segments; a segment's length (LAEA metres) is
    credited to the hex / municipality containing its midpoint (segments are << 8 km, error is tiny).
  * Points: OSM nodes, or the mean of way vertices for features mapped as areas.
    Muni / district by point-in-polygon on the full-resolution HDX boundaries (lookup._polys(3)).
  * Hydropower capacity comes from Wikipedia "List of power stations in Nepal" (operating table, which cites
    NEA / DoED); plant coordinates come from OSM power=plant features matched by name, else the centroid
    of the municipality named in the "Location" column (props.location_approx = true), else district only.
  * Travel times are derived with a hex-graph Dijkstra (see travel_times()).
"""
import os, sys, json, re, io, math, difflib
from collections import Counter, defaultdict
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookup as L

ROOT = L.ROOT
RAW = os.path.join(ROOT, "data", "raw", "infrastructure")
CACHE = os.path.join(RAW, "cache")
OUT_LAYER = os.path.join(ROOT, "data", "layers", "infrastructure.json")
OUT_DIST = os.path.join(ROOT, "data", "tables", "infrastructure_districts.csv")
OUT_MUNI = os.path.join(ROOT, "data", "tables", "infrastructure_municipalities.csv")
OUT_PTS = os.path.join(ROOT, "data", "points", "infrastructure.json")
OUT_SRC = os.path.join(ROOT, "data", "sources", "infrastructure.json")

OSM = "osm_geofabrik_nepal"
W_POWER, W_AIR, W_UNI = "wiki_power_stations_nepal", "wiki_airports_nepal", "wiki_universities_nepal"
SOURCES = [
    {"id": OSM, "name": "OpenStreetMap Nepal extract (roads, railways, power, health, education, banks, aerodromes)",
     "publisher": "OpenStreetMap contributors / Geofabrik GmbH", "url": "https://download.geofabrik.de/asia/nepal.html",
     "license": "ODbL 1.0", "year": 2026, "notes": "nepal-latest.osm.pbf downloaded 2026-11-26; completeness varies by area"},
    {"id": W_POWER, "name": "List of power stations in Nepal (operating hydro, solar, thermal, under-construction hydro)",
     "publisher": "Wikipedia (compiled from NEA / DoED / IPPAN)", "url": "https://en.wikipedia.org/wiki/List_of_power_stations_in_Nepal",
     "license": "CC BY-SA 4.0", "year": 2026, "notes": "operating hydro table totals ~3,242 MW"},
    {"id": W_AIR, "name": "List of airports in Nepal (CAAN airports, coordinates, 2024 passengers for international airports)",
     "publisher": "Wikipedia (compiled from CAAN)", "url": "https://en.wikipedia.org/wiki/List_of_airports_in_Nepal",
     "license": "CC BY-SA 4.0", "year": 2026, "notes": ""},
    {"id": W_UNI, "name": "List of universities in Nepal (location, student enrollment)",
     "publisher": "Wikipedia (compiled from UGC Nepal)", "url": "https://en.wikipedia.org/wiki/List_of_universities_in_Nepal",
     "license": "CC BY-SA 4.0", "year": 2026, "notes": "enrollment counted at university HQ, not by campus"},
]

ROAD = ["trunk", "primary", "secondary", "tertiary", "local", "track"]


# ---------------------------------------------------------------- helpers
def hex_of(lon, lat):
    """Vectorised lookup.point_to_hex (non-strict): returns array of 'q_r' strings."""
    x, y = L._tf().transform(np.asarray(lon, float), np.asarray(lat, float))
    R = L.HEX_R
    qf = (2.0 / 3.0 * x) / R
    rf = (-1.0 / 3.0 * x + math.sqrt(3) / 3.0 * y) / R
    sf = -qf - rf
    q, r, s = np.round(qf), np.round(rf), np.round(sf)
    dq, dr, ds = abs(q - qf), abs(r - rf), abs(s - sf)
    m1 = (dq > dr) & (dq > ds)
    m2 = ~m1 & (dr > ds)
    q = np.where(m1, -r - s, q)
    r = np.where(m2, -q - s, r)
    return np.char.add(np.char.add(q.astype(int).astype(str), "_"), r.astype(int).astype(str))


def muni_join(lon, lat, near_km=2.0):
    """Point-in-polygon against HDX local levels (+PA polygons). Returns array of muni codes (or None)."""
    import geopandas as gpd, shapely
    g, idx = L._polys(3)
    pts = shapely.points(np.asarray(lon, float), np.asarray(lat, float))
    out = np.full(len(pts), None, dtype=object)
    pi, gi = idx.query(pts, predicate="intersects")
    codes = g.code.values
    out[pi[::-1]] = codes[gi[::-1]]          # first hit wins
    miss = np.where(pd.isna(out))[0]
    if len(miss):
        pi2, gi2 = idx.nearest(pts[miss], return_all=False)
        d = shapely.distance(pts[miss][pi2], g.geometry.values[gi2]) * 111
        ok = d <= near_km
        out[miss[pi2[ok]]] = codes[gi2[ok]]
    return out


def num(s):
    if s is None or (isinstance(s, float) and np.isnan(s)):
        return None
    m = re.search(r"-?\d[\d,]*\.?\d*", str(s))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def mw(s):
    """OSM capacity string ('456 MW', '60000 kW', '22') -> MW."""
    if not s:
        return None
    v = num(s)
    if v is None:
        return None
    t = str(s).lower()
    if "kw" in t and "mw" not in t:
        return v / 1000
    if "gw" in t:
        return v * 1000
    if re.search(r"\bw\b", t) and "mw" not in t:
        return v / 1e6
    return v


def kv(s):
    if not s:
        return None
    vals = [num(p) for p in re.split(r"[;,/]", str(s))]
    vals = [v for v in vals if v]
    if not vals:
        return None
    v = max(vals)
    return v / 1000 if v > 2000 else v


def coords(s):
    m = re.search(r"(-?\d+\.\d+)°N\W+(-?\d+\.\d+)°E", str(s))
    return (float(m.group(2)), float(m.group(1))) if m else None


def wiki_tables(page):
    with open(os.path.join(RAW, "wiki", page + ".json"), encoding="utf-8") as f:
        html = json.load(f)["parse"]["text"]
    return pd.read_html(io.StringIO(html))


def wiki_link_map(page):
    """{cell text: wiki title} for every linked cell in the page's tables."""
    with open(os.path.join(RAW, "wiki", page + ".json"), encoding="utf-8") as f:
        html = json.load(f)["parse"]["text"]
    out = {}
    for t in pd.read_html(io.StringIO(html), extract_links="body"):
        for v in t.values.ravel():
            if isinstance(v, tuple) and len(v) == 2 and isinstance(v[1], str) and v[1].startswith("/wiki/")                     and ":" not in v[1][6:]:
                out.setdefault(re.sub(r"\[.*?\]", "", str(v[0])).strip(), v[1][6:])
    return out


def wiki_coords(titles, cache_name):
    """Coordinates of Wikipedia articles via the MediaWiki API (prop=coordinates), cached in data/raw/infrastructure/wiki/."""
    import requests
    from urllib.parse import unquote
    path = os.path.join(RAW, "wiki", cache_name)
    cache = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    todo = sorted({unquote(t).replace("_", " ") for t in titles} - set(cache))
    for i in range(0, len(todo), 50):
        chunk = todo[i:i + 50]
        r = requests.get("https://en.wikipedia.org/w/api.php", timeout=60,
                         headers={"User-Agent": "NepalCivDataPipeline/0.1 (open-data research)"},
                         params={"action": "query", "prop": "coordinates", "titles": "|".join(chunk), "redirects": 1,
                                 "format": "json", "formatversion": 2, "colimit": "max"}).json()
        q = r.get("query", {})
        fwd = {}
        for k in ("normalized", "redirects"):
            for m in q.get(k, []):
                fwd[m["from"]] = m["to"]
        pages = {pg["title"]: pg for pg in q.get("pages", [])}
        for t in chunk:
            tt = t
            for _ in range(3):
                tt = fwd.get(tt, tt)
            c = (pages.get(tt) or {}).get("coordinates")
            cache[t] = [c[0]["lon"], c[0]["lat"]] if c else None
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    return {t: cache.get(unquote(t).replace("_", " ")) for t in titles}


STOP = r"\b(hydro ?electric|hydro ?power|hydel|hydro|power|electric(ity)?|project|station|plant|centre|center|" \
       r"hpp|powerhouse|house|hep|h\.?e\.?p|shp|small|mini|micro|storage|pvt|ltd|limited|company|the|stage|scheme)\b"
ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}


def pnorm(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    s = re.sub(STOP, " ", s)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    toks = [ROMAN.get(t, t) for t in s.split()]
    return " ".join(toks)


def loc_to_admin(loc, province=None):
    """Free-text location -> (district_code, muni_code|None)."""
    if loc is None or (isinstance(loc, float) and np.isnan(loc)):
        return None, None
    loc = re.sub(r"\[.*?\]", "", str(loc))
    pcode = L.match_province(province) if isinstance(province, str) else None
    toks = [t.strip() for t in re.split(r"[,()/;]| and ", loc) if t.strip()]
    toks2 = [re.sub(r"\b(village|bazaar|bazar|district|rural municipality|municipality|vdc)\b", "", t, flags=re.I).strip()
             for t in toks]
    split_old = {("nawalparasi", "NP04"): "Nawalparasi East", ("nawalparasi", "NP05"): "Nawalparasi West",
                 ("rukum", "NP05"): "Rukum East", ("rukum", "NP06"): "Rukum West"}
    words = [w for t in toks2 for w in t.split() if len(w) > 3]
    d = None
    # the province column of Wikipedia lists is sometimes wrong, so retry without it
    for pc in ([pcode, None] if pcode else [None]):
        for t in [loc] + toks2[::-1] + words[::-1]:
            alt = split_old.get((t.strip().lower(), pcode))
            c = L.match_district(alt or t)
            if c and (not pc or c.startswith(pc)):
                d = c; break
        if d:
            break
    m = None
    pc = d[:4] if d else pcode
    # most specific token first (e.g. "Kathmandu (Kirtipur)" -> Kirtipur); skip tokens that are district names
    for pass_ in (1, 2):
        for t in toks2[::-1] + (words[::-1] if d else []):
            if not t or (pass_ == 1 and L.match_district(t)):
                continue
            if pass_ == 2 and re.search(r"district", loc, re.I):
                continue
            c = L.match_muni(t, d) if d else L.match_muni(t)
            if c and (not pc or c.startswith(pc)) and (not d or c.startswith(d)):
                m = c
                d = d or c[:6]
                break
        if m:
            break
    return d, m


# ---------------------------------------------------------------- load OSM cache
def load_osm():
    z = np.load(os.path.join(CACHE, "lines.npz"))
    classes = [str(c) for c in z["classes"]]
    seg = pd.DataFrame({"lon": z["mlon"].astype(float), "lat": z["mlat"].astype(float),
                        "len_km": z["len_m"].astype(float) / 1000, "cls": [classes[i] for i in z["cls"]] if False else z["cls"],
                        "way": z["way"]})
    seg["cls"] = pd.Categorical.from_codes(seg["cls"].astype(int), classes)
    with open(os.path.join(CACHE, "lines_meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    with open(os.path.join(CACHE, "features.json"), encoding="utf-8") as f:
        feats = json.load(f)
    return seg, meta, feats


# ---------------------------------------------------------------- hydro / power plants
def build_power(osm_plants, munis):
    T = wiki_tables("List_of_power_stations_in_Nepal")
    rows = []

    def take(df, kind, status, name_col, prov_col=None, loc_col="Location", cap_col="Capacity (MW)", year_col=None):
        for _, r in df.iterrows():
            name = r.get(name_col)
            cap = num(r.get(cap_col))
            if not isinstance(name, str) or cap is None or str(r.get(loc_col, "")).strip().lower() == "total":
                continue
            prov = r.get(prov_col) if prov_col else None
            d, m = loc_to_admin(r.get(loc_col), prov)
            yr = num(r.get(year_col)) if year_col else None
            rows.append(dict(name=re.sub(r"\[.*?\]", "", name).strip(), kind=kind, status=status, mw=cap,
                             location=str(r.get(loc_col)) if isinstance(r.get(loc_col), str) else None,
                             owner=r.get("Owner") if isinstance(r.get("Owner"), str) else None,
                             year=int(yr) if yr else None, district_code=d, muni_code=m))

    for t in T:
        cols = list(t.columns)
        if isinstance(cols[0], tuple):
            continue
        cs = " ".join(map(str, cols))
        if "Capacity (MW)" not in cs:
            continue
        namec = cols[1] if cols[0] in ("S/N", "S.N.", "S.N") else cols[0]
        if "Name of station" in cs:
            take(t, "hydro", "operating", namec, "Province", year_col="Commissioned")
        elif "Hydropower station" in cs and "Estimated date" in cs:
            take(t, "hydro", "under_construction", namec, "Province")
        elif "Power station" in cs and "Commissioned" in cs:
            take(t, "solar", "operating", namec, year_col="Commissioned")
        elif "Hydropower" == namec and "Commissioned" in cs:
            take(t, "cogeneration", "operating", namec, "Province", year_col="Commissioned")
        elif "Name" == namec and "Commissioned" in cs:
            take(t, "thermal", "operating", namec, year_col="Commissioned")
    W = pd.DataFrame(rows)
    print("wiki power rows:", W.groupby(["kind", "status"]).mw.agg(["count", "sum"]).round(1).to_dict("index"))

    # 1) coordinates of the plant's own Wikipedia article (most reliable)
    links = wiki_link_map("List_of_power_stations_in_Nepal")
    W["wiki_title"] = W.name.map(lambda n: links.get(n))
    wc = wiki_coords([t for t in W.wiki_title.dropna()], "power_station_coords.json")
    W["wlon"] = W.wiki_title.map(lambda t: (wc.get(t) or [None, None])[0] if isinstance(t, str) else None)
    W["wlat"] = W.wiki_title.map(lambda t: (wc.get(t) or [None, None])[1] if isinstance(t, str) else None)
    # reject article coords outside Nepal or far from the listed district
    for i, r in W[W.wlon.notna()].iterrows():
        dcode = L.district_of(r.wlon, r.wlat)
        if dcode is None or (r.district_code and dcode[:4] != r.district_code[:4]):
            W.loc[i, ["wlon", "wlat"]] = [np.nan, np.nan]
            continue
        if not r.district_code:
            W.loc[i, "district_code"] = dcode
    # OSM candidates
    P = pd.DataFrame(osm_plants)
    P["pn"] = P.name.map(pnorm)
    W["pn"] = W.name.map(pnorm)
    W["lon"] = W.wlon.astype(float); W["lat"] = W.wlat.astype(float); W["osm"] = None; W["location_approx"] = False
    W["loc_source"] = np.where(W.lon.notna(), "wikipedia article", None)
    used = set()
    for i, r in W[(W.status == "operating")].sort_values("mw", ascending=False).iterrows():
        best, bs = None, 0
        for j, p in P.iterrows():
            if j in used or not p.pn or not r.pn:
                continue
            s = difflib.SequenceMatcher(None, r.pn, p.pn).ratio()
            if r.pn.split()[0] != p.pn.split()[0]:
                s -= 0.15
            same_d = r.district_code and p.district_code == r.district_code
            thr = 0.72 if same_d else 0.9
            if s >= thr and s + (0.1 if same_d else 0) > bs:
                best, bs = j, s + (0.1 if same_d else 0)
        if best is not None:
            used.add(best)
            p = P.loc[best]
            W.loc[i, "osm"] = p.osm
            if pd.isna(r.lon):
                W.loc[i, ["lon", "lat", "loc_source"]] = [p.lon, p.lat, "osm"]
            if not r.district_code:
                W.loc[i, "district_code"] = p.district_code
    # municipality centroid fallback
    mc = munis.set_index("muni_code")
    for i, r in W[W.lon.isna() & W.muni_code.notna()].iterrows():
        W.loc[i, ["lon", "lat"]] = [mc.loc[r.muni_code, "lon"], mc.loc[r.muni_code, "lat"]]
        W.loc[i, "location_approx"] = True
        W.loc[i, "loc_source"] = "municipality centroid"
    # OSM-only plants with capacity tags not matched to the wiki list
    extra = P[~P.index.isin(used) & P.cap_mw.notna() & (P.source.isin(["hydro", "solar"]))].copy()
    # drop OSM plants that resemble any listed plant (avoid double counting)
    wn = list(W.pn)
    extra = extra[[max((difflib.SequenceMatcher(None, a, b).ratio() for b in wn), default=0) < 0.6 for a in extra.pn]]
    # every plant > 50 MW in Nepal is in the Wikipedia list, so an unmatched OSM plant tagged > 50 "MW"
    # is a unit error (e.g. Salleri Chyalsa micro-hydro tagged "300" = 300 kW): reinterpret as kW
    big = extra.cap_mw > 50
    extra.loc[big, "cap_mw"] = extra.loc[big, "cap_mw"] / 1000
    print(W[W.status == "operating"].loc_source.value_counts(dropna=False).to_dict(), W[W.status != "operating"].loc_source.value_counts(dropna=False).to_dict())
    print(f"power: {W[(W.status=='operating')].osm.notna().sum()} wiki plants matched to OSM, "
          f"{(W.location_approx).sum()} at muni centroid, {len(extra)} OSM-only plants with capacity")
    return W, extra


# ---------------------------------------------------------------- airports
def build_airports(osm_aero):
    T = wiki_tables("List_of_airports_in_Nepal")
    out = []
    for ti, t in enumerate(T[:3]):
        if isinstance(t.columns[0], tuple):
            t.columns = [c[-2] if len(c) > 2 else c[-1] for c in t.columns]
        t.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in t.columns]
        section = "International" if ti == 0 else ("Planned/under construction" if ti == 2 else None)
        for _, r in t.iterrows():
            vals = [str(v) for v in r.values]
            if len(set(vals[:4])) == 1:      # section header row
                section = vals[0]; continue
            c = coords(r.get("Coordinates"))
            if not c:
                continue
            codes = [str(r.get(k)) for k in ("IATA", "ICAO")]
            icao = next((x for x in codes if re.fullmatch(r"VN[A-Z]{2}", x)), None)
            iata = next((x for x in codes if re.fullmatch(r"[A-Z]{3}", x)), None)
            pax = r.get("Total passengers")
            pyear = re.search(r"\((\d{4})\)", str(pax))
            out.append(dict(name=re.sub(r"\[.*?\]", "", str(r.get("Airport name"))).strip(),
                            city=r.get("City served") if isinstance(r.get("City served"), str) else None,
                            lon=c[0], lat=c[1], icao=icao, iata=iata, category=section,
                            runway=r.get("Runway(s)") if isinstance(r.get("Runway(s)"), str) else None,
                            passengers=num(pax) if pyear else None, passengers_year=int(pyear.group(1)) if pyear else None,
                            source=W_AIR))
    A = pd.DataFrame(out)
    A["operational"] = ~A.category.fillna("").str.contains(r"not in|non|closed|under|planned|halted|propos", case=False)
    print("airport sections:", A.category.value_counts().to_dict())
    # OSM aerodromes not already listed
    ex = []
    if len(osm_aero):
        from scipy.spatial import cKDTree
        tr = cKDTree(np.c_[A.lon * 0.885, A.lat])
        for a in osm_aero:
            d, _ = tr.query([a["lon"] * 0.885, a["lat"]])
            t = a["tags"]
            if d * 111 > 3 and t.get("military") is None and t.get("aerodrome:type") != "military":
                ex.append(dict(name=t.get("name:en") or t.get("name") or "Unnamed airstrip", lon=a["lon"], lat=a["lat"],
                               icao=t.get("icao"), iata=t.get("iata"), category="OSM aerodrome (not in CAAN list)",
                               operational=None, source=OSM, osm=a["osm"]))
    return A, pd.DataFrame(ex)


# ---------------------------------------------------------------- universities
def build_universities(osm_edu, munis):
    T = wiki_tables("List_of_universities_in_Nepal")
    rows = []
    for t in T[:2]:
        t = t.copy()
        t.columns = [re.sub(r"\[.*?\]", "", str(c[0] if isinstance(c, tuple) else c)) for c in t.columns]
        for _, r in t.iterrows():
            if not re.fullmatch(r"\d+\.?", str(r.get("No.")).strip()):
                continue
            nm = re.sub(r"\[.*?\]|\(Nepali:.*?\)", "", str(r.iloc[1])).strip()
            rows.append(dict(name=nm, acronym=r.get("Acronym"), established=num(r.get("Established")),
                             location=r.get("Location"), province=r.get("Province"),
                             enrollment=num(r.get("Student Enrollment")), campuses=num(r.get("Constituent Campus"))))
    U = pd.DataFrame(rows)
    E = pd.DataFrame(osm_edu)
    E = E[E.kind.isin(["university", "college"])]
    E["nn"] = E.name.fillna("").map(lambda s: L.norm(s))
    mc = munis.set_index("muni_code")
    out = []
    for _, r in U.iterrows():
        nn = L.norm(r["name"])
        d, m = loc_to_admin(r.location, r.province)
        cand = E[E.nn == nn]
        if len(cand) == 0:
            sims = E.nn.map(lambda s: difflib.SequenceMatcher(None, nn, s).ratio())
            cand = E[sims >= 0.9]
        if len(cand) and d is not None and (cand.district_code == d).any():
            cand = cand[cand.district_code == d]
        approx = False
        if len(cand):
            c = cand.iloc[0]; lon, lat, osm = c.lon, c.lat, c.osm
        elif m:
            lon, lat, osm, approx = mc.loc[m, "lon"], mc.loc[m, "lat"], None, True
        else:
            lon = lat = osm = None
        out.append(dict(r, lon=lon, lat=lat, osm=osm, location_approx=approx))
    U = pd.DataFrame(out)
    print(f"universities: {len(U)} listed, {U.osm.notna().sum()} placed via OSM, {U.location_approx.sum()} at muni centroid,"
          f" {U.lon.isna().sum()} unplaced")
    return U


# ---------------------------------------------------------------- travel time
def travel_times(hexes, H, sources):
    """Hex-graph Dijkstra. Hex speed (km/h): 40 if >=2 km trunk/primary, 30 if >=2 km secondary/tertiary,
    20 if >=3 km other motorable road, 12 if any motorable road; else walking speed by Tobler's hiking function on
    the hex mean slope (6*exp(-3.5*|tan(slope)+0.05|)), 0.5 km/h for impassable Civ mountains.
    Edge cost centre-to-centre = 4 km / v_a + 4 km / v_b. Returns {name: hours array}."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    terr = json.load(open(os.path.join(ROOT, "data", "layers", "terrain.json"), encoding="utf-8"))["hexes"]
    ids = [h["id"] for h in hexes]
    ix = {h: i for i, h in enumerate(ids)}
    v = np.zeros(len(ids))
    for i, h in enumerate(ids):
        t = terr.get(h, {})
        sl = math.radians(t.get("slope_mean") or 0)
        walk = 6 * math.exp(-3.5 * abs(math.tan(sl) * 0.5 + 0.05))   # mean path gradient ~ half the terrain slope
        if t.get("passable") is False:
            walk = 0.5
        rk = H.loc[h]
        road = 0
        if rk.km_trunk + rk.km_primary >= 2: road = 40
        elif rk.km_secondary + rk.km_tertiary >= 2: road = 30
        elif rk.km_local + rk.km_track >= 3: road = 20
        elif rk.road_km > 0: road = 12
        v[i] = max(walk, road)
    r_, c_, w_ = [], [], []
    for i, h in enumerate(ids):
        for nb in L.hex_neighbors(h):
            j = ix.get(nb)
            if j is not None:
                r_.append(i); c_.append(j); w_.append(4 / v[i] + 4 / v[j])
    G = coo_matrix((w_, (r_, c_)), shape=(len(ids), len(ids))).tocsr()
    out = {}
    for k, src in sources.items():
        s = sorted({ix[x] for x in src if x in ix})
        out[k] = dijkstra(G, indices=s, min_only=True)
        print(f"travel time to {k}: {len(s)} source hexes, median {np.median(out[k]):.1f} h, max {out[k].max():.1f} h")
    return out, v


# ---------------------------------------------------------------- main
def main():
    hexes = L.load_hexes()
    hids = [h["id"] for h in hexes]
    hidx = {h: i for i, h in enumerate(hids)}
    area = pd.Series({h["id"]: h["area_km2"] for h in hexes})
    munis = L.munis()
    dists = L.districts()

    seg, meta, feats = load_osm()
    print(f"segments {len(seg):,}, ways {len(meta):,}, features {len(feats):,}")
    seg["hex"] = hex_of(seg.lon.values, seg.lat.values)
    seg["muni"] = muni_join(seg.lon.values, seg.lat.values, near_km=0.5)
    seg = seg[seg.muni.notna()].copy()            # drop segments outside Nepal
    seg["district"] = seg.muni.str[:6]
    seg["status"] = [meta[w]["status"] for w in seg.way.values]
    seg["kv"] = None

    # ---------------- points
    F = pd.DataFrame(feats)
    F["name"] = F.tags.map(lambda t: t.get("name:en") or t.get("name"))
    F["muni"] = muni_join(F.lon.values, F.lat.values)
    F = F[F.muni.notna()].copy()
    F["district_code"] = F.muni.str[:6]
    F["hex"] = hex_of(F.lon.values, F.lat.values)
    print("OSM point kinds in Nepal:", F.kind.value_counts().to_dict())

    # ---------------- per-hex line aggregation
    H = pd.DataFrame(index=hids)
    lk = seg.groupby(["hex", "cls"], observed=True).len_km.sum().unstack(fill_value=0)
    for c in ROAD + ["trail", "rail", "power_line", "power_minor_line"]:
        H["km_" + c] = lk[c].reindex(hids).fillna(0) if c in lk else 0.0
    # operational vs construction rail
    rail_uc = seg[(seg.cls == "rail") & seg.status.isin(["construction", "disused"])].groupby("hex").len_km.sum()
    H["km_rail_uc"] = rail_uc.reindex(hids).fillna(0)
    H["km_rail"] = H.km_rail - H.km_rail_uc
    H["road_km"] = H[["km_" + c for c in ROAD]].sum(axis=1)
    # max line voltage per hex
    vmap = {i: kv(m["voltage"]) for i, m in enumerate(meta) if m["cls"] == "power_line"}
    pl = seg[seg.cls == "power_line"].copy()
    pl["kv"] = pl.way.map(vmap)
    H["tx_max_kv"] = pl.groupby("hex").kv.max().reindex(hids)
    # dominant highway ref
    hw = seg[seg.cls.isin(["trunk", "primary"])].copy()
    hw["ref"] = [meta[w]["ref"] or meta[w]["name"] for w in hw.way.values]
    href = hw.dropna(subset=["ref"]).groupby(["hex", "ref"]).len_km.sum().reset_index().sort_values("len_km") \
        .drop_duplicates("hex", keep="last").set_index("hex").ref
    # distance to nearest trunk/primary road + its ref
    from scipy.spatial import cKDTree
    hx, hy = L._tf().transform(np.array([h["lon"] for h in hexes]), np.array([h["lat"] for h in hexes]))
    sx, sy = L._tf().transform(hw.lon.values, hw.lat.values)
    dd, ii = cKDTree(np.c_[sx, sy]).query(np.c_[hx, hy])
    H["dist_highway_km"] = np.round(dd / 1000, 1)
    near_ref = [meta[w]["ref"] or meta[w]["name"] for w in hw.way.values[ii]]

    # ---------------- per-hex point counts
    cnt = F.groupby(["hex", "kind"]).size().unstack(fill_value=0)
    for k in ["hospital", "health_post", "pharmacy", "school", "college", "university", "bank", "atm", "fuel",
              "comm_tower", "helipad", "substation", "bus_station", "rail_station"]:
        H["n_" + k] = cnt[k].reindex(hids).fillna(0).astype(int) if k in cnt else 0

    # ---------------- power plants
    PL = F[F.kind.isin(["power_plant", "generator"])].copy()
    PL["source"] = PL.tags.map(lambda t: t.get("plant:source") or t.get("generator:source"))
    PL["cap_mw"] = PL.tags.map(lambda t: mw(t.get("plant:output:electricity") or t.get("generator:output:electricity")))
    PL = PL[PL.name.notna() & ((PL.kind == "power_plant") | PL.source.isin(["hydro", "solar"]))]
    PL = PL.sort_values("cap_mw", na_position="last").drop_duplicates("name")   # multi-unit generators
    W, extra = build_power(PL[["osm", "name", "lon", "lat", "district_code", "source", "cap_mw"]].reset_index(drop=True), munis)
    W["hex"] = [L.point_to_hex(a, b) if not pd.isna(a) else None for a, b in zip(W.lon, W.lat)]
    # local level from the plant's coordinates (point-in-polygon); the location-text match is only a fallback,
    # because plants placed from OSM / Wikipedia coordinates often have no parseable location text
    has = W.lon.notna() & ~W.location_approx.astype(bool)
    if has.any():
        pm = muni_join(W.loc[has, "lon"].values, W.loc[has, "lat"].values)
        W.loc[has, "muni_code"] = [m if m is not None else old for m, old in zip(pm, W.loc[has, "muni_code"])]
    extra["hex"] = [L.point_to_hex(a, b) for a, b in zip(extra.lon, extra.lat)]
    op = W[W.status == "operating"]
    hyd = op[op.kind == "hydro"]
    H["hydro_mw"] = pd.concat([hyd.groupby("hex").mw.sum(),
                               extra[extra.source == "hydro"].groupby("hex").cap_mw.sum()]).groupby(level=0).sum().reindex(hids).fillna(0)
    H["n_hydro"] = pd.concat([hyd.groupby("hex").size(), extra[extra.source == "hydro"].groupby("hex").size()]) \
        .groupby(level=0).sum().reindex(hids).fillna(0).astype(int)
    H["solar_mw"] = pd.concat([op[op.kind == "solar"].groupby("hex").mw.sum(),
                               extra[extra.source == "solar"].groupby("hex").cap_mw.sum()]).groupby(level=0).sum().reindex(hids).fillna(0)
    H["hydro_mw_uc"] = W[(W.status == "under_construction")].groupby("hex").mw.sum().reindex(hids).fillna(0)
    bh = hyd.dropna(subset=["hex"]).sort_values("mw").drop_duplicates("hex", keep="last").set_index("hex").name

    # ---------------- airports
    A, AX = build_airports(F[F.kind == "aerodrome"].to_dict("records"))
    A["hex"] = [L.point_to_hex(a, b) for a, b in zip(A.lon, A.lat)]
    if len(AX):
        AX["hex"] = [L.point_to_hex(a, b) for a, b in zip(AX.lon, AX.lat)]
    Aop = A[A.operational & A.hex.notna()]
    H["n_airports"] = Aop.groupby("hex").size().reindex(hids).fillna(0).astype(int)
    if len(AX):
        H["n_airstrips_osm"] = AX.groupby("hex").size().reindex(hids).fillna(0).astype(int)
    big = Aop.assign(p=Aop.passengers.fillna(0) + (Aop.category == "International") * 1e9) \
        .sort_values("p").drop_duplicates("hex", keep="last").set_index("hex")
    H["airport_pax"] = Aop.groupby("hex").passengers.sum(min_count=1).reindex(hids)

    # ---------------- universities
    U = build_universities(F.assign(name=F.name), munis)
    # Lumbini Buddhist University: OSM name match hits a Kathmandu-valley office; the university's seat is
    # Lumbini, Rupandehi (lbu.edu.np). Use the Lumbini Sanskritik municipality centroid instead.
    lbu = U.name.str.contains("Lumbini Buddhist", case=False, na=False)
    if lbu.any():
        lm = munis[munis.name.str.contains("Lumbini Sanskritik", case=False, na=False)]
        if len(lm):
            U.loc[lbu, ["lon", "lat", "osm"]] = [float(lm.lon.iloc[0]), float(lm.lat.iloc[0]), None]
            U.loc[lbu, "location_approx"] = True
    U["hex"] = [L.point_to_hex(a, b) if a is not None and not pd.isna(a) else None for a, b in zip(U.lon, U.lat)]
    H["univ_enrollment"] = U.groupby("hex").enrollment.sum(min_count=1).reindex(hids)

    # ---------------- border crossings & dry ports
    import shapely
    from shapely.ops import unary_union
    g, _ = L._polys(2)
    border = unary_union(g.geometry.values).boundary
    BC = F[F.kind == "border_control"].copy()
    BC["border_km"] = [shapely.distance(shapely.Point(a, b), border) * 111 for a, b in zip(BC.lon, BC.lat)]
    BC = BC[BC.border_km <= 3]
    # de-duplicate (several gates of one crossing): keep one per 1.5 km cluster, prefer named
    BC = BC.sort_values("name", na_position="last")
    keep, kept_xy = [], []
    for i, r in BC.iterrows():
        if all(math.hypot((r.lon - x) * 98, (r.lat - y) * 111) > 1.5 for x, y in kept_xy):
            keep.append(i); kept_xy.append((r.lon, r.lat))
    BC = BC.loc[keep]
    DP = F[F.kind == "dry_port"].copy()
    H["border_crossing"] = BC.groupby("hex").size().reindex(hids).fillna(0).astype(int) > 0
    H["n_dry_ports"] = DP.groupby("hex").size().reindex(hids).fillna(0).astype(int)

    # ---------------- travel times
    city = munis[munis.type_code.isin([1, 2])]
    srcs = {"city": [L.point_to_hex(a, b) for a, b in zip(city.lon, city.lat)],
            "hospital": list(F[F.kind == "hospital"].hex),
            "airport": list(Aop.hex)}
    TT, speed = travel_times(hexes, H, srcs)
    H["speed_kmh"] = speed
    for k in TT:
        H["tt_" + k + "_h"] = np.round(TT[k], 1)

    # ---------------- Civ fields
    def route(r):
        if r.km_rail > 0.5: return "Railroad"
        if r.km_trunk + r.km_primary >= 1: return "Industrial Road"
        if r.km_secondary + r.km_tertiary >= 1: return "Classical Road"
        if r.km_local + r.km_track >= 1: return "Ancient Road"
        if r.km_trail >= 1: return "Trail"
        return None
    H["civ_route"] = H.apply(route, axis=1)
    H["road_density"] = H.road_km / area.reindex(hids).clip(lower=1)
    H["best_road"] = H.apply(lambda r: next((c for c in ROAD if r["km_" + c] >= 0.5), None), axis=1)
    H["highway_ref"] = href.reindex(hids)
    H["nearest_highway"] = near_ref

    # ---------------- write layer
    FIELDS = {
        "road_km": ("Road length (motorable)", "km", "OSM highway=motorway..track (trunk, primary, secondary, tertiary, unclassified/residential/service, track) length in the hex", OSM),
        "km_trunk": ("National highway (trunk) km", "km", "OSM highway=motorway/trunk(+_link)", OSM),
        "km_primary": ("Primary road km", "km", "OSM highway=primary(+_link)", OSM),
        "km_secondary": ("Secondary road km", "km", "OSM highway=secondary(+_link)", OSM),
        "km_tertiary": ("Tertiary road km", "km", "OSM highway=tertiary(+_link)", OSM),
        "km_local": ("Local road km", "km", "OSM highway=unclassified/residential/living_street/service/road", OSM),
        "km_track": ("Track km", "km", "OSM highway=track (mostly earthen rural roads)", OSM),
        "km_trail": ("Trail / footpath km", "km", "OSM highway=path/footway/bridleway/steps/pedestrian", OSM),
        "road_density": ("Road density", "km/km²", "derived: road_km / hex area inside Nepal", OSM),
        "best_road": ("Best road class", "", "highest OSM road class with >= 0.5 km in the hex", OSM),
        "highway_ref": ("Main highway", "", "ref (e.g. NH01) or name of the trunk/primary road with most km in the hex", OSM),
        "nearest_highway": ("Nearest highway", "", "ref or name of the trunk/primary road nearest the hex centre", OSM),
        "dist_highway_km": ("Distance to highway", "km", "straight-line distance from hex centre to the nearest OSM trunk/primary road", OSM),
        "km_rail": ("Railway km (operating)", "km", "OSM railway=rail/narrow_gauge/light_rail (Janakpur-Jaynagar, Raxaul-Sirsiya ICD line)", OSM),
        "km_rail_uc": ("Railway km (construction/disused)", "km", "OSM railway=construction/disused", OSM),
        "km_power_line": ("Transmission line km", "km", "OSM power=line/cable length", OSM),
        "km_power_minor_line": ("Distribution line km", "km", "OSM power=minor_line length (very incomplete in OSM)", OSM),
        "tx_max_kv": ("Max line voltage", "kV", "highest voltage tag of OSM power lines in the hex", OSM),
        "n_substations": ("Substations", "count", "OSM power=substation", OSM),
        "hydro_mw": ("Hydropower capacity (operating)", "MW", "derived: Wikipedia operating hydro list (NEA/DoED/IPPAN) placed at matched OSM plant, else municipality centroid of listed location; plus OSM-only hydro plants with capacity tags. Plants with only a district-level location are excluded here (see district table)", W_POWER),
        "n_hydro": ("Hydropower plants", "count", "operating plants located as in hydro_mw", W_POWER),
        "hydro_mw_uc": ("Hydropower under construction", "MW", "derived: Wikipedia under-construction table, located only via municipality centroid", W_POWER),
        "solar_mw": ("Solar capacity (operating)", "MW", "Wikipedia operating solar list + OSM solar plants with capacity", W_POWER),
        "n_hospital": ("Hospitals", "count", "OSM amenity/healthcare=hospital", OSM),
        "n_health_post": ("Health posts & clinics", "count", "OSM amenity=clinic/doctors, healthcare=clinic/centre/health_post/doctor", OSM),
        "n_pharmacy": ("Pharmacies", "count", "OSM amenity=pharmacy", OSM),
        "n_school": ("Schools", "count", "OSM amenity=school", OSM),
        "n_college": ("Colleges", "count", "OSM amenity=college (incl. university campuses tagged as college)", OSM),
        "n_university": ("University campuses", "count", "OSM amenity=university", OSM),
        "univ_enrollment": ("University students (HQ)", "students", "Wikipedia/UGC student enrollment credited to the university headquarters hex", W_UNI),
        "n_bank": ("Banks", "count", "OSM amenity=bank (branches)", OSM),
        "n_atm": ("ATMs", "count", "OSM amenity=atm", OSM),
        "n_fuel": ("Fuel stations", "count", "OSM amenity=fuel", OSM),
        "n_comm_tower": ("Telecom towers", "count", "OSM man_made=mast/tower with tower:type=communication (very incomplete)", OSM),
        "n_bus_station": ("Bus parks", "count", "OSM amenity=bus_station", OSM),
        "n_rail_station": ("Railway stations", "count", "OSM railway=station/halt", OSM),
        "n_helipad": ("Helipads", "count", "OSM aeroway=helipad/heliport", OSM),
        "n_airports": ("Airports (operational)", "count", "CAAN airports listed as operational on Wikipedia", W_AIR),
        "n_airstrips_osm": ("Other airstrips", "count", "OSM aerodromes not in the Wikipedia/CAAN list (STOL strips, closed fields)", OSM),
        "airport_pax": ("Airport passengers", "passengers/yr", "Total passengers 2024 (only the 3 international airports have figures)", W_AIR),
        "border_crossing": ("Border crossing", "bool", "OSM barrier=border_control within 3 km of the national boundary", OSM),
        "n_dry_ports": ("Dry ports / ICDs", "count", "OSM features named dry port / ICD / customs", OSM),
        "speed_kmh": ("Travel speed", "km/h", "derived: 40 (>=2 km trunk/primary), 30 (>=2 km secondary/tertiary), 20 (>=3 km local/track), 12 (any road), else walking speed by Tobler's function on mean slope; 0.5 for impassable mountains", OSM),
        "tt_city_h": ("Travel time to city", "hours", "derived: hex-graph Dijkstra over speed_kmh to the nearest metropolitan/sub-metropolitan city (17)", OSM),
        "tt_hospital_h": ("Travel time to hospital", "hours", "derived: hex-graph Dijkstra over speed_kmh to the nearest OSM hospital", OSM),
        "tt_airport_h": ("Travel time to airport", "hours", "derived: hex-graph Dijkstra over speed_kmh to the nearest operational CAAN airport", OSM),
        "civ_route": ("Civ route", "", "derived: Railroad (rail) > Industrial Road (trunk/primary >= 1 km) > Classical Road (secondary/tertiary) > Ancient Road (local/track) > Trail", OSM),
    }
    FIELDS = {k: v for k, v in FIELDS.items() if k in H.columns}
    rnd = {"count": 0}
    hexout = {}
    for h, r in H.iterrows():
        d = {}
        for k, (lab, unit, desc, src) in FIELDS.items():
            v = r[k]
            if v is None or (isinstance(v, float) and np.isnan(v)):
                continue
            if isinstance(v, (bool, np.bool_)):
                if v: d[k] = True
                continue
            if isinstance(v, str):
                d[k] = v; continue
            if unit == "count" or k in ("univ_enrollment", "airport_pax"):
                if v: d[k] = int(v)
                continue
            v = round(float(v), 2 if k == "road_density" else 1)
            if v or k.startswith("tt_") or k in ("dist_highway_km", "speed_kmh"):
                d[k] = v
        hexout[h] = d
    layer = {"source_ids": [s["id"] for s in SOURCES],
             "fields": {k: {"label": v[0], "unit": v[1], "description": v[2], "source_id": v[3]} for k, v in FIELDS.items()},
             "hexes": hexout}
    os.makedirs(os.path.dirname(OUT_LAYER), exist_ok=True)
    with open(OUT_LAYER, "w", encoding="utf-8") as f:
        json.dump(layer, f, ensure_ascii=False, separators=(",", ":"))

    # ---------------- points
    pts = []

    def add(pid, name, typ, lon, lat, props):
        loc = L.locate(lon, lat)
        props = {k: (None if isinstance(v, float) and np.isnan(v) else (int(v) if isinstance(v, (np.integer,)) else v))
                 for k, v in props.items() if v is not None and not (isinstance(v, float) and np.isnan(v))}
        pts.append({"id": pid, "name": name, "type": typ, "lon": round(float(lon), 5), "lat": round(float(lat), 5),
                    "hex": loc["hex"], "district_code": loc["district_code"], "props": props})
    for _, r in A.iterrows():
        add(f"airport_{(r.icao or r.iata or L.norm(r['name']).replace(' ', '_'))}".lower(), r["name"], "airport", r.lon, r.lat,
            dict(icao=r.icao, iata=r.iata, city=r.city, category=r.category, operational=bool(r.operational),
                 runway=r.runway, passengers=r.passengers, passengers_year=r.passengers_year, source=W_AIR))
    for _, r in AX.iterrows():
        add(f"airstrip_{r.osm}", r["name"], "airstrip", r.lon, r.lat, dict(icao=r.icao, source=OSM, osm=r.osm))
    for _, r in W[W.lon.notna()].iterrows():
        typ = {"hydro": "hydro_plant", "solar": "solar_plant", "thermal": "thermal_plant", "cogeneration": "thermal_plant"}[r.kind]
        add(f"{typ}_{re.sub(r'[^a-z0-9]+', '_', r['name'].lower()).strip('_')}", r["name"], typ, r.lon, r.lat,
            dict(capacity_mw=r.mw, status=r.status, commissioned=r.year, owner=r.owner, location=r.location,
                 location_approx=bool(r.location_approx), location_source=r.loc_source, wiki=r.wiki_title, osm=r.osm,
                 source=W_POWER))
    for _, r in extra.iterrows():
        typ = "hydro_plant" if r.source == "hydro" else "solar_plant"
        add(f"{typ}_{r.osm}", r["name"], typ, r.lon, r.lat, dict(capacity_mw=round(r.cap_mw, 2), status="operating?",
                                                                  osm=r.osm, source=OSM, note="OSM only, not in Wikipedia list"))
    for _, r in U[U.lon.notna()].iterrows():
        add(f"university_{str(r.acronym).lower() if isinstance(r.acronym, str) else L.norm(r['name']).replace(' ', '_')}",
            r["name"], "university", r.lon, r.lat,
            dict(acronym=r.acronym if isinstance(r.acronym, str) else None, established=r.established, enrollment=r.enrollment,
                 constituent_campuses=r.campuses, location=r.location, location_approx=bool(r.location_approx), source=W_UNI))
    for kind, typ in [("hospital", "hospital"), ("college", "college"), ("university", "campus"), ("substation", "substation"),
                      ("rail_station", "rail_station"), ("dry_port", "dry_port")]:
        for _, r in F[F.kind == kind].iterrows():
            t = r.tags
            if typ in ("college", "campus") and not r["name"]:
                continue
            props = dict(osm=r.osm, source=OSM, operator=t.get("operator"), operator_type=t.get("operator:type"))
            if typ == "hospital":
                props["beds"] = num(t.get("beds"))
            if typ == "substation":
                props["voltage_kv"] = kv(t.get("voltage"))
            add(f"{typ}_{r.osm}", r["name"] or {"hospital": "Hospital", "substation": "Substation"}.get(typ, typ),
                typ, r.lon, r.lat, props)
    for _, r in BC.iterrows():
        add(f"border_{r.osm}", r["name"] or "Border crossing", "border_crossing", r.lon, r.lat,
            dict(osm=r.osm, source=OSM, border_km=round(r.border_km, 2)))
    os.makedirs(os.path.dirname(OUT_PTS), exist_ok=True)
    with open(OUT_PTS, "w", encoding="utf-8") as f:
        json.dump(pts, f, ensure_ascii=False, separators=(",", ":"))
    print("points:", Counter(p["type"] for p in pts))

    # ---------------- district table
    D = dists[["district_code", "name", "area_km2"]].rename(columns={"name": "district_name"}).set_index("district_code")
    lk = seg.groupby(["district", "cls"], observed=True).len_km.sum().unstack(fill_value=0)
    for c in ROAD + ["trail", "rail", "power_line"]:
        D["km_" + c] = lk[c].reindex(D.index).fillna(0).round(1) if c in lk else 0
    D["road_km"] = D[["km_" + c for c in ROAD]].sum(axis=1).round(1)
    D["road_density"] = (D.road_km / D.area_km2).round(3)
    D["paved_class_km"] = D[["km_trunk", "km_primary", "km_secondary", "km_tertiary"]].sum(axis=1).round(1)
    dc = F.groupby(["district_code", "kind"]).size().unstack(fill_value=0)
    for k in ["hospital", "health_post", "pharmacy", "school", "college", "university", "bank", "atm", "fuel",
              "comm_tower", "helipad", "substation", "bus_station", "rail_station"]:
        D["n_" + k] = dc[k].reindex(D.index).fillna(0).astype(int) if k in dc else 0
    for kind, st, col in [("hydro", "operating", "hydro_mw"), ("hydro", "under_construction", "hydro_mw_uc"),
                          ("solar", "operating", "solar_mw")]:
        s = W[(W.kind == kind) & (W.status == st)]
        D[col] = s.groupby("district_code").mw.sum().reindex(D.index).fillna(0).round(2)
        if col == "hydro_mw":
            D["n_hydro"] = s.groupby("district_code").size().reindex(D.index).fillna(0).astype(int)
    A["district_code"] = [L.district_of(a, b) for a, b in zip(A.lon, A.lat)]
    D["n_airports"] = A[A.operational].groupby("district_code").size().reindex(D.index).fillna(0).astype(int)
    D["airport_pax"] = A.groupby("district_code").passengers.sum(min_count=1).reindex(D.index)
    U["district_code"] = [L.district_of(a, b) if a is not None and not pd.isna(a) else None for a, b in zip(U.lon, U.lat)]
    D["univ_enrollment"] = U.groupby("district_code").enrollment.sum(min_count=1).reindex(D.index)
    D["n_border_crossings"] = BC.groupby("district_code").size().reindex(D.index).fillna(0).astype(int)
    # area-weighted mean travel times over hexes
    acc = defaultdict(lambda: np.zeros(4))
    for h in hexes:
        r = H.loc[h["id"]]
        for d, s in h["district_shares"].items():
            w = s * h["area_km2"]
            acc[d] += np.array([w, w * r.tt_city_h, w * r.tt_hospital_h, w * r.tt_airport_h])
    for j, k in enumerate(["tt_city_h", "tt_hospital_h", "tt_airport_h"], start=1):
        D[k + "_mean"] = pd.Series({d: a[j] / a[0] for d, a in acc.items()}).reindex(D.index).round(1)
    # optional per-capita if a population table exists
    pop_path = os.path.join(ROOT, "data", "tables", "population_districts.csv")
    if os.path.exists(pop_path):
        P = pd.read_csv(pop_path, dtype={"district_code": str}).set_index("district_code")
        pc = next((c for c in P.columns if c.startswith("pop") and "2021" in c), None) or \
             next((c for c in P.columns if c.startswith("pop")), None)
        if pc:
            pop = P[pc].reindex(D.index)
            print(f"population check ({pc}): total {pop.sum():,.0f}")
            D["hospitals_per_100k"] = (D.n_hospital / pop * 1e5).round(2)
            D["schools_per_10k"] = (D.n_school / pop * 1e4).round(2)
            D["road_km_per_1k"] = (D.road_km / pop * 1e3).round(3)
    D = D.reset_index()
    os.makedirs(os.path.dirname(OUT_DIST), exist_ok=True)
    D.to_csv(OUT_DIST, index=False)

    # ---------------- municipality table
    M = munis[["muni_code", "name", "type", "district_code", "area_km2"]].rename(columns={"name": "muni_name"}).set_index("muni_code")
    mk = seg[seg.cls.isin(ROAD)].groupby("muni").len_km.sum()
    M["road_km"] = mk.reindex(M.index).fillna(0).round(1)
    M["km_trunk_primary"] = seg[seg.cls.isin(["trunk", "primary"])].groupby("muni").len_km.sum().reindex(M.index).fillna(0).round(1)
    M["road_density"] = (M.road_km / M.area_km2.clip(lower=0.1)).round(3)
    mc = F.groupby(["muni", "kind"]).size().unstack(fill_value=0)
    for k in ["hospital", "health_post", "school", "college", "university", "bank", "atm", "fuel", "comm_tower"]:
        M["n_" + k] = mc[k].reindex(M.index).fillna(0).astype(int) if k in mc else 0
    M["hydro_mw"] = W[(W.kind == "hydro") & (W.status == "operating")].groupby("muni_code").mw.sum().reindex(M.index).fillna(0).round(2)
    M = M.reset_index()
    M.to_csv(OUT_MUNI, index=False)

    # ---------------- sources
    os.makedirs(os.path.dirname(OUT_SRC), exist_ok=True)
    with open(OUT_SRC, "w", encoding="utf-8") as f:
        json.dump(SOURCES, f, ensure_ascii=False, indent=1)

    # ---------------- validation
    print("\n=== validation ===")
    print("districts in table:", len(D), "| missing from admin:", set(dists.district_code) - set(D.district_code))
    print("districts with 0 road km:", list(D[D.road_km == 0].district_name))
    print("national totals: road km %.0f (trunk %.0f, primary %.0f, secondary %.0f, tertiary %.0f, local %.0f, track %.0f), trail %.0f, rail %.0f, power line %.0f"
          % tuple([D.road_km.sum()] + [D["km_" + c].sum() for c in ROAD] + [D.km_trail.sum(), D.km_rail.sum(), D.km_power_line.sum()]))
    print("hydro operating MW (wiki): %.1f in table, %.1f assigned to districts, %.1f placed on hexes"
          % (W[(W.kind == 'hydro') & (W.status == 'operating')].mw.sum(), D.hydro_mw.sum(), H.hydro_mw.sum()))
    unl = W[(W.kind == "hydro") & (W.status == "operating") & W.district_code.isna()]
    print("hydro operating plants with no district:", len(unl), list(unl.name)[:15])
    print("counts:", {c: int(D[c].sum()) for c in D.columns if c.startswith("n_")})
    print("layer size %.2f MB, points %.2f MB" % (os.path.getsize(OUT_LAYER) / 1e6, os.path.getsize(OUT_PTS) / 1e6))


if __name__ == "__main__":
    main()
