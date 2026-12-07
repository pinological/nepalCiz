"""
foundation_grid.py -- admin units + hex grid for Nepal Civ.

Inputs : data/raw/foundation/hdx/shp/npl_admin{0,1,2,3}.shp  (OCHA/HDX COD-AB Nepal, Survey Dept. source)
Outputs: data/grid/admin.json                     provinces / districts / munis with codes, names, centroid, area, parents
         data/grid/admin_simplified.geojson       province + district boundaries, coverage-simplified (~250 m) for web
         data/grid/munis_simplified.geojson       local-level (muni) boundaries, coverage-simplified (~150 m) for web
         data/grid/hexes.json                     hex grid (see docs/DATA_CONTRACT.md)
         data/grid/_hexes_proj.parquet            (internal) projected hex polygons used by later foundation steps

Hex grid: FLAT-TOP hexagons, axial coords (q, r), in a Lambert Azimuthal Equal-Area projection centred on
Nepal (GRID_CRS below). Flat-to-flat width = 8 km  => circumradius R = 8/sqrt(3) = 4.6188 km, area = 55.43 km2.
  centre x = ORIGIN_X + R * 1.5 * q
  centre y = ORIGIN_Y + R * sqrt(3) * (r + q/2)
A hex is kept if its centre lies in Nepal or >30% of its area overlaps Nepal.

Usage: python pipeline/foundation_grid.py
"""
import os, json, math, time
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from shapely.geometry import Polygon, Point, mapping

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "foundation", "hdx", "shp")
GRID = os.path.join(ROOT, "data", "grid")

GRID_CRS = "+proj=laea +lat_0=28.3 +lon_0=84.1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
HEX_WIDTH_M = 8000.0                       # flat-to-flat
R = HEX_WIDTH_M / math.sqrt(3)             # circumradius (= side length)
ORIGIN_X, ORIGIN_Y = 0.0, 0.0              # hex (0,0) centred on projection origin (84.1E, 28.3N)

MUNI_TYPES = {"1": "Metropolitan City", "2": "Sub-Metropolitan City", "3": "Municipality",
              "4": "Rural Municipality", "5": "Protected Area"}
PROVINCE_NAMES = {  # official English short names; HDX uses "Sudur Paschim"
    "NP01": "Koshi", "NP02": "Madhesh", "NP03": "Bagmati", "NP04": "Gandaki",
    "NP05": "Lumbini", "NP06": "Karnali", "NP07": "Sudurpashchim"}
PROVINCE_NAMES_NE = {
    "NP01": "कोशी", "NP02": "मधेश", "NP03": "बागमती", "NP04": "गण्डकी",
    "NP05": "लुम्बिनी", "NP06": "कर्णाली", "NP07": "सुदूरपश्चिम"}


def hex_center(q, r):
    return ORIGIN_X + R * 1.5 * q, ORIGIN_Y + R * math.sqrt(3) * (r + q / 2.0)


def hex_corners(cx, cy):
    # flat-top: corners at 0,60,...,300 degrees; corner i sits between edge directions
    return [(cx + R * math.cos(math.radians(60 * i)), cy + R * math.sin(math.radians(60 * i))) for i in range(6)]


def main():
    t0 = time.time()
    os.makedirs(GRID, exist_ok=True)
    a0 = gpd.read_file(os.path.join(RAW, "npl_admin0.shp"))
    a1 = gpd.read_file(os.path.join(RAW, "npl_admin1.shp"))
    a2 = gpd.read_file(os.path.join(RAW, "npl_admin2.shp"))
    a3 = gpd.read_file(os.path.join(RAW, "npl_admin3.shp"))
    P = lambda g: g.to_crs(GRID_CRS)
    a0p, a1p, a2p, a3p = P(a0), P(a1), P(a2), P(a3)
    for g in (a0p, a1p, a2p, a3p):
        g["geometry"] = g.geometry.make_valid()

    # ---------- admin.json ----------
    def cent(gp):
        rp = gp.geometry.representative_point()
        c = gpd.GeoSeries(gp.geometry.centroid, crs=GRID_CRS)
        # use centroid if inside polygon else representative point
        inside = gp.geometry.contains(c)
        pts = gpd.GeoSeries(np.where(inside, c, rp), crs=GRID_CRS).to_crs(4326)
        return [(round(p.x, 4), round(p.y, 4)) for p in pts]

    provinces = []
    for (i, r), c in zip(a1p.sort_values("adm1_pcode").iterrows(), cent(a1p.sort_values("adm1_pcode"))):
        provinces.append(dict(province_code=r.adm1_pcode, name=PROVINCE_NAMES[r.adm1_pcode],
                              name_hdx=r.adm1_name, name_ne=PROVINCE_NAMES_NE[r.adm1_pcode],
                              lon=c[0], lat=c[1], area_km2=round(r.geometry.area / 1e6, 1)))
    a2s = a2p.sort_values("adm2_pcode")
    districts = []
    for k, ((i, r), c) in enumerate(zip(a2s.iterrows(), cent(a2s))):
        districts.append(dict(district_code=r.adm2_pcode, name=r.adm2_name, province_code=r.adm1_pcode,
                              lon=c[0], lat=c[1], area_km2=round(r.geometry.area / 1e6, 1)))
    a3s = a3p.sort_values("adm3_pcode")
    munis = []
    for (i, r), c in zip(a3s.iterrows(), cent(a3s)):
        t = r.adm3_pcode[6]
        nm = r.adm3_name if t != "5" else f"{r.adm3_name} (protected area)"
        munis.append(dict(muni_code=r.adm3_pcode, name=r.adm3_name if t != "5" else nm,
                          type=MUNI_TYPES[t], type_code=int(t), is_local_level=t != "5",
                          district_code=r.adm2_pcode, province_code=r.adm1_pcode,
                          lon=c[0], lat=c[1], area_km2=round(r.geometry.area / 1e6, 2)))
    admin = dict(source_ids=["hdx_cod_ab_npl"],
                 notes="Codes are OCHA COD-AB P-codes. muni type from 7th char of P-code: 1 Metropolitan, 2 Sub-Metropolitan, "
                       "3 Municipality, 4 Rural Municipality, 5 Protected-area polygon outside any local level (not a local government). "
                       "753 local levels + 22 protected-area polygons.",
                 provinces=provinces, districts=districts, munis=munis)
    with open(os.path.join(GRID, "admin.json"), "w", encoding="utf-8") as f:
        json.dump(admin, f, ensure_ascii=False, separators=(",", ":"))
    print("admin:", len(provinces), "provinces", len(districts), "districts", len(munis), "munis",
          sum(m["is_local_level"] for m in munis), "local levels")

    # ---------- simplified boundaries ----------
    def csimp(gp, tol, props):
        geoms = shapely.coverage_simplify(np.array(gp.geometry.values), tol)
        out = gpd.GeoDataFrame(gp[props].copy(), geometry=list(geoms), crs=GRID_CRS).to_crs(4326)
        out["geometry"] = shapely.set_precision(out.geometry.values, 1e-4)
        return out
    d_s = csimp(a2s, 250, ["adm2_pcode", "adm2_name", "adm1_pcode"]).rename(
        columns={"adm2_pcode": "district_code", "adm2_name": "name", "adm1_pcode": "province_code"})
    d_s["level"] = "district"
    a1s = a1p.sort_values("adm1_pcode")
    p_s = csimp(a1s, 250, ["adm1_pcode"]).rename(columns={"adm1_pcode": "province_code"})
    p_s["name"] = p_s.province_code.map(PROVINCE_NAMES); p_s["level"] = "province"
    allb = pd.concat([p_s, d_s], ignore_index=True)
    allb.to_file(os.path.join(GRID, "admin_simplified.geojson"), driver="GeoJSON", COORDINATE_PRECISION=4)
    m_s = csimp(a3s, 150, ["adm3_pcode", "adm2_pcode"]).rename(columns={"adm3_pcode": "muni_code", "adm2_pcode": "district_code"})
    m_s["name"] = [m["name"] for m in munis]; m_s["type"] = [m["type"] for m in munis]
    m_s.to_file(os.path.join(GRID, "munis_simplified.geojson"), driver="GeoJSON", COORDINATE_PRECISION=4)

    # ---------- hex grid ----------
    nepal = shapely.union_all(a0p.geometry.values)
    minx, miny, maxx, maxy = nepal.bounds
    qmin = int(math.floor((minx - ORIGIN_X) / (1.5 * R))) - 2
    qmax = int(math.ceil((maxx - ORIGIN_X) / (1.5 * R))) + 2
    rows = []
    for q in range(qmin, qmax + 1):
        # y = R*sqrt3*(r + q/2)  =>  r range
        rmin = int(math.floor((miny - ORIGIN_Y) / (R * math.sqrt(3)) - q / 2.0)) - 2
        rmax = int(math.ceil((maxy - ORIGIN_Y) / (R * math.sqrt(3)) - q / 2.0)) + 2
        for r in range(rmin, rmax + 1):
            cx, cy = hex_center(q, r)
            rows.append((q, r, cx, cy, Polygon(hex_corners(cx, cy))))
    cand = gpd.GeoDataFrame(rows, columns=["q", "r", "px", "py", "geometry"], crs=GRID_CRS)
    shapely.prepare(nepal)
    cand = cand[shapely.intersects(nepal, cand.geometry.values)].copy()
    inter = shapely.intersection(cand.geometry.values, nepal)
    cand["area_km2"] = shapely.area(inter) / 1e6
    hexarea = cand.geometry.iloc[0].area / 1e6
    cin = shapely.contains_xy(nepal, cand.px.values, cand.py.values)
    keep = cin | (cand.area_km2 / hexarea > 0.30)
    hx = cand[keep].copy().reset_index(drop=True)
    hx["id"] = hx.q.astype(str) + "_" + hx.r.astype(str)
    print(f"hexes: {len(hx)} kept of {len(cand)} intersecting; hex area {hexarea:.2f} km2")

    # max-overlap admin assignment
    def assign(units, code_col, filt=None):
        u = units if filt is None else units[filt]
        ov = gpd.overlay(hx[["id", "geometry"]], u[[code_col, "geometry"]], how="intersection", keep_geom_type=True)
        ov["a"] = ov.geometry.area
        best = ov.sort_values("a", ascending=False).drop_duplicates("id").set_index("id")
        return best[code_col], ov
    hx["province_code"] = hx.id.map(assign(a1p, "adm1_pcode")[0])
    dser, dov = assign(a2p, "adm2_pcode")
    hx["district_code"] = hx.id.map(dser)
    a3p["is_ll"] = a3p.adm3_pcode.str[6] != "5"
    mser, mov = assign(a3p, "adm3_pcode", a3p.is_ll)
    hx["muni_code"] = hx.id.map(mser)
    # hexes lying entirely inside a protected-area polygon: fall back to the nearest local level
    miss = hx.muni_code.isna()
    if miss.any():
        ll_units = a3p[a3p.is_ll][["adm3_pcode", "geometry"]]
        nn = gpd.sjoin_nearest(gpd.GeoDataFrame(hx.loc[miss, ["id"]], geometry=gpd.points_from_xy(hx.loc[miss, "px"], hx.loc[miss, "py"]), crs=GRID_CRS),
                               ll_units, how="left").drop_duplicates("id").set_index("id")
        hx.loc[miss, "muni_code"] = hx.loc[miss, "id"].map(nn.adm3_pcode)
    hx["muni_fallback"] = miss
    pser, pov = assign(a3p, "adm3_pcode", ~a3p.is_ll)
    pov["frac"] = pov.a / (hexarea * 1e6)
    pa = pov.groupby("id").frac.sum()
    hx["pa_frac"] = hx.id.map(pa).fillna(0).round(3)
    # district share list (for splitting district values onto hexes)
    dov["frac"] = dov.a / dov.groupby("id").a.transform("sum")
    dshare = dov[dov.frac > 0.02].groupby("id").apply(
        lambda g: {k: round(v, 3) for k, v in zip(g.adm2_pcode, g.frac)}, include_groups=False)
    hx["district_shares"] = hx.id.map(dshare)

    ll = gpd.GeoSeries(gpd.points_from_xy(hx.px, hx.py), crs=GRID_CRS).to_crs(4326)
    polys = hx.geometry.to_crs(4326)
    out = []
    for i, h in hx.iterrows():
        out.append(dict(
            id=h.id, q=int(h.q), r=int(h.r),
            lon=round(ll.iloc[i].x, 4), lat=round(ll.iloc[i].y, 4),
            poly=[[round(x, 4), round(y, 4)] for x, y in list(polys.iloc[i].exterior.coords)[:-1]],
            province_code=h.province_code, district_code=h.district_code,
            muni_code=None if pd.isna(h.muni_code) else h.muni_code,
            area_km2=round(h.area_km2, 2), pa_frac=float(h.pa_frac),
            district_shares=h.district_shares if isinstance(h.district_shares, dict) else {h.district_code: 1.0}))
    with open(os.path.join(GRID, "hexes.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    hx[["id", "q", "r", "px", "py", "area_km2", "geometry"]].to_parquet(os.path.join(GRID, "_hexes_proj.parquet"))
    print("missing muni:", hx.muni_code.isna().sum(), " missing district:", hx.district_code.isna().sum())
    print("districts covered by >=1 hex as max-overlap:", hx.district_code.nunique(),
          " munis:", hx.muni_code.nunique())
    print("total Nepal area in hexes km2: %.0f (Nepal %.0f)" % (hx.area_km2.sum(), nepal.area / 1e6))
    print("done in %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
