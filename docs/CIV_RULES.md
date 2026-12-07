# Nepal Civ: the Civ translation rules

Every game word in Nepal Civ is a label for one real figure. Every pick (wonder, resource, city district, badge) follows
a rule written down here, and the same text is shipped inside the data files (`web/data/*.json`) so the UI quotes it.
All of this is implemented in `pipeline/civ.py`. The source ids refer to `web/data/sources.json`, which is merged from
`data/sources/*.json`.

Honesty conventions:
- **Missing stays missing.** A null shows grey and never counts as 0.
- **≈ marks a derived estimate.** The field description starts with `derived:`.
- **Positions are schematic.** City banners sit at the population-weighted centroid of the local level (from the census and WorldPop). Resource icons sit on a representative hex.

---

## 1. Yields

Yields are counts in honest units. The top bar shows national totals. Banners and the City View show values per local level.

| Yield | Unit | National / district figure | Per local level (city) | Per hex (lens `yield_*`) | Source |
|---|---|---|---|---|---|
| 🌾 Food | t cereals / yr | MoALD district cereal production 2021/22 (paddy, maize, wheat, millet, barley, buckwheat) | **derived:** district cereal t × local share of the district's agricultural workers (Census 2021, ISIC A) | economy layer `cereal_prod_t` (district tonnes split by cropland area) | `moald_sina_2078_79` |
| ⚙️ Production | workers | Census 2021 workers in B mining, C manufacturing, D electricity, E water/waste, F construction | sum of `emp_B..F` (economy municipal table) | hex workers × (mining + manufacturing + energy + construction share) | `census2021_nso` |
| 💰 Gold | NPR million, 2024/25 current prices | NSO provincial GDP 2024/25R (national total NPR 6.20 trn) | **derived:** `gva_est_excl_real_estate_npr_m` (provincial GVA per ISIC section split by Census workers in that section; real estate left out) | economy layer `gdp_npr_m` | `nso_national_accounts_2025_26` |
| 🔬 Science | workers | Census workers in J ICT, M professional/scientific, P education | `emp_J + emp_M + emp_P` | hex workers × (ICT + professional + education share) | `census2021_nso` |
| 🎭 Culture | workers | Census workers in I accommodation & food, R arts & recreation | `emp_I` + workers × arts & recreation share | hex workers × (hotels/food + arts share) | `census2021_nso` |
| 🙏 Faith | places of worship | OSM `amenity=place_of_worship` | `worship_total` (a local level with none mapped = 0) | `worship_total` | `osm_worship` |
| ⚡ Power | MW installed | operating hydro + solar (Wikipedia list compiled from NEA/DoED/IPPAN) | `hydro_mw` | `hydro_mw + solar_mw` | `wiki_power_stations_nepal` |

Province yields are sums over their local levels. The exceptions are Gold, which uses the NSO provincial GDP, and Food
and Power, which use district sums. Remittances are not part of Gold: Nepal Rastra Bank publishes them only nationally.

### Tile yields (points drawn on hexes at close zoom)

For each yield, a hex gets **+1 point for every threshold its real value passes**. The thresholds are the p50, p80 and
p95 of the non-zero hex values, rounded to 2 significant digits:

| yield | thresholds |
|---|---|
| food (t cereals) | 2,700 / 8,800 / 19,000 |
| production (workers) | 180 / 760 / 3,200 |
| gold (NPR m) | 900 / 3,000 / 7,500 |
| science (workers) | 85 / 250 / 620 |
| culture (workers) | 24 / 100 / 350 |
| faith (sites, fixed) | 3 / 10 / 30 |
| power (MW, fixed) | 1 / 25 / 100 |

Any non-zero amount earns at least 1 point (power excepted). Some yields get extra points:
- **Food** adds the foundation's terrain base yield (`civ_food`).
- **Production** adds the terrain base `civ_prod` plus the power points.
- **Culture** adds 2 on World Heritage hexes.
- **Faith** adds 2 on pilgrimage hexes.

All tile yields are capped at 6. The exact thresholds are written to `nation.json.tile_rules` at build time.

---

## 2. Civilizations = the 7 provinces

- **Colours:** Koshi #2f7fc1, Madhesh #d4a017, Bagmati #c0392b, Gandaki #2e9e6b, Lumbini #8e44ad, Karnali #d35400, Sudurpashchim #16a3a3.
- **Federal capital:** Kathmandu (★).
- **Provincial capitals (☆):** Biratnagar, Janakpur(dham), Hetauda, Pokhara, Deukhuri valley (Lumbini, banner on Lamahi), Birendranagar and Godawari (Kailali).
  - **Lumbini:** the provincial assembly declared Deukhuri the capital on 6 Oct 2020, but most offices are still in Butwal. The UI flags this with a note.
- **Civ ability:** the ISIC section where the province's share of output most exceeds Nepal's share. It is the ratio (provincial GVA share) / (national GVA share), counting only sections that make up at least 3% of provincial output. Source: NSO provincial accounts 2024/25.

---

## 3. City districts (real specialisation, all 753 local levels)

**Location quotient:**

LQ = (local level's Census 2021 workers in the district's sections ÷ its employed) ÷ (the same ratio for Nepal).

**Rule** (published in `cities.json.rule`):
- A district appears when:
  - LQ ≥ 1.25 and it has at least 200 workers (**broad**), or
  - one speciality section alone has LQ ≥ 3 with at least 100 workers (**specialty**), or
  - its evidence rule applies (**evidence**).
- Districts are ranked by strength = workers − workers / LQ, which is the number of workers above the national norm. The top 5 are kept.
- A capital always keeps its Government plaza.

| id | Name | ISIC sections | Extra requirement / evidence | Nickname (speciality nicknames when sub-LQ ≥ 3) |
|---|---|---|---|---|
| campus | Campus | J, M, P | university HQ shown as evidence | College town (J: Tech town, M: Knowledge city) |
| commercial_hub | Commercial hub | K, G | — | Market town (K: Finance city) |
| industrial_zone | Industrial zone | B, C | — | Factory town (B: Mining town) |
| tourism | Entertainment & tourism | I | — | Resort town |
| aerodrome | Aerodrome | H | **needs** an operational CAAN airport in the local level | Air hub |
| dry_port | Dry port | H | **needs** a dry port, customs office or OSM border control in the local level | Trade town |
| dam | Dam & aqueduct | D, E | or ≥ 25 MW operating hydro in the local level (enough on its own) | Power town |
| government_plaza | Government plaza | O | federal or provincial capital (enough on its own) | Government town / Capital city / Province capital |
| holy_site | Holy site | — | evidence only: a curated pilgrimage site or World Heritage religious monument in the local level, or ≥ 5 OSM places of worship and a rate per 10,000 people of at least 2× Nepal's | Temple town / Pilgrim town |
| encampment | Encampment | — | evidence only: Census armed-forces occupation (ISCO 0, by residence) with LQ ≥ 2.5 and at least 200 people. No bases, units or headcounts are shown | Garrison town |

A point is assigned to a local level with the full-resolution HDX polygons (`lookup.muni_of`). Points that fall in a
protected-area polygon go to the local level that overlaps their hex most.

**City-type badge:**
1. The default is the nickname of the strongest district. If that district's best section has its own LQ ≥ 3, the speciality nickname is used instead.
2. A district with LQ ≥ 5 and at least 3% of local workers overrides rule 1.
3. Kathmandu is "Capital city". Provincial capitals keep the ☆ but take their badge from rules 1 and 2.
4. A local level with no district is a "Farming town" when agriculture employs more than 60% of workers, and "Diversified" otherwise.

---

## 4. Citizens (City View figure rows)

The data is from Census 2021 (local level). Each row is drawn as N figures, with counts set by **largest-remainder
rounding** so that every row adds up exactly.

| Row | Figures | Categories |
|---|---|---|
| Workforce | 20 | the 10 ISCO-08 major groups (`occ_*` counts, economy table) |
| Age | 10 | 0–14, 15–64, 65+ |
| Literacy | 10 | can / cannot read and write (age 5+) |
| Home & abroad | 10 | residents vs absentees abroad, split by destination region |
| Faith | 10 | Hindu, Buddhist, Muslim, Kirat, Christian, other |
| Mother tongue | 10 | main tongue, Nepali (if it is not the main one), other |

- **Specialists:** a category is marked ▲ at ≥ 1.5× its national share and ▼ at ≤ 0.67×. Categories under 1% both locally and nationally are skipped.
- **Standout citizens** (the great-person analogue): the workforce group with the highest local-to-national share ratio among the ▲ groups. No persons are invented.
- Rows describe what people do. Caste and ethnicity appear only as a lens, with its caveat.

---

## 5. Wonders (`wonders.json`, 45)

A site is never repeated across rules. The first rule that takes a site keeps it.

1. **eight_thousander** (8): every principal peak of 8,000 m or more on Nepal's border or inside it. These are the main peaks in the Himalayan Database; subsidiary summits are excluded. Ranked by height, with Everest first.
2. **unesco** (10): Nepal's 4 World Heritage properties. Kathmandu Valley counts as its 7 monument zones (Wikidata / UNESCO 120, 121, 284, 666).
3. **protected_area** (6): the most-visited other protected areas by foreign visitors in 2024 (NTS 2024, Table 5.5).
4. **great_dam** (5): the largest operating hydropower plants that have a map location.
5. **university** (3): the universities with the most enrolled students, counted at headquarters.
6. **airport** (3): every international airport with 2024 passenger figures.
7. **pilgrimage** (10, `curated: true`): the curated list of pilgrimage sites, at most one per district. A site that shares a World Heritage monument's hex and name is dropped (Pashupatinath, Swayambhu, Boudha and Changu Narayan are already World Heritage zones; Maya Devi is inside Lumbini).

---

## 6. Resources (`resources.json`, 403 items)

| Resource | Class | Rule | Source |
|---|---|---|---|
| Rice 🌾 | bonus | hexes with estimated paddy ≥ 10,000 t (district paddy split by cropland) | MoALD 2021/22 |
| Maize, Wheat, Millet, Potato, Sugarcane, Dairy | bonus | the top-N districts by production (N = 10/6/6/6/5/8); the icon goes on the district hex with the most (hill) cropland | MoALD 2021/22 |
| Tea, Cardamom, Coffee | luxury | the top 5/5/4 districts by production, on the hex with the most hill cropland | MoALD 2021/22 |
| Goats & sheep, Buffalo | bonus | the top 6 districts by head count, on the grassiest hex | MoALD 2021/22 |
| Sal timber | bonus | per district, the lowland hex (< 1,000 m) with the highest tree cover, if that cover is ≥ 80% | ESA WorldCover 2021 |
| Hydropower ("white gold") | strategic | hexes with ≥ 25 MW of operating hydro | Wikipedia / NEA / DoED |
| Glacier ice | strategic | hexes with ≥ 25 km² of OSM glacier | OSM |
| Bengal tiger | luxury | hexes holding ≥ 3 of their park's 2026 tigers (the park count spread over park hexes) | Tiger survey 2026 |
| One-horned rhino | luxury | hexes holding ≥ 10 of their park's 2021 rhinos | Rhino count 2021 |

There is no yak, marble or limestone resource. No public per-district data for these was found in the team outputs.

---

## 7. Improvements (map links)

Roads, rail, trekking routes and transmission lines are drawn as **links between neighbouring hex centres**. Candidate
links are thinned into chains:
- Links are accepted strongest-first, where strength is the km of that route class in both hexes.
- A link is accepted only if both hexes have degree < 2 (< 3 for highways and transmission lines) and the link closes no cycle.

| Layer | Links between neighbouring hexes that |
|---|---|
| Highways | carry the same national highway (OSM ref NHxx) |
| Feeder roads | each have ≥ 4 km of primary, secondary or tertiary road and no NH ref |
| Rail | each have > 0.5 km of operating railway |
| Treks | share the same longest OSM hiking route |
| Power | each have ≥ 3 km of power line at ≥ 132 kV |

---

## 8. Lenses (36)

Each lens paints every hex with one value. The ramp domain is the p2–p98 range of hex values. Long-tailed log lenses
and natural scales use fixed domains, listed in `DOMAIN_FIX` in `civ.py`. Null is grey. Every lens carries
`description` (the exact formula) and `note` (its caveat).

| Group | Lenses |
|---|---|
| People | density, absentee rate, sex ratio, growth, median age, caste, mother tongue |
| Faith | religion, places of worship per 10k |
| Knowledge | literacy, internet |
| Prosperity | amenities index, GDP density, GDP per person, HDI 2011 |
| Economy | hydropower kernel, tourism lodging |
| Daily life | road density, hours to a city, hours to a hospital |
| Hazards | 2015 shaking, landslide susceptibility, flood-prone land, BIPAD incidents, hazard score |
| Land | elevation belt, elevation, cropland, forest, snow & ice |
| Yields | 6 yield lenses |

Two lenses are built here rather than taken straight from a layer:
- **Amenities index:** derived. It is the equal-weight mean of the household shares with electric lighting, LPG cooking, internet, TV and fridge (Census 2021).
- **Hydropower lens:** derived. It is the hex's MW plus half of the MW in hexes within 16 km.

The **Explorer** can paint any table column as a lens. The hex takes the value of its province, district or main
(max-overlap) local level.

---

## 9. Explorer roll-ups

- **Province rows:** the NSO provincial table, plus roll-ups of district columns:
  - count columns are summed;
  - rate, share, index and mean columns are population-weighted means of districts, marked "≈ population-weighted mean".
- **District and local-level rows:** every numeric column from every domain table, joined on `district_code` / `muni_code`. When two tables have a column with the same name, the first table wins: yields, then people, economy, infrastructure, nature_culture, hazards.

---

## 10. Terrain painting (art only, not data)

- **Cover class:**
  - water ≥ 0.5 → lake;
  - built ≥ 0.22 → town;
  - Snow terrain or Glacier feature → snow;
  - Desert / Tundra terrain → trans-Himalayan desert / alpine;
  - tree ≥ 0.4 → sal jungle (< 1,000 m), hill forest, or conifer (≥ 2,600 m);
  - crop ≥ 0.3 → Terai farmland (< 400 m) or terraced hills;
  - otherwise shrub, grassland or tundra.
- **Relief:** the foundation's `civ_relief`. Hills are promoted to "high hills" when the mean elevation is ≥ 2,500 m or the relief is ≥ 1,800 m.
- **Hillshade:** the elevation difference between the north-west and south-east neighbours (and north–south), with light from the north-west.
- **Shrines:** Buddhist stupas and Hindu shikharas are drawn at close zoom from the hex's census majority religion, so they reflect real data.
