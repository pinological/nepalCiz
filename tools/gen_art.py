"""Generate game art for Nepal Civ with ComfyUI + Krea 2 Turbo (local server at 127.0.0.1:8188).

Usage:
  python tools/gen_art.py tools/art_prompts.json [--only name1,name2] [--force]

art_prompts.json: {"style": {"icon": "...", "portrait": "...", "scene": "..."},
                   "items": [{"name": "food", "kind": "icon", "prompt": "..."}, ...]}
Writes art/raw/<name>.png (skips existing unless --force).
"""
import json, sys, time, uuid, pathlib, urllib.request, urllib.parse, random

SERVER = "http://127.0.0.1:8188"
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "art" / "raw"
SIZES = {"tex": (1024, 1024), "sprite": (1024, 1024), "tile": (1024, 1024), "icon": (768, 768), "portrait": (896, 1152), "scene": (1344, 768)}


def graph(prompt, w, h, seed):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "krea2_turbo_nvfp4.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_4b_fp8_scaled.safetensors", "type": "krea2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
        "6": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "7": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0],
                                                  "latent_image": ["6", 0], "seed": seed, "steps": 8, "cfg": 1.0,
                                                  "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "nepalciv"}},
    }


def post(path, data):
    req = urllib.request.Request(SERVER + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())


def get(path):
    return urllib.request.urlopen(SERVER + path).read()


def run(item, style, force=False):
    out = OUT / f"{item['name']}.png"
    if out.exists() and not force:
        return "skip"
    kind = item.get("kind", "icon")
    w, h = SIZES[kind]
    text = f"{item['prompt']}. {style.get(kind, '')}".strip()
    seed = item.get("seed", random.randint(1, 2**31))
    pid = post("/prompt", {"prompt": graph(text, w, h, seed), "client_id": str(uuid.uuid4())})["prompt_id"]
    t0 = time.time()
    while True:
        time.sleep(1.5)
        hist = json.loads(get(f"/history/{pid}"))
        if pid in hist:
            st = hist[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError(json.dumps(st)[:800])
            imgs = [im for o in hist[pid]["outputs"].values() for im in o.get("images", [])]
            if imgs:
                im = imgs[0]
                q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im["subfolder"], "type": im["type"]})
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(get(f"/view?{q}"))
                return f"{time.time() - t0:.0f}s"
        if time.time() - t0 > 900:
            raise TimeoutError(item["name"])


def main():
    spec = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    only = None
    force = "--force" in sys.argv
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
    for it in spec["items"]:
        if only and it["name"] not in only:
            continue
        try:
            print(it["name"], run(it, spec.get("style", {}), force), flush=True)
        except Exception as e:  # keep going on failures
            print(it["name"], "FAILED", e, flush=True)


if __name__ == "__main__":
    main()
