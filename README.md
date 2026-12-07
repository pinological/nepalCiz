# Nepal Civ

Nepal Civ shows the real Nepal as a 4X strategy map built from public data. Its 2,722 hexes are 8 km across. Each
hex is painted from elevation and land cover. The map also shows:

- the 7 provinces as civilizations;
- all 753 local levels as cities, with a City View for each;
- 45 wonders and 403 resources, each placed by a published rule;
- 36 lenses;
- nine advisors and an Explorer that puts any column on a table, a scatter plot and the map.

The yields are real figures under game names:

| Yield | Real figure |
|---|---|
| Food | cereal tonnes |
| Production | industry workers |
| Gold | GDP |
| Science | ICT, professional and education workers |
| Culture | hotel, restaurant and arts workers |
| Faith | mapped places of worship |
| Power | megawatts of installed capacity |

It is modelled on Andrej Karpathy's [usaciv](https://karpathy.ai/usaciv/) (MIT). All art is drawn in code. The project is
not affiliated with any game publisher.

The method, with every formula and selection rule, is in [`docs/CIV_RULES.md`](docs/CIV_RULES.md). The data
layout is in [`docs/DATA_CONTRACT.md`](docs/DATA_CONTRACT.md). The design is in [`docs/NEPAL_DESIGN.md`](docs/NEPAL_DESIGN.md).

## Run it

The site in `web/` is static: plain ES modules and Canvas 2D, with no build step and no npm. It uses ES modules, so it
has to be served over HTTP:

```
python -m http.server 8765 --directory web
# open http://localhost:8765
```

In Claude Code, the `nepal-civ` configuration in `.claude/launch.json` does the same thing.

### Controls

| Action | How |
|---|---|
| Pan | Drag, arrow keys or WASD |
| Zoom | Wheel, pinch or `+`/`-` |
| Home view | `H` |
| City View | Click a city banner |
| Tile inspector | Click any tile (it lists every lens value for that tile) |
| Cycle lenses | `L` / `Shift+L` |
| Search | `/` or `Ctrl+K` |
| Toggle resources / tile yields | `R` / `Y` |
| Help, methods and all sources | `?` |

The URL hash keeps the lens, the selected city, the open advisor and the camera position, so a link reopens the same view.

## Rebuild the data

Pipeline scripts live in `pipeline/`. Raw downloads go to `data/raw/<domain>/` and are treated as untrusted: run the
scripts with `python -I` where they read raw files. Run them in this order:

```
python pipeline/foundation_download.py      # boundaries, DEM, land cover -> data/raw/foundation
python pipeline/foundation_grid.py          # data/grid/hexes.json, admin.json, boundaries
python pipeline/foundation_terrain.py       # data/layers/terrain.json, data/grid/rivers.json
python pipeline/people.py                   # census 2021 -> layers/tables/points people
python pipeline/economy_download.py && python pipeline/economy.py
python pipeline/infrastructure_download.py && python pipeline/infrastructure_osm.py && python pipeline/infrastructure.py
python pipeline/nature_culture_download.py && python pipeline/nature_culture.py
python pipeline/hazards_download.py && python pipeline/hazards.py
python pipeline/civ.py                      # Civ translation + pack everything into web/data/ (~10 s)
node   pipeline/check_web.mjs [http://localhost:8765]   # self-test: JS syntax, JSON, data contract, HTTP
python pipeline/check_browser.py [port]  # headless browser test (pip install playwright; uses installed Chrome/Edge),
                                         # saves docs/screens/final_desktop.png and final_mobile.png
```

Requirements:
- Python 3.11+ with numpy, pandas, pyproj, shapely, plus rasterio and geopandas for the foundation and terrain scripts.
- Node 18+ for the self-test.

`civ.py` reads only the processed outputs in `data/` and writes these files to `web/data/`:

| File | Contents |
|---|---|
| `world.json` | packed per-hex arrays, provinces, districts, rivers, lakes, parks |
| `lenses.json` | the 36 lenses |
| `cities.json` | the 753 local levels |
| `cityview.json` | City View detail, loaded lazily |
| `wonders.json` | wonders and their rules |
| `resources.json` | resources and their rules |
| `improvements.json` | roads, rail, treks and power lines as hex links, plus markers |
| `nation.json` | national totals and yield definitions |
| `advisors.json` | pre-aggregated advisor data |
| `explorer_provinces.json`, `explorer_districts.json`, `explorer_munis.json` | every numeric column with labels, units, descriptions and sources |
| `sources.json` | the merged source registry |

The total is about 4.6 MB.

## Deploy (static hosting)

The `web/` folder is the whole site. Publish it as it is:

| Host | How |
|---|---|
| Netlify | Drag `web/` into app.netlify.com/drop, or `netlify deploy --dir web --prod`. With Git, set the publish directory to `web` and leave the build command empty. |
| Cloudflare Pages | Create a project with no framework preset and the build output directory `web` (no build command), or run `npx wrangler pages deploy web`. |
| Vercel | `vercel deploy web --prod`, or set the project's root directory to `web` with framework "Other" and no build command. |
| GitHub Pages | Publish the `web/` folder, for example with a Pages workflow that uploads `web` as the artifact. |

All paths in the site are relative, so it also works from a sub-path.

## Reading the map honestly

- A missing value stays grey; it is never drawn as zero.
- Derived estimates are marked ≈. This covers district and municipal GDP and anything spread to hexes.
- OpenStreetMap counts measure what volunteers have mapped, and coverage varies by area.
- Selections follow published rules. The only curated list, the pilgrimage sites, is flagged.

## Known gaps

These are limits of the data, not bugs. Each is disclosed in the app where it applies.

- **Gold below province level is an estimate.** NSO publishes GDP by province only. District and local-level Gold, and Gold
  on hexes, are spread by census workers per industry and are marked ≈. Remittance amounts are national only.
- **Population totals differ by 0.8 %.** Local levels add up to 28.93 M against the census 29.16 M, because institutional
  population is counted only at district level. Province populations and hex totals use the district (census) figures.
- **Hydropower location.** Only about 1,850 of the 3,266 MW of operating hydropower has a plant location
  (Wikipedia article or OpenStreetMap); the rest is counted in district totals but not drawn or credited to a local
  level. City Power therefore sums to 1,826 MW. Rasuwagadhi (111 MW) and Solu Dudhkoshi (86 MW) have no location, so
  the "great dam" wonder rule skips them.
- **Missing figures stay missing.** 14 of 26 universities have no published enrolment (shown as "n/a") and 31 of 34
  operating airports have no public 2024 passenger count; the advisor lists show only those with figures and say so.
- **OpenStreetMap counts** (hospitals, places of worship, hotels, border posts) measure what volunteers have mapped.
  Border posts outside the hex grid (on the Indian side, or in disputed Lipulekh) are not drawn.
- **City districts use the 2021 census industry sections**, not the 2018 Economic Census, which has no local-level
  machine-readable release.
- **No yak, marble or limestone resources**: no local-level production table was found.
- **2011 HDI lenses** copy the old undivided Nawalparasi and Rukum values into both halves (stated in the lens).
- **Lumbini provincial capital** banner sits on Lamahi (Deukhuri valley, the official seat); most offices are still in
  Butwal. Capitals were checked against secondary sources, not a government gazette.
- **Samsi (Mahottari)** is too small to own a hex centre, so it is attached to the nearest hex.
- `python -m http.server` lets browsers cache the JavaScript; after editing it, hard-refresh.

## Licences and credits

- **Code:** MIT.
- **Data:** each source keeps its own licence, listed in the in-app Almanac (`?`) and in `web/data/sources.json`.
  - Government of Nepal (NSO, MoALD, MoHA/BIPAD, MoCTCA).
  - © OpenStreetMap contributors (ODbL).
  - USGS, NASA, JRC, ESA WorldCover, Copernicus DEM, WorldPop, HDX, the Himalayan Database, Wikipedia and Wikidata.

## Painted art (ComfyUI + Krea 2 Turbo)

All icons, map tiles, advisor portraits and wonder scenes were generated locally.

```powershell
# ComfyUI must be running on 127.0.0.1:8188 (krea2_turbo_nvfp4 in models/diffusion_models)
python tools/gen_art.py tools/art_prompts.json            # writes art/raw/*.png (skips existing; --force, --only a,b)
python tools/process_art.py                               # cut-outs + resize -> web/art/**.webp (--force to redo)
```

- `web/art/icons` replace every emoji (`web/js/icons.js` swaps them in the DOM and on the canvas; the emoji shows if an image is missing).
- `web/art/tex` are seamless ground textures (made seamless by `process_art.py`) painted in world space, and `web/art/sprites` are cut-out peaks, hills, towns, named cities and wonders; both are drawn at close zoom in the terrain view (`web/js/tiles.js`). Bump `ART_V` in `web/js/icons.js` whenever art files change.
- `process_art.py` also writes the low-resolution twins `web/art/tex_small` (192 px) and `web/art/sprites_small` (128 px), rebuilt from the finished WebP files. The map paints those first and swaps in the full art as it arrives (see *Lazy loading*).
- `web/art/portraits` are the advisors, `web/art/scenes` the wonder pictures, `web/art/ui/title.webp` the loading-screen backdrop.

## Deploy (Vercel, static)

The site is plain HTML/JS, not Next.js. In Vercel: import the project, set **Root Directory** to `web`, framework **Other**, no build command, output directory `.`. Then add the domain `nepalciv.peterkarki.com.np` and create a `CNAME` record `nepalciv` -> `cname.vercel-dns.com` at your DNS provider.

## Lazy loading

At the country view the app makes about 36 requests and downloads no painted art. The real lake outlines
(`data/lakes_poly.json`) load only when lakes are big enough to see, and City View / Explorer data and advisor and wonder
images on demand.

Painted terrain (`warmTiles()` in `web/js/tiles.js`) loads in two stages, each one zoom step apart:

| Stage | Starts at | Bytes | What you see |
|---|---|---|---|
| Small twins (`tex_small`, `sprites_small`) | 55% of `TILE_ZOOM` | 546 kB (87 files) | the painted map at once, soft |
| Full art (`tex`, `sprites`) | 90% of `TILE_ZOOM` | 5.3 MB | the same view, sharp |

The twins are decoded first and drawn scaled up, each covering exactly the same 36 km of ground as its full-size twin, so
the swap is invisible apart from the detail. Images are decoded with `img.decode()` rather than at first `drawImage()`,
which keeps the WebP decode off the main thread, and arrivals are coalesced into at most ~5 map rebuilds a second, so a
burst of art never stutters the zoom.

## Neighbouring land

Around Nepal the map shows the Tibetan plateau (north) and the Indo-Gangetic plain (south, east, west) as unlabelled, dimmed land so Nepal is not floating in space.
At the country view it is flat colour; zoomed in it gets painted ground and a few mountain / village sprites (`foreignTexture`, `drawForeignSprites` in `web/js/tiles.js`), blended and faded with distance. There is no data and no label on it.

## 3D relief view (`web/3d/`)

A second, separate view of the same data: a real-elevation Three.js terrain drawn on the GPU, with the 2D map's lenses draped on top.
Open `/3d/` next to the 2D map at `/` (each links to the other). The original 2D map is also saved untouched in `snapshots/2d-v1/`.

- `pipeline/terrain3d.py` builds `web/3d/data/height.png` (16-bit elevation packed in R,G), `color.webp` (land-cover ground colour with rivers and lakes) and `meta.json` from the Copernicus DEM and WorldCover rasters (it fetches DEM tiles it does not have).
- `web/3d/viewer.js` shades the relief in the shader (normals from the height map), adds fine detail near the camera and flat sun-lit water, drapes any lens from `data/lenses.json`, and picks hexes by ray-marching the height field.
- Not in 3D yet: City View, the advisors and the Explorer (they remain in the 2D app).

### City View and advisors in 3D

The 3D page runs the 2D app's own `cityview.js`, `advisors.js` and `explorer.js` unchanged: `web/3d/app3d.js` builds the small `app` object they expect
(`app.map` is a shim over the viewer: outline hexes, mark places, fly the camera). `../js/main.js` is deliberately not imported (it boots the 2D map).

- Click a **city marker** or use the **search box** -> City View (all 753 local levels, urban and rural). Click bare **land** -> a place card with City View / District buttons.
- **Advisors** opens the council: 9 advisors + the Explorer. Hovering a row outlines those hexes on the terrain; clicking flies the camera. The Explorer's "show on the map" paints its column as a lens on the terrain.
- `web/3d/panels.css` is **generated** from `css/style.css` by `python tools/scope_css.py` (every rule prefixed with `.ui3d`) so the 2D panel styles cannot restyle the 3D page. Re-run it after editing `css/style.css`.
- Tests: `python pipeline/check_3d.py` (needs the server on :8765) - 29 checks covering advisors, City View (urban + rural, all tabs), marker/land/search/Explorer paths, no 404s, desktop and phone.
