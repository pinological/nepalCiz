"""Turn raw Krea renders (art/raw/*.png) into web assets (web/art/**.webp).

- icon / tile: flood-fill the flat dark backdrop from the borders into transparency, autocrop, resize.
- portrait / scene / title: plain resize (no cut-out).
- every texture and sprite also gets a small twin in tex_small/ and sprites_small/ (LOD: the map paints the
  small twin while the full-resolution art streams in).
Usage: python tools/process_art.py [--force]
"""
import json, pathlib, sys
import numpy as np
import cv2
from PIL import Image, ImageFilter, ImageDraw
from scipy import ndimage as ndi

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "art" / "raw"
OUT = ROOT / "web" / "art"
SPEC = json.loads((ROOT / "tools" / "art_prompts.json").read_text(encoding="utf-8"))
KIND = {it["name"]: it.get("kind", "icon") for it in SPEC["items"]}
FORCE = "--force" in sys.argv


def cutout(im, tol=34):
    rgb = np.asarray(im.convert("RGB")).astype(np.int16)
    h, w, _ = rgb.shape
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    near = (np.abs(rgb - bg).sum(axis=2) < tol)
    lab, n = ndi.label(near)
    edge_labels = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    bgmask = np.isin(lab, list(edge_labels))
    alpha = (~bgmask).astype(np.uint8) * 255
    alpha = ndi.binary_opening(alpha > 0, iterations=2)  # drop specks
    lab2, n2 = ndi.label(alpha)
    if n2 > 1:  # keep only the large components
        sizes = ndi.sum(alpha, lab2, range(1, n2 + 1))
        keep = [i + 1 for i, s in enumerate(sizes) if s > 0.002 * h * w]
        alpha = np.isin(lab2, keep)
    alpha = ndi.binary_fill_holes(alpha)
    a = Image.fromarray((alpha * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2))
    out = im.convert("RGBA")
    out.putalpha(a)
    return out.crop(out.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox())


def hexcrop(im, out_w=512, shrink=0.435):
    """Crop a cut-out tile to an exact flat-top regular hexagon (so tiles sit flush on the map grid).
    The art is an isometric hex with a dirt rim and a thick base; we keep only the painted top face."""
    a = im.getchannel("A")
    x0, y0, x1, y1 = a.point(lambda v: 255 if v > 16 else 0).getbbox()
    w = x1 - x0
    R = w * shrink                       # hex circumradius in source pixels
    cx = (x0 + x1) / 2
    cy = y0 + 0.07 * w + 0.866 * R      # centre of the top face
    ow, oh = out_w, round(out_w * 0.8660254)
    k = 4                                 # supersample the mask for clean edges
    mask = Image.new("L", (ow * k, oh * k), 0)
    ImageDraw.Draw(mask).polygon([(0, oh * k / 2), (ow * k / 4, 0), (ow * k * 3 / 4, 0), (ow * k, oh * k / 2),
                                  (ow * k * 3 / 4, oh * k), (ow * k / 4, oh * k)], fill=255)
    mask = mask.resize((ow, oh), Image.LANCZOS)
    box = (cx - R, cy - 0.866 * R, cx + R, cy + 0.866 * R)
    crop = im.convert("RGB").transform((ow, oh), Image.EXTENT, box, Image.BICUBIC)
    # paint over any background that leaked into the hex (dark wedges at the corners / ragged rim)
    ac = np.asarray(a.transform((ow, oh), Image.EXTENT, box, Image.BILINEAR))
    hole = ((ac < 235) & (np.asarray(mask) > 0)).astype(np.uint8) * 255
    if hole.any():
        hole = cv2.dilate(hole, np.ones((9, 9), np.uint8))
        bgr = cv2.cvtColor(np.asarray(crop), cv2.COLOR_RGB2BGR)
        bgr = cv2.inpaint(bgr, hole, 9, cv2.INPAINT_TELEA)
        crop = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    out = crop.convert("RGBA")
    out.putalpha(mask)
    return out


def flatten_light(im, sigma=70):
    """Remove the slow brightness / colour gradient of a texture (keeps the fine detail) so it can wrap without a seam."""
    a = np.asarray(im.convert("RGB")).astype(np.float32)
    low = cv2.GaussianBlur(a, (0, 0), sigma, borderType=cv2.BORDER_REFLECT)
    out = a - low + a.reshape(-1, 3).mean(axis=0)
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def seamless(im):
    """Make a square texture tile seamlessly in both directions.
    Roll by half so the old edges meet in the middle, then cross-fade the middle back to the original with a smooth window:
    the new image edges come from the (already continuous) rolled copy, the centre from the untouched original."""
    a = np.asarray(im.convert("RGB")).astype(np.float32)
    h, w, _ = a.shape
    rolled = np.roll(np.roll(a, h // 2, axis=0), w // 2, axis=1)
    wx = np.sin(np.pi * (np.arange(w) + 0.5) / w) ** 2
    wy = np.sin(np.pi * (np.arange(h) + 0.5) / h) ** 2
    m = (wy[:, None] * wx[None, :])[..., None]
    m = np.clip(m * 1.0, 0, 1)
    out = a * m + rolled * (1 - m)
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def soft_edge(im, frac=0.075):
    """Fade the outer rim of a cut-out sprite to transparent so its painted ground plate melts into the terrain under it."""
    a = np.asarray(im.getchannel("A")).astype(np.float32) / 255.0
    d = ndi.distance_transform_edt(a > 0.5)
    fw = max(6.0, frac * max(im.size))
    k = np.clip(d / fw, 0, 1)
    k = k * k * (3 - 2 * k)  # smoothstep
    out = im.copy()
    out.putalpha(Image.fromarray((a * k * 255).astype(np.uint8)))
    return out


def fit(im, box):
    im = im.copy()
    im.thumbnail(box, Image.LANCZOS)
    return im


LOD = {"tex": (192, 192), "sprites": (128, 128)}  # small twin: the size the painted map can use before the full art arrives


def write_lods():
    """Low-resolution twins of the WebP art, so the map can paint immediately and sharpen as the full files arrive.
    Built from the finished web/art files (not the raw renders) and rebuilt only when the source is newer."""
    made = 0
    for sub, box in LOD.items():
        src_dir, dst_dir = OUT / sub, OUT / f"{sub}_small"
        if not src_dir.exists():
            continue
        dst_dir.mkdir(parents=True, exist_ok=True)
        keep = set()
        for src in sorted(src_dir.glob("*.webp")):
            keep.add(src.name)
            dst = dst_dir / src.name
            if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
                continue
            fit(Image.open(src).convert("RGBA"), box).save(dst, "WEBP", quality=80, method=6)
            made += 1
        for stale in dst_dir.glob("*.webp"):  # a deleted source must not linger in the manifest
            if stale.name not in keep:
                stale.unlink()
    return made


def main():
    n = 0
    for src in sorted(RAW.glob("*.png")):
        name, kind = src.stem, KIND.get(src.stem, "icon")
        if kind == "tile":  # superseded by seamless textures + sprites (kept in art/raw for reference)
            continue
        sub = {"icon": "icons", "tile": "tiles", "portrait": "portraits", "scene": "scenes", "tex": "tex", "sprite": "sprites"}[kind]
        if name == "title":
            sub = "ui"
        dst = OUT / sub / f"{name}.webp"
        if dst.exists() and not FORCE:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        im = Image.open(src)
        if kind == "icon":
            fit(cutout(im), (128, 128)).save(dst, "WEBP", quality=88, method=6)
        elif kind == "tile":
            hexcrop(cutout(im)).save(dst, "WEBP", quality=86, method=6)
        elif kind == "tex":
            if name == "tex_water":  # the render has a horizon band along the bottom: keep only the uniform top part
                im = flatten_light(im.crop((0, 0, 560, 560)).resize((1024, 1024), Image.LANCZOS))
            seamless(im).resize((768, 768), Image.LANCZOS).save(dst, "WEBP", quality=84, method=6)
        elif kind == "sprite":
            sp = cutout(im)
            if name not in ("spr_boats", "spr_barahi"):
                sp = soft_edge(sp)
            fit(sp, (512, 512)).save(dst, "WEBP", quality=86, method=6)
        elif kind == "portrait":
            fit(im.convert("RGB"), (448, 576)).save(dst, "WEBP", quality=84, method=6)
        else:
            fit(im.convert("RGB"), (1600 if name == "title" else 960, 900)).save(dst, "WEBP", quality=82, method=6)
        n += 1
    lods = write_lods()
    dirs = ("tex", "sprites", "tex_small", "sprites_small")
    manifest = {k: sorted(f.stem for f in (OUT / k).glob("*.webp")) for k in dirs if (OUT / k).exists()}
    (OUT / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    print("processed", n, "lods", lods, {k: len(v) for k, v in manifest.items()})


if __name__ == "__main__":
    main()
