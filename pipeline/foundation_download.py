"""
foundation_download.py -- fetch raw inputs for the Foundation (geometry & terrain) step.

Downloads (idempotent; skips files that already exist):
  * HDX COD-AB Nepal admin boundaries (shapefile zip + xlsx)          -> data/raw/foundation/hdx/
  * Copernicus DEM GLO-90 1x1 degree COG tiles covering Nepal (AWS)   -> data/raw/foundation/dem/
  * ESA WorldCover 10m 2021 v200, read as a ~40 m decimated mosaic
    via HTTP range requests on the COG overviews                       -> data/raw/foundation/worldcover/
  * OSM rivers (waterway=river) + named water bodies, Nepal bbox, Overpass -> data/raw/foundation/osm/

Usage:  python pipeline/foundation_download.py
"""
import os, sys, zipfile, json, time
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "foundation")
UA = {"User-Agent": "nepal-civ-data-pipeline/0.1"}


def fetch(url, path, timeout=600):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return True
    os.makedirs(os.path.dirname(path), exist_ok=True)
    r = requests.get(url, headers=UA, stream=True, timeout=timeout)
    if r.status_code != 200:
        print("  !", r.status_code, url)
        return False
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    os.replace(tmp, path)
    return True


def hdx():
    base = "https://data.humdata.org/dataset/07db728a-4f0f-4e98-8eb0-8fa9df61f01c/resource/"
    d = os.path.join(RAW, "hdx")
    z = os.path.join(d, "npl_admin_boundaries.shp.zip")
    fetch(base + "b6ab1a5a-8b6e-41fb-a61f-8202ce98d16c/download/npl_admin_boundaries.shp.zip", z)
    fetch(base + "5bf18581-ef08-471c-b5d4-582c2d70228d/download/npl_admin_boundaries.xlsx",
          os.path.join(d, "npl_admin_boundaries.xlsx"))
    if not os.path.exists(os.path.join(d, "shp", "npl_admin3.shp")):
        with zipfile.ZipFile(z) as zf:
            zf.extractall(os.path.join(d, "shp"))


def dem():
    d = os.path.join(RAW, "dem")
    for lat in range(26, 31):
        for lon in range(80, 89):
            name = f"Copernicus_DSM_COG_30_N{lat:02d}_00_E{lon:03d}_00_DEM"
            url = f"https://copernicus-dem-90m.s3.amazonaws.com/{name}/{name}.tif"
            ok = fetch(url, os.path.join(d, name + ".tif"))
            print("dem", name, "ok" if ok else "missing")


def worldcover(res_deg=1/2700.0):
    """Read WorldCover tiles at a decimated resolution (~1/2700 deg ~ 37-41 m) and mosaic
    into one GeoTIFF for Nepal bbox. Uses nearest overview => class fractions stay unbiased."""
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds
    from rasterio.transform import from_origin
    out = os.path.join(RAW, "worldcover", "worldcover2021_nepal_decimated.tif")
    if os.path.exists(out):
        return
    os.makedirs(os.path.dirname(out), exist_ok=True)
    W, S, E, N = 80.0, 26.3, 88.25, 30.5
    nx = int(round((E - W) / res_deg)); ny = int(round((N - S) / res_deg))
    mosaic = np.zeros((ny, nx), dtype="uint8")
    tiles = [(la, lo) for la in (24, 27, 30) for lo in (78, 81, 84, 87)]
    env = rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                       GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2")
    with env:
        for la, lo in tiles:
            t = f"N{la:02d}E{lo:03d}"
            url = f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{t}_Map.tif"
            tw, ts, te, tn = lo, la, lo + 3, la + 3
            bw, bs, be, bn = max(W, tw), max(S, ts), min(E, te), min(N, tn)
            if bw >= be or bs >= bn:
                continue
            t0 = time.time()
            try:
                with rasterio.open(url) as src:
                    win = from_bounds(bw, bs, be, bn, src.transform)
                    ox = int(round((bw - W) / res_deg)); oy = int(round((N - bn) / res_deg))
                    w = int(round((be - bw) / res_deg)); h = int(round((bn - bs) / res_deg))
                    arr = src.read(1, window=win, out_shape=(h, w), resampling=rasterio.enums.Resampling.nearest)
                    sub = mosaic[oy:oy + h, ox:ox + w]
                    m = arr[:sub.shape[0], :sub.shape[1]]
                    sub[m > 0] = m[m > 0]
                print("worldcover", t, "%.0fs" % (time.time() - t0))
            except Exception as e:
                print("worldcover", t, "FAILED", e)
    prof = dict(driver="GTiff", width=nx, height=ny, count=1, dtype="uint8", crs="EPSG:4326",
                transform=from_origin(W, N, res_deg, res_deg), compress="deflate", tiled=True)
    with rasterio.open(out, "w", **prof) as dst:
        dst.write(mosaic, 1)


def overpass(q, out):
    if os.path.exists(out):
        return
    os.makedirs(os.path.dirname(out), exist_ok=True)
    for ep in ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
               "https://overpass.kumi.systems/api/interpreter"]:
        try:
            r = requests.post(ep, data={"data": q}, headers=UA, timeout=900)
            if r.status_code == 200 and b'"elements"' in r.content[:2000]:
                open(out, "wb").write(r.content); print("ok", out, len(r.content)); return
            print("overpass", ep, r.status_code)
        except Exception as e:
            print("overpass", ep, e)


def osm():
    """Rivers/lakes for the Nepal bbox (clipped to Nepal later). 'out tags geom' drops relation members,
    so lake relations are fetched separately with 'out geom'."""
    bb = "(26.3,80.0,30.5,88.25)"
    d = os.path.join(RAW, "osm")
    overpass(f'[out:json][timeout:500];way["waterway"="river"]{bb};out tags geom;', os.path.join(d, "rivers_ways.json"))
    overpass(f'[out:json][timeout:500];(way["natural"="water"]["name"]{bb};relation["natural"="water"]["name"]{bb};);out tags geom;',
             os.path.join(d, "lakes.json"))
    overpass(f'[out:json][timeout:300];relation["natural"="water"]["name"]{bb};out geom;', os.path.join(d, "lakes_rel.json"))


if __name__ == "__main__":
    which = sys.argv[1:] or ["hdx", "dem", "worldcover", "osm"]
    for w in which:
        t0 = time.time(); globals()[w](); print(w, "done in %.0fs" % (time.time() - t0))
