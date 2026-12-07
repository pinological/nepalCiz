# Reference notes: karpathy.ai/usaciv

Study of Andrej Karpathy's "usaciv" (the United States as a strategy-game map), done 2026-11-26.

**How this was studied.** The live page (`https://karpathy.ai/usaciv/`) was fetched with its CSS and every ES module
it imports (34 files, saved under `data/raw/reference/js`, `data/raw/reference/css`). The in-app help (`?`) links the
full source, `usaciv-source.zip` (MIT, 8.0 MB). It was downloaded and unpacked to
`data/raw/reference/src_zip/x/usaciv/` and read, not executed. It holds the README, `docs/DATA_CONTRACTS.md` (70 kB,
the spec of every data file), the Python pipeline, the whole `web/` site including the built `web/data/*.json`, and
screenshots in `docs/images/`. Everything below comes from that code and data. Where I give a number (a threshold, a
colour, a size), it is copied from the source.

License: the code is MIT, so we may reuse it with attribution. The data is mostly US public domain. The README
says the look is "inspired by" 4X games, but every glyph, icon and texture is original and drawn in code, and the
project is not affiliated with any game publisher. **We should follow the same rule: no Civilization assets, names
of game units or logos.**

---

## 1. What it is, in one paragraph

It is a static site with no framework, no npm and no build step: plain ES modules plus Canvas 2D. The map is the
lower 48 on a **25 km-radius pointy-top hex grid** (117×90 = 10,530 cells, Albers equal-area, map units = km, y
down). Each hex is painted as strategy-game terrain from elevation (ETOPO1) and land cover (NLCD). Cities (524
CBSAs, 383 metros and 141 micros, all with ACS 1-year data) are bronze banners showing five **yields** (Food,
Production, Gold, Science, Culture). There are 19 choropleth **lenses**, tile **resources** (power plants, mines,
shale plays), **tile improvements** (Interstates, rail, ports, airports), **forts**, **wonders** and freight **trade
routes**. Clicking a city opens a **City View** with citizens, districts, economy, workforce, resources and peers. Ten
**Advisors** (9 themed dashboards plus the **Explorer**) dock beside the map and link to it both ways. Every number
is traceable through the in-app **Almanac** (sources, URLs, sha256 of each file). The URL hash holds the whole view.

Total built data: about 5.8 MB of JSON in 15 files.

---

## 2. UI layout

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ ★ UNITED STATES  👥334M 🌾2.1M ⚙️31M 💰$29T 🔬23M 🎭3.3M  [Search /] Turn 2025·ACS  [Share][?][Almanac][Advisors] │ topbar 40px
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ [Advisor dock 460px, left]          full-screen <canvas id="map">          [City panel / │
│  (when open)                                                               City View dock│
│                                                                            right]        │
│                                                                                          │
│ [minimap toggle]                     [lens legend + histogram]                           │
│                                      [lens dock: Map▾ | Terrain | 3 recent | Lenses…]    │ bottom centre
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

* **Top bar** (`#topbar`, 40 px, dark blue gradient `#24364a→#131e2a`, gold bottom rule). It holds the brand emblem
  (a blue disc with a white star in a gold ring) and the name in serif small caps. Then come the national stats as
  buttons (population, the five yields, unemployment), each with an icon, a value and a caret. Clicking one opens a
  **yield report** dropdown with its definition, what makes it up, and state and metro leaderboards, plus a button
  to the related lens and advisor. Then search (`/` or Ctrl-K, with prefix, word-prefix and substring matching,
  ties by population), a "Turn **2025** · ACS 2025 1-year" label (the data vintage dressed as a game turn), and the
  Share, Help, Almanac and Advisors buttons.
* **Map**: one full-window canvas (`#map`) with a grab cursor.
* **Tooltip**: a floating HTML tooltip for the cell, city, resource or layer item under the pointer.
* **City panel** (`#city-panel`): a quick right-hand panel for a state (or a city from search). On phones it becomes
  a bottom sheet you can swipe.
* **Lens area**, bottom centre:
  * the **lens dock**: a "Map" menu (toggles for resources, roads, rail, ports and airports, military, wonders and
    trade), a quick row (Terrain plus the 3 most recently used lenses) and a "Lenses…" button;
  * the **lens picker**: a grouped grid (People, Prosperity, Knowledge, Daily life, Faith, Hazards, Land);
  * the **legend**: the ramp drawn as a **histogram of hex values**. Hovering or dragging the ramp highlights a
    band, and cells outside it fade to slate grey. Ticks are numbers only, with the long unit printed once.
    `≤`/`≥` appear on the ends because the ramp clamps. The lens `note` (its caveat) is always shown. Categorical
    lenses get clickable swatches that isolate one category.
* **Minimap** (bottom-left, can be toggled): a pre-rendered thumbnail with the camera's box. Click or drag it to
  jump.
* **Modals**: the Almanac (`#pedia`: nav plus article; what every number means, with sources) and Help (the
  controls cheat-sheet).
* **Share popover**: copy a link, or download a 1600×900 PNG rendered off-screen with a caption strip and a vignette.
* **Loading** text: "Surveying the land…".

## 3. Visual style

* **Palette (CSS tokens)**: `--ink #efe4c6` (parchment text), `--ink-dim #b9ab88`, `--gold #c9a45c`,
  `--gold-bright #ecd08e`, `--panel rgba(16,25,35,.98)`, `--panel-2 rgba(28,41,56,.98)`,
  `--line rgba(201,164,92,.55)`. The page background is `#0d2a47` (deep sea). Panels have a vertical gradient, a 1 px
  gold border, a black outer ring plus a drop shadow, an inner highlight and an 8 px backdrop blur. Buttons are
  steel-blue gradients with gold borders and serif gold text. The pressed state is bronze (`#5a4a24→#3a2f15`).
* **Fonts**: no webfonts. Headings, buttons and banners use a serif stack, `"Palatino Linotype", Palatino, "Book
  Antiqua", Georgia, serif`, often uppercase with letter-spacing .06–.14em (small caps on banner names). Body text
  uses the system sans. Numbers use `font-variant-numeric: tabular-nums`.
* **"Player" colours for states**: 12 colours (`#d8483f #3b7dd8 #e2b23a #3aa865 #9a58d0 #e57c32 #2fb3b0 #d9549b
  #8cb83a #5b6fd8 #b8653a #56c1e6`), assigned so that neighbouring states differ. They are used for border bands
  inside each state's edge (62% alpha on terrain, 45% under a lens), the banner caps and city-tile accents.
* **Yield colours**: Food `#7fbf3f` 🌾, Production `#d9823b` ⚙️, Gold `#f2c94c` 💰, Science `#4fa3e0` 🔬, Culture
  `#b07ce0` 🎭. Icons are hand-made inline SVGs in `icons.js` (49 kB, ids like `y-food`, `r-hydro`, `l-faith`,
  `d-campus`, `c-executive`), with emoji fallbacks.
* **Hex terrain art** (`render/art/terrain.js`, 102 kB). Painterly world-anchored textures per family (grass
  strokes, canopy dapples, sand ripples, rock speckle, marsh streaks, snow), filled through one Path2D per family.
  Then come per-cell **stamps** (sprites): forests (deciduous, conifer or mixed), crop patchwork (a world-anchored
  pattern so fields run across hexes, aligned to the township grid in the West), pasture, prairie, scrub, marsh,
  suburbs, barren rock and ice, plus relief stamps (rolling hills, mountain ranges, snowy peaks, mesas) that are
  combined sensibly (forested hills) and **bridged across neighbouring hexes** so ranges read continuously. Foreign
  land (Canada, Mexico) is painted at 40% opacity as "fog of war". Edge fog surrounds the world.
* **Water** (`water.js`): ocean tiles get darker with depth and are blended so no hex steps show. A wave texture,
  a **smoothed shoreline** (Chaikin through hex-edge midpoints) with shallows, foam, sand and surf, lakes in one
  brighter colour, and tapered rivers with banks and a lighter centre line.
* **City tiles** (`city.js`, 70 kB). Size classes by population: village (<150K: 6–10 houses, a church or water
  tower, fields), town (150K), city (400K), metropolis (1.5M) and megalopolis (5M). From town up, a pseudo-isometric
  street grid of blocks grows into a skyline. Metros of 1.5M+ "spill" onto urban neighbour hexes as smaller tiles.
  The capital gets a domed landmark. Zoomed out, a city is a coloured dot.
* **Banners** (`banners.js`), drawn in screen space. The upper tier is a bevelled bronze plate: a state-coloured cap
  with population and a growth chevron (▲ ▲▲ ▼ ▼▼ ◆), the name in small caps, % growth, and a medallion of the most
  specialised industry. The lower tier (zoomed in, big cities only) is the yield row (🌾 12K · ⚙ 310K · 💰 420B · …).
  A "city-type" tab (e.g. TECH CITY) comes from districts.json. Each banner is pre-rendered into a sprite and blitted.
  Greedy de-cluttering: the selected and hovered cities go first, then cities by population above a floor that
  falls with zoom, under a count budget scaled to the screen area. There is a compact layout for the national view.
* **Sites** (`sites.js`): forts with one glyph per service, hatched restricted ground, wonder tiles with hand-picked
  motifs (canyon, forest, statue…), soft green wash plus a dotted boundary for protected park land, and name
  plaques.
* **Improvements** (`improvements.js`): roads and rail are **links between neighbouring hex centres**, not
  polylines. A road with exactly two links in a hex is a smooth quadratic through the centre (so it reads as a
  winding road). Rail next to a road is offset to run in parallel. Trade routes are dashed caravan arcs coloured by
  mode, with a cart, boat or barrel marker.
* **Citizens art** (`people.js`): little person figures in a 24×24 box with one neutral skin tone on purpose. The
  rows describe occupation, age and so on, never race.
* **Level of detail**: tiers by hex radius in css px (`Rpx`): far < 10, mid < 22, near < 44, close ≥ 44. Glyphs
  appear from Rpx 7, resources from 11 (headline sites from 2.5), Interstates and main rail from 10, and major
  roads and secondary rail from 18.

Screenshots of the result are in `data/raw/reference/src_zip/x/usaciv/docs/images/` (hero, east-coast, california,
rockies, lens-income).

## 4. Map interactions

| Input | Effect |
|---|---|
| Drag / arrows / WASD | Pan (held keys pan smoothly at px/s) |
| Wheel / + / – | Eased zoom about the pointer |
| Double-click / double-tap | Zoom in on that spot (never selects) |
| Two fingers | Pinch zoom plus pan about the midpoint |
| Hover | Tooltip: a layer item (highest z first), else city banner, else cell (terrain, cover, elevation, lens value) |
| Click a city | Opens the **City View** (a mode). A search result opens the quick panel with an "Open City View" button |
| Click land | Opens that **state's** panel (yields, ranks, land, energy, cities) with a pulsing border |
| `/`, Ctrl-K | Search |
| `L` / Shift-L | Next / previous lens |
| `R` | Resources on or off |
| `?` | Help |
| Esc | Closes the topmost thing (help → search → share → report → lens picker → Almanac → panel) |
| Minimap | Click or drag to jump |

* **Camera** (`camera.js`): screen = (world − centre) × scale + viewport/2. `flyTo` animates along a van Wijk & Nuij
  optimal path (zoom out, travel, zoom in). The home view fits the land in the area left free by the top bar and docks.
* **URL state** (`#lens=income&city=35620&state=06&at=x,y,z&advisor=economy&layers=roads,rail&view=city`). `at`
  uses map km plus `z = log2(scale / homeFitScale)`, so a link frames the same area on any screen. Lens, selection
  and mode changes push history (Back undoes them); camera moves replace the current entry (debounced 350 ms).
* **Click order**: a static layer's `click(item)` runs first, then `"mapclick"` handlers, then the default. Inside a
  mode (City View, advisors) the mode's handlers go first.

## 5. Lenses (all 19)

Mechanics (`world.js applyLens`). With a lens on, every land cell is filled with the ramp colour of its value (6-stop
ramp, linear or log scale, domain = **2nd–98th percentile of hex values** computed at build time; values beyond
clamp to the end colours), then shaded by relief (`shadeK × 0.6`) so the mountains still read. Terrain glyphs are
**not** drawn under a lens. Null shows a NO_DATA grey. Foreign land is desaturated and darkened. A legend **band**
dims out-of-band cells to slate (`mix(desaturate(c,.92), DIM, .66)`). Values per cell come from county data spread
to hexes. Each hex has 7 sample points (centre + 6) and a county's population is split by its share of samples.
Density = people ÷ hex land area, and other lenses are the **population-weighted mean** of the counties in the hex.

| id | group | name | unit / format | scale, domain | higher_is | ramp (dark → light) | source |
|---|---|---|---|---|---|---|---|
| density | people | Population | people/km², int | log [0.34, 390] | neutral | `#1b1035 #4b2377 #9a3b8a #e0645e #f9b24a #fff3a8` (magma-like) | ACS 5y |
| income | prosperity | Income | USD | lin [41K, 110K] | good | `#3a1c0b … #e3b23c #f6e27f #fffbe0` (bronze→gold) | ACS |
| home | prosperity | Home value | USD | log | neutral | teal→cream | ACS |
| poverty | prosperity | Poverty | pct | lin [.065, .30] | bad | `#03051a #4c1d4b #a11a5b #e83f3f #f69c73 #faebdd` | ACS |
| age | people | Median age | years | lin [31, 54] | neutral | cividis | ACS |
| foreign_born | people | Born abroad | pct | lin | neutral | mako-like | ACS |
| bachelors | knowledge | Degrees | pct | lin [.12, .51] | good | navy→ice blue | ACS |
| broadband | knowledge | Broadband | pct | lin | good | purple ramp | ACS |
| commute | life | Commute | minutes | lin [13, 33] | bad | plum→pink | ACS |
| homeownership | life | Homeowners | pct | lin | neutral | olive→cream | ACS |
| uninsured | life | Uninsured | pct | lin | bad | oxblood→peach | ACS |
| forest | land | Forest | pct of land | lin [0, .84] | neutral | dark→light green | NLCD |
| farmland | land | Farmland | pct of land | lin | neutral | olive→lime | NLCD |
| developed | land | Built-up | pct of land | lin | neutral | slate→lavender | NLCD |
| faith | faith | Faith | adherents per 100 | lin fixed [0, 100] | neutral | indigo→gold | US Religion Census (note: congregations, not beliefs) |
| faith_tradition | faith | Largest tradition | **category** (7 cats) | — | — | one colour per category | USRC |
| amenities | life | Wellbeing ("Amenities") | index, 100 = avg county | lin [85, 120] | good | maroon→green | CDC PLACES (note: model-based) |
| disasters | hazards | Disasters | FEMA DR declarations since 2000 | lin [0, 18] | bad | night→amber | OpenFEMA (note: administrative act, not damage) |
| veterans | people | Veterans | pct | lin | neutral | forest→sand | ACS |

Each lens has a long `description` with the exact formula and table lines, and an optional `note` (the caveat) that
the legend always shows. Advisors can add extra lenses at runtime, such as population growth by metro on a
diverging brick → parchment → teal ramp, and science-job share. Categorical lenses use `format:"category"` with
`categories:[{id,name,color}]`, `domain [0,n-1]`.

**Terrain** (no lens) is the default. Cover classes (id: colour): 1 deciduous `#4f7a35`, 2 conifer `#2f5a3a`, 3
mixed `#43703f`, 4 scrub/desert `#c9b07a`, 5 grassland `#a9b35a`, 6 pasture `#8fb04e`, 7 cropland `#c2b84e`, 8
wetland `#4f8a6e`, 9 urban `#8a8378` (when developed is ≥ 30% of the hex), 10 barren `#bfae95`, 11 ice `#e8eef2`.
Relief: 0 flat, 1 hills (elevation SD ≥ 85 m), 2 mountains (SD ≥ 260 m or mean ≥ 2,300 m), 3 peaks (mean ≥
2,700 m). Valley floors are eased down one class. Water: ocean `#1b4266`, coast `#2d6d97`, lake `#3a80b0`.

## 6. City View (a mode: `#city=<id>&view=city`)

On the map, the metro's **footprint** (hexes where ≥ 4 of 7 samples fall in member counties) is outlined in the
state colour with a glow, and the rest is dimmed. Each footprint hex shows "tile yields": ≈ residents (county density
× hex area) and its main land use. The metro's resource sites are labelled. Its **districts** stand as plaques on
nearby hexes at schematic positions (not where the jobs really are). The other banners fade. Esc flies back to the
previous camera.

The right-hand dock (a bottom sheet on phones) has a header and tabbed sections:

1. **Header**: "City View · Metropolitan area", a crest with the population, name (★ if capital), full CBSA name,
   **city-type badge** (from districts), chips, big numbers (Population with growth %, GDP with GDP per person),
   and rank badges (#n of 524 for population, GDP, GDP per person and growth).
2. **Citizens**: a population sparkline (PEP 2020–25) and stat meters against the US value (a bar with a US tick).
   Then **rows of little figures**: Workforce (20 figures, 9 occupation kinds: executive, engineer, scholar,
   healer, service, clerk, farmer, builder, maker), Age (10: child, young, midlife, elder), Commute (10: drove alone,
   carpool, transit, walk, other, home), Education (10) and Nativity/origin (10). Each row has "each figure ≈ 72K
   workers", a hover read-out ("1 in 7 workers in San Jose is an engineer… (US: 1 in 14)"), a thin US comparison bar,
   and ▲/▼ chevrons on **specialists**. A **"Standout citizens"** call-out (the great-person analogue) names the
   strongest specialist: "26% of workers here, 7.4% nationally: 3.5× the U.S. share".
3. **Districts**: up to 5 district cards from BLS QCEW location quotients (see §8), with LQ, jobs, average pay, the
   strongest speciality and "≥" on suppressed lower bounds. Encampment is merged in from military.json.
4. **Economy**: GDP by industry (BEA) with shares and LQs against US GDP shares.
5. **Workforce**: jobs by industry (ACS C24030, by residence) with LQs.
6. **Resources**: the metro's mapped power plants and mines.
7. **Compare**: the 5 **peer** cities closest in population (|log p/q|), side by side.

A city that Census left out of a table says so in words. It is never drawn as zeros.

## 7. Advisors (`#advisor=<id>`, a 460 px dock on the left)

The **Council** picker groups them: "Wealth and work" (Economy, Prosperity, Commerce, Energy), "People and land"
(People, Knowledge, Culture, Land), "Defense" (Military) and "Your own questions" (Explorer). Each advisor has an
original SVG emblem (a gilded medallion), a role title, a colour and a blurb. Every chart, table row and scatter point
links both ways with the map: hover highlights on the map, map hover highlights the row, click selects or frames.
Highlights dim the rest and outline the group, and proportional "bubbles" with a beacon pulse that stops after a few
rounds.

| id | Name | Role | Blurb | Sections |
|---|---|---|---|---|
| energy | Energy & Resources | Minister of Power | Where the power comes from, and what lies underground. | The national power mix · Filter the map · Sites · Power by state · What the symbols mean |
| economy | Economy | Treasurer | Who makes what: GDP by industry and the metros that lead it. | GDP by industry · Metro economies on the map · Leading metros · Who specialises in what · Growth vs output |
| people | People | Keeper of the Census | Where people live, where they are moving, how old and how new. | Who is growing, who is shrinking · How crowded · Age and immigration |
| prosperity | Prosperity & Housing | Steward of the Hearth | Incomes, home prices, rents and who is being left behind. | What a home costs · Poverty · Rent burden by metro · Unemployment |
| knowledge | Knowledge | Royal Scholar | Degrees, broadband and the science workforce. | The Science yield · Degrees and income · Who is offline |
| land | Land | Surveyor General | Forest, farmland, desert and city: what covers the country. | What covers the country · The states' make-up · Who works the land |
| military | Military | General | Bases and ranges, troops and defense dollars by state, and where veterans live. | installations, ranges, personnel, spending, garrison metros, veterans |
| commerce | Commerce | Master of Trade | The great freight routes between metros, and the busiest ports and airports. | Trade routes · Ports · Airports · On the map · Roads and rails |
| culture | Culture | Keeper of Wonders | Wonders of the land, faith and wellbeing, and the disasters places endure. | Wonders · Faith · Amenities and wellbeing · Disasters |
| explorer | Explorer | Cartographer | Slice and dice every number: any level, any columns, any chart. | Explore the data · Table · Chart |

The advisor kit (`ext/advisors/core/`) is all hand-written with no libraries:
* `charts.js`: barList (with diverging bars), stackedBars, shareBar, donut, histogram, smallMultiples and legends.
* `table.js`: a sortable, searchable, **virtualised** table (28 px rows; smooth with 3,100 counties).
* `scatter.js`: a canvas scatter with hover, click, **drag-rectangle brushing**, size-by (radius ∝ √s), colour-by, log
  axes, reference lines (y = k·x) and labels for the biggest points.
* `data.js`: three **levels** (states, metros, counties) of typed rows (`{key,name,sub,v:{field:value}}`), fields with
  format, unit, higher_is, source, description and optional `lens`. It handles row → map highlight and cell → row.
  County measures roll up to states and metros as population-weighted means (flagged as approximate for medians) or
  as sums with recomputed shares.
* `link.js`: base highlight plus transient hover, and map bubbles.
* `frame.js`: fits km boxes into the free area beside the dock.

**Explorer** steps: pick a level (states, metros or counties) → pick columns (any field) → add filters (`≥ 1M`
presets; values typed like "25%" or "80K") → a sortable table → a chart with any X, Y, size and colour, log toggles
→ **brush points onto the map** → show a column as a map lens where one exists. The setup is remembered per viewer
in localStorage.

## 8. How the game concepts are computed (the rules)

All selection rules are published as text inside the data files (`rule` / `rules`), and the UI and Almanac quote them.

* **Yields** (`pipeline/build/yields.py`, exported to `nation.json.yields`):
  * Food = ACS C24030 workers in agriculture, forestry, fishing & hunting (by residence).
  * Production = workers in manufacturing + construction + mining.
  * **Gold = GDP** (BEA CAGDP2, current $, metro = sum of member counties).
  * Science = workers in professional/scientific/technical + information.
  * Culture = workers in arts, entertainment & recreation.
  * The units are honest (workers, USD). The game names are labels for real figures. Ranks are 1..N per yield.
* **Growth**: PEP population(end)/population(2021) − 1, same vintage and same borders. It is null if |g| > 25% or the
  borders differ.
* **Districts** (`districts.py`, BLS QCEW county data summed to metros):
  `LQ = (metro jobs in the district's NAICS ÷ metro total) ÷ (same for the US)`.
  A district appears if LQ ≥ 1.25 **and** (≥ 1,000 jobs or ≥ 1% of metro jobs) ("broad"), **or** one speciality has
  LQ ≥ 3 with ≥ 1,000 jobs ("specialty"). Districts are ranked by **strength = emp − emp/LQ** (jobs above the
  national norm), up to 5. Harbor needs a water or river hex. The catalogue: Campus (5417, 6113, 5415, 5132,
  5182), Commercial hub (52), Industrial zone (31-33, 211, 2121), Harbor (483, 4883), Theater square (711, 512, 516),
  Entertainment complex (713, 721), Aerodrome (481, 4881, 3364), Government plaza (921-927), Encampment (928110),
  Aqueduct & dam (22).
  **City-type badge** = the strongest district's nickname. An extreme district (LQ ≥ 6 and ≥ 3% of jobs) overrides
  it. The speciality nickname is used when the sub-LQ is ≥ 3 ("Tech city", "Motor city", "College town"). Fallback:
  "College town" when R1 enrolment is ≥ 15% of the population. Nicknames: Knowledge city, Finance city, Factory
  town, Port city, Arts city, Resort city, Air hub, Government town, Military town, Utility town, Capital city.
* **Citizens** (`citizens.py`): shares from ACS tables. Figure counts use **largest-remainder rounding** so each row
  sums exactly. **Specialists** are categories with share ≥ 1.5× national (up to 4) or ≤ 0.67× (up to 2), ignoring
  categories under 1% in both. The strongest over-represented one is the "Standout citizens" (great person)
  call-out. Micropolitan rows are flagged `reliable:false` and greyed.
* **Wonders** (`wonders.py`), 52 in all:
  * the 15 most-visited lower-48 National Parks (NPS visits, ranked only against each other);
  * the 5 most-visited other park units (linear units excluded; National Mall memorials merged, never summed);
  * the 20 R1 universities with the most R&D (NSF HERD), at most 2 per metro;
  * 12 curated landmarks (flagged `curated: true`, listed alphabetically, never duplicating a park).
  A wonder gets a motif sprite and big parks get "protected land" cells.
* **Resources** (`resources.py`): only sites above published thresholds. Hydro ≥ 250 MW, nuclear (all operating),
  coal plant ≥ 1,000 MW, gas ≥ 1,500 MW, wind/solar ≥ 500 MW per hex (summed per hex), battery ≥ 400, geothermal
  ≥ 100, coal mine ≥ 2 Mt/yr, metal mines ≥ 100 employees, uranium and rare earths ≥ 10. Shale plays are thinned to
  about 1 hex in 4. At most one icon per cell at low zoom (the highest-ranked type wins).
* **Military**: installation tiers from boundary area (≥ 100 km² = major) plus a curated flagship list. Headcounts
  per base are never invented. Encampment for a metro needs a base in it **and** armed forces ≥ 1% of the 16+
  population (or ≥ 2,000 and ≥ 0.3%); ≥ 3% makes it a "fortress".
* **Trade routes**: the 40 largest interstate FAF5 flows by value, with anchors ≥ 250 km apart. The drawn path is the
  cheapest chain of road links: "a drawing aid, not data".
* **Honesty rules** (README, "Reading the map honestly"): yields are names for real figures; positions are
  schematic; **missing stays null, never 0**; selections are rules, not opinions; every lens states its caveat;
  lower bounds are flagged (≥); estimates are flagged (≈).

## 9. Data pipeline architecture and file formats

```
pipeline/
  core/    fetch.py (cached downloads + manifest.json with url, sha256, bytes, date; retries; --offline),
           source.py (Source base: fetch() + process() → data/interim/<id>.json), geo.py (Albers projection,
           point-in-polygon, KML/GeoJSON readers), hexgrid.py (pointy-top odd-r grid), store.py (atomic JSON IO)
  sources/ one module per publisher (29 modules, 31 sources), auto-discovered
  build/   builders with REQUIRES / PRODUCES / build() and optional check(web_dir); run in dependency order,
           skipped when up to date. world → cities/states/lenses/counties → districts/citizens/... → catalog (RUN_LAST)
  check.py validates web/data against DATA_CONTRACTS.md: PASS / NOTE / WARN / FAIL, exit 1 on any FAIL
  package.py  deterministic zip of the site plus the source
```

The flow is always **source → interim → builder → web/data**. Python uses the **standard library only** (no numpy or
geopandas). Rasters are point-sampled. Hexes use 7 sample points, and land, county and cover are decided by majority
of samples. `catalog` writes `sources.json` (the Almanac bibliography) from the source registry plus manifests, so
provenance is automatic.

**Web data files** (`web/data/`):

| file | size | load | shape |
|---|---|---|---|
| world.json | 556 kB | core | `grid{radius,cols,rows}`, width/height/margin, per-cell **flat arrays** of length cols×rows (`owner`, `county`, `elev`, `elev_max`, `water`, `relief`, `cover`, `pct{forest,crop,...}`), `tables{water,relief,cover}` with colours and rules, `states`, `counties`, `rivers[{name,rank,pts:[x,y,...]}]` |
| cities.json | 900 kB | core | list sorted by population: id, name, x, y, cell, population, yields{}, jobs{}, gdp, growth, counties[], footprint[], pop_series{}, ranks{}, peers[] |
| states.json | 103 kB | core | same economic shape + label anchor, land shares, energy |
| nation.json | 5 kB | core | national row + `yields` definitions + industry names |
| lenses.json | 1.1 MB | core | `groups`, `lenses[{id,group,name,icon,unit,format,scale,domain,ramp,higher_is,source,description,note,values:[per cell]}]` |
| resources.json | 150 kB | core | `types[]` + `items[{type,name,x,y,cell,value,detail,state,cbsa}]` + summary |
| sources.json | 59 kB | core | `[{id,title,publisher,homepage,license,description,used_for,vintage,files:[{file,url,retrieved,sha256,bytes}]}]` |
| infrastructure / military / wonders / trade | 20–290 kB | eager after first frame | roads and rail as `[cellA, cellB, class, name]` links; sites with cell, x, y |
| citizens / districts / disasters / counties | 160–950 kB | lazy (`app.loadData`) | per-city rows; counties.json is **column-oriented** `{fields, columns, rows:[[...]]}` |

Conventions: coordinates are map km (Albers, y down); per-cell arrays are indexed `row*cols+col`; money is in plain
USD; shares are 0..1 fractions; `null` means unknown; every optional file has `version`, `vintage` and `sources`.
Rules are text inside the file.

## 10. Performance tricks

* **Canvas 2D, not SVG**, for the map. SVG and HTML are used only in panels (charts, figures).
* **Static layer cache**: everything that depends only on view, lens and toggles (tiles, glyphs, rivers, borders,
  city tiles, resources, fog, labels, registered layers) is rendered into an **offscreen canvas covering the view
  plus a margin**. Panning just blits it. Zooming blits it scaled and **re-renders once when the camera settles**
  (or when a zoom-in gets too blurry). A pan that runs off an edge re-renders a cache that leads further in that
  direction. The cache key is the lens, toggles and every layer's `id + visible() + sig()`.
* **Per frame**, only the hover/selection overlay, the highlight, extension overlays and banner blits are drawn. **An
  idle map draws no frames** (no continuous animation; pulses stop after a few rounds; prefers-reduced-motion is
  respected).
* **Sprite cache** (`sprites.js`): every piece of art is painted once per (kind, variant, quarter-octave zoom
  bucket) into a small canvas, then stamped with `drawImage`. LRU eviction by a device-pixel budget. Idle-time
  **warm-up** paints the next zoom step's sprites a strip at a time.
* **World-anchored patterns** (one `CanvasPattern` per texture family, filled through one Path2D per family)
  instead of per-hex texture drawing.
* **Banners**: one sprite per city, layout, selection and DPR, blitted.
* **Culling**: draw only the visible cells (`range r0..r1, c0..c1`). Road networks are pre-bucketed into ~300 km
  tiles of Path2D.
* **Data packing**: per-cell flat int arrays (no per-cell objects), column-oriented county rows, small eager files
  (< ~300 kB each), big files lazy, link lists instead of polylines, integer rounding at build time. Lens domains
  are precomputed.
* **Hit testing** in world km against layers (highest z first), with the hex lookup by `cell_at(x,y)` arithmetic.
* **Extension API** (`window.__app`): `registerStaticLayer({id,z,draw,visible,sig,minRpx,maxRpx,hit,tooltip,click,warm})`,
  `registerOverlay`, `registerMode` + `ui.dock`, `ui.addMapToggle`, `loadData`, `setHighlight`, `flyTo`, `setLens`,
  events (`hover`, `mapclick`, `camera`, `data`, `mode`). City View, Advisors and map layers are all extensions loaded
  after the first frame, and a missing one is skipped.

## 11. What to copy and what to change for Nepal

Copy:
* The static-site architecture (ES modules, Canvas 2D cache, no build step).
* The `world.json` cell-array format and odd-r pointy hex math.
* The lens object shape, including the histogram legend with brushing.
* Banners with de-cluttering.
* The City View tabs.
* The advisor kit (table, scatter, link) and the Explorer.
* The URL-hash state.
* The Almanac fed by a sources registry.
* The honesty rules (null not 0, published rules, caveat notes).

Change:
* The grid scale (much finer).
* Relief thresholds (the Himalaya break every US threshold).
* No ocean: the surroundings are foreign land (India, Tibet) as fog.
* Units: workers, NPR and MW.
* The "city" unit: local levels instead of CBSAs.
* Data gaps: district GDP is not published, so Gold needs a declared derivation.

Details are in `docs/NEPAL_DESIGN.md`.
