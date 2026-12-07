"""
hazards.py -- Nepal Civ "hazards" domain: earthquakes, floods, landslides, GLOF and the disaster record.

    python pipeline/hazards_download.py      # raw data -> data/raw/hazards/ (BIPAD, USGS ComCat + ShakeMaps)
    python pipeline/hazards.py               # ~1-2 min

Inputs (data/raw/hazards/, fetched by hazards_download.py or by hand, see data/sources/hazards.json):
  bipad/incidents.jsonl.gz, bipad/hazards.json      BIPAD Portal incident API (2011-2026, 65k incidents)
  usgs/comcat_m4.5.csv                              USGS ComCat catalogue, M>=4.5, 1900-2026
  usgs/shakemap_{gorkha2015,dolakha2015,jajarkot2023}.xml.zip   USGS ShakeMap grids
  hdx/moha_sheet.csv                                MoHA/NEOC official 2015 casualties & damage by district
  hdx/npl_admpop_adm2_2023.csv                      HDX COD-PS district population 2023 (rate denominators)
  nasa/lhasa_susceptibility_2023.tif                NASA global landslide susceptibility (1 km, classes 1-5)
  jrc/ID19{1,2}_N{40,30}_E80_RP100_depth.tif        JRC/Copernicus GloFAS river flood hazard, 1-in-100-yr depth (90 m)

Outputs:
  data/layers/hazards.json            per-hex fields (see FIELDS below)
  data/tables/hazards_districts.csv   77 districts
  data/tables/hazards_municipalities.csv  BIPAD record by local level (753 + PA polygons with incidents)
  data/points/hazards.json            M>=5 earthquakes, deadly BIPAD incidents (>=5 dead), ShakeMap epicentres,
                                      ICIMOD potentially dangerous glacial lakes
  data/sources/hazards.json

BIPAD window: incidents dated 2011-01-01 .. 2025-12-31 (15 full years); 2026 is partial and excluded.
BIPAD hazard groups follow BIPAD's own hazard list; "natural" = BIPAD hazard type "natural" (note BIPAD counts
structure fires and animal incidents as natural). Earthquakes are kept out of the BIPAD totals because the
2015 earthquake losses are entered as one district-total record pinned to a single ward; earthquake impact
comes from MoHA (2015) and BIPAD's 2023-11-03 records (Jajarkot) instead.
"""
import os, sys, json, gzip, zipfile, io, re, math
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookup as L

ROOT = L.ROOT
RAW = os.path.join(ROOT, "data", "raw", "hazards")
OUT_L = os.path.join(ROOT, "data", "layers"); OUT_T = os.path.join(ROOT, "data", "tables")
OUT_P = os.path.join(ROOT, "data", "points"); OUT_S = os.path.join(ROOT, "data", "sources")
for d in (OUT_L, OUT_T, OUT_P, OUT_S):
    os.makedirs(d, exist_ok=True)

Y0, Y1 = 2011, 2025
NYEARS = Y1 - Y0 + 1

HEXES = L.load_hexes()
HIDX = L.hex_index()
HIDS = [h["id"] for h in HEXES]
DIST = L.districts()
DCODES = DIST.district_code.tolist()


# ------------------------------------------------------------------ helpers
def to_hex(lon, lat):
    """Vectorised lookup.point_to_hex (same LAEA + flat-top axial rounding). Returns array of ids or None."""
    from pyproj import Transformer
    tf = Transformer.from_crs("EPSG:4326", L.GRID_CRS, always_xy=True)
    x, y = tf.transform(np.asarray(lon, float), np.asarray(lat, float))
    R = L.HEX_R
    qf = (2.0 / 3.0 * x) / R
    rf = (-1.0 / 3.0 * x + math.sqrt(3) / 3.0 * y) / R
    sf = -qf - rf
    q, r, s = np.round(qf), np.round(rf), np.round(sf)
    dq, dr, ds = abs(q - qf), abs(r - rf), abs(s - sf)
    a = (dq > dr) & (dq > ds)
    b = ~a & (dr > ds)
    q = np.where(a, -r - s, q)
    r = np.where(b, -q - s, r)
    ids = np.array([f"{int(a)}_{int(b)}" for a, b in zip(q, r)], dtype=object)
    ok = np.array([i in HIDX for i in ids])
    ids[~ok] = None
    return ids


def to_admin(lon, lat, level=3, tol_km=2.0):
    """Vectorised point-in-polygon on the full-res HDX polygons (level 2 district, 3 muni). Nearest within tol."""
    import geopandas as gpd
    g, _ = L._polys(level)
    pts = gpd.GeoDataFrame({"i": np.arange(len(lon))}, geometry=gpd.points_from_xy(lon, lat), crs=g.crs)
    j = gpd.sjoin(pts, g, how="left", predicate="intersects").drop_duplicates("i").set_index("i")["code"]
    out = np.array(j.reindex(range(len(lon))).astype(object).values, dtype=object)
    miss = pd.isna(out)
    if miss.any():
        pm = pts[miss]
        nn = gpd.sjoin_nearest(pm, g, how="left", max_distance=tol_km / 111.0).drop_duplicates("i").set_index("i")["code"]
        out[np.where(miss)[0]] = nn.reindex(pm.i.values).values
    out = np.array([None if (v is None or (isinstance(v, float) and np.isnan(v))) else v for v in out], dtype=object)
    return out


def rnd(v, n=2):
    if v is None or (isinstance(v, float) and (np.isnan(v) or np.isinf(v))):
        return None
    return round(float(v), n)


def pct_rank(s):
    return s.rank(pct=True, method="average")


FIELDS = {}
LAYER = {h: {} for h in HIDS}


def add_field(name, label, unit, desc, src, values, nd=2):
    """values: dict hex -> value (missing = no data)"""
    FIELDS[name] = {"label": label, "unit": unit, "description": desc, "source_id": src}
    for h, v in values.items():
        if h in LAYER and v is not None:
            if isinstance(v, (float, np.floating)):
                v = rnd(v, nd)
                if v is None:
                    continue
            elif isinstance(v, (np.integer,)):
                v = int(v)
            LAYER[h][name] = v


# ------------------------------------------------------------------ 1. ShakeMaps
def read_shakemap(key):
    z = zipfile.ZipFile(os.path.join(RAW, "usgs", f"shakemap_{key}.xml.zip"))
    txt = z.open(z.namelist()[0]).read().decode("utf-8")
    names = re.findall(r'<grid_field index="(\d+)" name="(\w+)"', txt)
    cols = [n for _, n in sorted(names, key=lambda t: int(t[0]))]
    body = txt.split("<grid_data>")[1].split("</grid_data>")[0]
    arr = np.loadtxt(io.StringIO(body))
    df = pd.DataFrame(arr, columns=cols)
    return df[(df.LON > 79.9) & (df.LON < 88.3) & (df.LAT > 26.2) & (df.LAT < 30.6)]


SHAKE_EVENTS = json.load(open(os.path.join(RAW, "usgs", "shakemap_events.json")))


def shakemaps():
    out = {}
    for key, lab in [("gorkha2015", "Gorkha M7.8 (25 Apr 2015)"), ("dolakha2015", "Dolakha M7.3 aftershock (12 May 2015)"),
                     ("jajarkot2023", "Jajarkot M5.7 (3 Nov 2023)")]:
        df = read_shakemap(key)
        df["hex"] = to_hex(df.LON.values, df.LAT.values)
        g = df.dropna(subset=["hex"]).groupby("hex")
        mmax, pga = g.MMI.max(), g.PGA.max()
        ev = SHAKE_EVENTS[key]
        f = f"mmi_{key}"
        add_field(f, f"Shaking {lab}", "MMI",
                  f"Maximum USGS ShakeMap Modified Mercalli Intensity over ShakeMap grid nodes in the hex, event {ev['eventid']} "
                  f"(M{ev['mag']}). Hexes outside the ShakeMap extent have no value.", "usgs_shakemap",
                  mmax.to_dict(), 1)
        if key == "gorkha2015":
            add_field("pga_gorkha2015", "Peak ground acceleration, Gorkha 2015", "%g",
                      "Maximum ShakeMap PGA (percent of g) over grid nodes in the hex, event us20002926.", "usgs_shakemap",
                      pga.to_dict(), 1)
        out[key] = mmax
        print(f"  shakemap {key}: {len(df)} nodes, {len(mmax)} hexes, MMI max {mmax.max():.1f}")
    return out


# ------------------------------------------------------------------ 2. ComCat
def comcat():
    df = pd.read_csv(os.path.join(RAW, "usgs", "comcat_m4.5.csv"))
    df = df[df.type == "earthquake"].copy()
    df["hex"] = to_hex(df.longitude.values, df.latitude.values)
    df["district_code"] = to_admin(df.longitude.values, df.latitude.values, level=2, tol_km=2)
    m5 = df[df.mag >= 5].copy()
    # per hex: epicentres in hex, and M>=5 within 50 km of the hex centre
    from pyproj import Transformer
    tf = Transformer.from_crs("EPSG:4326", L.GRID_CRS, always_xy=True)
    ex, ey = tf.transform(m5.longitude.values, m5.latitude.values)
    hx, hy = tf.transform([h["lon"] for h in HEXES], [h["lat"] for h in HEXES])
    hx, hy = np.array(hx), np.array(hy)
    D = np.hypot(hx[:, None] - ex[None, :], hy[:, None] - ey[None, :]) / 1000.0
    near = D <= 50
    mags = m5.mag.values
    n50 = near.sum(1)
    mx50 = np.where(near, mags[None, :], np.nan)
    with np.errstate(all="ignore"):
        mx50 = np.nanmax(mx50, axis=1)
    cnt_in = m5.dropna(subset=["hex"]).groupby("hex").size()
    add_field("quakes_m5", "M5+ earthquakes (epicentre in hex)", "count",
              "Number of USGS ComCat earthquakes of magnitude 5.0 or more, 1900-2026, with the epicentre inside the hex.",
              "usgs_comcat", {h: int(cnt_in.get(h, 0)) for h in HIDS})
    add_field("quakes_m5_50km", "M5+ earthquakes within 50 km", "count",
              "Number of USGS ComCat M>=5.0 epicentres (1900-2026) within 50 km of the hex centre.",
              "usgs_comcat", {h: int(n) for h, n in zip(HIDS, n50)})
    add_field("quake_maxmag_50km", "Largest earthquake within 50 km", "Mw",
              "Largest USGS ComCat magnitude (1900-2026) with an epicentre within 50 km of the hex centre (none if no M>=5).",
              "usgs_comcat", {h: (None if np.isnan(m) else float(m)) for h, m in zip(HIDS, mx50)}, 1)
    print(f"  comcat: {len(df)} M4.5+ events in bbox, {len(m5)} M5+, {m5.district_code.notna().sum()} M5+ inside Nepal")
    return df


# ------------------------------------------------------------------ 3. LHASA landslide susceptibility
def lhasa():
    import rasterio
    from rasterio.windows import from_bounds
    with rasterio.open(os.path.join(RAW, "nasa", "lhasa_susceptibility_2023.tif")) as src:
        w = from_bounds(79.9, 26.2, 88.3, 30.6, src.transform).round_offsets().round_lengths()
        a = src.read(1, window=w).astype(float)
        t = src.window_transform(w)
    rows, cols = np.indices(a.shape)
    lon = t.c + (cols + 0.5) * t.a
    lat = t.f + (rows + 0.5) * t.e
    v = a.ravel(); ok = (v >= 1) & (v <= 5)
    df = pd.DataFrame({"lon": lon.ravel()[ok], "lat": lat.ravel()[ok], "v": v[ok]})
    df["hex"] = to_hex(df.lon.values, df.lat.values)
    g = df.dropna(subset=["hex"]).groupby("hex").v
    mean = g.mean(); hi = g.apply(lambda s: (s >= 4).mean())
    add_field("landslide_susc", "Landslide susceptibility", "class 1-5",
              "Mean NASA global landslide susceptibility class (1 very low .. 5 very high; 1 km cells, Stanley & Kirschbaum "
              "method, 2023 release) over cells in the hex.", "nasa_lhasa_susc", mean.to_dict(), 2)
    add_field("landslide_high_frac", "Share of high/very-high landslide susceptibility", "fraction 0-1",
              "Share of 1 km cells in the hex in NASA susceptibility class 4 (high) or 5 (very high).",
              "nasa_lhasa_susc", hi.to_dict(), 2)
    print(f"  lhasa: {len(mean)} hexes, mean class {mean.mean():.2f}")
    return mean, hi


# ------------------------------------------------------------------ 4. JRC flood hazard (RP100)
def jrc_flood():
    import rasterio
    from rasterio.windows import from_bounds
    fl_area, dep_sum = {}, {}
    for f, (b, t_) in [("ID192_N30_E80_RP100_depth.tif", (26.2, 30.0054)), ("ID191_N40_E80_RP100_depth.tif", (30.0054, 30.6))]:
        with rasterio.open(os.path.join(RAW, "jrc", f)) as src:
            w = from_bounds(79.98, b, 88.3, t_, src.transform).round_offsets().round_lengths()
            a = src.read(1, window=w)
            t = src.window_transform(w)
        r, c = np.nonzero((a > 0) & (a < 1000))
        if not len(r):
            continue
        lon = t.c + (c + 0.5) * t.a; lat = t.f + (r + 0.5) * t.e
        dep = a[r, c].astype(float)
        cell_km2 = (abs(t.a) * 111.32) * (abs(t.e) * 110.57) * np.cos(np.radians(lat))
        hx = to_hex(lon, lat)
        df = pd.DataFrame({"hex": hx, "a": cell_km2, "d": dep * cell_km2}).dropna(subset=["hex"])
        g = df.groupby("hex").sum()
        for h, row in g.iterrows():
            fl_area[h] = fl_area.get(h, 0) + row.a; dep_sum[h] = dep_sum.get(h, 0) + row.d
        print(f"  jrc {f}: {len(r)} flooded cells")
    frac = {h: min(1.0, fl_area.get(h, 0) / max(HIDX[h]["area_km2"], 1e-6)) for h in HIDS}
    dmean = {h: dep_sum[h] / fl_area[h] for h in fl_area if fl_area[h] > 0}
    add_field("flood_rp100_frac", "Flood-prone share (1-in-100-yr river flood)", "fraction 0-1",
              "Share of the hex's Nepal area inundated in the JRC/Copernicus GloFAS global river flood hazard map for a "
              "100-year return period (90 m, v2.1). River floods only; flash floods and pluvial flooding are not modelled.",
              "jrc_glofas_flood_hazard", frac, 3)
    add_field("flood_rp100_depth", "Mean 1-in-100-yr flood depth", "m",
              "Mean water depth over the inundated cells of the hex, JRC GloFAS 100-year river flood map.",
              "jrc_glofas_flood_hazard", dmean, 2)
    s = pd.Series(frac)
    print(f"  jrc: flooded area {sum(fl_area.values()):.0f} km2 in {int((s > 0).sum())} hexes")
    return s


# ------------------------------------------------------------------ 5. BIPAD incidents
GROUPS = {
    "flood": ["Flood", "Heavy Rainfall", "Inundation", "Rainfall"],
    "landslide": ["Landslide", "Soil Erosion"],
    "lightning": ["Thunderbolt"],
    "fire": ["Fire", "Forest Fire"],
    "storm": ["Wind Storm", "Storm", "Hailstorm", "Snow Storm"],
    "cold": ["Cold Wave"],
    "avalanche": ["Avalanche"],
    "glof": ["Glacial lake outburst"],
    "earthquake": ["Earthquake"],
}


def bipad():
    hz = json.load(open(os.path.join(RAW, "bipad", "hazards.json"), encoding="utf-8"))
    title = {h["id"]: h["title"] for h in hz}; htype = {h["id"]: h["type"] for h in hz}
    grp_of = {t: g for g, ts in GROUPS.items() for t in ts}
    recs = []
    with gzip.open(os.path.join(RAW, "bipad", "incidents.jsonl.gz"), "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            pt = r.get("pt") or r.get("wc")
            if not pt or not r.get("on"):
                continue
            lo = r.get("loss") or {}
            recs.append({"id": r["id"], "title": r["title"], "date": r["on"][:10], "year": int(r["on"][:4]),
                         "hazard": title.get(r["hz"], "Unknown"), "natural": htype.get(r["hz"]) == "natural",
                         "lon": pt[0], "lat": pt[1],
                         "dead": lo.get("peopleDeathCount") or 0, "missing": lo.get("peopleMissingCount") or 0,
                         "injured": lo.get("peopleInjuredCount") or 0,
                         "houses_destroyed": lo.get("infrastructureDestroyedHouseCount") or 0,
                         "houses_damaged": lo.get("infrastructureAffectedHouseCount") or 0,
                         "families_affected": lo.get("familyAffectedCount") or 0,
                         "loss_npr": lo.get("estimatedLoss") or 0})
    df = pd.DataFrame(recs)
    df["group"] = df.hazard.map(grp_of).fillna(pd.Series(np.where(df.natural, "other_natural", "non_natural"), index=df.index))
    df["muni_code"] = to_admin(df.lon.values, df.lat.values, level=3, tol_km=3)
    df["district_code"] = df.muni_code.map(lambda m: m[:6] if isinstance(m, str) else None)
    df["hex"] = to_hex(df.lon.values, df.lat.values)
    print(f"  bipad: {len(df)} incidents, {df.district_code.isna().sum()} not located in Nepal, "
          f"{df.hex.isna().sum()} outside hex grid")
    return df


def bipad_window(df):
    return df[(df.year >= Y0) & (df.year <= Y1) & df.natural & (df.group != "earthquake")]


def bipad_hex_fields(df):
    w = bipad_window(df).dropna(subset=["hex"])
    g = w.groupby("hex")
    src = "bipad_incidents"
    span = f"{Y0}-{Y1}"
    add_field("disaster_incidents", f"Disaster incidents {span}", "count",
              f"BIPAD Portal natural-hazard incidents located in the hex, {span} (BIPAD 'natural' hazards excluding "
              "earthquakes; includes structure fires and wildlife incidents as BIPAD classifies them).",
              src, {h: int(v) for h, v in g.size().items()})
    add_field("disaster_deaths", f"Disaster deaths {span}", "people",
              f"Deaths plus missing people in BIPAD natural-hazard incidents (excluding earthquakes) located in the hex, {span}.",
              src, {h: int(v) for h, v in (g.dead.sum() + g.missing.sum()).items()})
    for grp, lab in [("landslide", "Landslides"), ("flood", "Floods & heavy rain"), ("lightning", "Lightning strikes"),
                     ("fire", "Fires")]:
        s = w[w.group == grp].groupby("hex").size()
        add_field(f"incidents_{grp}", f"{lab} {span}", "count",
                  f"BIPAD incidents of type {', '.join(GROUPS[grp])} located in the hex, {span}.", src,
                  {h: int(v) for h, v in s.items()})


# ------------------------------------------------------------------ 6. MoHA 2015 earthquake by district
def moha2015():
    m = pd.read_csv(os.path.join(RAW, "hdx", "moha_sheet.csv"))
    m = m[m.DISTRICT.notna()].copy()
    cols = {"Tot_Deaths": "eq2015_deaths", "Total_Injured": "eq2015_injured",
            "PublicBuild_Damage": "eq2015_houses_destroyed", "PublicBuild_PartDamage": "eq2015_houses_damaged",
            "GovtBuild_Damage": "eq2015_govt_bldg_destroyed", "GovtBuild_PartDamage": "eq2015_govt_bldg_damaged"}
    m = m[["DISTRICT"] + list(cols)].rename(columns=cols)
    for c in cols.values():
        m[c] = pd.to_numeric(m[c], errors="coerce").fillna(0)
    print(f"  moha2015: {len(m)} rows, deaths {m.eq2015_deaths.sum():.0f}, houses destroyed {m.eq2015_houses_destroyed.sum():.0f}")
    area = DIST.set_index("district_code").area_km2
    rows = []
    split = {"nawalparasi": ["Nawalparasi East", "Nawalparasi West"], "rukum": ["Rukum East", "Rukum West"]}
    unmatched = []
    for _, r in m.iterrows():
        nm = r.DISTRICT.strip()
        if nm.lower() in split:
            codes = [L.match_district(x) for x in split[nm.lower()]]
            tot = sum(area[c] for c in codes)
            for c in codes:
                rr = r.copy(); rr["district_code"] = c; rr["_split"] = True
                for k in cols.values():
                    rr[k] = r[k] * area[c] / tot
                rows.append(rr)
            continue
        c = L.match_district(nm)
        if c is None:
            unmatched.append(nm); continue
        rr = r.copy(); rr["district_code"] = c; rr["_split"] = False
        rows.append(rr)
    out = pd.DataFrame(rows).groupby("district_code").agg({**{k: "sum" for k in cols.values()}, "_split": "max"})
    if unmatched:
        print("  moha2015 UNMATCHED:", unmatched)
    return out


# ------------------------------------------------------------------ 7. points
PDGL = [  # ICIMOD (2011) Glacial Lakes and GLOF in Nepal: the six Category I potentially dangerous lakes
    ("Imja Tsho", "Imja Tsho"), ("Tsho Rolpa", "Tsho Rolpa Lake"), ("Lower Barun", "Lower Barun Glacial Lake"),
    ("Lumding Tsho", "Lumding Tsho"), ("Thulagi (Dona) Lake", None), ("West Chamjang", None)]
NOMINATIM = {"Thulagi (Dona) Lake": (84.4846592, 28.4889600)}   # OSM Nominatim "Dona Lake", Nashong, Manang


def glacial_lakes():
    rv = json.load(open(os.path.join(L.GRID, "rivers.json"), encoding="utf-8"))
    lakes = {l["name"]: l for l in rv["lakes"]}
    pts, missing = [], []
    for name, osm in PDGL:
        if osm and osm in lakes:
            lo, la, area = lakes[osm]["lon"], lakes[osm]["lat"], lakes[osm]["area_km2"]
        elif name in NOMINATIM:
            (lo, la), area = NOMINATIM[name], None
        else:
            missing.append(name); continue
        loc = L.locate(lo, la)
        pts.append({"id": "pdgl_" + re.sub(r"\W+", "_", name.lower()).strip("_"), "name": name, "type": "glacial_lake_pdgl",
                    "lon": round(lo, 5), "lat": round(la, 5), "hex": loc["hex"], "district_code": loc["district_code"],
                    "props": {"icimod_category": "I", "area_km2": area, "source_id": "icimod_glof_2011",
                              "location_source": "OSM (foundation rivers.json / Nominatim)"}})
    return pts, missing


def main():
    print("ShakeMaps"); sm = shakemaps()
    print("ComCat"); cc = comcat()
    print("LHASA"); ls_mean, ls_hi = lhasa()
    print("JRC flood"); fl = jrc_flood()
    print("BIPAD"); bp = bipad(); bipad_hex_fields(bp)
    print("MoHA 2015"); mo = moha2015()
    print("GLOF lakes"); gl, gl_missing = glacial_lakes()
    gl_hex = {}
    for p in gl:
        if p["hex"]:
            gl_hex.setdefault(p["hex"], []).append(p["name"])
    add_field("glof_lake", "Potentially dangerous glacial lake", "name",
              "Name of an ICIMOD (2011) Category I potentially dangerous glacial lake located in the hex.",
              "icimod_glof_2011", {h: ", ".join(v) for h, v in gl_hex.items()})

    # ---------------- hex hazard score (derived)
    hx = pd.DataFrame(index=HIDS)
    mmi_any = pd.concat([sm[k] for k in sm], axis=1).max(axis=1)
    hx["mmi"] = mmi_any
    hx["ls"] = ls_mean; hx["fl"] = fl
    hx["q50"] = pd.Series({h: LAYER[h].get("quakes_m5_50km", 0) for h in HIDS})
    # seismic: normalised max historic MMI (4..9 -> 0..1), plus M5 density; outside ShakeMap extents use density only
    seis_mmi = ((hx.mmi - 4) / 5).clip(0, 1)
    seis_den = (hx.q50 / max(hx.q50.quantile(0.98), 1)).clip(0, 1)
    hx["seis"] = np.where(hx.mmi.notna(), 0.7 * seis_mmi.fillna(0) + 0.3 * seis_den, seis_den)
    hx["land"] = ((hx.ls - 1) / 4).clip(0, 1)
    hx["flood"] = (hx.fl / 0.3).clip(0, 1)
    hx[["seis", "land", "flood"]] = hx[["seis", "land", "flood"]].fillna(0)
    hx["score"] = 100 * (hx.seis + hx.land + hx.flood) / 3
    for h in HIDS:
        if h in gl_hex:
            hx.loc[h, "score"] = max(hx.loc[h, "score"], 75)
    add_field("hazard_score", "Natural hazard score", "0-100",
              "derived: mean of three 0-1 components x 100: seismic = 0.7 x (max MMI of the Gorkha 2015 / Dolakha 2015 / "
              "Jajarkot 2023 ShakeMaps, 4->0 .. 9->1) + 0.3 x (M5+ epicentres within 50 km / 98th percentile, capped 1) "
              "(density only where no ShakeMap covers the hex); landslide = (NASA susceptibility mean - 1)/4; flood = "
              "JRC 100-yr flood share / 0.3 (capped 1). Hexes holding an ICIMOD Category I glacial lake are floored at 75.",
              "derived_hazards", hx.score.to_dict(), 1)

    def civ_label(r, h):
        if h in gl_hex:
            return "Glacial Lake Outburst"
        if r.mmi >= 8 or r.q50 >= 25:
            return "Earthquake"
        if r.fl >= 0.15:
            return "Flood"
        if r.ls >= 4.8:
            return "Landslide"
        return None
    add_field("civ_disaster", "Civ disaster type", "category",
              "derived: first rule that applies: 'Glacial Lake Outburst' (ICIMOD Category I lake in hex); 'Earthquake' "
              "(historic ShakeMap MMI >= 8 or >= 25 M5+ epicentres within 50 km); 'Flood' (>= 15% of the hex in the JRC "
              "100-yr flood zone); 'Landslide' (NASA susceptibility mean >= 4.8, i.e. nearly all very high); else empty. "
              "Like Civ VI Gathering Storm disaster zones.", "derived_hazards",
              {h: civ_label(r, h) for h, r in hx.iterrows()})

    # ---------------- district table
    hexdf = pd.DataFrame([{"hex": h["id"], "d": h["district_code"], "a": h["area_km2"], "shares": h["district_shares"]}
                          for h in HEXES])
    # area-weighted district stats from hex values (use district_shares)
    long = [(h["id"], d, s * h["area_km2"]) for h in HEXES for d, s in h["district_shares"].items()]
    lw = pd.DataFrame(long, columns=["hex", "district_code", "w"])
    lw["ls"] = lw.hex.map(ls_mean); lw["lsh"] = lw.hex.map(ls_hi); lw["fl"] = lw.hex.map(fl)
    for k in sm:
        lw[k] = lw.hex.map(sm[k])
    lw["hs"] = lw.hex.map(hx.score)

    def wmean(g, c):
        m = g[c].notna()
        return (g.loc[m, c] * g.loc[m, "w"]).sum() / g.loc[m, "w"].sum() if m.any() else np.nan
    T = DIST[["district_code", "name", "province_code", "area_km2"]].rename(columns={"name": "district_name"}).set_index("district_code")
    gl_ = lw.groupby("district_code")
    T["landslide_susc"] = gl_.apply(lambda g: wmean(g, "ls"))
    T["landslide_high_frac"] = gl_.apply(lambda g: wmean(g, "lsh"))
    T["flood_rp100_frac"] = gl_.apply(lambda g: wmean(g, "fl"))
    T["flood_rp100_km2"] = gl_.apply(lambda g: (g.fl.fillna(0) * g.w).sum())
    T["hazard_score_mean"] = gl_.apply(lambda g: wmean(g, "hs"))
    for k in sm:
        T[f"mmi_{k}_max"] = gl_.apply(lambda g: g[k].max())
    # population (rates)
    pop = pd.read_csv(os.path.join(RAW, "hdx", "npl_admpop_adm2_2023.csv"))
    pop["district_code"] = pop.ADM2_PCODE if "ADM2_PCODE" in pop else pop.ADM2_EN.map(L.match_district)
    T["pop_2023"] = pop.set_index("district_code").T_TL
    # 2015 MoHA
    T = T.join(mo.drop(columns="_split"))
    # quakes
    m5 = cc[(cc.mag >= 5) & cc.district_code.notna()]
    T["quakes_m5"] = m5.groupby("district_code").size()
    T["quake_maxmag"] = m5.groupby("district_code").mag.max()
    # BIPAD
    w = bipad_window(bp)
    gb = w.groupby("district_code")
    T["disaster_incidents"] = gb.size()
    T["disaster_deaths"] = gb.dead.sum() + gb.missing.sum()
    T["disaster_injured"] = gb.injured.sum()
    T["disaster_houses_destroyed"] = gb.houses_destroyed.sum()
    T["disaster_loss_npr_m"] = gb.loss_npr.sum() / 1e6
    for grp in ["flood", "landslide", "lightning", "fire", "storm", "cold", "avalanche", "other_natural"]:
        s = w[w.group == grp].groupby("district_code")
        T[f"incidents_{grp}"] = s.size()
        T[f"deaths_{grp}"] = s.dead.sum() + s.missing.sum()
    eq23 = bp[(bp.group == "earthquake") & (bp.date >= "2023-11-03") & (bp.date <= "2023-11-05")]
    T["eq2023_deaths"] = eq23.groupby("district_code").dead.sum()
    T["eq2023_houses_destroyed"] = eq23.groupby("district_code").houses_destroyed.sum()
    eq_all = bp[(bp.group == "earthquake") & (bp.year >= Y0) & (bp.year <= Y1)]
    T["eq_deaths_bipad"] = eq_all.groupby("district_code").dead.sum()
    T["glof_pdgl"] = pd.Series([p["district_code"] for p in gl]).value_counts()
    cnt_cols = [c for c in T.columns if c.startswith(("incidents_", "deaths_", "disaster_", "eq20", "eq_", "quakes_", "glof_"))]
    T[cnt_cols] = T[cnt_cols].fillna(0)
    T["disaster_deaths_per100k_yr"] = T.disaster_deaths / T.pop_2023 * 1e5 / NYEARS
    T["eq_deaths_per100k"] = (T.eq2015_deaths + T.eq2023_deaths) / T.pop_2023 * 1e5
    # top hazard by deaths
    dcols = [f"deaths_{g}" for g in ["flood", "landslide", "lightning", "fire", "storm", "cold", "avalanche"]]
    T["deadliest_hazard"] = T[dcols].idxmax(axis=1).str.replace("deaths_", "").where(T[dcols].max(axis=1) > 0)
    # disaster index
    impact = (pct_rank(T.disaster_deaths_per100k_yr) + pct_rank(T.disaster_houses_destroyed / T.pop_2023)
              + pct_rank(T.eq_deaths_per100k)) / 3
    mmi_any_d = T[[f"mmi_{k}_max" for k in sm]].max(axis=1).fillna(4)
    hazard = (pct_rank(mmi_any_d) + pct_rank(T.landslide_susc) + pct_rank(T.flood_rp100_frac)) / 3
    T["disaster_index"] = 100 * (0.5 * impact + 0.5 * hazard)
    T["disaster_index"] = 100 * (T.disaster_index - T.disaster_index.min()) / (T.disaster_index.max() - T.disaster_index.min())
    T["disaster_rank"] = T.disaster_index.rank(ascending=False, method="min").astype(int)

    # district index -> hexes (intensive value, max-overlap district)
    add_field("district_disaster_index", "District disaster index", "0-100",
              "derived: the hex's (max-overlap) district disaster_index from data/tables/hazards_districts.csv "
              "(50% recorded impact, 50% physical hazard; see table notes).", "derived_hazards",
              {h["id"]: T.disaster_index.get(h["district_code"]) for h in HEXES}, 1)

    # rounding & write table
    T = T.reset_index()
    T.insert(1, "district_name", T.pop("district_name"))
    for c in T.columns:
        if T[c].dtype.kind == "f":
            T[c] = T[c].round(3 if c.endswith(("frac", "_yr")) or c.startswith("landslide") else 2)
    intc = [c for c in T.columns if c.startswith(("incidents_", "deaths_", "quakes_", "glof_", "eq20", "eq_deaths_b"))
            or c in ("disaster_incidents", "disaster_deaths", "disaster_injured", "disaster_houses_destroyed", "pop_2023")]
    for c in intc:
        if c in ("eq_deaths_per100k",):
            continue
        T[c] = T[c].round(0).astype("Int64") if not c.startswith("eq2015") else T[c].round(1)
    T.to_csv(os.path.join(OUT_T, "hazards_districts.csv"), index=False, encoding="utf-8")

    # ---------------- municipality table
    adm = L.munis().set_index("muni_code")
    wm = w.dropna(subset=["muni_code"])
    gm = wm.groupby("muni_code")
    M = pd.DataFrame({"incidents": gm.size(), "deaths": gm.dead.sum() + gm.missing.sum(), "injured": gm.injured.sum(),
                      "houses_destroyed": gm.houses_destroyed.sum(), "loss_npr_m": (gm.loss_npr.sum() / 1e6).round(2)})
    for grp in ["flood", "landslide", "lightning", "fire"]:
        s = wm[wm.group == grp].groupby("muni_code")
        M[f"incidents_{grp}"] = s.size(); M[f"deaths_{grp}"] = s.dead.sum() + s.missing.sum()
    M = M.reindex(sorted(set(adm[adm.is_local_level].index) | set(M.index))).fillna(0)
    for c in M.columns:
        if c != "loss_npr_m":
            M[c] = M[c].astype(int)
    M.insert(0, "muni_name", adm.name.reindex(M.index))
    M.insert(1, "district_code", [c[:6] for c in M.index])
    M.index.name = "muni_code"
    M.to_csv(os.path.join(OUT_T, "hazards_municipalities.csv"), encoding="utf-8")

    # ---------------- points
    pts = []
    m5all = cc[cc.mag >= 5]
    for _, r in m5all.iterrows():
        pts.append({"id": "eq_" + r.id, "name": f"M{r.mag:.1f} earthquake {r.time[:10]}", "type": "earthquake",
                    "lon": round(r.longitude, 4), "lat": round(r.latitude, 4), "hex": r.hex,
                    "district_code": r.district_code,
                    "props": {"mag": r.mag, "mag_type": r.magType, "depth_km": r.depth, "time": r.time[:19],
                              "place": r.place, "in_nepal": r.district_code is not None, "usgs_id": r.id,
                              "source_id": "usgs_comcat"}})
    names = {"gorkha2015": "2015 Gorkha earthquake (M7.8)", "dolakha2015": "2015 Dolakha aftershock (M7.3)",
             "jajarkot2023": "2023 Jajarkot earthquake (M5.7)"}
    deaths = {"gorkha2015": float(mo.eq2015_deaths.sum()), "jajarkot2023": float(T.eq2023_deaths.sum())}
    for k, ev in SHAKE_EVENTS.items():
        loc = L.locate(ev["lon"], ev["lat"])
        pts.append({"id": "shakemap_" + k, "name": names[k], "type": "major_earthquake", "lon": ev["lon"], "lat": ev["lat"],
                    "hex": loc["hex"], "district_code": loc["district_code"],
                    "props": {"mag": ev["mag"], "depth_km": ev["depth_km"],
                              "time": pd.to_datetime(ev["time"], unit="ms").isoformat()[:19], "usgs_id": ev["eventid"],
                              "usgs_url": ev["url"], "max_mmi_in_nepal": rnd(sm[k].max(), 1),
                              "deaths": deaths.get(k), "deaths_note": {"gorkha2015": "MoHA/NEOC district total as of 2015-06-05 (includes the 12 May aftershock)",
                                                                       "jajarkot2023": "BIPAD earthquake incidents 2023-11-03..05"}.get(k),
                              "source_id": "usgs_shakemap"}})
    deadly = bp[(bp.dead + bp.missing >= 5) & (bp.group != "earthquake") & bp.natural]
    for _, r in deadly.iterrows():
        pts.append({"id": f"bipad_{r.id}", "name": r.title, "type": "disaster_incident",
                    "lon": round(r.lon, 4), "lat": round(r.lat, 4), "hex": r.hex, "district_code": r.district_code,
                    "props": {"hazard": r.hazard, "group": r.group, "date": r.date, "deaths": int(r.dead),
                              "missing": int(r.missing), "injured": int(r.injured), "houses_destroyed": int(r.houses_destroyed),
                              "bipad_id": int(r.id), "source_id": "bipad_incidents"}})
    pts += gl
    for p in pts:
        for k in ("hex", "district_code"):
            if isinstance(p[k], float):
                p[k] = None
    json.dump(pts, open(os.path.join(OUT_P, "hazards.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    # ---------------- layer
    layer = {"source_ids": ["usgs_shakemap", "usgs_comcat", "nasa_lhasa_susc", "jrc_glofas_flood_hazard", "bipad_incidents",
                            "moha_eq2015", "icimod_glof_2011", "hdx_cod_ps_npl", "derived_hazards"],
             "fields": FIELDS, "hexes": {h: v for h, v in LAYER.items() if v}}
    json.dump(layer, open(os.path.join(OUT_L, "hazards.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    # ---------------- validation
    print("\nVALIDATION")
    print("  districts in table:", len(T), "| with MoHA 2015 rows:", int(T.eq2015_deaths.notna().sum()),
          "| missing pop:", int(T.pop_2023.isna().sum()))
    print(f"  pop_2023 total {T.pop_2023.sum():,} (HDX COD-PS 2023 projection; census 2021 = 29,164,578)")
    print(f"  2015 deaths {T.eq2015_deaths.sum():.0f} (MoHA 2015-06-05 total 8,712)  houses destroyed {T.eq2015_houses_destroyed.sum():.0f}")
    print(f"  2023 Jajarkot deaths (BIPAD) {T.eq2023_deaths.sum()}  by district: "
          f"{T[T.eq2023_deaths > 0].set_index('district_name').eq2023_deaths.to_dict()}")
    print(f"  BIPAD {Y0}-{Y1} natural non-EQ: incidents {T.disaster_incidents.sum()}, deaths+missing {T.disaster_deaths.sum()}; "
          f"unlocated {int(w.district_code.isna().sum())}")
    print("  top 8 disaster_index:", T.sort_values("disaster_index", ascending=False).head(8)[["district_name", "disaster_index"]].values.tolist())
    print("  GLOF lakes located:", [p["name"] for p in gl], "missing:", gl_missing)
    print(f"  layer hexes {len(layer['hexes'])}, fields {len(FIELDS)}; points {len(pts)}; muni rows {len(M)}")
    for f in ("hazards.json",):
        print("  sizes KB: layer", os.path.getsize(os.path.join(OUT_L, f)) // 1024, "points", os.path.getsize(os.path.join(OUT_P, f)) // 1024)
    write_sources()


def write_sources():
    S = [
        {"id": "usgs_shakemap", "name": "USGS ShakeMap grids: 2015 Gorkha M7.8 (us20002926), 2015 Dolakha M7.3 (us20002ejl), 2023 Jajarkot M5.7 (us7000l8p5)",
         "publisher": "U.S. Geological Survey, Earthquake Hazards Program", "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us20002926/shakemap",
         "license": "Public domain (USGS)", "year": 2023, "notes": "grid.xml (MMI, PGA) via the ComCat event detail feed; per-hex maximum over grid nodes."},
        {"id": "usgs_comcat", "name": "USGS ANSS Comprehensive Earthquake Catalog (ComCat), M>=4.5, 1900-2026",
         "publisher": "U.S. Geological Survey", "url": "https://earthquake.usgs.gov/fdsnws/event/1/",
         "license": "Public domain (USGS)", "year": 2026, "notes": "Query box 79.5-88.8E, 25.8-31.0N; includes ISC-GEM historical events. Points keep all M>=5 in the box (in_nepal flag)."},
        {"id": "bipad_incidents", "name": "BIPAD Portal disaster incident records",
         "publisher": "Government of Nepal, National Disaster Risk Reduction and Management Authority (NDRRMA) / MoHA",
         "url": "https://bipadportal.gov.np/api/v1/incident/", "license": "Open government data (BIPAD Portal terms)", "year": 2026,
         "notes": f"65,653 incidents downloaded 2026-11-26 (2011-2026). Tables use {Y0}-{Y1}, BIPAD 'natural' hazards excluding earthquakes; location = incident point (else ward centroid) -> HDX local level polygon."},
        {"id": "moha_eq2015", "name": "Nepal: Official figures for casualties and damage (2015 earthquake), by district",
         "publisher": "Ministry of Home Affairs / NEOC and Nepal Police, via HDX", "url": "https://data.humdata.org/dataset/official-figures-for-casualties-and-damage",
         "license": "HDX (public)", "year": 2015,
         "notes": "Google Sheet export, figures as of 2015-06-05 (deaths 8,712; final govt toll later 8,970). Column PublicBuild_Damage (505,577 nationally) matches MoHA's count of fully damaged private houses and is used as eq2015_houses_destroyed. 75 old districts: Nawalparasi and Rukum split to the new East/West districts by area (derived)."},
        {"id": "nasa_lhasa_susc", "name": "Global Landslide Susceptibility Map (LHASA), 2023 release",
         "publisher": "NASA Goddard Space Flight Center", "url": "https://gpm.nasa.gov/landslides/data.php",
         "license": "NASA open data (public domain)", "year": 2023, "notes": "global-landslide-susceptibility-map-2-27-23.tif, 30 arc-second, classes 1 (very low) .. 5 (very high). Stanley & Kirschbaum (2017) method."},
        {"id": "jrc_glofas_flood_hazard", "name": "Global river flood hazard maps v2.1, 100-year return period (depth)",
         "publisher": "European Commission JRC / Copernicus Emergency Management Service (GloFAS)",
         "url": "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/flood_hazard/", "license": "CC BY 4.0", "year": 2024,
         "notes": "Tiles ID192_N30_E80 and ID191_N40_E80, 3 arc-second (~90 m). River (fluvial) flooding only."},
        {"id": "icimod_glof_2011", "name": "Glacial Lakes and Glacial Lake Outburst Floods in Nepal",
         "publisher": "ICIMOD (International Centre for Integrated Mountain Development)", "url": "https://lib.icimod.org/record/27755",
         "license": "ICIMOD publication (cite)", "year": 2011,
         "notes": "transcribed: names of the 6 Category I potentially dangerous glacial lakes (Imja Tsho, Tsho Rolpa, Lower Barun, Lumding Tsho, Thulagi, West Chamjang). Locations from OSM (foundation rivers.json; Thulagi = OSM 'Dona Lake' via Nominatim). West Chamjang not located in OSM and omitted."},
        {"id": "hdx_cod_ps_npl", "name": "Nepal - Subnational Population Statistics (COD-PS), 2023",
         "publisher": "OCHA / HDX (based on NSO Census 2021 projections)", "url": "https://data.humdata.org/dataset/cod-ps-npl",
         "license": "CC BY-IGO", "year": 2023, "notes": "District T_TL used only as the denominator for per-capita disaster rates."},
        {"id": "derived_hazards", "name": "Nepal Civ derived hazard indices", "publisher": "Nepal Civ pipeline (pipeline/hazards.py)",
         "url": "pipeline/hazards.py", "license": "CC BY 4.0", "year": 2026, "notes": "hazard_score, civ_disaster, disaster_index: formulas in field descriptions and pipeline/hazards.py."},
    ]
    json.dump(S, open(os.path.join(OUT_S, "hazards.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
