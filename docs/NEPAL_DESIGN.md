# Nepal Civ: design

The Nepal adaptation of usaciv (see `docs/REFERENCE_NOTES.md` for how the original works). It is a static site that
draws the real Nepal as a 4X strategy map from public data. Every number traces to a source, missing stays missing,
and every selection is a published rule.

`docs/DATA_CONTRACT.md` (the foundation agent's file) is authoritative for the hex grid, hex ids and admin codes.
Where this document gives grid parameters, they are a recommendation for that file to confirm or override.

---

## 0. Key decisions (summary)

| Question | Decision |
|---|---|
| Frontend | **Fork usaciv's `web/` (MIT, keep its LICENSE notice and credit)** and adapt it: plain ES modules, Canvas 2D static cache, no build step, no npm. It is the fastest route to the same quality. Rewrite the art modules where the Himalaya need new glyphs |
| Grid | Pointy-top odd-r hexes on an equal-area projection (Albers, standard parallels 27°N / 30°N, lat0 28.4°N, lon0 84.1°E, km, y down). **Hex radius 4 km** (≈ 41.6 km², about 6.9 km across): about 3,500 hexes in Nepal, about 4–5 per local level (median local level ≈ 195 km²). That is fine enough for municipal lenses and close to usaciv's ~5,000 US hexes, so performance is a non-issue |
| "City" set | **All 753 local levels are clickable units with a City View**. **Banners for the 293 urban ones** (6 metropolitan cities, 11 sub-metropolitan cities, 276 municipalities). The 460 rural municipalities (gaunpalika) appear as village tiles and get a compact banner only when zoomed in or selected |
| "States" | The 7 **provinces** get the player colours (border bands, banner caps). The 77 **districts** (jilla) are a thinner second border, a panel level and an Explorer level |
| Explorer levels | provinces (7) · districts (77) · local levels (753) |
| Units | People (workers), tonnes, MW, NPR (rupees, plain, not lakhs/crores in data; the UI may print "NPR 1.2 kharab" style or "NPR 120B"), visitors |
| Honesty | `null` ≠ 0. A derived figure says `derived: <method>` in its description and shows "≈" in the UI. The only curated pick is marked `curated: true` |
| Naming clash | "District" is an admin unit in Nepal. In the UI, admin units are "District (jilla)", and the game concept is **"City districts"** (file `citydistricts.json`) |

---

## 1. Civ translation table (yields and city stats)

Banner and top-bar yields are **counts with honest units**, as in usaciv. The game word is a label for one real
figure, defined once in `pipeline/` and exported to `nation.json.yields` so the UI and the Almanac quote the same
definition.

| Yield | Icon / colour | Real figure (banner, top bar) | Unit | Source | Level available → how we get local level |
|---|---|---|---|---|---|
| **Food** 🌾 | `#7fbf3f` | Production of the main food crops (paddy, maize, wheat, millet, barley, buckwheat, potato as cereal-equivalent or as summed tonnes, stated) | tonnes / yr | MoALD *Statistical Information on Nepalese Agriculture* (district tables) | district → local level **derived: district tonnes × local share of the district's cropland pixels (ICIMOD land cover)** |
| **Production** ⚙️ | `#d9823b` | Employed people in mining (B), manufacturing (C), electricity/gas/water (D, E) and construction (F) | workers | Census 2021 economic activity by industry (ISIC sections); or National Economic Census 2018 persons engaged | local level if NSO publishes it; else district × population share (derived) |
| **Power** ⚡ (new, top bar and City View) | `#e8d44d` | Installed capacity of operating hydropower (and solar) plants sited in the unit | MW | NEA Annual Report generation tables + DoED licence list (operating projects with coordinates); OSM `power=plant` for location | point data → summed per unit |
| **Gold** 💰 | `#f2c94c` | GDP at current prices | NPR | NSO national accounts: national and **provincial GDP by industry** | province → district / local level **derived: provincial GVA by industry × the unit's share of the province's workers in that industry (Census 2021)**, flagged ≈. National sub-lines in the Gold report: **remittance inflow** (NRB, ≈ a quarter of GDP; national only) and **tourism receipts** (MoCTCA, national) |
| **Science** 🔬 | `#4fa3e0` | Employed people in information & communication (J), professional/scientific/technical (M) and education (P) | workers | Census 2021 industry | as Production. Education is included because in Nepal teachers are most of the knowledge workforce (the Almanac says so) |
| **Culture** 🎭 | `#b07ce0` | Employed people in accommodation & food (I) and arts, entertainment & recreation (R) | workers | Census 2021 industry | as Production. The note says this is Nepal's tourism and heritage economy |
| **Faith** 🙏 (new yield) | `#e0a24f` | Places of worship mapped in OpenStreetMap (`amenity=place_of_worship`), split by `religion=*` | sites | OSM (Geofabrik Nepal extract) | point data → counted per unit. **Caveat** (always shown): OSM completeness varies, so this counts mapped sites, not faith |

City View stats in the "Civ" vocabulary (not yields):

| Civ stat | Real figure | Source |
|---|---|---|
| **Population** (crest) | Census 2021 population (and 2011 on the new boundaries where NSO publishes it → growth) | NSO Census 2021 |
| **Housing** | Households in **permanent housing**: outer walls of cement-bonded brick/stone or RCC, and RCC or tile roof (state the exact categories), as a share of households | Census 2021 housing tables |
| **Amenities** | Index 0–100: mean of the household shares with electricity, piped/tap water, a flush toilet, LPG or electric cooking, and internet (equal weights, stated in the description) | Census 2021 household facilities |
| **Loyalty / absent citizens** | Absentee population (living abroad) as a share of the population, plus top destination countries | Census 2021 absentee tables |
| **Literacy** | Literacy rate, age 5+ | Census 2021 |
| **Growth** | (pop2021 / pop2011) − 1 on the same boundaries; null otherwise | Census 2021 |

The **top bar** reads: ★ NEPAL · 👥 Population · 🌾 Food · ⚙️ Production · ⚡ Power · 💰 Gold · 🔬 Science · 🎭
Culture · 🙏 Faith · "Turn **2021** · Census 2021". Each stat opens a report with its definition, parts, and
leaderboards by province, district and local level, as in usaciv's `yieldReport.js`.

---

## 2. City districts (real specialisation)

Same mechanism as usaciv: the **location quotient** LQ = (unit's persons engaged in the district's industries ÷
unit's total) ÷ (same ratio for Nepal). The preferred source is the **National Economic Census 2018** (NSO), which
gives establishments and persons engaged by ISIC division for every district and local level. Census 2021 industry
sections are the fallback at section level. Some districts also need a point-data test (an airport, a dam, a dry
port), as usaciv's Harbor needs water.

**Rule (published in `citydistricts.json.rule.text`):** a city district appears when its LQ ≥ 1.25 **and** it has ≥
200 persons engaged or ≥ 1% of the unit's total ("broad"). It also appears when one speciality has LQ ≥ 3 with ≥ 100
persons ("specialty"). Districts with a point requirement need it too. Districts are ranked by **strength = emp −
emp/LQ**, up to 5 per unit. (The thresholds are scaled down from usaciv's 1,000 jobs because Nepali towns are
smaller. Tune them once and publish the values.)

| id | Name (UI) | Industries (ISIC Rev.4 divisions) | Extra requirement / evidence | Specialities (`sub`) | Badge nickname |
|---|---|---|---|---|---|
| campus | Campus | 85 education (tertiary where split), 72 R&D, 62–63 ICT | — ; UGC enrolment of universities and campuses in the unit | universities, software/IT, research | **College town** / Knowledge city |
| commercial_hub | Commercial hub | 64–66 finance & insurance, 46 wholesale | — | banks & cooperatives, wholesale markets | **Market town** / Finance city |
| holy_site | Holy site | 94 membership organisations (incl. religious) | **≥ 1 pilgrimage wonder or UNESCO religious zone in the unit, OR places of worship per 10,000 people ≥ 2× the national rate (OSM)** | Hindu temples, Buddhist gompas/monasteries, mosques, churches, Kirat sites | **Temple town** / Pilgrim town |
| industrial_zone | Industrial zone | 05–09 mining, 10–33 manufacturing | an Industrial District (Industrial District Management Ltd list) strengthens it, as `evidence` | 23 cement, 10–11 food and beverages, 13–14 textiles and carpets, 24–25 metals, 20–21 chemicals/pharma | **Factory town** |
| encampment | Encampment | 84.22 defence (where NEC/Census split it; usually not) | **Public OSM military land (`landuse=military`, `military=barracks`) of ≥ 1 km² in the unit.** No unit names, no headcounts, nothing beyond what OSM publicly tags | Army barracks, Armed Police Force (APF) bases | **Garrison town** |
| aerodrome | Aerodrome | 51 air transport, 52.23 airport services | **An airport with scheduled service in the unit (CAAN passenger statistics)** | international, domestic hub, mountain STOL airstrip | **Air hub** |
| tourism | Entertainment & Tourism (Civ's Entertainment complex / Preserve) | 55 accommodation, 56 food service, 79 travel agencies & trekking operators, 93 sports/recreation | Hotel beds (MoCTCA) or a park/wonder gateway in or next to the unit | hotels & lodges, trekking & rafting agencies, restaurants | **Resort town** / Trekking hub |
| dry_port | Dry port (stands in for Harbor) | 52 warehousing and transport support, 49 land transport | **An inland clearance depot or a customs office in the unit (Department of Customs)**. Ranked by customs revenue or trade value | ICD/dry port (Birgunj–Sirsiya, Biratnagar, Bhairahawa, Kakarbhitta, Tatopani/Larcha, Rasuwagadhi–Timure, Chobhar (planned)), border customs | **Trade town** / Gateway town |
| dam | Dam & aqueduct | 35 electricity, 36–39 water and waste | **Operating hydropower ≥ 25 MW in the unit (NEA/DoED)**, or the D-section LQ test | storage, run-of-river, peaking (Kulekhani) | **Power town** |
| government_plaza | Government plaza | 84 public administration | the **federal capital** (Kathmandu) → "Capital city"; a **provincial capital** → "Province capital" | federal ministries, provincial government | **Capital city** / Province capital / Government town |

Provincial capitals are needed for the rule. Verify the current designations from the official government source
before building: Koshi → Biratnagar; Madhesh → Janakpurdham; Bagmati → Hetauda; Gandaki → Pokhara; Lumbini →
Deukhuri, Dang (moved from Butwal); Karnali → Birendranagar; Sudurpashchim → Godawari, Kailali (Dhangadhi has been
used in the interim).

**City-type badge** = the strongest district's nickname. A district with LQ ≥ 5 and ≥ 3% of the unit's workers
overrides it, and the speciality nickname is used when its sub-LQ is ≥ 3. With no district: "Farming town" when
agriculture is > 60% of workers (Census), else "Diversified". Examples we expect (not hard-coded): Kathmandu =
Capital city; Lalitpur = Campus + Industrial (handicrafts, Patan Industrial District); Pokhara = Resort town;
Birgunj = Trade town (dry port); Biratnagar = Factory town; Lumbini Sanskritik = Pilgrim town; Bharatpur =
Commercial/Market town; Bhairahawa (Siddharthanagar) = Air hub (Gautam Buddha International) and Trade town;
Khumbu Pasanglhamu = Trekking hub.

---

## 3. Wonders (each picked by a published rule)

`wonders.json` follows usaciv's shape: `rules[]` hold the text and `wonders[]` hold
`{id,name,short,kind,rule,rank,metrics,x,y,cell,cells,district_code,muni_code,curated}`. A site is never repeated
across rules. The first rule that takes it wins, in this order:

| Rule id | Rule text (to publish) | Expected members | kind / motif | Source |
|---|---|---|---|---|
| `eight_thousander` | Every peak of 8,000 m or more on or inside Nepal's border, ranked by height | **8**: Sagarmatha/Everest 8,849 (2020 joint survey), Kangchenjunga 8,586, Lhotse 8,516, Makalu 8,485, Cho Oyu 8,188, Dhaulagiri I 8,167, Manaslu 8,163, Annapurna I 8,091. Sagarmatha is the top wonder | natural / snow pyramid; Sagarmatha gets its own motif | Heights transcribed from official published heights (Survey Department and Nepal–China joint announcement for Everest), marked `notes:"transcribed"`. Coordinates from OSM `natural=peak` and checked against the DEM maximum in the hex |
| `unesco` | The World Heritage properties in Nepal. The Kathmandu Valley property is drawn as its seven monument zones | **10 tiles**: Kathmandu Valley (Hanuman Dhoka Durbar Square, Patan Durbar Square, Bhaktapur Durbar Square, Swayambhu, Bouddhanath, Pashupati, Changu Narayan); Lumbini, the birthplace of the Lord Buddha; Sagarmatha National Park; Chitwan National Park | monument (pagoda / stupa / temple motifs); natural (park) | UNESCO WHC list (whc.unesco.org: properties 121, 666, 120, 284) |
| `protected_area` | The 6 most-visited other protected areas (national parks, conservation areas, wildlife reserves) by foreign visitors in the latest fiscal year, excluding those a rule above already holds | probably Annapurna CA, Langtang NP, Manaslu CA, Shey Phoksundo NP, Bardiya NP, Rara NP… (the data decides) | natural / park; protected land drawn from boundaries | MoCTCA *Nepal Tourism Statistics* (visitors to protected areas); DNPWC boundaries (or WDPA / OSM `boundary=protected_area`) |
| `great_dam` | The 5 largest operating hydropower plants by installed capacity | led by Upper Tamakoshi (456 MW) and Kali Gandaki A (144 MW); the rest by data | dam motif | NEA Annual Report; DoED |
| `university` | The 3 universities with the most enrolled students (all constituent and affiliated campuses counted at the central campus) | Tribhuvan University first; then by data | campus motif | UGC Nepal *Education Management Information System* report |
| `pilgrimage` | **Curated** (`curated: true`): widely known pilgrimage and natural landmarks not already covered, at most one per district, listed alphabetically | e.g. Gosaikunda, Halesi Mahadev, Janaki Mandir (Janakpurdham), Manakamana, Muktinath, Rara Lake (Nepal's largest lake), Tilicho Lake | temple / lake motifs | Department of Archaeology, OSM positions |

That makes about 35 wonders. Big parks get `cells` (protected land wash), as in usaciv.

---

## 4. Citizens and the standout citizen (great person)

The source is **Census 2021** (occupation, age, education, absentee and language tables), at local level where
published, else district. Same mechanics as usaciv: shares, **largest-remainder figure counts**, and specialists at ≥
1.5× or ≤ 0.67× the national share (categories under 1% in both are skipped). The strongest over-represented
category is the **"Standout citizens"** call-out: "Skilled farmers are 74% of workers here, 50% nationally: 1.5× the
national share". Figures use one neutral stylised skin tone, as in usaciv. **Rows describe what people do, never
caste or ethnicity**: caste/ethnicity is a lens with its caveats, not a figure row.

| Row (figures) | Categories → figure kind | Census table |
|---|---|---|
| Workforce (20) | ISCO-08 major groups: Managers → *executive*; Professionals → *scholar*; Technicians & associate professionals → *engineer*; Clerical support → *clerk*; Service & sales → *service*; Skilled agricultural, forestry & fishery → *farmer*; Craft & related trades → *builder/artisan*; Plant & machine operators → *driver/operator*; Elementary occupations → *porter/labourer*; Armed forces → *soldier* | occupation of the usually economically active population |
| Age (10) | child 0–14, young 15–29, midlife 30–59, elder 60+ | age by sex |
| Education (10) | cannot read & write, literate without schooling/basic, secondary, higher secondary (+2), bachelor's+ | literacy and educational attainment (5+ / 25+) |
| Away (10) — **Nepal-specific** | absent members by destination: India, Gulf countries (Qatar, UAE, Saudi Arabia, Kuwait, Bahrain, Oman), Malaysia, other Asia, Europe/Americas/Oceania; plus a "home" share | absentee population by country of destination |
| Mother tongue (10, top 4 + other) | the unit's four largest mother tongues + other | mother tongue |

Each row has a caption ("each figure ≈ 1,240 workers"), a hover read-out ("1 in 3 households here has a member
abroad (Nepal: 1 in 4)"), a thin national comparison bar, and ▲/▼ chevrons.

**Great People layer** (optional, phase 3): no invented persons. Instead there are "great works" (the wonders) and
the Standout citizens. If we later list famous people, it is only from a published list (e.g. national heroes
designated by the Government of Nepal) and marked curated.

---

## 5. Lenses (20, grouped)

Mechanics are copied from usaciv. Each hex gets a value. The ramp domain is the 2nd–98th percentile of hex values
(or a fixed domain where natural, e.g. 0–100%). The histogram legend can be brushed. Relief shading stays under the
lens colour. `null` is grey. Each lens has `description` (the exact formula) and `note` (the caveat, always shown).
Local-level values are spread to hexes by **area share** (the hex's 7 sample points). Density uses **WorldPop
2020 constrained** (or GHSL) as the within-unit weight, scaled so the unit totals equal the Census.

| # | id | Group | Name | Value per hex | Format / scale | higher_is | Ramp (reuse usaciv ramps) | Source | Note (caveat) |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `belt` | Land | Elevation & belt | **category** from DEM: Terai (< 300 m), Siwalik/Chure (300–1,000 m, southern ranges), Mid-hills (1,000–3,000 m), High mountains (3,000–5,000 m), High Himal (> 5,000 m); the tooltip also gives mean and max elevation | category (5) | — | `#c2b84e #8fa64a #5f8a46 #8a7f72 #e8eef2` | Copernicus GLO-30 DEM (or NASADEM) | Physiographic classes from elevation, not the official district ecological belts |
| 2 | `density` | People | Population density | people / km² | log | neutral | magma (`#1b1035 … #fff3a8`) | Census 2021 + WorldPop weights | Within a local level, people are placed by WorldPop modelled weights |
| 3 | `growth` | People | Growth 2011–2021 | % change | diverging, linear | neutral | brick ↔ parchment ↔ teal | Census 2021 (2011 on 2021 boundaries) | null where boundaries are not comparable |
| 4 | `absentee` | People | Living abroad (remittance lens) | absentee population ÷ (resident + absentee) | pct | neutral | indigo→gold | Census 2021 absentee | Counts people abroad, not money sent home. Remittance amounts are national only (NRB) |
| 5 | `sex_ratio` | People | Men per 100 women | ratio | linear, centred on 100 | neutral | diverging | Census 2021 | Low ratios mostly show men working abroad |
| 6 | `religion` | Faith | Largest religion | category: Hindu, Buddhist, Islam, Kirat, Christian, Other | category | — | one colour each | Census 2021 religion | Self-reported religion of residents. The tooltip shows all shares |
| 7 | `faith_sites` | Faith | Places of worship | OSM places of worship per 10,000 people (and per km² in the tooltip) | log | neutral | indigo→gold (usaciv faith ramp) | OSM | Mapped sites only: OSM completeness varies by area |
| 8 | `caste_ethnicity` | People | Largest caste / ethnic group | category: the ~10 largest groups nationally + "Other" | category | — | categorical | Census 2021 caste/ethnicity | Census categories as published. The largest group is often a minority of the place: the tooltip shows its share |
| 9 | `mother_tongue` | People | Largest mother tongue | category: Nepali, Maithili, Bhojpuri, Tharu, Tamang, Bajjika, Magar, Doteli, Newar, Yakthung/Limbu, Other (data decides the top 10) | category | — | categorical | Census 2021 | Mother tongue, not language of daily use |
| 10 | `literacy` | Knowledge | Literacy | literate ÷ population 5+ | pct | good | navy→ice (usaciv "Degrees") | Census 2021 | — |
| 11 | `hdi` | Prosperity | Human Development Index | HDI | linear | good | bronze→gold (usaciv "Income") | NPC/UNDP Nepal Human Development Report (provincial, 2019/2020); district values from NHDR 2014 (2011 data) if used, clearly dated | Old or coarse: the legend states the year and level |
| 12 | `poverty` | Prosperity | Poverty | multidimensional poverty headcount (NPC/OPHI Nepal MPI 2021, district if published, else province); or the NLSS-IV consumption poverty rate by province | pct | bad | usaciv poverty ramp | NPC MPI / NSO NLSS-IV 2022/23 | Level and year shown. Never mix the two measures in one lens |
| 13 | `amenities` | Daily life | Household amenities | the Amenities index (§1) | linear 0–100 | good | usaciv wellbeing ramp | Census 2021 | Equal-weight index of five household facilities |
| 14 | `agriculture` | Land | Farmland & farmers | cropland share of the hex (ICIMOD), with the tooltip showing the district's crop tonnes and the agricultural share of workers | pct | neutral | olive→lime (usaciv "Farmland") | ICIMOD land cover; MoALD; Census | Satellite land cover; terraces under ~30 m may be missed |
| 15 | `forest` | Land | Forest | forest share of the hex | pct | neutral | usaciv forest ramp | ICIMOD land cover (Nepal NLCMS) | — |
| 16 | `glaciers` | Land | Glaciers & glacial lakes | glacier/ice share of the hex. Glacial lakes as markers (potentially dangerous ones flagged) | pct | neutral | slate→ice white | ICIMOD glacier inventory and glacial lake inventory | Inventory years differ; glaciers are retreating |
| 17 | `hydropower` | Economy | Hydropower | operating MW within the hex's ~15 km neighbourhood (kernel), plus markers for plants under construction | log | neutral | navy→cyan | NEA / DoED | Licensed capacity, not generation. Small plants under 1 MW omitted |
| 18 | `access` | Daily life | Road access | travel time (minutes) from the hex centre to the nearest motorable road over terrain (a simple slope-penalised walking-time model, stated), or road km per km² | minutes, log | bad | usaciv commute ramp | OSM roads + DEM | derived: walking-time model. OSM road classes vary in quality |
| 19 | `health_access` | Daily life | Health access | travel time to the nearest hospital or primary health care centre (same model) | minutes, log | bad | oxblood→peach (usaciv "Uninsured") | National Health Facility Registry (MoHP) or OSM `amenity=hospital/clinic` | derived: model, not surveyed travel |
| 20 | `tourism` | Economy | Tourism | tourist hotel beds per 1,000 residents (unit level) plus protected-area visitor counts in the tooltip | log | neutral | amber ramp | MoCTCA *Nepal Tourism Statistics* | Registered tourist-standard accommodation only; homestays undercounted |
| 21 | `quake2015` | Hazards | 2015 earthquake | USGS ShakeMap peak intensity (MMI) for the 25 April 2015 M7.8 Gorkha earthquake; the tooltip adds district deaths and destroyed houses | linear (MMI 4–9) | bad | night→amber (usaciv "Disasters") | USGS ShakeMap (event us20002926); MoHA / PDNA district tables | One event; the aftershock of 12 May 2015 is not included |
| 22 | `hazards` | Hazards | Floods & landslides | recorded flood + landslide incidents since 2011 per local level (per 10,000 people in the tooltip) | int, log | bad | usaciv disaster ramp | BIPAD Portal (MoHA) / DesInventar Nepal | A record is a reported incident, not a measure of damage |

That is 22. Ship 1, 2, 4, 6, 8, 9, 10, 15, 14 and 21 in the MVP. The quick row defaults to Terrain + Belt + Population +
Living abroad. Groups and order in the picker: People · Prosperity · Knowledge · Daily life · Faith · Economy ·
Hazards · Land.

---

## 6. Advisors (9 + Explorer)

The same kit as usaciv (`ext/advisors/core`: charts, table, scatter, link, frame, data). Each advisor has an original
emblem, a role, a colour and a blurb. All are linked to the map both ways. The Council groups: *Wealth and work*
(Treasurer, Steward, Master of Trade, Minister of Power) · *People and land* (Keeper of the Census, Royal Scholar,
Keeper of Faith & Wonders, Surveyor General) · *Defence and hazards* (Warden) · *Your own questions* (Explorer).

| id | Name | Role | Blurb | Sections |
|---|---|---|---|---|
| economy | Economy & Remittances | Treasurer (Mukhiya of the Treasury) | Who makes what, and the money that comes home from abroad. | GDP by province and industry (NSO) · Gold by district (≈ derived, flagged) · Remittance inflow and its share of GDP over time (NRB, national) · Labour permits by destination and district (DoFE) · Living abroad vs GDP per person (scatter) |
| people | People | Keeper of the Census | Where Nepalis live, who has gone abroad, and the many peoples and languages. | Who is growing, who is emptying (growth lens) · How crowded (density histogram) · Away from home (absentee by district, destinations, men per 100 women) · Peoples and tongues (caste/ethnicity, mother tongue as share bars; caveats) |
| prosperity | Prosperity & Housing | Steward of the Hearth | Development, poverty, and what a home has inside it. | HDI by province · Poverty (MPI / NLSS) · Housing (permanent-housing share) · Amenities (electricity, water, toilet, clean cooking, internet as small multiples) |
| knowledge | Knowledge | Royal Scholar | Literacy, universities and the knowledge workforce. | Literacy by local level (histogram + map) · The Science yield · Universities and campuses (UGC enrolment, bubbles) · Who is offline (internet households) |
| land | Land | Surveyor General | From the Terai fields to the high Himal: what covers the country. | The five belts (share of land and people per belt) · Land cover (forest, cropland, grass, barren, snow and ice) · Glaciers and glacial lakes · Who works the land (agricultural workers, crop tonnes) |
| energy | Energy & Water | Minister of Power | The rivers' power: hydropower built, building and possible. | National capacity mix (NEA) · Plants by size (bar list → map) · Power by province · Under construction (DoED) · The great river basins (Koshi, Gandaki, Karnali, Mahakali) |
| commerce | Commerce | Master of Trade | Roads over mountains, border trade and the airports that link it all. | Customs points and dry ports by trade value (Department of Customs) · Trade partners (India, China, others; national TEPC/Customs) · Airports by passengers (CAAN) · Roads: strategic road network by class, access lens |
| culture | Faith & Wonders | Keeper of Wonders | Peaks, temples and parks: the wonders, the faiths and the visitors. | Wonders by rule · Faith (religion shares; places of worship, with the OSM caveat) · Tourism (arrivals by year, visitors per protected area) · Festivals (curated calendar, text only, no numbers invented) |
| hazards | Hazards & Defence | Warden of the Mountains | Earthquakes, floods, landslides and glacial lakes, and who stands guard. | 2015 Gorkha earthquake (ShakeMap, deaths and houses by district) · Floods and landslides (BIPAD incidents by year and district) · Dangerous glacial lakes (ICIMOD) · Encampments (only public OSM military land; no troop numbers) |
| explorer | Explorer | Cartographer | Slice and dice every number: any level, any columns, any chart. | Level (provinces / districts / local levels) · columns · filters · table · scatter (X / Y / size / colour, log, brush to map) · "show as lens" |

The **Explorer** reads `data/tables/*_districts.csv` and `*_municipalities.csv` (joined on `district_code` /
`muni_code`), packed by the web build into a column-oriented `explorer.json` per level
(`{fields:[{key,label,format,unit,higher_is,source,description,lens?}], columns, rows}`). Province rows are
population-weighted roll-ups or sums of districts. Approximate roll-ups are flagged, as in usaciv `data.js`.

---

## 7. City View for a local level

The tabs follow usaciv:

1. **Header**: "City View · Metropolitan city / Sub-metropolitan city / Municipality / Rural municipality". It shows
   a population crest, the name in English and Devanagari (if available in the admin data), district and province,
   the city-type badge, Population (with growth), Gold ≈ (derived, flagged), and ranks among the 753 (and among
   the 293 urban units).
2. **Citizens**: the five figure rows (§4), meters against Nepal (literacy, absentee share, Housing, Amenities) and
   the Standout citizens.
3. **City districts**: up to 5 cards (§2) with LQ, persons engaged, the speciality and the evidence (airport, dam, dry
   port, wonder).
4. **Economy**: workers by industry section with LQs; ≈ GVA by industry (derived, flagged); the Gold note about
   remittances.
5. **Resources & works**: hydropower plants (MW, river), airports, dry ports, industrial districts, wonders and
   protected areas in or next to the unit.
6. **Faith & culture**: religion shares, places of worship (OSM caveat), heritage sites (DoA), mother tongues.
7. **Hazards**: 2015 earthquake intensity, BIPAD incidents, glacial lakes upstream (if any).
8. **Compare**: the 5 peers closest in population within the same class (urban or rural).

On the map, the unit's hexes (footprint: hexes whose majority of 7 samples fall in the unit) get a glowing outline,
and per-hex "tile yields" (≈ residents and main land cover) are drawn. District plaques stand at schematic positions.

---

## 8. Map art for Nepal (original, drawn in code)

* **No ocean.** Everything outside Nepal is foreign-land fog: the Indo-Gangetic plain to the south (desaturated
  green and cropland) and the Tibetan plateau to the north (brown-ochre, snowy ranges). It is drawn at 40% opacity
  as in usaciv. The page background turns from deep sea to dusk slate (`#1a2230`). The home view is long and narrow
  (Nepal is about 885 × 190 km). On portrait phones, start on the Kathmandu Valley and Pokhara rather than the
  whole country.
* **Relief classes (retuned)**: 0 flat = Terai and inner-Terai valley floors (elevation SD < 40 m and mean < 400 m),
  1 hills (mean < 2,000 m), 2 mountains (2,000–4,500 m or SD ≥ 450 m), 3 high Himal (mean ≥ 4,500 m or max ≥
  6,000 m). The 8,000 m peaks get their wonder tile on top.
* **New stamps**:
  * **terraced hillsides** (contour-following rice and millet terraces) for Mid-hill cropland, the signature Nepal
    glyph;
  * sal forest for the Terai and Siwalik;
  * rhododendron and conifer forest higher up;
  * alpine meadow (kharka);
  * moraine and glacier tongue;
  * a snow pyramid for 6,000 m+;
  * braided river fans (Koshi, Karnali) on the Terai;
  * stupas and prayer flags on Buddhist-majority village tiles and a shikhara or pagoda temple on Hindu-majority
    ones (driven by the religion data, so honest);
  * brick Newar towns for the Kathmandu Valley tiles;
  * a pagoda landmark in place of usaciv's capital dome.
* **Rivers**: HydroRIVERS, or OSM `waterway=river` main stems, ranked by order: Koshi (Sapta Koshi, Arun, Sun Koshi,
  Tamor), Gandaki (Narayani, Kali Gandaki, Trishuli, Marsyangdi), Karnali (Bheri, Seti), Mahakali, Rapti, Bagmati.
  **Lakes**: Rara, Phewa, Begnas, Tilicho, Gokyo, Phoksundo, plus the glacial lakes at close zoom.
* **Province colours**: 7 of usaciv's 12 player colours, neighbours different. Districts get thin dashed lines.
* **Improvements (Map menu)**:
  * roads: national highways and feeder roads from the Department of Roads strategic road network, or OSM
    `trunk`/`primary`/`secondary`, rasterised to hex links as in usaciv;
  * airports: international, domestic, and mountain STOL airstrips (Lukla and others);
  * dry ports and customs points;
  * transmission lines (OSM `power=line`, ≥ 132 kV);
  * **trekking routes** (OSM `route=hiking`: Everest Base Camp, Annapurna Circuit, Manaslu, Langtang, Great
    Himalaya Trail), drawn as dotted trails;
  * suspension bridges at close zoom (optional);
  * **"Caravans abroad"** (Nepal's trade-route analogue): arcs leaving the map edge toward destination countries,
    weighted by absentee population (Census 2021, national or province by destination). The tooltip says "people,
    not money".

---

## 9. Data architecture (team layout → web files)

The team layout (fixed by the task):

```
pipeline/<domain>.py            one script per domain, re-runnable, documented at top, run with python -I
data/raw/<domain>/              downloads (untrusted)
data/grid/                      hexes + admin units (DATA_CONTRACT.md)
data/layers/<domain>.json       {"source_ids":[...], "fields":{f:{label,unit,description,source_id}}, "hexes":{hexId:{f:v}}}
data/tables/<domain>_districts.csv, <domain>_municipalities.csv
data/points/<domain>.json       [{id,name,type,lon,lat,hex,district_code,props}]
data/sources/<domain>.json      source entries → merged into data/sources.json
```

Add one **web build step**, `pipeline/build_web.py` (Python, standard library + pandas). It packs the team outputs
into usaciv-style browser files under `web/data/`. Packed per-cell arrays are about 10× smaller and faster than
`{hexId:{...}}` dictionaries, and they let the forked frontend work almost unchanged.

| web file | built from | shape (follows usaciv DATA_CONTRACTS) | load |
|---|---|---|---|
| `world.json` | data/grid + DEM + land-cover layers | `grid{radius,cols,rows}`, per-cell arrays `owner` (province index, −2 foreign), `district`, `muni`, `elev`, `elev_max`, `relief`, `cover`, `pct{forest,crop,grass,shrub,barren,snow,built}`, `water` (lakes and big rivers only), `tables`, `provinces`, `districts`, `munis`, `rivers` | core |
| `cities.json` | admin + census tables | 753 rows sorted by population: `id` (muni_code), `name`, `name_ne`, `class` (metro / submetro / muni / rural), `district_code`, `province`, `x`, `y`, `cell`, `population`, `yields{}`, `jobs{}`, `growth`, `footprint[]`, `ranks{}`, `peers[]`, `capital` (federal / provincial / null) | core |
| `provinces.json`, `nation.json` | tables | as usaciv states and nation; `nation.yields` = the §1 definitions | core |
| `lenses.json` | data/layers/* | usaciv lens objects, with `values` as a per-cell array | core |
| `resources.json` | points: hydropower, mines (cement and limestone, magnesite, iron if mapped), dry ports | usaciv `types` + `items` with thresholds in `description` | core |
| `infrastructure.json`, `wonders.json`, `trade.json` (caravans abroad), `military.json` (public OSM only) | points + OSM lines | usaciv shapes | eager after first frame |
| `citizens.json`, `citydistricts.json`, `hazards.json`, `explorer_{provinces,districts,munis}.json` | tables | usaciv shapes | lazy |
| `sources.json` | data/sources.json | `[{id,name,publisher,url,license,year,notes,used_for}]` for the Almanac | core |

The size budget is < 10 MB total (usaciv: 5.8 MB). Use ints and fixed decimals, and leave out foreign cells from
per-cell lens arrays (they are null).

**Map projection in the browser**: `world.json` carries the projection parameters so the frontend can convert lon/lat
(points) to km. The hex math (`hex.js`) must mirror `pipeline`'s grid function exactly, as usaciv mirrors
`hexgrid.py`. Write a fixture test comparing 20 lon/lat → cell cases.

---

## 10. Data sources (primary list for the pipeline agents)

| Domain | Source | Publisher | Notes |
|---|---|---|---|
| Admin boundaries (7 / 77 / 753) | HDX COD-AB Nepal (`cod-ab-npl`) or geoBoundaries NPL; Survey Department / nationalgeoportal.gov.np | OCHA / Survey Dept | Make sure the local-level layer has 753 units and the 2015 constitution's names |
| Elevation | Copernicus GLO-30 DEM (AWS open data), or NASADEM / SRTM 30 m | ESA / NASA | Point-sample 7 per hex + max |
| Land cover | ICIMOD Nepal National Land Cover Monitoring System (RDS) or ESA WorldCover 10 m as fallback | ICIMOD / ESA | Classes → usaciv cover ids + snow / glacier |
| Glaciers, glacial lakes | ICIMOD glacier inventory; glacial lake inventory | ICIMOD | |
| Population and census | NSO Census 2021 (censusnepal.cbs.gov.np, nsonepal.gov.np); DataNepal; HDX census tables | NSO | Population, households, literacy, religion, caste/ethnicity, mother tongue, absentee, housing, facilities, occupation, industry |
| Population grid | WorldPop 2020 constrained 100 m (NPL) | WorldPop | Within-unit weights only |
| Economy | NSO national accounts (provincial GDP by industry); National Economic Census 2018 | NSO | District/local GDP is derived (§1) |
| Remittance | NRB current macroeconomic situation / BoP tables; DoFE labour-permit reports | NRB, DoFE | National; DoFE by district |
| Agriculture | MoALD *Statistical Information on Nepalese Agriculture* | MoALD | District crop production |
| Hydropower | NEA Annual Report; DoED licence lists (operation / construction) | NEA, DoED | Point data with MW |
| Infrastructure | OSM Geofabrik Nepal extract (roads, airports, power, places of worship, hospitals, military land, peaks, trails); DoR SRN | OSM contributors (ODbL), DoR | ODbL attribution in the Almanac |
| Tourism | MoCTCA *Nepal Tourism Statistics* (arrivals, protected-area visitors, hotel beds) | MoCTCA | Often PDF → transcribe with page refs |
| Parks | DNPWC; WDPA | DNPWC / UNEP-WCMC | |
| Universities | UGC Nepal EMIS report | UGC | Enrolment by university |
| Heritage | UNESCO WHC; Department of Archaeology | UNESCO, DoA | |
| HDI, poverty | NPC/UNDP Nepal HDR 2020 (provincial), NHDR 2014 (district, 2011); NPC Nepal MPI 2021; NSO NLSS-IV 2022/23 | NPC, UNDP, NSO | Date-stamp every value |
| Health | National Health Facility Registry (MoHP) or OSM | MoHP | |
| Hazards | USGS ShakeMap us20002926; BIPAD Portal; DesInventar; 2015 PDNA (NPC) | USGS, MoHA, NPC | |
| Trade | Department of Customs annual report (revenue and trade by customs office); TEPC | DoC, TEPC | |
| Airports | CAAN annual report / civil aviation statistics (passengers by airport) | CAAN | |

---

## 11. Implementation plan (finish-first ordering)

1. **MVP map**:
   * grid + DEM relief + land cover + admin;
   * the `world.json` / `lenses.json` / `cities.json` packer;
   * the forked frontend running on Nepal data (terrain, province borders, banners for the 293 urban units, search,
     URL state);
   * lenses: belt, density, absentee, religion, caste/ethnicity, mother tongue, literacy, forest, agriculture,
     quake2015.
2. **Yields and City View**:
   * the top bar (Population, Food, Production, Power, Gold ≈, Science, Culture, Faith) with reports;
   * City View header, citizens, economy and compare;
   * resources (hydropower, airports, dry ports).
3. **City districts and wonders**: NEC 2018 LQs, the badges, `wonders.json`, protected land, map layers (roads,
   trails, transmission, airports).
4. **Advisors and Explorer**: the 9 advisors and the Explorer on the three levels.
5. **Polish**:
   * Nepal art stamps (terraces, stupas, pagodas, glaciers);
   * the Almanac from sources.json;
   * share images;
   * deploy to a static host (Cloudflare Pages / Netlify / GitHub Pages; `web/` as is).

**Acceptance checks** (a `pipeline/check.py` in usaciv's spirit):
* every per-cell array has `cols*rows` entries;
* 753 cities, each with a land `cell`;
* the population sum equals the Census 2021 national total (29,164,578) within rounding;
* no lens value is 0 where the source was missing (null);
* every `source_id` used exists in sources.json;
* every rule text is present in wonders.json and citydistricts.json;
* total web data < 10 MB.
