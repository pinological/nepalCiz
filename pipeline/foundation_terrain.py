"""
foundation_terrain.py -- per-hex elevation, land cover, Civ terrain, rivers and lakes.

Run after foundation_download.py and foundation_grid.py.
Inputs : data/raw/foundation/dem/Copernicus_DSM_COG_30_*.tif        (Copernicus GLO-90 DEM)
         data/raw/foundation/worldcover/worldcover2021_nepal_decimated.tif  (ESA WorldCover 2021 v200, nearest-decimated to 1/2700 deg)
         data/raw/foundation/osm/rivers_ways.json, lakes.json        (OSM via Overpass)
         data/raw/foundation/hdx/shp/npl_admin0.shp                  (Nepal outline)
         data/grid/_hexes_proj.parquet, data/grid/hexes.json
Outputs: data/layers/terrain.json   per-hex terrain/elevation/landcover/river fields
         data/grid/rivers.json      river polylines (lon/lat), lakes, per-hex river edges
All statistics are computed over the part of each hex that lies inside Nepal.

Usage: python pipeline/foundation_terrain.py
"""
import os, json, math, time, glob, re
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
import rasterio
from rasterio.merge import merge
from rasterio.warp import reproject, Resampling, calculate_default_transform
from rasterio.features import rasterize
from rasterio.transform import Affine

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "foundation")
GRID = os.path.join(ROOT, "data", "grid")
LAYERS = os.path.join(ROOT, "data", "layers")
GRID_CRS = "+proj=laea +lat_0=28.3 +lon_0=84.1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
HEX_R = 8000.0 / math.sqrt(3)

LC = {10: "tree", 20: "shrub", 30: "grass", 40: "crop", 50: "built", 60: "bare",
      70: "snow", 80: "water", 90: "wetland", 95: "mangrove", 100: "moss"}


def load():
    hx = gpd.read_parquet(os.path.join(GRID, "_hexes_proj.parquet"))
    nep = gpd.read_file(os.path.join(RAW, "hdx", "shp", "npl_admin0.shp")).to_crs(GRID_CRS)
    nepal = shapely.union_all(nep.geometry.make_valid().values)
    hx["clip"] = shapely.intersection(hx.geometry.values, nepal)
    return hx, nepal


# ---------------------------------------------------------------- elevation
def elevation(hx):
    t0 = time.time()
    files = sorted(glob.glob(os.path.join(RAW, "dem", "Copernicus_DSM_COG_30_*.tif")))
    srcs = [rasterio.open(f) for f in files]
    arr, tr = merge(srcs, bounds=(79.9, 26.2, 88.3, 30.6), nodata=-9999)
    crs = srcs[0].crs
    for s in srcs: s.close()
    arr = arr[0].astype("float32")
    h, w = arr.shape
    dt, dw, dh = calculate_default_transform(crs, GRID_CRS, w, h, *rasterio.transform.array_bounds(h, w, tr), resolution=90)
    dem = np.full((dh, dw), np.nan, dtype="float32")
    reproject(arr, dem, src_transform=tr, src_crs=crs, src_nodata=-9999, dst_transform=dt, dst_crs=GRID_CRS,
              dst_nodata=np.nan, resampling=Resampling.bilinear)
    del arr
    gy, gx = np.gradient(dem, 90.0)
    slope = np.degrees(np.arctan(np.hypot(gx, gy))).astype("float32")
    idx = rasterize(((g, i + 1) for i, g in enumerate(hx["clip"].values) if not g.is_empty),
                    out_shape=dem.shape, transform=dt, fill=0, dtype="int32")
    m = (idx > 0) & np.isfinite(dem)
    df = pd.DataFrame({"h": idx[m] - 1, "z": dem[m], "s": slope[m]})
    g = df.groupby("h")
    st = pd.DataFrame({"elev_mean": g.z.mean(), "elev_min": g.z.min(), "elev_max": g.z.max(),
                       "elev_p10": g.z.quantile(0.1), "elev_p90": g.z.quantile(0.9), "slope_mean": g.s.mean()})
    st["relief_m"] = st.elev_max - st.elev_min
    print("elevation done %.0fs" % (time.time() - t0))
    return st


# ---------------------------------------------------------------- land cover
def landcover(hx):
    t0 = time.time()
    clip4326 = gpd.GeoSeries(hx["clip"].values, crs=GRID_CRS).to_crs(4326).values
    path = os.path.join(RAW, "worldcover", "worldcover2021_nepal_decimated.tif")
    counts = np.zeros((len(hx), 101), dtype="int64")
    with rasterio.open(path) as src:
        H, W = src.height, src.width
        step = 1500
        bounds = shapely.bounds(clip4326)
        for y0 in range(0, H, step):
            win = rasterio.windows.Window(0, y0, W, min(step, H - y0))
            wt = src.window_transform(win)
            lc = src.read(1, window=win)
            top = wt.f; bot = top + wt.e * lc.shape[0]
            sel = [(g, i + 1) for i, g in enumerate(clip4326)
                   if not g.is_empty and bounds[i][3] >= bot and bounds[i][1] <= top]
            if not sel:
                continue
            idx = rasterize(sel, out_shape=lc.shape, transform=wt, fill=0, dtype="int32")
            m = idx > 0
            key = (idx[m].astype("int64") - 1) * 101 + lc[m]
            counts += np.bincount(key, minlength=len(hx) * 101).reshape(len(hx), 101)
    tot = counts[:, [k for k in LC]].sum(1)
    out = pd.DataFrame(index=range(len(hx)))
    for k, nm in LC.items():
        out["lc_" + nm] = np.where(tot > 0, counts[:, k] / np.maximum(tot, 1), np.nan)
    out["lc_wetland"] = out.lc_wetland + out.lc_mangrove
    out = out.drop(columns=["lc_mangrove"])
    print("landcover done %.0fs" % (time.time() - t0))
    return out


# ---------------------------------------------------------------- rivers & lakes
SUFFIX = re.compile(r"\s+(river|nadi|nadī|nala|gad|gaad)$", re.I)


def _rkey(name):
    n = SUFFIX.sub("", name.strip())
    n = n.replace("Kosi", "Koshi").replace("Gandak ", "Gandaki ")
    return n.strip()


def rivers(hx, nepal, min_len_km=40):
    t0 = time.time()
    els = json.load(open(os.path.join(RAW, "osm", "rivers_ways.json"), encoding="utf-8"))["elements"]
    rows = []
    for e in els:
        t = e.get("tags", {}); g = e.get("geometry")
        nm = t.get("name:en") or t.get("name")
        if not nm or not g or len(g) < 2 or not re.search(r"[A-Za-z]", nm):
            continue
        rows.append((_rkey(nm), t.get("name:ne"), shapely.LineString([(p["lon"], p["lat"]) for p in g])))
    gdf = gpd.GeoDataFrame(rows, columns=["key", "name_ne", "geometry"], crs=4326).to_crs(GRID_CRS)
    shapely.prepare(nepal)
    gdf = gdf[shapely.intersects(nepal, gdf.geometry.values)].copy()
    gdf["geometry"] = shapely.intersection(gdf.geometry.values, nepal)
    gdf = gdf[~gdf.geometry.is_empty]
    # split same-named rivers into spatially connected instances (e.g. East vs West Rapti, several Setis)
    insts = []
    for key, grp in gdf.groupby("key"):
        blobs = shapely.union_all(grp.geometry.buffer(1500).values)
        parts = list(blobs.geoms) if hasattr(blobs, "geoms") else [blobs]
        for p in parts:
            sub = grp[grp.geometry.intersects(p)]
            line = shapely.line_merge(shapely.union_all(sub.geometry.values))
            L = line.length / 1000
            if L >= min_len_km:
                ne = sub.name_ne.dropna()
                insts.append(dict(name=key, name_ne=ne.iloc[0] if len(ne) else None, length_km=round(L, 1), geom=line))
    insts.sort(key=lambda d: -d["length_km"])
    # disambiguate repeated names with region suffix
    seen = {}
    for d in insts:
        seen.setdefault(d["name"], []).append(d)
    for nm, lst in seen.items():
        for k, d in enumerate(lst):
            d["id"] = re.sub(r"\W+", "_", nm.lower()).strip("_") + (f"_{k+1}" if len(lst) > 1 else "")
    # per-hex river membership & edge (flat-top edge i: between corners i and i+1, midpoint at 30+60i deg)
    hexes = hx.reset_index(drop=True)
    tree = shapely.STRtree(hexes.geometry.values)
    per_hex = {}
    for d in insts:
        for hi in tree.query(d["geom"], predicate="intersects"):
            seg = shapely.intersection(hexes.geometry.values[hi], d["geom"])
            L = seg.length
            if L < 1500:
                continue
            cx, cy = hexes.px[hi], hexes.py[hi]
            mids = [shapely.Point(cx + HEX_R * math.cos(math.radians(30 + 60 * i)) * math.sqrt(3) / 2,
                                  cy + HEX_R * math.sin(math.radians(30 + 60 * i)) * math.sqrt(3) / 2) for i in range(6)]
            dist = [seg.distance(p) for p in mids]
            e = int(np.argmin(dist))
            per_hex.setdefault(hexes.id[hi], []).append((d["id"], d["name"], L, e))
    # lakes
    lk = [e for e in json.load(open(os.path.join(RAW, "osm", "lakes.json"), encoding="utf-8"))["elements"] if e["type"] == "way"]
    relp = os.path.join(RAW, "osm", "lakes_rel.json")   # relations fetched with member geometry
    if os.path.exists(relp):
        lk += json.load(open(relp, encoding="utf-8"))["elements"]
    lakes = []
    for e in lk:
        t = e.get("tags", {})
        if t.get("water") not in ("lake", "reservoir", "glacial_lake", None) or t.get("waterway"):
            continue
        nm = t.get("name:en") or t.get("name")
        try:
            if e["type"] == "way":
                g = e.get("geometry")
                if not g or len(g) < 4: continue
                poly = shapely.Polygon([(p["lon"], p["lat"]) for p in g])
            else:
                lines = [shapely.LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                         for m in e.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
                poly = shapely.union_all(list(shapely.polygonize(lines).geoms))
            poly = shapely.make_valid(poly)
        except Exception:
            continue
        lakes.append(dict(name=nm, name_ne=t.get("name:ne"), water=t.get("water") or "lake", geometry=poly))
    lg = gpd.GeoDataFrame(lakes, crs=4326).to_crs(GRID_CRS)
    lg = lg[shapely.intersects(nepal, lg.geometry.values)].copy()
    lg["area_km2"] = lg.geometry.area / 1e6
    lg = lg[lg.area_km2 >= 0.1].sort_values("area_km2", ascending=False).drop_duplicates("name")
    lj = []
    for _, r in lg.iterrows():
        c = gpd.GeoSeries([r.geometry.representative_point()], crs=GRID_CRS).to_crs(4326).iloc[0]
        hi = list(tree.query(r.geometry.representative_point(), predicate="intersects"))
        lj.append(dict(name=r["name"], name_ne=r.name_ne, type=r.water, area_km2=round(r.area_km2, 2),
                       lon=round(c.x, 4), lat=round(c.y, 4), hex=hexes.id[hi[0]] if hi else None))
    # outputs
    rv = []
    for d in insts:
        g = gpd.GeoSeries([d["geom"].simplify(300)], crs=GRID_CRS).to_crs(4326).iloc[0]
        parts = list(g.geoms) if hasattr(g, "geoms") else [g]
        rv.append(dict(id=d["id"], name=d["name"], name_ne=d["name_ne"], length_km_in_nepal=d["length_km"],
                       lines=[[[round(x, 4), round(y, 4)] for x, y in p.coords] for p in parts if p.length > 0]))
    hexrivers = {}
    for hid, lst in per_hex.items():
        lst.sort(key=lambda x: -x[2])
        hexrivers[hid] = dict(rivers=[x[0] for x in lst], main=lst[0][1], edges=sorted({x[3] for x in lst}))
    out = dict(source_ids=["osm_overpass_waterways"],
               notes=("Named OSM waterway=river ways clipped to Nepal; same-name ways merged into spatially connected "
                      f"instances; instances >= {min_len_km} km kept. Name suffixes River/Nadi/Gad stripped (Khola kept). "
                      "hex_rivers.edges: flat-top edge index 0..5, edge i midpoint direction 30+60*i deg CCW from east "
                      "(0=NE,1=N,2=NW,3=SW,4=S,5=SE); neighbour across edge i = (q,r)+[(1,0),(0,1),(-1,1),(-1,0),(0,-1),(1,-1)][i]. "
                      "Edge chosen = edge whose midpoint is nearest to the river segment inside the hex (one per river per hex)."),
               rivers=rv, lakes=lj, hex_rivers=hexrivers)
    with open(os.path.join(GRID, "rivers.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("rivers: %d instances, %d river hexes, %d lakes; %.0fs" % (len(rv), len(hexrivers), len(lj), time.time() - t0))
    return hexrivers


# ---------------------------------------------------------------- Civ classification
def classify(r):
    em, ex = r.elev_mean, r.elev_max
    # physiographic / ecological belt (derived from mean elevation)
    if em < 300: zone = "Terai"
    elif em < 1000: zone = "Siwalik"
    elif em < 3000: zone = "Hill"
    elif em < 5000: zone = "Mountain"
    else: zone = "Himal"
    belt3 = {"Terai": "Terai", "Siwalik": "Hill", "Hill": "Hill", "Mountain": "Mountain", "Himal": "Mountain"}[zone]
    snow, bare = r.lc_snow, r.lc_bare + r.lc_moss * 0.5
    # base terrain
    if snow >= 0.35 or em >= 5200: base = "Snow"
    elif bare >= 0.45: base = "Desert"          # barren trans-Himalayan / rock / scree
    elif em >= 3800: base = "Tundra"           # alpine meadow & scrub
    elif em < 1000: base = "Grassland"         # fertile lowland (Terai, inner Terai, Siwalik valleys)
    else: base = "Plains"                       # mid-hill terraces
    # relief
    if ex >= 6000 or em >= 5000: relief = "Mountains"
    elif r.relief_m >= 600 or r.slope_mean >= 12: relief = "Hills"
    else: relief = "Flat"
    # feature
    feat = None
    if r.lc_water >= 0.5: feat = "Lake"
    elif snow >= 0.25 and base != "Snow": feat = "Glacier"
    elif snow >= 0.25: feat = "Glacier"
    elif r.lc_wetland >= 0.08: feat = "Marsh"
    elif r.lc_tree >= 0.40 and em < 1000: feat = "Jungle"   # Terai/Siwalik tropical-subtropical broadleaf (sal)
    elif r.lc_tree >= 0.40: feat = "Forest"
    elif r.river and zone == "Terai" and r.lc_crop >= 0.4: feat = "Floodplains"
    # Civ VI-style base yields (derived, illustrative)
    food = {"Grassland": 2, "Plains": 1, "Desert": 0, "Tundra": 1, "Snow": 0}[base]
    prod = {"Grassland": 0, "Plains": 1, "Desert": 0, "Tundra": 0, "Snow": 0}[base]
    if relief == "Hills": prod += 1
    if feat == "Forest": prod += 1
    if feat in ("Jungle", "Marsh"): food += 1
    if feat == "Floodplains": food += 1
    if feat == "Lake": food, prod = 1, 0
    if relief == "Mountains" or feat == "Glacier": food, prod = 0, 0
    passable = not (relief == "Mountains" or (feat == "Glacier" and base == "Snow"))
    return pd.Series(dict(physio_zone=zone, ecological_belt=belt3, terrain=base, civ_relief=relief, feature=feat,
                          civ_food=food, civ_prod=prod, passable=passable))


def main():
    T = time.time()
    hx, nepal = load()
    el = elevation(hx)
    lc = landcover(hx)
    hr = rivers(hx, nepal)
    df = hx[["id"]].reset_index(drop=True).join(el).join(lc)
    df["river"] = df.id.isin(hr)
    df["river_name"] = df.id.map(lambda i: hr[i]["main"] if i in hr else None)
    df["river_edges"] = df.id.map(lambda i: hr[i]["edges"] if i in hr else None)
    df = df.join(df.apply(classify, axis=1))
    fields = {
        "elev_mean": ("Mean elevation", "m", "Mean of Copernicus GLO-90 DEM cells in hex (Nepal part)", "copernicus_glo90"),
        "elev_min": ("Min elevation", "m", "Minimum DEM cell", "copernicus_glo90"),
        "elev_max": ("Max elevation", "m", "Maximum DEM cell (90 m; true summits slightly higher)", "copernicus_glo90"),
        "elev_p10": ("Elevation p10", "m", "10th percentile DEM cell", "copernicus_glo90"),
        "elev_p90": ("Elevation p90", "m", "90th percentile DEM cell", "copernicus_glo90"),
        "relief_m": ("Relief", "m", "elev_max - elev_min", "copernicus_glo90"),
        "slope_mean": ("Mean slope", "deg", "Mean slope of 90 m DEM (projected, central differences)", "copernicus_glo90"),
    }
    for nm in ["tree", "shrub", "grass", "crop", "built", "bare", "snow", "water", "wetland", "moss"]:
        fields["lc_" + nm] = (f"Land cover: {nm}", "fraction", f"Share of ESA WorldCover 2021 pixels classed {nm}"
                              + (" (incl. mangrove class)" if nm == "wetland" else "") + "; read at ~40 m (nearest decimation of 10 m)", "esa_worldcover_2021")
    fields.update({
        "river": ("River", "bool", "Hex crossed (>=1.5 km) by a named OSM river instance >=40 km long in Nepal", "osm_overpass_waterways"),
        "river_name": ("Main river", "", "Longest qualifying river crossing the hex", "osm_overpass_waterways"),
        "river_edges": ("River edges", "edge idx", "Flat-top hex edge indices (0=NE,1=N,2=NW,3=SW,4=S,5=SE) carrying a river; see rivers.json notes", "osm_overpass_waterways"),
        "physio_zone": ("Physiographic zone", "", "derived: elev_mean <300 Terai, <1000 Siwalik (Churia/inner Terai), <3000 Hill, <5000 Mountain, else Himal", "copernicus_glo90"),
        "ecological_belt": ("Ecological belt", "", "derived: 3-belt grouping of physio_zone (Terai | Hill=Siwalik+Hill | Mountain=Mountain+Himal); per-hex, not the official district-level belt", "copernicus_glo90"),
        "terrain": ("Civ base terrain", "", "derived: Snow if snow>=0.35 or elev_mean>=5200; Desert if bare(+0.5*moss)>=0.45; Tundra if elev_mean>=3800; Grassland if elev_mean<1000; else Plains", "copernicus_glo90"),
        "civ_relief": ("Civ relief", "", "derived: Mountains if elev_max>=6000 or elev_mean>=5000 (impassable); Hills if relief>=600 m or slope_mean>=12 deg; else Flat", "copernicus_glo90"),
        "feature": ("Civ feature", "", "derived: Lake if water>=0.5; Glacier if snow>=0.25; Marsh if wetland>=0.08; Jungle if tree>=0.4 and elev_mean<1000; Forest if tree>=0.4; Floodplains if river & Terai & crop>=0.4", "esa_worldcover_2021"),
        "civ_food": ("Base Food", "yield", "derived: Civ VI-style base food from terrain/feature (illustrative)", "copernicus_glo90"),
        "civ_prod": ("Base Production", "yield", "derived: Civ VI-style base production from terrain/relief/feature (illustrative)", "copernicus_glo90"),
        "passable": ("Passable", "bool", "derived: false for Mountains relief or Snow+Glacier", "copernicus_glo90"),
    })
    hexes = {}
    for _, r in df.iterrows():
        d = {}
        for k in fields:
            v = r[k]
            if isinstance(v, (float, np.floating)):
                if np.isnan(v): v = None
                elif k.startswith("lc_"): v = round(float(v), 3)
                elif k == "slope_mean": v = round(float(v), 1)
                else: v = int(round(v))
            elif isinstance(v, (np.bool_, bool)): v = bool(v)
            elif isinstance(v, np.integer): v = int(v)
            elif isinstance(v, list): v = [int(x) for x in v]
            d[k] = v
        hexes[r.id] = d
    sources = sorted({f[3] for f in fields.values()})
    out = dict(source_ids=sources,
               fields={k: dict(label=f[0], unit=f[1], description=f[2], source_id=f[3]) for k, f in fields.items()},
               hexes=hexes)
    os.makedirs(LAYERS, exist_ok=True)
    with open(os.path.join(LAYERS, "terrain.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(df.physio_zone.value_counts().to_dict()); print(df.terrain.value_counts().to_dict())
    print(df.civ_relief.value_counts().to_dict()); print(df.feature.value_counts(dropna=False).to_dict())
    print("elev range", df.elev_mean.min(), df.elev_max.max(), " river hexes", int(df.river.sum()))
    return df


if __name__ == "__main__":
    T = time.time()
    main()
    print("total %.0fs" % (time.time() - T))
