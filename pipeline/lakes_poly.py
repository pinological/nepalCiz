"""lakes_poly.py -- real lake outlines (OSM) for the painted map: web/data/lakes_poly.json

Reads the raw Overpass lake files fetched by foundation_download.py, builds the polygons the same way foundation_terrain.py does,
projects them to the map's km coordinates and writes simplified outer rings for lakes >= 0.25 km2.
Run: python pipeline/lakes_poly.py
"""
import json, os
import shapely
import geopandas as gpd
from pyproj import Transformer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "foundation", "osm")
GRID_CRS = "+proj=laea +lat_0=28.3 +lon_0=84.1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"

els = [e for e in json.load(open(os.path.join(RAW, "lakes.json"), encoding="utf-8"))["elements"] if e["type"] == "way"]
relp = os.path.join(RAW, "lakes_rel.json")
if os.path.exists(relp):
    els += json.load(open(relp, encoding="utf-8"))["elements"]
rows = []
for e in els:
    t = e.get("tags", {})
    if t.get("water") not in ("lake", "reservoir", "glacial_lake", None) or t.get("waterway"):
        continue
    nm = t.get("name:en") or t.get("name")
    try:
        if e["type"] == "way":
            g = e.get("geometry")
            if not g or len(g) < 4:
                continue
            poly = shapely.Polygon([(p["lon"], p["lat"]) for p in g])
        else:
            lines = [shapely.LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
                     for m in e.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
            poly = shapely.union_all(list(shapely.polygonize(lines).geoms))
        poly = shapely.make_valid(poly)
    except Exception:
        continue
    rows.append(dict(name=nm, water=t.get("water") or "lake", geometry=poly))
g = gpd.GeoDataFrame(rows, crs=4326).to_crs(GRID_CRS)
g["area"] = g.geometry.area / 1e6
g = g[g.area >= 0.25].sort_values("area", ascending=False)
g = g.drop_duplicates("name") if g.name.notna().all() else g
out = []
for _, r in g.iterrows():
    geom = r.geometry.simplify(40)  # metres
    polys = [geom] if geom.geom_type == "Polygon" else [p for p in getattr(geom, "geoms", []) if p.geom_type == "Polygon"]
    rings = []
    for p in polys:
        if p.area < 1e5:
            continue
        rings.append([round(v / 1000, 2) for xy in p.exterior.coords for v in xy])
    if rings:
        out.append({"name": r["name"], "type": "glacial_lake" if r["water"] == "glacial_lake" else "lake", "area": round(float(r["area"]), 2), "rings": rings})
dst = os.path.join(ROOT, "web", "data", "lakes_poly.json")
json.dump(out, open(dst, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(len(out), "lakes ->", dst, round(os.path.getsize(dst) / 1024), "KB")
print([x["name"] for x in out if x["name"] and any(k in x["name"] for k in ("Phewa", "Begnas", "Rupa", "Rara", "Tilicho"))])
