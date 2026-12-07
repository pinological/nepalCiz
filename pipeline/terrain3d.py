"""terrain3d.py -- terrain data for the 3D viewer (web/3d/): elevation + ground colour in the app's world frame.

Run:  python pipeline/terrain3d.py            (re-runnable; downloads only missing DEM tiles)

Outputs (web/3d/data/):
  height.png   8-bit RGB PNG, lossless.  v = R*256 + G (0..65535);  metres = v/65535*(hMax-hMin)+hMin ;  B = 0 (reserved).
               Row 0 = NORTH (max y), column 0 = WEST (min x).
  color.webp   RGB ground colour, 2x the height resolution, same extent/orientation. No baked hillshade (shade it in the shader).
  meta.json    extent in world km (same frame as web/data/world.json hx/hy, lakes_poly.json, rivers), pixel sizes, hMin/hMax.

World frame: LAEA km, x east / y north, centre 28.3N 84.1E (the project's GRID_CRS, as in pipeline/civ.py).
Both images cover EXACTLY [xmin,xmax] x [ymin,ymax] edge to edge:   u = (x-xmin)/(xmax-xmin),  v = (ymax-y)/(ymax-ymin)
(v measured from the top = north).  A pixel (col,row) covers x in [xmin+col*k, xmin+(col+1)*k], y in [ymax-(row+1)*k, ymax-row*k].

Sources: Copernicus DEM GLO-90 (AWS, same tiles as foundation_download.py, plus the extra tiles needed for the margin),
ESA WorldCover 2021 (data/raw/foundation/worldcover), project rivers/lakes (web/data/world.json, web/data/lakes_poly.json).

Heights: the 90 m DEM is resampled down to ~0.7 km/px. Plain averaging flattens the Himalaya (Everest averages ~7.6 km over a pixel),
so high ground blends the area-average with the area-MAXIMUM (weight ramps 0 -> 0.9 between 3000 m and 5500 m): valleys keep their
average height, big peaks keep their summit height.
"""
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import rasterio
import requests
from PIL import Image
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.transform import Affine
from rasterio.warp import reproject

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "foundation")
DEM_DIR = os.path.join(RAW, "dem")
WC = os.path.join(RAW, "worldcover", "worldcover2021_nepal_decimated.tif")
OUT = os.path.join(ROOT, "web", "3d", "data")
GRID_CRS = "+proj=laea +lat_0=28.3 +lon_0=84.1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
TF = Transformer.from_crs("EPSG:4326", GRID_CRS, always_xy=True)
INV = Transformer.from_crs(GRID_CRS, "EPSG:4326", always_xy=True)

MARGIN_KM = 90.0
MAX_W = 1400
TARGET_KM_PER_PX = 0.5
COLOR_SCALE = 2
VERT_EXAGG_HINT = 1.8


# ----------------------------------------------------------------------------- extent
def hex_extent():
    hexes = json.load(open(os.path.join(ROOT, "data", "grid", "hexes.json"), encoding="utf-8"))
    xs, ys = [], []
    for h in hexes:
        for lo, la in h["poly"]:
            x, y = TF.transform(lo, la)
            xs.append(x / 1000)
            ys.append(y / 1000)
    return min(xs), max(xs), min(ys), max(ys)


def make_grid():
    x0, x1, y0, y1 = hex_extent()
    xmin, xmax, ymin, ymax = x0 - MARGIN_KM, x1 + MARGIN_KM, y0 - MARGIN_KM, y1 + MARGIN_KM
    w = min(MAX_W, int(round((xmax - xmin) / TARGET_KM_PER_PX)))
    k = (xmax - xmin) / w
    h = int(math.ceil((ymax - ymin) / k))
    ymax = ymin + h * k  # grow north a little so the row count is an integer
    return dict(xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax, w=w, h=h, k=k)


# ----------------------------------------------------------------------------- DEM tiles
def tile_name(lat, lon):
    return f"Copernicus_DSM_COG_30_N{lat:02d}_00_E{lon:03d}_00_DEM"


def needed_tiles(g):
    need = set()
    for u in np.linspace(0, 1, 90):
        for v in np.linspace(0, 1, 60):
            lon, lat = INV.transform((g["xmin"] + u * (g["xmax"] - g["xmin"])) * 1000, (g["ymin"] + v * (g["ymax"] - g["ymin"])) * 1000)
            need.add((int(math.floor(lat)), int(math.floor(lon))))
    return sorted(need)


def fetch_tile(args):
    lat, lon = args
    name = tile_name(lat, lon)
    dst = os.path.join(DEM_DIR, name + ".tif")
    if os.path.exists(dst) and os.path.getsize(dst) > 1000:
        return name, "have"
    url = f"https://copernicus-dem-90m.s3.amazonaws.com/{name}/{name}.tif"
    for attempt in range(3):
        try:
            r = requests.get(url, stream=True, timeout=120)
            if r.status_code == 404:
                return name, "missing(404)"
            r.raise_for_status()
            with open(dst + ".part", "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            os.replace(dst + ".part", dst)
            return name, "downloaded"
        except Exception as e:  # retry
            err = str(e)[:80]
            time.sleep(2)
    return name, "FAILED " + err


def ensure_dem(g):
    os.makedirs(DEM_DIR, exist_ok=True)
    tiles = needed_tiles(g)
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(fetch_tile, tiles))
    got = [n for n, s in res if s in ("have", "downloaded")]
    print("DEM tiles needed %d: have %d, downloaded %d, missing %s" % (
        len(tiles), sum(s == "have" for _, s in res), sum(s == "downloaded" for _, s in res), [n for n, s in res if s not in ("have", "downloaded")]))
    return [os.path.join(DEM_DIR, n + ".tif") for n in got]


def build_height(g, paths):
    tr = Affine(g["k"] * 1000, 0, g["xmin"] * 1000, 0, -g["k"] * 1000, g["ymax"] * 1000)
    avg = np.full((g["h"], g["w"]), np.nan, np.float32)
    mx = np.full((g["h"], g["w"]), np.nan, np.float32)
    for p in paths:
        with rasterio.open(p) as src:
            for arr, how in ((avg, Resampling.average), (mx, Resampling.max)):
                tmp = np.full(arr.shape, np.nan, np.float32)
                reproject(source=rasterio.band(src, 1), destination=tmp, dst_transform=tr, dst_crs=GRID_CRS,
                          resampling=how, dst_nodata=np.nan, init_dest_nodata=True, num_threads=4)
                m = ~np.isnan(tmp)
                arr[m] = tmp[m]
    hole = np.isnan(avg)
    print("DEM cells without data: %.2f%%" % (100 * hole.mean()))
    if hole.any():  # nearest valid value
        from scipy import ndimage as ndi
        idx = ndi.distance_transform_edt(hole, return_distances=False, return_indices=True)
        avg = avg[tuple(idx)]
        mx = np.where(np.isnan(mx), avg, mx)
    mx = np.maximum(mx, avg)
    t = np.clip((avg - 2500.0) / 2200.0, 0, 1)
    h = avg + t * (mx - avg)
    h = cv2.GaussianBlur(h, (0, 0), 0.42, borderType=cv2.BORDER_REFLECT)  # kill DEM stair-steps only
    return np.clip(h, -50, None).astype(np.float32)


def save_height(h, g, path):
    h_min = float(math.floor(h.min() / 10) * 10)
    h_max = float(math.ceil(h.max() / 10) * 10)
    v = np.round((h - h_min) / (h_max - h_min) * 65535).astype(np.uint16)
    rgb = np.zeros(h.shape + (3,), np.uint8)
    rgb[..., 0] = v >> 8
    rgb[..., 1] = v & 255
    Image.fromarray(rgb, "RGB").save(path, optimize=True, compress_level=9)
    size = os.path.getsize(path)
    if size > 3 * 1024 * 1024:  # entropy of the low byte: quantise to 4 steps (0.54 m) if the PNG is too big
        v = (v >> 2) << 2
        rgb[..., 0] = v >> 8
        rgb[..., 1] = v & 255
        Image.fromarray(rgb, "RGB").save(path, optimize=True, compress_level=9)
    return h_min, h_max


# ----------------------------------------------------------------------------- colour
CLASS_RGB = {  # ESA WorldCover class -> natural Himalayan palette
    10: (38, 82, 40),     # tree      deep green
    20: (110, 118, 62),   # shrub     olive
    30: (150, 158, 78),   # grass     yellow-green
    40: (172, 164, 74),   # crop      golden green
    50: (152, 142, 130),  # built     warm grey
    60: (178, 152, 114),  # bare      tan / ochre
    70: (226, 238, 248),  # snow/ice  white-blue
    80: (60, 120, 170),   # water
    90: (62, 128, 120),   # wetland   teal
    95: (50, 110, 70),    # mangrove
    100: (128, 138, 112), # moss      grey-green
}
WATER = np.array((62, 124, 178), np.float32)
SNOW = np.array((238, 245, 251), np.float32)
ROCK = np.array((128, 122, 114), np.float32)
TUNDRA = np.array((158, 142, 112), np.float32)
FARM_GOLD = np.array((190, 174, 84), np.float32)
FARM_GREEN = np.array((118, 150, 62), np.float32)
FARM_BROWN = np.array((158, 128, 82), np.float32)
FOREST = np.array((46, 92, 46), np.float32)
SCRUB = np.array((120, 126, 70), np.float32)
GRASS = np.array((150, 156, 78), np.float32)

rng = np.random.default_rng(20261127)


def fbm(shape, scales, weights=None):
    """Sum of smoothed random fields, each 'scale' pixels wide; result roughly in [-1, 1]."""
    h, w = shape
    out = np.zeros(shape, np.float32)
    wts = weights or [1.0] * len(scales)
    for s, wt in zip(scales, wts):
        small = rng.standard_normal((max(2, int(h / s) + 2), max(2, int(w / s) + 2))).astype(np.float32)
        out += wt * cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    out /= sum(wts)
    return out / (np.abs(out).max() + 1e-6)


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def build_color(g, h_height):
    cw, ch = g["w"] * COLOR_SCALE, g["h"] * COLOR_SCALE
    kc = g["k"] / COLOR_SCALE
    hc = cv2.resize(h_height, (cw, ch), interpolation=cv2.INTER_CUBIC)
    tr = Affine(kc * 1000, 0, g["xmin"] * 1000, 0, -kc * 1000, g["ymax"] * 1000)
    cls = np.zeros((ch, cw), np.uint8)
    with rasterio.open(WC) as src:
        reproject(source=rasterio.band(src, 1), destination=cls, dst_transform=tr, dst_crs=GRID_CRS,
                  resampling=Resampling.mode, dst_nodata=0, init_dest_nodata=True, num_threads=4)
    have = cls > 0
    print("WorldCover covers %.1f%% of the colour map" % (100 * have.mean()))

    lut = np.zeros((256, 3), np.float32)
    for c, rgb in CLASS_RGB.items():
        lut[c] = rgb
    col = lut[cls]

    # ---- farmland look shared by WorldCover "crop" and the fallback plain, so there is no seam between them:
    # smooth patches of green / gold / fallow (no hard blobs)
    patch = fbm((ch, cw), [140, 45, 16], [1.0, 0.8, 0.5])
    patch = cv2.GaussianBlur(patch, (0, 0), 3.0)
    p = patch / (np.abs(patch).max() + 1e-6) * 1.6
    w_gold = smoothstep(-0.1, 0.7, p)[..., None]
    w_brown = smoothstep(0.1, 0.9, -p)[..., None]
    farm = FARM_GREEN * (1 - w_gold - w_brown).clip(0, 1) + FARM_GOLD * w_gold + FARM_BROWN * w_brown
    col = np.where((cls == 40)[..., None], farm, col)
    # forest: lighter and warmer in the subtropical lowlands, darker and bluer high up
    f_t = smoothstep(700, 3300, hc)[..., None]
    forest = np.array((70, 116, 56), np.float32) * (1 - f_t) + np.array((34, 72, 52), np.float32) * f_t
    col = np.where((cls == 10)[..., None], forest, col)

    # ---- fallback outside WorldCover (Tibet north, India south/east/west): from elevation
    fb = np.zeros_like(col)
    fb[:] = farm                                    # Indo-Gangetic plain
    # foothills: forest -> scrub/grass -> tundra with elevation
    t1 = smoothstep(350, 700, hc)[..., None]       # plain -> forest
    fb = fb * (1 - t1) + forest * t1
    t2 = smoothstep(1700, 2600, hc)[..., None]     # forest -> scrub / grass
    fb = fb * (1 - t2) + np.where(patch[..., None] > 0, SCRUB, GRASS) * t2
    t3 = smoothstep(3500, 4300, hc)[..., None]     # -> dry tan tundra (Tibetan plateau)
    fb = fb * (1 - t3) + TUNDRA * t3
    t4 = smoothstep(4700, 5500, hc)[..., None]     # high bare rock
    fb = fb * (1 - t4) + ROCK * t4
    # feathered join with the WorldCover area (and WorldCover itself is trusted only away from its rectangle's edge)
    hv = have.astype(np.float32)
    hv[:2, :] = hv[-2:, :] = hv[:, :2] = hv[:, -2:] = 0
    hv_f = cv2.GaussianBlur(hv, (0, 0), 22)[..., None]
    hv_f = np.clip((hv_f - 0.15) / 0.7, 0, 1)
    col = np.where(have[..., None], col, fb)  # empty cells are black in the LUT: never blend them in
    col = col * hv_f + fb * (1 - hv_f)

    # ---- everywhere: high ground greys out, then snow
    bare_t = smoothstep(4300, 5300, hc)[..., None] * np.isin(cls, (0, 60, 20, 30))[..., None]
    col = col * (1 - 0.6 * bare_t) + ROCK * (0.6 * bare_t)
    snow_t = smoothstep(5250, 5750, hc)[..., None]
    col = col * (1 - 0.96 * snow_t) + SNOW * (0.96 * snow_t)
    ice = (cls == 70)[..., None] & (hc < 5600)[..., None]
    col = np.where(ice, np.array((214, 230, 244), np.float32), col)

    # ---- blend class edges, then fine texture so it is not flat
    col = cv2.GaussianBlur(col, (0, 0), 1.1)
    n1 = fbm((ch, cw), [3, 9, 27], [0.6, 0.8, 1.0])
    lum = 1 + 0.085 * n1
    crop_like = ((cls == 40) | (~have & (hc < 400)))[..., None]
    hue = (fbm((ch, cw), [6, 14], [1.0, 0.7])[..., None] * np.array((10, 6, -8), np.float32)) * crop_like
    col = col * lum[..., None] + hue
    return col, cls, hc, kc


def burn_water(col, g, kc):
    h, w = col.shape[:2]
    world = json.load(open(os.path.join(ROOT, "web", "data", "world.json"), encoding="utf-8"))
    lakes = json.load(open(os.path.join(ROOT, "web", "data", "lakes_poly.json"), encoding="utf-8"))
    ss = 3  # supersample the mask so thin lines stay smooth
    mask = np.zeros((h * ss, w * ss), np.uint8)

    def px(xs, ys):
        return np.stack([(np.asarray(xs) - g["xmin"]) / kc * ss, (g["ymax"] - np.asarray(ys)) / kc * ss], 1)

    for rv in world["rivers"]:
        th = 3 if rv["len"] > 300 else 2 if rv["len"] > 120 else 1
        for ln in rv["lines"]:
            a = np.asarray(ln, np.float64).reshape(-1, 2)
            if len(a) < 2:
                continue
            pts = np.round(px(a[:, 0], a[:, 1])).astype(np.int32)
            cv2.polylines(mask, [pts], False, 255, thickness=th * ss, lineType=cv2.LINE_8)
    nlake = 0
    for lk in lakes:
        for ring in lk["rings"]:
            a = np.asarray(ring, np.float64).reshape(-1, 2)
            pts = np.round(px(a[:, 0], a[:, 1])).astype(np.int32)
            cv2.fillPoly(mask, [pts], 255)
        nlake += 1
    m = cv2.resize(mask, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    m = np.clip(m * 1.15, 0, 1)[..., None]
    # slightly darker, deeper blue toward the middle of wide water
    deep = cv2.GaussianBlur(m[..., 0], (0, 0), 2.5)[..., None]
    water = WATER * (1 - 0.18 * deep) + np.array((8, 18, 30), np.float32) * 0.0
    print("burned %d rivers and %d lakes" % (len(world["rivers"]), nlake))
    return col * (1 - m) + water * m


# ----------------------------------------------------------------------------- validation helpers
def to_xy_km(lon, lat):
    x, y = TF.transform(lon, lat)
    return x / 1000, y / 1000


def sample(h, g, lon, lat, rad_km=0.0):
    x, y = to_xy_km(lon, lat)
    c = int((x - g["xmin"]) / g["k"])
    r = int((g["ymax"] - y) / g["k"])
    n = int(round(rad_km / g["k"]))
    win = h[max(0, r - n):r + n + 1, max(0, c - n):c + n + 1]
    return (float(win.max()), float(win.mean())) if n else (float(h[r, c]), float(h[r, c]))


def hillshade(h, g, azimuth=315.0, altitude=45.0, exag=2.2):
    cell = g["k"] * 1000.0
    dzdy, dzdx = np.gradient(h * exag, cell)
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    az = np.radians(360 - azimuth + 90)
    alt = np.radians(altitude)
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(shade, 0, 1)


def main():
    os.makedirs(OUT, exist_ok=True)
    g = make_grid()
    print("extent km x %.1f..%.1f  y %.1f..%.1f  -> height %dx%d @ %.3f km/px" % (g["xmin"], g["xmax"], g["ymin"], g["ymax"], g["w"], g["h"], g["k"]))
    paths = ensure_dem(g)
    h = build_height(g, paths)
    hp = os.path.join(OUT, "height.png")
    h_min, h_max = save_height(h, g, hp)
    print("height range %.0f..%.0f m, PNG %.2f MB" % (h_min, h_max, os.path.getsize(hp) / 1048576))

    col, cls, hc, kc = build_color(g, h)
    col = burn_water(col, g, kc)
    rgb = np.clip(col, 0, 255).astype(np.uint8)
    cp = os.path.join(OUT, "color.webp")
    Image.fromarray(rgb, "RGB").save(cp, "WEBP", quality=88, method=6)
    print("color %dx%d, WEBP %.2f MB" % (rgb.shape[1], rgb.shape[0], os.path.getsize(cp) / 1048576))

    meta = {"projection": GRID_CRS, "xmin": round(g["xmin"], 3), "xmax": round(g["xmax"], 3), "ymin": round(g["ymin"], 3), "ymax": round(g["ymax"], 3),
            "heightW": g["w"], "heightH": g["h"], "colorW": g["w"] * COLOR_SCALE, "colorH": g["h"] * COLOR_SCALE,
            "kmPerPx": round(g["k"], 5), "hMin": h_min, "hMax": h_max, "vertExaggerationHint": VERT_EXAGG_HINT}
    json.dump(meta, open(os.path.join(OUT, "meta.json"), "w"), indent=1)

    # ---- preview + checks
    prev = os.path.join(ROOT, "art", "terrain3d_preview.png")
    shade = hillshade(h, g)
    small = cv2.resize(rgb, (g["w"], g["h"]), interpolation=cv2.INTER_AREA).astype(np.float32)
    out = np.clip(small * (0.35 + 0.9 * shade[..., None]), 0, 255).astype(np.uint8)
    Image.fromarray(out, "RGB").save(prev)
    print("preview ->", prev)
    checks = {"Everest (86.925E 27.988N)": (86.925, 27.9881, 8.0), "Kathmandu (85.324E 27.717N)": (85.324, 27.7172, 0),
              "Pokhara (83.986E 28.21N)": (83.9856, 28.2096, 0), "Rara lake (82.09E 29.53N)": (82.0927, 29.5294, 0),
              "Kagbeni / Kali Gandaki (83.77E 28.83N)": (83.7706, 28.8349, 0), "Birgunj (84.88E 27.01N)": (84.88, 27.0104, 0),
              "Lhasa-side plateau (86.0E 30.8N)": (86.0, 30.8, 0)}
    for k, (lo, la, rad) in checks.items():
        mxv, avv = sample(h, g, lo, la, rad)
        print("  %-42s height max %.0f m  mean %.0f m" % (k, mxv, avv))
    x, y = -14.84, -9.78
    c, r = int((x - g["xmin"]) / kc), int((g["ymax"] - y) / kc)
    print("  Phewa (-14.84,-9.78) colour RGB", rgb[r, c].tolist(), "(water-ish if B > R)")
    print("meta:", json.dumps(meta))


if __name__ == "__main__":
    main()
