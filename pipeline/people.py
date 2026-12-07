"""
people.py -- Nepal Civ "people" domain: National Population and Housing Census 2021 (NPHC 2021)
at district and local-level (municipality) resolution, spread onto the 8 km hex grid with the
WorldPop 2021 constrained 100 m population raster.

Run:   python pipeline/people.py            (~1-2 min; downloads ~45 MB on first run)

Inputs (downloaded into data/raw/people/ if missing):
  * NPHC 2021 public tables (NSO Nepal, censusnepal.cbs.gov.np). The official portal was unreachable
    from here, so the files are fetched from a verbatim scrape of the portal's download pages:
    github.com/manab-prakash/Nepal_census_2021_public_tables (downloads/census-dataset/*.csv and
    downloads/data/cast-ethnicity-report/*.xlsx, degurba-report). Spot-checked against the NSO national
    report (total 29,164,578; households 6,666,937; absentees abroad 2,190,592; Hindu 81.19 %).
  * WorldPop Global2 R2025A constrained 100 m population counts, 2021 (NPL).
  * Foundation outputs: data/grid/hexes.json, admin.json and the full-res HDX ADM3 shapefile.

Method:
  1. Every census table is parsed at district level (77 rows, includes the institutional population)
     and at local level (753 rows). District/muni names are matched to OCHA P-codes with lookup.py.
  2. Muni count variables are scaled per district so that munis sum exactly to the district rows
     (this spreads each district's institutional population -- barracks, prisons, hostels -- across its
     munis pro rata; derived).
  3. WorldPop pixels are rasterised against muni polygons and hexes; each muni's census counts are
     spread over hexes in proportion to its WorldPop population in each hex (dasymetric; falls back to
     pixel area if a muni has no WorldPop population). Pixels in the 22 protected-area polygons are
     ignored (census counts nobody there).
  4. Hex rates/shares are recomputed from the hex counts, so they are population-weighted.

Outputs:
  data/layers/people.json, data/tables/people_districts.csv, data/tables/people_municipalities.csv,
  data/points/people.json (293 urban local levels), data/sources/people.json
"""
import os, sys, json, re, math
import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import lookup as L  # noqa: E402

RAW = os.path.join(ROOT, "data", "raw", "people")
GH = "https://raw.githubusercontent.com/manab-prakash/Nepal_census_2021_public_tables/HEAD/downloads"
WP_URL = ("https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A/2021/NPL/v1/100m/constrained/"
          "npl_pop_2021_CN_100m_R2025A_v1.tif")
CSVS = ["Indv01_PopulationBySex", "Indv04_PopulationByFiveYear", "Indv17_PopulationByLiteracyStatus",
        "Indv55_PopulationByOccupation", "Indv56_PopulationByIndustry", "Hhld03_OuterwallOfHouse",
        "Hhld04_RoofOfHouse", "Hhld07_TypeOfCookingFuel", "Hhld08_SourceOfLighting", "Hhld10_HouseholdFacility",
        "Hhld17_AbsentHousehold", "Hhld19_AbsentPopnByCountry"]
XLSX = {"religion": "cast-ethnicity-report/Religion_NPHC_2021.xlsx",
        "language": "cast-ethnicity-report/Mother_Tongues_NPHC_2021.xlsx",
        "caste": "cast-ethnicity-report/Cast_Ethinicity_NPHC_2021.xlsx",
        "degurba": "degurba-report/DegurbaUrbanRural.xlsx"}


# ------------------------------------------------------------------ download
def fetch(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 30000:
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    print("  download", url)
    r = requests.get(url, timeout=600)
    r.raise_for_status()
    if r.content[:200].lstrip(b"\xef\xbb\xbf").lower().startswith(b"<!doctype"):
        raise RuntimeError("got HTML instead of data: " + url)
    with open(path, "wb") as f:
        f.write(r.content)
    return path


def download():
    for c in CSVS:
        fetch(f"{GH}/census-dataset/{c}.csv", os.path.join(RAW, "census", c + ".csv"))
    for k, p in XLSX.items():
        fetch(f"{GH}/data/{p}", os.path.join(RAW, "xlsx", os.path.basename(p)))
    fetch(WP_URL, os.path.join(RAW, "worldpop", os.path.basename(WP_URL)))


# ------------------------------------------------------------------ name matching
MUNI_FIX = {("NP0438", "manang ngisyang"): "NP0438401"}


def clean_muni(name):
    s = str(name).strip()
    s = s.replace("Metropolitian", "Metropolitan")
    return s


def muni_code(name, dcode):
    s = clean_muni(name)
    base = re.sub(r"\s+(Gaunpalika|Municipality|Sub-Metropolitan City|Metropolitan City)$", "", s).strip().lower()
    if (dcode, base) in MUNI_FIX:
        return MUNI_FIX[(dcode, base)]
    c = L.match_muni(s, dcode)
    return c if (c and c[:6] == dcode) else None


# ------------------------------------------------------------------ CSV tables (prov,dist,gapa keyed)
def read_csv(name):
    p = os.path.join(RAW, "census", name + ".csv")
    raw = pd.read_csv(p, header=None, encoding="utf-8-sig", dtype=str)  # title rows may hold quoted newlines
    hdr = int(np.flatnonzero(raw[0].astype(str).str.strip() == "prov")[0])
    df = raw.iloc[hdr + 1:].copy()
    df.columns = [str(c).strip() for c in raw.iloc[hdr]]
    df = df.loc[:, [c for c in df.columns if c and c != "nan"]]
    for c in df.columns:
        if c not in ("provname", "dname", "gapaname", "sexname", "agegrpname", "occname", "indname"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df[pd.to_numeric(df["prov"], errors="coerce").notna()].copy()
    for c in ("prov", "dist", "gapa"):
        df[c] = df[c].astype(int)
    return df


CODEMAP = {}  # (cbs dist, cbs gapa) -> muni_code ; (cbs dist, 0) -> district_code


def build_codemap():
    d = read_csv("Indv01_PopulationBySex")
    bad = []
    for _, r in d[(d.dist > 0) & (d.gapa == 0)].iterrows():
        c = L.match_district(re.sub(r"\(TOTAL\)", "", r.gapaname).strip()) or L.match_district(r.dname)
        CODEMAP[(r.dist, 0)] = c
        if c is None:
            bad.append(("district", r.dname))
    for _, r in d[(d.gapa > 0) & (d.gapa < 99)].iterrows():
        c = muni_code(r.gapaname, CODEMAP[(r.dist, 0)])
        CODEMAP[(r.dist, r.gapa)] = c
        if c is None:
            bad.append(("muni", r.dname, r.gapaname))
    codes = [v for k, v in CODEMAP.items() if k[1] > 0]
    assert len(set(codes)) == len(codes), "duplicate muni matches"
    return bad


def split_levels(df, value_cols):
    """-> (district frame indexed by district_code, muni frame indexed by muni_code) of value_cols."""
    df = df.copy()
    df["code"] = [CODEMAP.get((a, b)) if b < 99 else None for a, b in zip(df.dist, df.gapa)]
    D = df[(df.dist > 0) & (df.gapa == 0)].set_index("code")[value_cols]
    M = df[(df.gapa > 0) & (df.gapa < 99)].dropna(subset=["code"]).set_index("code")[value_cols]
    return D.astype(float), M.astype(float)


def parse_csv_tables():
    D, M = [], []

    def add(dm):
        D.append(dm[0]); M.append(dm[1])

    # population, households, sex
    t = read_csv("Indv01_PopulationBySex").rename(columns={"nHhld": "households", "total": "pop"})
    add(split_levels(t, ["pop", "male", "female", "households"]))
    dist_extra = t[(t.dist > 0) & (t.gapa == 0)].copy()
    dist_extra["code"] = [CODEMAP[(a, 0)] for a in dist_extra.dist]
    dist_extra = dist_extra.set_index("code")[["growth_rate", "pop_density", "avg_hhsize", "sex_ratio"]]

    # age (five-year groups, both sexes)
    t = read_csv("Indv04_PopulationByFiveYear")
    t = t[t.agegrp > 0]
    t["lo"] = t.agegrpname.str.extract(r"^(\d+)")[0].astype(int)
    w = t.pivot_table(index=["dist", "gapa"], columns="lo", values="rowtotal", aggfunc="sum").reset_index()
    w.columns = ["dist", "gapa"] + [f"age_{c:02d}" for c in w.columns[2:]]
    agecols = [c for c in w.columns if c.startswith("age_")]
    add(split_levels(w, agecols))

    # literacy (population 5+)
    t = read_csv("Indv17_PopulationByLiteracyStatus")
    t = t[(t.sex == 0) & (t.agegrp == 0)].rename(columns={"rowtotal": "pop5", "a_readwrite": "lit_rw",
                                                          "b_readonly": "lit_ro", "c_noreadwrite": "lit_no",
                                                          "d_notstd": "lit_ns"})
    add(split_levels(t, ["pop5", "lit_rw", "lit_ro", "lit_no", "lit_ns"]))

    # occupation of the economically active 10+
    t = read_csv("Indv55_PopulationByOccupation")
    t = t[t.sex == 0]
    occ = {-1: "occ_total", 0: "occ_armed", 1: "occ_managers", 2: "occ_professionals", 3: "occ_technicians",
           4: "occ_clerical", 5: "occ_service_sales", 6: "occ_agri_skilled", 7: "occ_craft", 8: "occ_machine",
           9: "occ_elementary", 99: "occ_ns"}
    w = t.pivot_table(index=["dist", "gapa"], columns="occ1", values="rowtotal", aggfunc="sum").rename(columns=occ).reset_index()
    add(split_levels(w, list(occ.values())))

    # industry (ISIC sections)
    t = read_csv("Indv56_PopulationByIndustry")
    t = t[t.sex == 0]
    w = t.pivot_table(index=["dist", "gapa"], columns="ind1", values="rowtotal", aggfunc="sum").rename(
        columns=lambda c: "ind_total" if c == 0 else f"ind_{c:02d}").reset_index()
    indcols = [c for c in w.columns if c.startswith("ind_")]
    add(split_levels(w, indcols))
    ind_names = t[["ind1", "indname"]].drop_duplicates().set_index("ind1").indname.to_dict()

    # housing
    t = read_csv("Hhld04_RoofOfHouse").rename(columns={"rowtotal": "hh_roof", "a_GalvSheet": "roof_galv",
                                                       "b_Cement": "roof_rcc", "c_Thatch": "roof_thatch",
                                                       "d_Tile": "roof_tile", "e_Stone": "roof_stone"})
    add(split_levels(t, ["hh_roof", "roof_galv", "roof_rcc", "roof_thatch", "roof_tile", "roof_stone"]))
    t = read_csv("Hhld03_OuterwallOfHouse").rename(columns={"rowtotal": "hh_wall", "a_MudBondBrick": "wall_mud",
                                                            "b_CmntBondBrick": "wall_cement", "c_Wood": "wall_wood",
                                                            "d_Bamboo": "wall_bamboo"})
    add(split_levels(t, ["hh_wall", "wall_mud", "wall_cement", "wall_wood", "wall_bamboo"]))
    t = read_csv("Hhld08_SourceOfLighting").rename(columns={"rowtotal": "hh_light", "a_Electricity": "light_elec",
                                                            "b_Solar": "light_solar"})
    add(split_levels(t, ["hh_light", "light_elec", "light_solar"]))
    t = read_csv("Hhld07_TypeOfCookingFuel").rename(columns={"rowtotal": "hh_cook", "a_firewood": "cook_wood",
                                                             "b_LPGas": "cook_lpg", "e_BioGas": "cook_biogas"})
    add(split_levels(t, ["hh_cook", "cook_wood", "cook_lpg", "cook_biogas"]))
    t = read_csv("Hhld10_HouseholdFacility").rename(columns={
        "rowtotal": "hh_fac", "x_NoFacility": "fac_none", "a_Radio": "fac_radio", "b_TV": "fac_tv",
        "d_MobilePhone1": "fac_mobile_basic", "e_MobilePhone2": "fac_smartphone", "f_Computer": "fac_computer",
        "g_Internet": "fac_internet", "h_CarJeep": "fac_car", "i_Motorcycle": "fac_motorcycle",
        "j_Bicycle": "fac_bicycle", "l_Refrigerator": "fac_fridge"})
    add(split_levels(t, ["hh_fac", "fac_none", "fac_radio", "fac_tv", "fac_mobile_basic", "fac_smartphone",
                         "fac_computer", "fac_internet", "fac_car", "fac_motorcycle", "fac_bicycle", "fac_fridge"]))

    # absentees abroad
    t = read_csv("Hhld17_AbsentHousehold").rename(columns={"absntHhld": "abs_hh", "total": "abs_pop",
                                                           "male": "abs_male", "female": "abs_female"})
    add(split_levels(t, ["abs_hh", "abs_pop", "abs_male", "abs_female"]))
    t = read_csv("Hhld19_AbsentPopnByCountry")
    t = t[(t.sex == 0) & (t.agegrp == 0)].rename(columns={
        "a_india": "dest_india", "c_asean": "dest_asean", "d_midleast": "dest_gulf", "e_othrasian": "dest_oth_asia",
        "h_northamericn": "dest_n_america", "k_pacific": "dest_oceania"})
    t["dest_europe"] = t.f_eucntry + t.g_othreuropn
    t["dest_other"] = t.b_saarc + t.i_southamericn + t.j_african + t.l_other + t.m_notstd
    add(split_levels(t, ["dest_india", "dest_gulf", "dest_asean", "dest_oth_asia", "dest_europe",
                         "dest_n_america", "dest_oceania", "dest_other"]))

    return pd.concat(D, axis=1), pd.concat(M, axis=1), dist_extra, ind_names


# ------------------------------------------------------------------ XLSX hierarchical tables
def parse_xlsx_long(path, wide=False):
    """NSO hierarchical sheets: col1 province, col2 district, col3 local level, col4 category (long) or sex (wide).
    Returns {('D', dcode) | ('M', mcode): {category: total}} and list of unmatched names."""
    df = pd.read_excel(path, sheet_name=1, header=None)
    out, unmatched = {}, []
    key = None
    dcode = None
    cats = None
    if wide:
        hdr = df.iloc[3]
        cats = {j: str(hdr[j]).strip() for j in range(7, df.shape[1]) if pd.notna(hdr[j])}
    for row in df.itertuples(index=False):
        v = list(row)
        if pd.notna(v[1]):
            key = None; continue
        if pd.notna(v[2]):
            dcode = L.match_district(str(v[2]).strip())
            key = ("D", dcode) if dcode else None
            if not dcode:
                unmatched.append(("district", v[2]))
            continue
        if pd.notna(v[3]):
            mc = muni_code(v[3], dcode) if dcode else None
            key = ("M", mc) if mc else None
            if not mc and "institution" not in str(v[3]).lower():
                unmatched.append((dcode, v[3]))
            continue
        if key is None or pd.isna(v[4]):
            continue
        if wide:
            if str(v[4]).strip() != "Total":
                continue
            out[key] = {cats[j]: float(v[j]) for j in cats if pd.notna(v[j])}
            out[key]["__total"] = float(v[6])
        else:
            cat = re.sub(r"\s+", " ", str(v[4])).strip()
            if pd.isna(v[5]):
                continue
            if cat.lower().startswith("all "):
                out.setdefault(key, {})["__total"] = float(v[5])
            else:
                out.setdefault(key, {})[cat] = out.get(key, {}).get(cat, 0) + float(v[5])
    return out, unmatched


def xlsx_frames(path, prefix, wide=False, keep=None):
    data, unmatched = parse_xlsx_long(path, wide)
    dd = {k[1]: v for k, v in data.items() if k[0] == "D"}
    mm = {k[1]: v for k, v in data.items() if k[0] == "M"}
    D = pd.DataFrame.from_dict(dd, orient="index").fillna(0)
    M = pd.DataFrame.from_dict(mm, orient="index").fillna(0)
    return D, M, unmatched


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


# ------------------------------------------------------------------ helpers
def median_age(row, agecols):
    vals = np.array([row[c] for c in agecols], float)
    tot = vals.sum()
    if tot <= 0:
        return np.nan
    cum = np.cumsum(vals)
    i = int(np.searchsorted(cum, tot / 2))
    lo = int(agecols[i][4:])
    prev = cum[i - 1] if i else 0
    return lo + 5 * (tot / 2 - prev) / max(vals[i], 1)


def sdiv(a, b):
    a = np.asarray(a, float); b = np.asarray(b, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(b > 0, a / b, np.nan)
    return r


RELIGIONS = {"Hindu": "hindu", "Bouddha": "buddhist", "Islam": "muslim", "Kirat": "kirat", "Christian": "christian"}
IND_SHORT = {1: "Agriculture", 2: "Mining", 3: "Manufacturing", 4: "Energy", 5: "Water & waste", 6: "Construction",
             7: "Trade", 8: "Transport", 9: "Hotels & food", 10: "ICT", 11: "Finance", 12: "Real estate",
             13: "Professional", 14: "Admin services", 15: "Public admin & defence", 16: "Education",
             17: "Health & social", 18: "Arts & recreation", 19: "Other services", 20: "Household employers",
             21: "Extra-territorial"}
OCC_SHORT = {"occ_armed": "Armed forces", "occ_managers": "Managers", "occ_professionals": "Professionals",
             "occ_technicians": "Technicians", "occ_clerical": "Clerical", "occ_service_sales": "Service & sales",
             "occ_agri_skilled": "Farmers (skilled agri)", "occ_craft": "Craft & trades",
             "occ_machine": "Machine operators", "occ_elementary": "Elementary"}
DEST = {"dest_india": "India", "dest_gulf": "Middle East", "dest_asean": "ASEAN (Malaysia etc.)",
        "dest_oth_asia": "Other Asia (Japan, Korea...)", "dest_europe": "Europe", "dest_n_america": "North America",
        "dest_oceania": "Oceania (Australia...)", "dest_other": "Other / not stated"}


def derive(C, caste_cols, lang_cols, rel_cols, nat):
    """Rates/categoricals from a count frame C (index = unit). nat = national count Series for LQs."""
    o = pd.DataFrame(index=C.index)
    o["pop"] = C["pop"].round()
    o["households"] = C["households"].round()
    o["sex_ratio"] = sdiv(C["male"] * 100, C["female"]).round(1)
    o["avg_hh_size"] = sdiv(C["pop"], C["households"]).round(2)
    agecols = sorted([c for c in C.columns if c.startswith("age_")])
    a = C[agecols]
    p014 = a[["age_00", "age_05", "age_10"]].sum(axis=1)
    p65 = a[[c for c in agecols if int(c[4:]) >= 65]].sum(axis=1)
    tot = a.sum(axis=1)
    o["pct_age_0_14"] = (100 * sdiv(p014, tot)).round(1)
    o["pct_age_65plus"] = (100 * sdiv(p65, tot)).round(1)
    o["dependency_ratio"] = (100 * sdiv(p014 + p65, tot - p014 - p65)).round(1)
    o["median_age"] = [round(median_age(r, agecols), 1) for _, r in C[agecols].iterrows()]
    o["literacy_rate"] = (100 * sdiv(C["lit_rw"], C["pop5"] - C["lit_ns"])).round(1)
    # absentees abroad
    o["absentees_abroad"] = C["abs_pop"].round()
    o["absentee_rate"] = (100 * sdiv(C["abs_pop"], C["pop"])).round(1)
    o["absentee_hh_share"] = (100 * sdiv(C["abs_hh"], C["households"])).round(1)
    o["absentee_female_share"] = (100 * sdiv(C["abs_female"], C["abs_pop"])).round(1)
    dsum = C[list(DEST)].sum(axis=1)
    for k in ["dest_india", "dest_gulf", "dest_asean", "dest_oth_asia", "dest_europe", "dest_n_america", "dest_oceania"]:
        o[k.replace("dest_", "abs_to_") + "_pct"] = (100 * sdiv(C[k], dsum)).round(1)
    o["abs_top_destination"] = [DEST[k] if s > 0 else None for k, s in zip(C[list(DEST)[:-1]].idxmax(axis=1), dsum)]
    # religion
    rtot = C["rel__total"]
    for nm, sl in RELIGIONS.items():
        o[f"rel_{sl}_pct"] = (100 * sdiv(C[f"rel_{nm}"], rtot)).round(1)
    o["main_religion"] = [c.replace("rel_", "").replace("Bouddha", "Buddhist").replace("Islam", "Muslim") if t > 0 else None
                          for c, t in zip(C[rel_cols].idxmax(axis=1), rtot)]
    # caste / ethnicity
    ct = C["caste__total"]
    cm = C[caste_cols]
    top = np.argsort(-cm.values, axis=1)
    o["largest_caste"] = [caste_cols[i[0]][6:] if t > 0 else None for i, t in zip(top, ct)]
    o["largest_caste_pct"] = (100 * sdiv(cm.values[np.arange(len(cm)), top[:, 0]], ct)).round(1)
    o["second_caste"] = [caste_cols[i[1]][6:] if t > 0 else None for i, t in zip(top, ct)]
    o["second_caste_pct"] = (100 * sdiv(cm.values[np.arange(len(cm)), top[:, 1]], ct)).round(1)
    shares = sdiv(cm.values, ct.values[:, None])
    o["ethnic_diversity"] = (1 - np.nansum(shares ** 2, axis=1)).round(3)
    # language
    lt = C["lang__total"]
    lm = C[lang_cols]
    top = np.argsort(-lm.values, axis=1)
    o["main_language"] = [lang_cols[i[0]][5:] if t > 0 else None for i, t in zip(top, lt)]
    o["main_language_pct"] = (100 * sdiv(lm.values[np.arange(len(lm)), top[:, 0]], lt)).round(1)
    o["second_language"] = [lang_cols[i[1]][5:] if t > 0 else None for i, t in zip(top, lt)]
    o["nepali_mother_tongue_pct"] = (100 * sdiv(C["lang_Nepali"], lt)).round(1)
    o["language_diversity"] = (1 - np.nansum(sdiv(lm.values, lt.values[:, None]) ** 2, axis=1)).round(3)
    # housing & amenities
    o["electricity_pct"] = (100 * sdiv(C["light_elec"], C["hh_light"])).round(1)
    o["solar_light_pct"] = (100 * sdiv(C["light_solar"], C["hh_light"])).round(1)
    o["lpg_cooking_pct"] = (100 * sdiv(C["cook_lpg"], C["hh_cook"])).round(1)
    o["firewood_cooking_pct"] = (100 * sdiv(C["cook_wood"], C["hh_cook"])).round(1)
    o["rcc_roof_pct"] = (100 * sdiv(C["roof_rcc"], C["hh_roof"])).round(1)
    o["tin_roof_pct"] = (100 * sdiv(C["roof_galv"], C["hh_roof"])).round(1)
    o["thatch_roof_pct"] = (100 * sdiv(C["roof_thatch"], C["hh_roof"])).round(1)
    o["cement_wall_pct"] = (100 * sdiv(C["wall_cement"], C["hh_wall"])).round(1)
    o["mud_wall_pct"] = (100 * sdiv(C["wall_mud"], C["hh_wall"])).round(1)
    for k, n in [("fac_internet", "internet_pct"), ("fac_smartphone", "smartphone_pct"),
                 ("fac_mobile_basic", "mobile_basic_pct"), ("fac_tv", "tv_pct"), ("fac_computer", "computer_pct"),
                 ("fac_motorcycle", "motorcycle_pct"), ("fac_car", "car_pct"), ("fac_fridge", "fridge_pct"),
                 ("fac_none", "no_amenities_pct")]:
        o[n] = (100 * sdiv(C[k], C["hh_fac"])).round(1)
    # workforce
    o["workers"] = C["ind_total"].round()
    o["worker_pop_pct"] = (100 * sdiv(C["ind_total"], C["pop"])).round(1)
    itot = C["ind_total"] - C["ind_99"]
    for i in range(1, 22):
        if i in (5, 20, 21):
            continue
        o[f"ind_{slug(IND_SHORT[i])}_pct"] = (100 * sdiv(C[f"ind_{i:02d}"], itot)).round(1)
    # specialisation: non-agricultural section with the highest location quotient (needs >= 2 % of workers)
    sec = [f"ind_{i:02d}" for i in range(2, 22) if i not in (20, 21)]
    sh = sdiv(C[sec].values, itot.values[:, None])
    natsh = (nat[sec] / (nat["ind_total"] - nat["ind_99"])).values
    lq = sh / natsh
    lq[sh < 0.02] = np.nan
    best = np.where(np.isnan(lq).all(1), -1, np.nanargmax(np.where(np.isnan(lq), -1, lq), axis=1))
    o["specialty_industry"] = [IND_SHORT[int(sec[b][4:])] if b >= 0 else None for b in best]
    o["specialty_lq"] = [round(float(lq[k, b]), 2) if b >= 0 else None for k, b in enumerate(best)]
    nonag = C[sec]
    o["top_nonag_industry"] = [IND_SHORT[int(c[4:])] if s > 0 else None for c, s in zip(nonag.idxmax(axis=1), nonag.sum(axis=1))]
    otot = C["occ_total"] - C["occ_ns"]
    for k in OCC_SHORT:
        o[k.replace("occ_", "occ_") + "_pct"] = (100 * sdiv(C[k], otot)).round(1)
    o["top_occupation"] = [OCC_SHORT[c] if s > 0 else None for c, s in zip(C[list(OCC_SHORT)].idxmax(axis=1), otot)]
    return o


# ------------------------------------------------------------------ main
def main():
    download()
    print("matching codes ...")
    bad = build_codemap()
    print("  unmatched CSV units:", bad)
    D, M, dist_extra, ind_names = parse_csv_tables()
    print("  csv: districts", len(D), "munis", len(M))

    xD, xM = {}, {}
    unmatched_x = {}
    for k, wide in [("religion", True), ("caste", False), ("language", False)]:
        d_, m_, um = xlsx_frames(os.path.join(RAW, "xlsx", os.path.basename(XLSX[k])), k, wide)
        pre = {"religion": "rel_", "caste": "caste_", "language": "lang_"}[k]
        d_.columns = [pre + c.replace("__total", "_total") if c != "__total" else pre + "_total" for c in d_.columns]
        m_.columns = [pre + c if c != "__total" else pre + "_total" for c in m_.columns]
        d_.columns = [c.replace(pre + pre, pre) for c in d_.columns]
        xD[k], xM[k] = d_, m_
        unmatched_x[k] = um
        print(f"  {k}: districts {len(d_)}, munis {len(m_)}, unmatched {len(um)} {um[:6]}")
    for k in xD:
        xD[k].columns = [c if not c.endswith("__total") else c for c in xD[k].columns]
    # unify column sets
    D = D.join([xD[k] for k in xD], how="left").fillna(0)
    M = M.join([xM[k] for k in xM], how="left")
    missing_x = M[M["caste__total"].isna() | M["lang__total"].isna() | M["rel__total"].isna()].index.tolist()
    print("  munis missing xlsx data:", missing_x)
    M = M.fillna(0)
    caste_cols = [c for c in D.columns if c.startswith("caste_") and c != "caste__total"]
    lang_cols = [c for c in D.columns if c.startswith("lang_") and c != "lang__total"]
    rel_cols = [c for c in D.columns if c.startswith("rel_") and c != "rel__total"]
    for c in caste_cols + lang_cols + rel_cols:
        if c not in M:
            M[c] = 0.0
    M = M[D.columns]

    # degurba (ward classes -> share of wards per muni) -- CBS codes match the CSV codes
    dg = pd.read_excel(os.path.join(RAW, "xlsx", "DegurbaUrbanRural.xlsx"))
    dg["code"] = [CODEMAP.get((a, b)) for a, b in zip(dg.dist, dg.gapa)]
    dgm = dg.groupby("code").agg(wards=("Ward", "size"),
                                 urban_wards=("UrbRurName", lambda s: (s == "Urban").sum()),
                                 periurban_wards=("UrbRurName", lambda s: (s == "Peri Urban").sum()))

    # ---------------- validation
    nat_pop = D["pop"].sum()
    print(f"  national pop {nat_pop:,.0f}  households {D['households'].sum():,.0f}  absentees {D['abs_pop'].sum():,.0f}")
    assert abs(nat_pop - 29164578) < 1, nat_pop
    assert len(D) == 77 and D.index.notna().all()
    msum = M.groupby(M.index.str[:6]).sum()
    print("  muni pop / district pop (institutional share): min %.4f max %.4f" % (
        (msum["pop"] / D["pop"]).min(), (msum["pop"] / D["pop"]).max()))

    # ---------------- scale munis to district totals (institutional pop etc.)
    fac = (D / msum.reindex(D.index)).replace([np.inf, -np.inf], np.nan).fillna(1.0)
    Ms = M * fac.reindex(M.index.str[:6]).values
    nat = D.sum()

    # ---------------- WorldPop dasymetric weights muni -> hex
    print("rasterising WorldPop ...")
    import rasterio
    from rasterio.features import rasterize
    import geopandas as gpd
    from shapely.geometry import Polygon
    src = rasterio.open(os.path.join(RAW, "worldpop", os.path.basename(WP_URL)))
    wp = src.read(1).astype(np.float64)
    wp[~np.isfinite(wp) | (wp < 0)] = 0
    tr, shp = src.transform, src.shape
    g3 = gpd.read_file(os.path.join(ROOT, "data", "raw", "foundation", "hdx", "shp", "npl_admin3.shp"))
    g3 = g3.to_crs(4326)
    adm = L.admin()
    mcodes = [m["muni_code"] for m in adm["munis"] if m["is_local_level"]]
    midx = {c: i + 1 for i, c in enumerate(mcodes)}
    g3 = g3[g3.adm3_pcode.isin(midx)]
    mr = rasterize(((geom, midx[c]) for geom, c in zip(g3.geometry, g3.adm3_pcode)), out_shape=shp, transform=tr,
                   fill=0, dtype="int32")
    hexes = L.load_hexes()
    hids = [h["id"] for h in hexes]
    hr = rasterize(((Polygon(h["poly"]), i + 1) for i, h in enumerate(hexes)), out_shape=shp, transform=tr,
                   fill=0, dtype="int32")
    ok = (mr > 0) & (hr > 0)
    nm, nh = len(mcodes) + 1, len(hids) + 1
    key = mr[ok].astype(np.int64) * nh + hr[ok]
    wsum = np.bincount(key, weights=wp[ok], minlength=nm * nh).reshape(nm, nh)
    csum = np.bincount(key, minlength=nm * nh).reshape(nm, nh).astype(float)
    # pop-weighted centroid per muni (for city points)
    rows, cols = np.nonzero(mr > 0)
    xs = tr.c + (cols + 0.5) * tr.a
    ys = tr.f + (rows + 0.5) * tr.e
    ww = wp[rows, cols]
    mm = mr[rows, cols]
    cw = np.bincount(mm, weights=ww, minlength=nm)
    cx = np.bincount(mm, weights=ww * xs, minlength=nm) / np.where(cw > 0, cw, 1)
    cy = np.bincount(mm, weights=ww * ys, minlength=nm) / np.where(cw > 0, cw, 1)
    del rows, cols, xs, ys, ww, mm, key
    print(f"  WorldPop 2021 total in munis {wp[mr>0].sum():,.0f}; in hex-and-muni {wsum.sum():,.0f}")

    W = np.zeros((len(mcodes), len(hids)))
    fallback = []
    for c, i in midx.items():
        r = wsum[i, 1:]
        if r.sum() > 0:
            W[i - 1] = r / r.sum()
        elif csum[i, 1:].sum() > 0:
            W[i - 1] = csum[i, 1:] / csum[i, 1:].sum(); fallback.append(c)
        else:
            # tiny muni missed by rasterisation: put it in the hex of its centroid
            m = next(x for x in adm["munis"] if x["muni_code"] == c)
            h = L.point_to_hex(m["lon"], m["lat"], strict=False)
            if h in hids:
                W[i - 1, hids.index(h)] = 1
            fallback.append(c)
    print("  munis using area/centroid fallback:", fallback)
    Mfull = Ms.reindex(mcodes).fillna(0)
    missing_census = [c for c in mcodes if c not in Ms.index]
    print("  local levels without census rows:", missing_census)
    H = pd.DataFrame(W.T @ Mfull.values, index=hids, columns=Mfull.columns)
    print(f"  hex pop total {H['pop'].sum():,.0f}")

    # ---------------- derived frames
    Dd = derive(D, caste_cols, lang_cols, rel_cols, nat)
    Md = derive(M, caste_cols, lang_cols, rel_cols, nat)
    Hd = derive(H, caste_cols, lang_cols, rel_cols, nat)

    dinfo = L.districts().set_index("district_code")
    minfo = L.munis().set_index("muni_code")
    hinfo = {h["id"]: h for h in hexes}

    # district table
    Dd.insert(0, "district_name", dinfo.loc[Dd.index, "name"])
    Dd.insert(1, "province_code", [c[:4] for c in Dd.index])
    Dd["area_km2"] = dinfo.loc[Dd.index, "area_km2"].round(1)
    Dd["pop_density"] = (Dd["pop"] / Dd["area_km2"]).round(1)
    Dd["census_pop_density"] = dist_extra.loc[Dd.index, "pop_density"]
    Dd["growth_rate_2011_21"] = dist_extra.loc[Dd.index, "growth_rate"]
    Dd["pop_rank"] = Dd["pop"].rank(ascending=False, method="min").astype(int)
    urb = dgm.groupby(dgm.index.str[:6]).sum()
    Dd["urban_ward_pct"] = (100 * urb["urban_wards"] / urb["wards"]).reindex(Dd.index).round(1)
    Dd = Dd.sort_index()
    Dd.index.name = "district_code"

    # muni table
    Md.insert(0, "muni_name", minfo.loc[Md.index, "name"])
    Md.insert(1, "muni_type", minfo.loc[Md.index, "type"])
    Md.insert(2, "district_code", [c[:6] for c in Md.index])
    Md["area_km2"] = minfo.loc[Md.index, "area_km2"].round(2)
    Md["pop_density"] = (Md["pop"] / Md["area_km2"]).round(1)
    Md["urban_ward_pct"] = (100 * dgm["urban_wards"] / dgm["wards"]).reindex(Md.index).round(1)
    Md["periurban_ward_pct"] = (100 * dgm["periurban_wards"] / dgm["wards"]).reindex(Md.index).round(1)
    Md["pop_lon"] = [round(cx[midx[c]], 4) if cw[midx[c]] > 0 else round(minfo.loc[c, "lon"], 4) for c in Md.index]
    Md["pop_lat"] = [round(cy[midx[c]], 4) if cw[midx[c]] > 0 else round(minfo.loc[c, "lat"], 4) for c in Md.index]
    Md["pop_rank"] = Md["pop"].rank(ascending=False, method="min").astype(int)
    Md = Md.sort_index()
    Md.index.name = "muni_code"

    # hex extras
    area = np.array([hinfo[h]["area_km2"] for h in Hd.index])
    Hd["pop_density"] = (Hd["pop"] / np.where(area > 0, area, np.nan)).round(1)
    dgr = dist_extra["growth_rate"]
    Hd["growth_rate_2011_21"] = [round(sum(dgr.get(d, 0) * s for d, s in hinfo[h]["district_shares"].items()) /
                                       max(sum(hinfo[h]["district_shares"].values()), 1e-9), 2) for h in Hd.index]
    # majority-muni (by population) for each hex
    Wp = W * Mfull["pop"].values[:, None]
    top = Wp.argmax(0)
    Hd["main_muni"] = [mcodes[t] if Wp[t, j] > 0 else hinfo[h]["muni_code"] for j, (t, h) in enumerate(zip(top, Hd.index))]
    Hd["main_muni_name"] = [minfo.loc[c, "name"] if c in minfo.index else None for c in Hd["main_muni"]]

    # ---------------- write outputs
    os.makedirs(os.path.join(ROOT, "data", "tables"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "data", "layers"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "data", "points"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "data", "sources"), exist_ok=True)
    Dd.to_csv(os.path.join(ROOT, "data", "tables", "people_districts.csv"), encoding="utf-8")
    Md.to_csv(os.path.join(ROOT, "data", "tables", "people_municipalities.csv"), encoding="utf-8")

    FIELDS = field_defs()
    hexcols = [c for c in FIELDS if c in Hd.columns]
    lay = {"source_ids": ["nso_nphc2021", "worldpop_2021_r2025a"], "fields": {c: FIELDS[c] for c in hexcols}, "hexes": {}}
    for h, r in Hd[hexcols].iterrows():
        if not (r["pop"] > 0):
            lay["hexes"][h] = {"pop": 0, "pop_density": 0.0}
            continue
        rec = {}
        for c in hexcols:
            v = r[c]
            if v is None or (isinstance(v, float) and math.isnan(v)):
                continue
            if isinstance(v, (np.floating, float)):
                v = float(v)
                if c in ("pop", "households", "absentees_abroad", "workers"):
                    v = int(round(v))
            rec[c] = v
        lay["hexes"][h] = rec
    with open(os.path.join(ROOT, "data", "layers", "people.json"), "w", encoding="utf-8") as f:
        json.dump(lay, f, ensure_ascii=False, separators=(",", ":"))

    # points: urban local levels (metropolitan, sub-metropolitan, municipality)
    pts = []
    urban = Md[Md.index.str[6].isin(["1", "2", "3"])].sort_values("pop", ascending=False)
    for rank, (c, r) in enumerate(urban.iterrows(), 1):
        t = {"1": "metropolitan_city", "2": "sub_metropolitan_city", "3": "municipality"}[c[6]]
        pts.append({"id": c, "name": r["muni_name"], "type": t, "lon": r["pop_lon"], "lat": r["pop_lat"],
                    "hex": (L.point_to_hex(r["pop_lon"], r["pop_lat"]) or L.point_to_hex(minfo.loc[c, "lon"], minfo.loc[c, "lat"]) or Hd.index[W[midx[c] - 1].argmax()]), "district_code": c[:6],
                    "props": {"pop": int(r["pop"]), "households": int(r["households"]), "urban_rank": rank,
                              "pop_density": r["pop_density"], "literacy_rate": r["literacy_rate"],
                              "absentee_rate": r["absentee_rate"], "sex_ratio": r["sex_ratio"],
                              "main_language": r["main_language"], "largest_caste": r["largest_caste"],
                              "specialty_industry": r["specialty_industry"],
                              "urban_ward_pct": None if pd.isna(r["urban_ward_pct"]) else r["urban_ward_pct"]}})
    with open(os.path.join(ROOT, "data", "points", "people.json"), "w", encoding="utf-8") as f:
        json.dump(pts, f, ensure_ascii=False, separators=(",", ":"))

    with open(os.path.join(ROOT, "data", "sources", "people.json"), "w", encoding="utf-8") as f:
        json.dump(SOURCES, f, ensure_ascii=False, indent=1)

    # ---------------- report
    print("\nVALIDATION")
    print(f"  districts joined {Dd['pop'].notna().sum()}/77; munis with census {len(Md)}/753")
    print(f"  pop: districts {Dd['pop'].sum():,.0f}  munis(raw, excl. institutional) {M['pop'].sum():,.0f}  hexes {Hd['pop'].sum():,.0f}")
    print(f"  hexes with pop>0: {(Hd['pop']>0).sum()} / {len(Hd)}; max hex pop {Hd['pop'].max():,.0f} ({Hd['pop'].idxmax()}, {Hd.loc[Hd['pop'].idxmax(),'main_muni_name']})")
    print("  national: literacy", round(100 * nat['lit_rw'] / (nat['pop5'] - nat['lit_ns']), 2),
          " absentees", int(nat['abs_pop']), " Hindu %", round(100 * nat['rel_Hindu'] / nat['rel__total'], 2))
    print("  top cities:", [(p['name'], p['props']['pop']) for p in pts[:8]])
    print("  sizes:", {f: round(os.path.getsize(os.path.join(ROOT, 'data', *f.split('/'))) / 1e6, 2)
                       for f in ["layers/people.json", "tables/people_districts.csv", "tables/people_municipalities.csv", "points/people.json"]})
    print("  xlsx unmatched:", {k: v for k, v in unmatched_x.items() if v})


SOURCES = [
    {"id": "nso_nphc2021", "name": "National Population and Housing Census 2021 (NPHC 2021) - public tables",
     "publisher": "National Statistics Office (NSO, formerly CBS), Government of Nepal",
     "url": "https://censusnepal.cbs.gov.np/results/downloads (mirror used: https://github.com/manab-prakash/Nepal_census_2021_public_tables)",
     "license": "Government of Nepal public data (free use with attribution)", "year": 2021,
     "notes": "Local-level CSV tables Indv01, Indv04, Indv17, Indv55, Indv56, Hhld03, Hhld04, Hhld07, Hhld08, Hhld10, Hhld17, Hhld19 "
              "and caste/ethnicity-report xlsx (religion, caste/ethnicity, mother tongue). The official portal timed out, so files "
              "came from a verbatim scrape of its download pages; totals checked against the NSO national report."},
    {"id": "nso_nphc2021_degurba", "name": "NPHC 2021 Degree of Urbanisation (DEGURBA) by ward",
     "publisher": "National Statistics Office, Nepal", "url": "https://censusnepal.cbs.gov.np/results/downloads",
     "license": "Government of Nepal public data", "year": 2021,
     "notes": "Ward-level Urban / Peri-urban / Rural classes; summarised as share of wards per local level."},
    {"id": "worldpop_2021_r2025a", "name": "WorldPop Global2 population counts 2021, constrained, 100 m (R2025A v1), Nepal",
     "publisher": "WorldPop, University of Southampton", "url": WP_URL, "license": "CC BY 4.0", "year": 2021,
     "notes": "Used only as a within-municipality distribution weight (dasymetric); hex totals are census counts."},
]


def field_defs():
    C, W = "nso_nphc2021", "worldpop_2021_r2025a"
    hexnote = "derived: NPHC 2021 local-level counts spread to hexes by WorldPop 2021 population share; "
    F = {}

    def f(k, label, unit, desc, src=C):
        F[k] = {"label": label, "unit": unit, "description": desc, "source_id": src}

    f("pop", "Population", "people", hexnote + "usual residents incl. institutional population (district totals exact)")
    f("pop_density", "Population density", "people/km2", "derived: hex pop / hex area inside Nepal")
    f("households", "Households", "households", hexnote + "census households")
    f("sex_ratio", "Sex ratio", "males per 100 females", "NPHC 2021 (hex: population-weighted)")
    f("avg_hh_size", "Household size", "people", "pop / households")
    f("growth_rate_2011_21", "Population growth 2011-2021", "% per year",
      "derived: NSO district annual growth rate, area-weighted over the districts in the hex (district-level only)")
    f("pct_age_0_14", "Children 0-14", "%", "share of population aged 0-14")
    f("pct_age_65plus", "Elderly 65+", "%", "share of population aged 65+")
    f("dependency_ratio", "Dependency ratio", "per 100 aged 15-64", "(0-14 + 65+) / 15-64 x 100")
    f("median_age", "Median age", "years", "derived: interpolated from 5-year age groups")
    f("literacy_rate", "Literacy rate", "%", "population 5+ who can read and write (not-stated excluded)")
    f("absentees_abroad", "Absentees abroad", "people", hexnote + "household members living abroad (remittance migrants)")
    f("absentee_rate", "Absentees abroad per 100 residents", "per 100", "absentees abroad / resident population x 100")
    f("absentee_hh_share", "Households with someone abroad", "%", "households with an absentee abroad / households")
    f("absentee_female_share", "Women among absentees", "%", "female share of absentees abroad")
    for k, n in [("india", "India"), ("gulf", "Middle East (Gulf)"), ("asean", "ASEAN (mostly Malaysia)"),
                 ("oth_asia", "Other Asia (Japan, Korea, China...)"), ("europe", "Europe"),
                 ("n_america", "North America"), ("oceania", "Oceania (Australia, NZ)")]:
        f(f"abs_to_{k}_pct", f"Absentees in {n}", "%", f"share of absentees abroad living in {n}")
    f("abs_top_destination", "Top migrant destination", "category", "region holding the most absentees abroad")
    for nm, sl in RELIGIONS.items():
        f(f"rel_{sl}_pct", f"{sl.capitalize()} share", "%", f"share of population reporting religion {nm}")
    f("main_religion", "Main religion", "category", "largest religion (Hindu, Buddhist, Muslim, Kirat, Christian, Prakriti, Bon...)")
    f("largest_caste", "Largest caste/ethnic group", "category", "largest of ~140 NPHC 2021 caste/ethnic groups")
    f("largest_caste_pct", "Largest group share", "%", "share of the largest caste/ethnic group")
    f("second_caste", "Second caste/ethnic group", "category", "second largest caste/ethnic group")
    f("second_caste_pct", "Second group share", "%", "share of the second caste/ethnic group")
    f("ethnic_diversity", "Ethnic diversity", "index 0-1", "derived: 1 - sum of squared caste/ethnic shares (Gini-Simpson)")
    f("main_language", "Main mother tongue", "category", "largest mother tongue")
    f("main_language_pct", "Main mother tongue share", "%", "share speaking the main mother tongue")
    f("second_language", "Second mother tongue", "category", "second largest mother tongue")
    f("nepali_mother_tongue_pct", "Nepali mother tongue", "%", "share with Nepali as mother tongue")
    f("language_diversity", "Language diversity", "index 0-1", "derived: 1 - sum of squared mother-tongue shares")
    f("electricity_pct", "Electric lighting", "%", "households using electricity as main lighting source")
    f("solar_light_pct", "Solar lighting", "%", "households using solar as main lighting source")
    f("lpg_cooking_pct", "LPG cooking", "%", "households cooking mainly with LPG")
    f("firewood_cooking_pct", "Firewood cooking", "%", "households cooking mainly with firewood")
    f("rcc_roof_pct", "Concrete (RCC) roofs", "%", "households with reinforced-cement-concrete roof")
    f("tin_roof_pct", "Tin roofs", "%", "households with galvanised sheet roof")
    f("thatch_roof_pct", "Thatch roofs", "%", "households with thatch/straw roof")
    f("cement_wall_pct", "Cement-bonded walls", "%", "households with cement-bonded brick/stone outer walls")
    f("mud_wall_pct", "Mud-bonded walls", "%", "households with mud-bonded brick/stone outer walls")
    for k, l in [("internet", "Internet"), ("smartphone", "Smartphone"), ("mobile_basic", "Basic mobile phone"),
                 ("tv", "Television"), ("computer", "Computer/laptop"), ("motorcycle", "Motorcycle/scooter"),
                 ("car", "Car/jeep/van"), ("fridge", "Refrigerator"), ("no_amenities", "No listed amenity")]:
        f(f"{k}_pct", f"{l}", "% of households", f"households with {l.lower()}")
    f("workers", "Workers (10+)", "people", hexnote + "population 10+ who did any economic activity in the last 12 months")
    f("worker_pop_pct", "Workers per 100 residents", "%", "workers / population")
    for i in range(1, 22):
        if i in (5, 20, 21):
            continue
        f(f"ind_{slug(IND_SHORT[i])}_pct", f"Workers in {IND_SHORT[i]}", "% of workers",
          f"share of workers (industry stated) in ISIC section: {IND_SHORT[i]}")
    f("specialty_industry", "Specialty industry (district-like)", "category",
      "derived: non-agricultural industry with highest location quotient vs Nepal (section >= 2 % of workers)")
    f("specialty_lq", "Specialty location quotient", "ratio", "derived: local share / national share for specialty_industry")
    f("top_nonag_industry", "Largest non-farm industry", "category", "non-agricultural industry with most workers")
    for k, l in OCC_SHORT.items():
        f(k + "_pct", f"{l}", "% of workers", f"share of workers (occupation stated) in ISCO major group: {l}")
    f("top_occupation", "Top occupation", "category", "ISCO major group with most workers")
    f("main_muni", "Main local level", "muni_code", "derived: local level contributing most population to the hex", W)
    f("main_muni_name", "Main local level name", "name", "derived: name of main_muni", W)
    return F


if __name__ == "__main__":
    main()
