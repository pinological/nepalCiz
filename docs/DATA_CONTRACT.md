# Nepal Civ data contract

Everything joins on three keys: **hex id**, **district_code**, **muni_code** (plus province_code).
Foundation outputs live in `data/grid/`; helpers in `pipeline/lookup.py`. Rebuild with:

```
python pipeline/foundation_download.py     # raw data -> data/raw/foundation/
python pipeline/foundation_grid.py         # admin.json, boundaries, hexes.json   (~30 s)
python pipeline/foundation_terrain.py      # terrain.json, rivers.json           (~50 s)
```

## 1. Code systems (OCHA COD-AB P-codes, HDX `cod-ab-npl` v02, valid 2024-03-14)

| Level | Key | Format | Count | Example |
|---|---|---|---|---|
| Country | - | `NP` | 1 | |
| Province | `province_code` | `NP0p` (p = 1..7) | 7 | `NP03` Bagmati |
| District | `district_code` | `NP0pdd` (dd = 01..77, national running number) | 77 | `NP0327` Kathmandu |
| Local level | `muni_code` | `NP0pddTnn` | 753 (+22 PA) | `NP0327101` Kathmandu Metropolitan City |

- Province order: NP01 Koshi, NP02 Madhesh, NP03 Bagmati, NP04 Gandaki, NP05 Lumbini, NP06 Karnali, NP07 Sudurpashchim.
- District `dd` runs 01 (Taplejung) .. 77 (Kanchanpur), roughly east to west. It likely follows the NSO district numbering, but that has not been checked, so join on the code or on a matched name, never on a CBS or NSO number. Province of a district = first 4 chars.
- Muni type digit `T` (7th char): 1 Metropolitan City (6), 2 Sub-Metropolitan City (11), 3 Municipality (276), 4 Rural Municipality (460), **5 = protected-area polygon outside any local level (22; not a government unit)**. Use `is_local_level` to filter.
- District names follow HDX spelling: Chitawan, Dhanusa, Kapilbastu, Kavrepalanchok, Makwanpur, Tanahu, Terhathum, Sindhupalchok, Nawalparasi East (= Nawalpur, Bardaghat Susta East, Gandaki), Nawalparasi West (= Parasi, Bardaghat Susta West, Lumbini), Rukum East (Lumbini), Rukum West (Karnali). **Always match names via `lookup.match_district` / `match_muni`**, never by raw string.
- Old 75-district data: `Nawalparasi` and `Rukum` are ambiguous and return None. Split them yourself (e.g. by municipality or area) and mark `derived:`.

## 2. Hex grid (`data/grid/hexes.json`)

- **Flat-top** hexagons, **8 km flat-to-flat** (circumradius R = 4618.8 m, area 55.43 km2), **2,722 hexes**.
- Built in Lambert Azimuthal Equal-Area centred on Nepal: `+proj=laea +lat_0=28.3 +lon_0=84.1 +datum=WGS84 +units=m` (equal area, so hex areas are true).
- Axial coords: centre x = 1.5 R q, y = sqrt(3) R (r + q/2), with (0,0) at 84.1E 28.3N. **q grows east, r grows north** (y up).
- Hex kept if its centre lies in Nepal or > 30% of its area overlaps Nepal.
- Neighbour / edge index i (edge midpoint direction 30+60i degrees, counter-clockwise from east):
  `0=NE (q+1,r)  1=N (q,r+1)  2=NW (q-1,r+1)  3=SW (q-1,r)  4=S (q,r-1)  5=SE (q+1,r-1)`.
  Polygon vertex k sits at angle 60k degrees, so edge i runs from vertex i to vertex i+1.

Each element:
```json
{"id":"17_-17","q":17,"r":-17,"lon":85.32,"lat":27.70,
 "poly":[[lon,lat] x6],                 // 4 dp, vertices at 0,60,...,300 deg
 "province_code":"NP03","district_code":"NP0327","muni_code":"NP0327101",   // max-overlap
 "area_km2":55.43,                      // area inside Nepal
 "pa_frac":0.0,                         // share of the hex covered by the 22 protected-area polygons
 "district_shares":{"NP0327":0.8,"NP0325":0.2}}   // share of the hex's Nepal area per district (>2%), sums ~1
```
- `muni_code` = max-overlap **local level** (type 1-4). Hexes lying wholly in a PA polygon get the nearest local level.
- 701 of 753 local levels are the max-overlap unit of some hex; small urban munis are not. For muni-level data, use points (`lookup.muni_of`) or the muni table, not hex membership.
- **Turning district values into hex values:** for an extensive quantity V_d (people, rupees), hex value = sum over d of V_d * (district_shares[d] * hex area_km2) / district area_km2 (area-weighted). Better: weight with a hex-level proxy (WorldPop population, built fraction) and say `derived: <method>` in the field description.

## 3. Admin (`data/grid/admin.json`)
```json
{"source_ids":["hdx_cod_ab_npl"],"notes":"...",
 "provinces":[{"province_code","name","name_hdx","name_ne","lon","lat","area_km2"}],
 "districts":[{"district_code","name","province_code","lon","lat","area_km2"}],
 "munis":[{"muni_code","name","type","type_code","is_local_level","district_code","province_code","lon","lat","area_km2"}]}
```
lon/lat = centroid (or an interior point if the centroid falls outside). Areas are computed in the LAEA projection.

Boundaries for the web (EPSG:4326, coverage-simplified so neighbours share edges, 4 dp):
- `data/grid/admin_simplified.geojson`: provinces (`level:"province"`, ~250 m tolerance) + districts (`level:"district"`). Properties: `level, province_code, district_code, name`.
- `data/grid/munis_simplified.geojson`: 775 local-level/PA polygons (~150 m tolerance). Properties: `muni_code, district_code, name, type`.

## 4. Layers (`data/layers/<domain>.json`)
```json
{"source_ids":["..."],
 "fields":{"field":{"label":"","unit":"","description":"","source_id":""}},
 "hexes":{"<hex id>":{"field":value}}}
```
A hex missing from `hexes` means no data. Null means not computable. Derived fields start their description with `derived:`.

### `terrain.json` fields (foundation)
| field | unit | meaning |
|---|---|---|
| elev_mean/min/max/p10/p90 | m | Copernicus GLO-90 stats over the Nepal part of the hex (90 m, so true summits read slightly low: Everest hex max 8,670) |
| relief_m | m | max - min |
| slope_mean | deg | mean slope |
| lc_tree, lc_shrub, lc_grass, lc_crop, lc_built, lc_bare, lc_snow, lc_water, lc_wetland, lc_moss | fraction 0-1 | ESA WorldCover 2021 class shares (sum to 1) |
| river | bool | named OSM river of 40 km or more crosses the hex for at least 1.5 km |
| river_name | str | longest such river |
| river_edges | [int] | edge indices carrying a river (Civ-style edge rivers) |
| physio_zone | Terai / Siwalik / Hill / Mountain / Himal | derived from elev_mean (cuts at 300, 1000, 3000, 5000 m) |
| ecological_belt | Terai / Hill / Mountain | derived 3-belt grouping (per hex, **not** the official district classification) |
| terrain | Grassland / Plains / Desert / Tundra / Snow | Civ base terrain (rules in the field description) |
| civ_relief | Flat / Hills / Mountains | Mountains are impassable (elev_max >= 6000 or elev_mean >= 5000) |
| feature | Forest / Jungle / Marsh / Glacier / Floodplains / Lake / null | Civ feature |
| civ_food, civ_prod | yield | illustrative Civ VI-style base yields |
| passable | bool | |

## 5. Rivers (`data/grid/rivers.json`)
```json
{"rivers":[{"id":"karnali","name":"Karnali","name_ne":"...","length_km_in_nepal":413.8,"lines":[[[lon,lat],...],...]}],
 "lakes":[{"name":"Rara Lake","name_ne":"...","type":"lake|reservoir|glacial_lake","area_km2":10.57,"lon":..,"lat":..,"hex":"-28_31"}],
 "hex_rivers":{"<hex id>":{"rivers":["karnali",...],"main":"Karnali","edges":[3]}}}
```
93 river instances (same-name rivers are split into separate connected pieces, e.g. `seti_1`, `seti_2`) and 74 lakes of 0.1 km2 or more.

## 6. Tables and points (other domains)
- `data/tables/<domain>_districts.csv`: first column `district_code`, optionally `district_name`. `<domain>_municipalities.csv`: first column `muni_code`.
- `data/points/<domain>.json`: `[{id,name,type,lon,lat,hex,district_code,props:{}}]`. Fill `hex` with `lookup.point_to_hex` and `district_code` with `lookup.district_of` (or use `lookup.locate`).
- Sources: append your own `data/sources/<domain>.json` (`[{id,name,publisher,url,license,year,notes}]`). Never overwrite `data/sources.json`.

## 7. lookup.py quick reference
```python
import sys; sys.path.insert(0, "pipeline"); import lookup as L
L.point_to_hex(85.32, 27.70)     # '17_-17'  (pure hex math; None if outside the grid)
L.district_of(lon, lat)          # 'NP0327'  (full-res HDX polygons, 2 km border tolerance)
L.muni_of(lon, lat)              # 'NP0327101'
L.locate(lon, lat)               # {'hex','district_code','province_code','muni_code'}
L.match_district("Kavre")        # 'NP0324'; also Nawalpur/Parasi, Rukum (East), Tanahun, Chitwan, Dhanusha, ...
L.match_province("Province No. 1")  # 'NP01'
L.match_muni("Budhanilkantha Municipality", "Kathmandu")   # 'NP0327303' (pass the district whenever you can)
L.hex_neighbors("17_-17")        # 6 ids in edge order 0..5
L.districts(), L.munis()         # pandas DataFrames
```
