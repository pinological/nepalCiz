"""
economy.py -- Economy domain for Nepal Civ (run economy_download.py first).

Inputs (data/raw/economy/, see economy_download.py for provenance):
  nso_national_accounts_2025_26.pdf   Annex II Tables 1.1-1.7: provincial GVA by ISIC section, current prices
  census_api/economic_*.json          Census 2021: employed persons by industry / occupation / status (district + local level)
  census_api/map_*.json               Census 2021 district values (population, absentee-abroad households, internet ...)
  opn_pcgni_2014.csv, opn_hdi_2011.csv, opn_labprod_2014.csv   NHDR 2014 district tables (2011 data, 75 districts)
  nlss4_province_income.csv           NLSS-IV 2022/23 per-capita income by province
  subnational_mpi.xlsx                OPHI Global MPI 2025, Nepal provinces (MICS 2024-25)
  sina_2078_79.pdf                    MoALD Statistical Information on Nepalese Agriculture 2078/79 (2021/22)
  nts_2023.pdf                        MoCTCA Nepal Tourism Statistics 2023, Table 5.5 protected-area foreign visitors
  worldpop_npl_2021_1km.tif           WorldPop 2021 constrained population (hex weights only)
  osm/*.json                          OSM banks/ATMs/remittance, lodging, industrial land, markets, protected areas

Outputs:
  data/tables/economy_provinces.csv        province GDP 2024/25R by section, NLSS income, MPI
  data/tables/economy_districts.csv        77 districts: derived GDP, census employment by industry, LQs, Civ districts,
                                           occupations (citizens), agriculture, finance/tourism counts, HDI 2011 ...
  data/tables/economy_municipalities.csv   753 local levels: census employment by industry, LQs, Civ district
  data/layers/economy.json                 per-hex values (derived GDP, gold, agriculture, finance/lodging counts ...)
  data/points/economy.json                 banks, hotels, industrial areas, protected-area tourism (visitors)
  data/sources/economy.json

Method for derived GDP (documented in field descriptions):
  1. Province GVA by ISIC section s, 2024/25 (revised), NSO.
  2. District GVA_ds = ProvGVA_ps * Emp_ds / Emp_ps  (census 2021 employed persons by industry), except
     L real estate (mostly imputed owner-occupied rent) which is split by census population.
     Taxes less subsidies are split pro rata to GVA. Sum of districts == province GDP exactly.
  3. Hex value = district agriculture GVA split by cropland area (WorldCover crop fraction x area) and all other
     sectors split by WorldPop 2021 population, inside each district (hex/district overlap from hexes.json).

Usage: python pipeline/economy.py
"""
import os, re, sys, json, math
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import lookup as L  # noqa: E402

RAW = os.path.join(ROOT, "data", "raw", "economy")
OUT_T = os.path.join(ROOT, "data", "tables")
OUT_L = os.path.join(ROOT, "data", "layers")
OUT_P = os.path.join(ROOT, "data", "points")
OUT_S = os.path.join(ROOT, "data", "sources")
for d in (OUT_T, OUT_L, OUT_P, OUT_S):
    os.makedirs(d, exist_ok=True)

PROV_NAMES = {"NP01": "Koshi", "NP02": "Madhesh", "NP03": "Bagmati", "NP04": "Gandaki", "NP05": "Lumbini",
              "NP06": "Karnali", "NP07": "Sudurpashchim"}

# NSO ISIC sections <-> census 2021 industry categories
SECTIONS = [  # key, NSO label start, census categories, short label
    ("A", "Agriculture, forestry", ["agriculture"], "Agriculture, forestry & fishing"),
    ("B", "Mining and quarrying", ["mining"], "Mining & quarrying"),
    ("C", "Manufacturing", ["manufacture"], "Manufacturing"),
    ("D", "Electricity and gas", ["electricity"], "Electricity & gas"),
    ("E", "Water supply", ["water"], "Water supply & waste"),
    ("F", "Construction", ["construction"], "Construction"),
    ("G", "Wholesale & retail", ["wholesale"], "Wholesale & retail trade"),
    ("H", "Transportation and storage", ["transportation"], "Transport & storage"),
    ("I", "Accommodation and food", ["accommodation"], "Accommodation & food"),
    ("J", "Information and communication", ["information"], "Information & communication"),
    ("K", "Financial and insurance", ["finance"], "Finance & insurance"),
    ("L", "Real estate activities", ["real_estate"], "Real estate"),
    ("M", "Professional, scientific", ["professional"], "Professional & scientific"),
    ("N", "Administrative and support", ["admin"], "Administrative & support"),
    ("O", "Public administration", ["pub_admin"], "Public administration & defence"),
    ("P", "Education", ["education"], "Education"),
    ("Q", "Human health", ["human_health"], "Health & social work"),
    ("RT", "Other Services", ["arts", "other_service", "hhld_activity", "extra_terrestrial"], "Arts & other services"),
]
SEC_KEYS = [s[0] for s in SECTIONS]

# Civ district types from groups of sections (employment location quotients)
CIV_DISTRICTS = {
    "Farm": (["A"], "Agriculture: rice paddies, maize terraces, livestock"),
    "Industrial Zone": (["B", "C", "F"], "Mining, manufacturing and construction"),
    "Dam": (["D", "E"], "Electricity (hydropower) and utilities"),
    "Commercial Hub": (["G", "K", "L"], "Trade, finance and real estate"),
    "Aerodrome": (["H"], "Transport and storage"),
    "Campus": (["J", "M", "P"], "Education, ICT and professional services"),
    "Entertainment Complex": (["I", "RT"], "Hotels, restaurants, arts and personal services (tourism)"),
    "Government Plaza": (["O", "N"], "Public administration, defence and administrative services"),
    "Neighborhood": (["Q"], "Health and social work"),
}


def num(x):
    if x is None:
        return np.nan
    if isinstance(x, (int, float, np.integer, np.floating)):
        return float(x)
    s = str(x).strip().replace(",", "")
    if s in ("", "-", "NA", "n.a.", "..", "–"):
        return np.nan
    try:
        return float(s)
    except ValueError:
        return np.nan


def rnd(v, nd=2):
    if v is None:
        return None
    try:
        if isinstance(v, (float, np.floating)) and (math.isnan(v) or math.isinf(v)):
            return None
    except TypeError:
        return v
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        v = float(v)
        if nd == 0:
            return int(round(v))
        return round(v, nd)
    return v


DIST = L.districts()
DCODES = list(DIST.district_code)
AREA = dict(zip(DIST.district_code, DIST.area_km2))


def mdist(name):
    n = str(name).strip()
    n = re.sub(r"(?i)nawalparasi\s*\(?\s*bardaghat susta east\s*\)?", "Nawalparasi East", n)
    n = re.sub(r"(?i)nawalparasi\s*\(?\s*bardaghat susta west\s*\)?", "Nawalparasi West", n)
    return L.match_district(n)


# =================================================================== 1. provincial GDP (NSO)
def canon(s):
    return re.sub(r"\s+", " ", s.replace("&", "and")).strip().lower()


def provincial_gdp():
    import pymupdf
    doc = pymupdf.open(os.path.join(RAW, "nso_national_accounts_2025_26.pdf"))
    order = ["NP01", "NP02", "NP03", "NP04", "NP05", "NP06", "NP07"]
    rows = []
    found = {}
    for pno in range(len(doc)):
        txt = doc[pno].get_text()
        m = re.search(r"Table 1\.(\d) GVA by Industrial Classification and GDP, (\w+) Province \(at current prices", txt)
        if not m:
            continue
        k = int(m.group(1))
        pc = order[k - 1]
        lines = [l.strip() for l in txt.split("\n") if l.strip()]
        rec = {}
        labels = [(s[0], s[1]) for s in SECTIONS] + [("GDP_basic", "Gross Domestic Product  (GDP) at basic"),
                                                     ("taxes", "Taxes less subsidies"),
                                                     ("GDP", "Gross Domestic Product (GDP)")]
        for key, lab in labels:
            for i, l in enumerate(lines):
                if canon(l).startswith(canon(lab)):
                    if key == "GDP" and "basic" in l:
                        continue
                    vals = []
                    j = i + 1
                    while j < len(lines) and len(vals) < 8:
                        v = num(lines[j])
                        if not np.isnan(v):
                            vals.append(v)
                        elif vals:
                            break
                        j += 1
                    if len(vals) == 8:
                        rec[key] = vals
                    break
        found[pc] = pno + 1
        for key, vals in rec.items():
            rows.append(dict(province_code=pc, item=key, y2023_24=vals[5], y2024_25R=vals[6], y2025_26P=vals[7]))
    df = pd.DataFrame(rows)
    assert df.province_code.nunique() == 7, found
    # The published Madhesh table (Table 1.2) has its "Taxes less subsidies" and "GDP" rows shifted by one year
    # (duplicated first values), so GDP_basic + taxes != GDP. NSO allocates product taxes to provinces pro rata to
    # GVA (identical taxes/GVA ratio in every other province), so for an inconsistent province-year we set
    # taxes = GDP_basic * (ratio of the consistent provinces) and GDP = GDP_basic + taxes. For 2024/25R this
    # reproduces the national total of Table 8 (6,199,865 Rs m) to within 1 Rs m.
    for yc in ("y2023_24", "y2024_25R", "y2025_26P"):
        w = df.pivot(index="province_code", columns="item", values=yc)
        bad = (w["GDP_basic"] + w["taxes"] - w["GDP"]).abs() > 5
        if bad.any():
            ratio = (w.loc[~bad, "taxes"] / w.loc[~bad, "GDP_basic"]).median()
            for pc in w.index[bad]:
                t = round(w.loc[pc, "GDP_basic"] * ratio)
                df.loc[(df.province_code == pc) & (df.item == "taxes"), yc] = t
                df.loc[(df.province_code == pc) & (df.item == "GDP"), yc] = w.loc[pc, "GDP_basic"] + t
                print(f"  fixed inconsistent NSO row {pc} {yc}: taxes -> {t:,.0f} (ratio {ratio:.4f})")
    piv = df.pivot(index="province_code", columns="item", values="y2024_25R")
    missing = [k for k in SEC_KEYS + ["GDP", "taxes", "GDP_basic"] if k not in piv.columns or piv[k].isna().any()]
    assert not missing, missing
    chk = (piv[SEC_KEYS].sum(axis=1) - piv["GDP_basic"]).abs().max()
    print(f"  NSO provincial GVA parsed (pages {sorted(found.values())}); max |sum sections - GDP basic| = {chk:.0f} Rs m")
    gdp_p = df.pivot(index="province_code", columns="item", values="y2025_26P")["GDP"]
    gdp_prev = df.pivot(index="province_code", columns="item", values="y2023_24")["GDP"]
    return piv, gdp_p, gdp_prev


# =================================================================== 2. census 2021
def census():
    codes = json.load(open(os.path.join(RAW, "census2021_area_codes.json"), encoding="utf-8"))
    cdist = {x["id"]: mdist(x["name"]) for x in codes["districts"]}
    bad = [k for k, v in cdist.items() if v is None]
    assert not bad, bad
    assert len(set(cdist.values())) == 77
    api = os.path.join(RAW, "census_api")

    def econ_record(js):
        rec = {}
        ind = js["industry"]
        cs = [s for s in ind["countSeries"] if s["name"] == "Total"][0]
        for c, v in zip(ind["categories"], cs["data"]):
            rec["emp_" + c] = num(v)
        rec["employed_total"] = num(cs.get("total"))
        occ = js["majorOccupation"]
        cs = [s for s in occ["countSeries"] if s["name"] == "Total"][0]
        for c, v in zip(occ["categories"], cs["data"]):
            rec["occ_" + c] = num(v)
        es = js["employmentStats"]
        cs = [s for s in es["countSeries"] if s["name"] == "Total"][0]
        for c, v in zip(es["categories"], cs["data"]):
            rec["status_" + c] = num(v)
        sc = js["sector"]
        cs = [s for s in sc["countSeries"] if s["name"] == "Total"][0]
        for c, v in zip(sc["categories"], cs["data"]):
            rec["sector_" + c] = num(v)
        ea = js["economicActivity"]
        try:
            t = [s for s in ea["economicActiveType"]["countSeries"] if s["name"] == "total"][0]["data"]
            rec["usually_employed"], rec["unemployed"] = num(t[0]), num(t[1])
        except Exception:
            pass
        try:
            et = ea["economicType"]
            rec["econ_active"], rec["econ_inactive"] = num(et["series"][0]), num(et["series"][1])
        except Exception:
            pass
        return rec

    drows = []
    for x in codes["districts"]:
        js = json.load(open(os.path.join(api, f"economic_d{x['id']:02d}.json"), encoding="utf-8"))
        r = econ_record(js)
        r["district_code"] = cdist[x["id"]]
        r["census_district_no"] = x["id"]
        drows.append(r)
    dfc = pd.DataFrame(drows).set_index("district_code")
    nat = econ_record(json.load(open(os.path.join(api, "economic_nation.json"), encoding="utf-8")))

    # district map values
    for f in sorted(os.listdir(api)):
        if not f.startswith("map_"):
            continue
        typ = f[:-5].split("_", 2)[2]
        js = json.load(open(os.path.join(api, f), encoding="utf-8"))
        vals = {}
        for m in js["mapData"]:
            if m["district"] == 0:
                continue
            vals[cdist[m["district"]]] = num(m["total"])
        dfc["census_" + typ] = pd.Series(vals)

    # local levels
    dmuni = L.munis()
    dmuni = dmuni[dmuni.is_local_level]
    mrows, unmatched = [], []
    for m in codes["munis"]:
        p = os.path.join(api, "muni", f"economic_d{m['district']:02d}_m{m['id']:02d}.json")
        if not os.path.exists(p):
            unmatched.append((m["name"], "no file")); continue
        dc = cdist[m["district"]]
        nm = re.sub(r"(?i)metropolitian", "Metropolitan", m["name"])
        code = L.match_muni(nm, dc)
        if code is None:
            base = re.sub(r"(?i)\b(rural municipality|gaunpalika|sub-?metropolitan city|metropolitan city|municipality)\b", "", nm).strip()
            code = L.match_muni(base, dc, cutoff=0.7)
        if code is None:
            unmatched.append((m["name"], dc)); continue
        r = econ_record(json.load(open(p, encoding="utf-8")))
        r["muni_code"] = code
        r["census_name"] = m["name"]
        mrows.append(r)
    dfm = pd.DataFrame(mrows)
    dup = dfm.muni_code[dfm.muni_code.duplicated()].tolist()
    if dup:
        print("  ! duplicate muni matches", dup)
        dfm = dfm.drop_duplicates("muni_code")
    dfm = dfm.set_index("muni_code")
    print(f"  census: {len(dfc)} districts, {len(dfm)} local levels matched, {len(unmatched)} unmatched {unmatched[:8]}")
    return dfc, nat, dfm, unmatched


def section_emp(df):
    out = pd.DataFrame(index=df.index)
    for key, _, cats, _ in SECTIONS:
        out[key] = sum(df["emp_" + c].fillna(0) for c in cats)
    return out


# =================================================================== 3. NHDR 2014 (2011 data)
def nhdr():
    p = pd.read_csv(os.path.join(RAW, "opn_pcgni_2014.csv"))
    p["Category"] = p.Category.str.replace(r"\s+", " ", regex=True).str.strip()
    p["v"] = p.Value.map(num)
    w = p.pivot_table(index="Districts", columns="Category", values="v", aggfunc="first")
    out = pd.DataFrame(index=w.index)
    out["nhdr_gdp_2011_npr_m"] = w["GDP at market price"]
    out["nhdr_pcincome_2011_npr"] = w["Per capita income, Rs. at market price"]
    out["nhdr_pcincome_2011_ppp"] = w["Per capita income, PPP $"]
    h = pd.read_csv(os.path.join(RAW, "opn_hdi_2011.csv"))
    h.columns = [c.strip() for c in h.columns]
    hdi = {mdist_old(n): num(v) for n, v in zip(h.District, h.HDI)}
    lp = pd.read_csv(os.path.join(RAW, "opn_labprod_2014.csv"))
    lp.columns = ["d", "k", "v"]
    lpw = lp.pivot_table(index="d", columns="k", values="v", aggfunc="first")
    res = {}
    for name, r in out.iterrows():
        res[mdist_old(name)] = r.to_dict()
    for name, r in lpw.iterrows():
        res.setdefault(mdist_old(name), {})["nhdr_labour_productivity_2011_npr"] = num(r.get("Labour Productivity (in Rs.)"))
    for k, v in hdi.items():
        res.setdefault(k, {})["hdi_2011"] = v
    return res


OLD_SPLIT = {"Nawalparasi": ("NP0447", "NP0547"), "Rukum": ("NP0552", "NP0652")}


def mdist_old(name):
    n = str(name).strip()
    for k in OLD_SPLIT:
        if n.lower() == k.lower():
            return k
    n2 = {"Accham": "Achham", "Baanke": "Banke"}.get(n, n)
    c = mdist(n2)
    if c is None:
        print("  ! NHDR name unmatched", name)
    return c


def expand_old(res, pop):
    """Old 75-district values -> 77 codes. Ratios/indices copied to both halves; extensive values split by 2021 pop."""
    out = {}
    for k, v in res.items():
        if k is None:
            continue
        if k in OLD_SPLIT:
            a, b = OLD_SPLIT[k]
            sa = pop[a] / (pop[a] + pop[b])
            for code, s in ((a, sa), (b, 1 - sa)):
                out[code] = {f: (val * s if f == "nhdr_gdp_2011_npr_m" else val) for f, val in v.items()}
        else:
            out[k] = v
    return out


# =================================================================== 4. agriculture (MoALD PDF)
NUMTOK = re.compile(r"^-?[\d,]*\.?\d+$|^-$")
PROVINCE_WORDS = {"KOSHI", "MADHESH", "BAGMATI", "BAGAMATI", "GANDAKI", "LUMBINI", "KARNALI", "SUDURPASHCHIM",
                  "SUDURPASCHIM", "PROVINCE", "SUBTOTAL", "(KOSHI)",
                  # running page header of the yearbook, which merges into rows of rotated tables
                  "STATISTICAL", "INFORMATION", "ON", "NEPALESE", "AGRICULTURE", "2078/79", "(2021/22)"}


def _rows_from(ws, ytol):
    ws = sorted(ws, key=lambda t: t[1])
    rows, cur, y0 = [], [], None
    for w in ws:
        if y0 is None or abs(w[1] - y0) <= ytol:
            cur.append(w); y0 = w[1] if y0 is None else y0
        else:
            rows.append(cur); cur, y0 = [w], w[1]
    if cur:
        rows.append(cur)
    out = []
    carry = ""
    for r in rows:
        r.sort(key=lambda t: t[0])
        if carry:
            r[0] = (r[0][0], r[0][1], r[0][2], r[0][3], carry + r[0][4]) if not NUMTOK.match(r[0][4]) else r[0]
            carry = ""
        if len(r) and r[-1][4].endswith("-") and len(r[-1][4]) > 2 and not any(NUMTOK.match(w[4]) for w in r):
            carry = r[-1][4][:-1]
            continue
        words = [w for w in r if not NUMTOK.match(w[4])]
        lab_x = max((w[3] for w in words), default=-1e9)
        label = " ".join(w[4] for w in words)
        nums = [(w[0], 0.0 if w[4] == "-" else num(w[4])) for w in r if NUMTOK.match(w[4]) and w[0] > lab_x]
        out.append((label, nums, lab_x))
    return out


def page_rows(page, ytol=4.0):
    """Words grouped into table rows [(label, [(x, value)], label_x_max)]. Many pages draw the table rotated
    inside an unrotated page, so all three reading orientations are tried and the one giving most
    'label + several numbers' rows wins."""
    raw = page.get_text("words")
    best, bscore = None, -1
    for orient in (0, 1, 2):
        ws = []
        for x0, y0, x1, y1, t, *_ in raw:
            if orient == 0:
                X0, X1, Y = x0, x1, (y0 + y1) / 2
            elif orient == 1:   # text runs bottom-to-top: reading x = -y, row = x
                X0, X1, Y = -y1, -y0, (x0 + x1) / 2
            else:               # text runs top-to-bottom: reading x = y, row = -x
                X0, X1, Y = y0, y1, -(x0 + x1) / 2
            ws.append(((X0 + X1) / 2, Y, X0, X1, t))
        rows = _rows_from(ws, ytol)
        score = sum(1 for lab, n, _ in rows if re.search(r"[A-Za-z]{3}", lab) and len(n) >= 2)
        if score > bscore:
            best, bscore = rows, score
    return best


def assign_cols(rows_list, k):
    """Column centres from rows having exactly k numbers (median), then map every number to nearest centre."""
    full = [n for _, n, _ in rows_list if len(n) == k]
    if not full:
        return None
    cent = np.median(np.array([[x for x, _ in n] for n in full]), axis=0)
    gap = np.min(np.diff(cent)) if k > 1 else 50
    res = []
    for lab, n, _ in rows_list:
        vals = [np.nan] * k
        for x, v in n:
            j = int(np.argmin(np.abs(cent - x)))
            if abs(cent[j] - x) <= 0.6 * gap:
                vals[j] = v if np.isnan(vals[j]) else vals[j]
        res.append((lab, vals))
    return res


def agri_tables():
    import pymupdf
    doc = pymupdf.open(os.path.join(RAW, "sina_2078_79.pdf"))
    pages = {}
    for i in range(len(doc)):
        t = doc[i].get_text()
        m = re.search(r"Table\s+(\d+\.\d+)\s*:", t)
        if m:
            pages.setdefault(m.group(1), []).append(i)

    def label_code(lab):
        toks = [t for t in lab.split() if t.upper() not in PROVINCE_WORDS]
        nm = " ".join(toks)
        if not nm or "TOTAL" in lab.upper() or not re.search(r"[A-Za-z]{3}", nm) or len(nm) > 40:
            return None
        up = lab.upper()
        if nm.upper() == "NAWALPARASI":   # old name; the row's province tells which half
            return "NP0447" if "GANDAKI" in up else "NP0547" if "LUMBINI" in up else None
        if re.search(r"KA[BV]H?REPALAN", up):  # wrapped "KABHREPALAN-CHOK" cell
            return mdist("Kavrepalanchok")
        if nm.upper() == "RUKUM":
            return "NP0552" if "LUMBINI" in up else "NP0652" if "KARNALI" in up else None
        return mdist(nm)

    def rows(table, k):
        res = {}
        for i in pages.get(table, []):
            pr = page_rows(doc[i])
            ac = assign_cols(pr, k)
            if ac is None:
                print("  ! no full rows", table, "page", i + 1); continue
            for lab, vals in ac:
                code = label_code(lab)
                if code and code not in res and not all(np.isnan(v) for v in vals):
                    res[code] = vals
        return res

    out = {}
    spec = {  # table: (ncols, {field: col})
        "1.3": (3, {"cereal_area_ha": 0, "cereal_prod_t": 1}),
        "1.4": (9, {"paddy_area_ha": 6, "paddy_prod_t": 7}),
        "1.5": (6, {"maize_prod_t": 1, "wheat_prod_t": 4}),
        "1.6": (9, {"millet_prod_t": 1}),
        "2.3": (9, {"oilseed_prod_t": 1, "sugarcane_prod_t": 4, "potato_prod_t": 7}),
        "2.8": (4, {"coffee_prod_t": 2}),
        "2.9": (10, {"tea_prod_t": 9}),
        "2.13": (19, {"cardamom_prod_t": 2}),
        "4.3": (7, {"cattle": 0, "buffalo": 1, "sheep": 2, "goat": 3, "pig": 4, "fowl": 5, "duck": 6}),
        "4.4": (5, {"milk_prod_t": 4}),
    }
    n = {}
    for tab, (k, cols) in spec.items():
        r = rows(tab, k)
        n[tab] = len(r)
        for code, vals in r.items():
            for f, j in cols.items():
                v = vals[j]
                if tab == "2.9" and not np.isnan(v):
                    v = v / 1000.0  # kg -> t
                out.setdefault(code, {})[f] = 0.0 if np.isnan(v) else v
    n["veg"] = vegetables(doc, pages.get("7.3", []), out)
    print("  agriculture rows per table:", n)
    return out


def vegetables(doc, page_idx, out):
    """Table 7.3 is transposed: up to 4 districts per page as column groups (area, production, yield)."""
    got = 0
    for i in page_idx:
        lines = [l.strip() for l in doc[i].get_text().split("\n") if l.strip()]
        try:
            a = lines.index("Commodity/Districts")
        except ValueError:
            continue
        names = []
        j = a + 1
        while j < len(lines) and lines[j] != "Area":
            names.append(lines[j]); j += 1
        k = len(names)
        pr = page_rows(doc[i])
        ac = assign_cols(pr, 3 * k)
        if ac is None:
            print("  ! vegetable page without full rows", i + 1); continue
        tot = [0.0] * k
        nrow = 0
        for lab, vals in ac:
            if not re.search(r"[A-Za-z]", lab) or "Area" in lab or "Total" in lab or "Commodity" in lab:
                continue
            nrow += 1
            for c in range(k):
                v = vals[3 * c + 1]
                tot[c] += 0.0 if np.isnan(v) else v
        for c, nm in enumerate(names):
            if "total" in nm.lower():
                continue
            code = mdist(nm)
            if nm.strip().lower() == "rukum":   # appears on the Karnali page (Rukum West)
                others = [mdist(x) for x in names if x.strip().lower() != "rukum"]
                prov = {o[:4] for o in others if o}
                code = "NP0652" if prov == {"NP06"} else "NP0552" if prov == {"NP05"} else None
            if code and "veg_prod_t" not in out.get(code, {}):
                out.setdefault(code, {})["veg_prod_t"] = tot[c]
                got += 1
            elif code is None:
                print("  ! vegetable column not matched:", nm)
    return got


# =================================================================== 5. tourism: protected-area visitors
def pa_visitors():
    import pymupdf
    doc = pymupdf.open(os.path.join(RAW, "nts_2023.pdf"))
    i = next(k for k in range(len(doc)) if "TABLE 5.5" in doc[k].get_text().upper() and "Chitwan National Park" in doc[k].get_text())
    txt = doc[i].get_text() + "\n" + doc[i + 1].get_text()
    lines = [l.strip() for l in txt.split("\n") if l.strip()]
    yrs = [str(y) for y in range(2016, 2024)]
    k = 0
    while k < len(lines):  # drop repeated column-header runs "2016 ... 2023"
        if lines[k:k + 8] == yrs:
            del lines[k:k + 8]
        else:
            k += 1
    start = min(k for k, l in enumerate(lines) if l.startswith("Chitwan National Park"))
    recs, name, vals = [], [], []
    for l in lines[start:]:
        if l.startswith("Source"):
            break
        if l in ("Conservation  Area", "Conservation Area") or "NEPAL TOURISM" in l:
            continue
        if NUMTOK.match(l.replace(" ", "")) or l == "NA":
            vals.append(num(l))
            if len(vals) == 8:
                recs.append((" ".join(name), vals)); name, vals = [], []
        else:
            name.append(l)
    years = list(range(2016, 2024))
    df = pd.DataFrame([dict(name=re.sub(r"\s+", " ", n).strip(), **{f"v{y}": v for y, v in zip(years, vs)}) for n, vs in recs])
    print(f"  NTS 2023 Table 5.5: {len(df)} rows; total 2023 = {df[df.name == 'Total'].v2023.tolist()}")
    return df[df.name != "Total"].reset_index(drop=True)


# =================================================================== 6. OSM points
def osm_elements(fname):
    p = os.path.join(RAW, "osm", fname)
    if not os.path.exists(p):
        print("  ! missing", fname); return []
    js = json.load(open(p, encoding="utf-8"))
    out = []
    for e in js.get("elements", []):
        if "lat" in e:
            lon, lat = e["lon"], e["lat"]
        elif "center" in e:
            lon, lat = e["center"]["lon"], e["center"]["lat"]
        else:
            continue
        out.append(dict(osm=f"{e['type'][0]}{e['id']}", lon=lon, lat=lat, tags=e.get("tags", {}), bounds=e.get("bounds")))
    return out


def assign_admin(df):
    """Vectorised district / muni / hex for a DataFrame with lon, lat."""
    import geopandas as gpd
    if df.empty:
        df["district_code"] = []; df["muni_code"] = []; df["hex"] = []
        return df
    g = gpd.GeoDataFrame(df.copy(), geometry=gpd.points_from_xy(df.lon, df.lat), crs="EPSG:4326")
    for level, col in ((2, "district_code"), (3, "muni_code")):
        polys, _ = L._polys(level)
        polys = polys.set_crs("EPSG:4326", allow_override=True)
        j = gpd.sjoin(g[["geometry"]], polys, how="left", predicate="within")
        j = j[~j.index.duplicated()]
        df[col] = j["code"].reindex(df.index).values
    x, y = L.lonlat_to_xy(df.lon.values, df.lat.values)
    q, r = axial_np(np.asarray(x), np.asarray(y))
    hx = L.hex_index()
    df["hex"] = [f"{a}_{b}" if f"{a}_{b}" in hx else None for a, b in zip(q, r)]
    return df


def axial_np(x, y):
    R = L.HEX_R
    qf = (2.0 / 3.0 * x) / R
    rf = (-1.0 / 3.0 * x + math.sqrt(3) / 3.0 * y) / R
    sf = -qf - rf
    q, r, s = np.round(qf), np.round(rf), np.round(sf)
    dq, dr, ds = np.abs(q - qf), np.abs(r - rf), np.abs(s - sf)
    c1 = (dq > dr) & (dq > ds)
    c2 = ~c1 & (dr > ds)
    q = np.where(c1, -r - s, q)
    r = np.where(c2, -q - s, r)
    return q.astype(int), r.astype(int)


def osm_points():
    fin = osm_elements("finance.json")
    lod = osm_elements("lodging.json")
    ind = osm_elements("industrial.json")
    mkt = osm_elements("markets.json")
    recs = []
    for e in fin:
        t = e["tags"]
        a = t.get("amenity") or ("financial_office" if t.get("office") == "financial" else "other")
        typ = {"bank": "bank", "atm": "atm", "money_transfer": "money_transfer", "bureau_de_change": "money_exchange"}.get(a, "financial_office")
        recs.append(dict(osm=e["osm"], lon=e["lon"], lat=e["lat"], type=typ, name=t.get("name:en") or t.get("name") or "",
                         props={k: t[k] for k in ("operator", "brand") if k in t}))
    for e in lod:
        t = e["tags"]
        props = {k: t[k] for k in ("stars", "rooms", "beds") if k in t}
        recs.append(dict(osm=e["osm"], lon=e["lon"], lat=e["lat"], type="lodging_" + t.get("tourism", ""),
                         name=t.get("name:en") or t.get("name") or "", props=props))
    for e in ind:
        b = e.get("bounds")
        area = None
        if b:
            dy = (b["maxlat"] - b["minlat"]) * 111.0
            dx = (b["maxlon"] - b["minlon"]) * 111.0 * math.cos(math.radians(e["lat"]))
            area = round(dx * dy, 3)
        t = e["tags"]
        recs.append(dict(osm=e["osm"], lon=e["lon"], lat=e["lat"], type="industrial_area",
                         name=t.get("name:en") or t.get("name") or "", props={"bbox_km2": area} if area else {}))
    for e in mkt:
        t = e["tags"]
        typ = "marketplace" if t.get("amenity") == "marketplace" else "shop_" + t.get("shop", "")
        recs.append(dict(osm=e["osm"], lon=e["lon"], lat=e["lat"], type=typ, name=t.get("name:en") or t.get("name") or "", props={}))
    df = pd.DataFrame(recs)
    df = assign_admin(df)
    df = df[df.district_code.notna()].reset_index(drop=True)
    print("  OSM points in Nepal by type:", df.type.value_counts().to_dict())
    return df


PA_ALIASES = {
    "Chitwan National Park": ["Chitwan National Park", "Chitawan National Park"],
    "Sagarmatha National Park": ["Sagarmatha National Park"],
    "SheyPhoksundo National Park": ["Shey Phoksundo National Park"],
    "ShivapuriNagarjun National Park": ["Shivapuri Nagarjun National Park", "Shivapuri National Park"],
    "Shukla Phata Wildlife Reserve": ["Shuklaphanta National Park", "Shukla Phanta National Park", "Suklaphanta National Park"],
    "KoshiTappu Wildlife Reserve": ["Koshi Tappu Wildlife Reserve", "Koshi Tappu National Park"],
    "Parsa Wildlife Reserve": ["Parsa National Park", "Parsa Wildlife Reserve"],
    "Krishnasar Conservation ARea": ["Blackbuck Conservation Area", "Krishnasar Conservation Area"],
    "ApinappaConsersation Area": ["Api Nampa Conservation Area", "Apinampa Conservation Area"],
    "Kanchanjunga": ["Kanchenjunga Conservation Area", "Kangchenjunga Conservation Area"],
    "Gaurishanker Conservation Area": ["Gaurishankar Conservation Area"],
    "Makalu Barun National Park": ["Makalu Barun National Park", "Makalu-Barun National Park"],
}


def pa_points(vis):
    import difflib
    pa = osm_elements("protected_areas.json")
    cand = {}
    for e in pa:
        for k in ("name:en", "name", "official_name"):
            n = e["tags"].get(k)
            if n:
                cand.setdefault(L.norm(n), e)
    keys = list(cand)
    recs, missing = [], []
    for _, r in vis.iterrows():
        names = PA_ALIASES.get(r["name"], [r["name"]])
        hit = None
        for n in names:
            nn = L.norm(n)
            if nn in cand:
                hit = cand[nn]; break
            m = difflib.get_close_matches(nn, keys, n=1, cutoff=0.85)
            if m:
                hit = cand[m[0]]; break
        if hit is None:  # fallback: area-weighted centre of the HDX protected-area polygons (admin.json type 5)
            key = L.norm(names[0].split()[0])
            parts = [m for m in L.munis().to_dict("records")
                     if m.get("type_code") == 5 and L.norm(m["name"]).startswith(key)]
            if parts:
                A = sum(m["area_km2"] for m in parts)
                hit = dict(osm="hdx_cod_ab", tags={"name": names[0]},
                           lon=round(sum(m["lon"] * m["area_km2"] for m in parts) / A, 4),
                           lat=round(sum(m["lat"] * m["area_km2"] for m in parts) / A, 4))
        if hit is None:
            missing.append(r["name"]); continue
        nm = names[0]
        props = {f"foreign_visitors_{y}": rnd(r[f"v{y}"], 0) for y in range(2016, 2024)}
        props["osm_name"] = hit["tags"].get("name:en") or hit["tags"].get("name")
        props["designation"] = ("conservation_area" if "Conservation" in nm else "wildlife_reserve" if "Reserve" in nm
                                else "hunting_reserve" if "Hunting" in nm else "national_park")
        recs.append(dict(osm=hit["osm"], lon=hit["lon"], lat=hit["lat"], type="protected_area_tourism", name=nm, props=props))
    if missing:
        print("  ! protected areas without OSM location:", missing)
    df = pd.DataFrame(recs)
    return assign_admin(df) if len(df) else df


# =================================================================== 7. hex weights
def hex_population():
    """WorldPop 2021 (1 km) summed per hex, split to districts by hex district_shares."""
    import rasterio
    with rasterio.open(os.path.join(RAW, "worldpop_npl_2021_1km.tif")) as src:
        a = src.read(1).astype("float64")
        nod = src.nodata
        tr = src.transform
    if nod is not None:
        a[a == nod] = 0
    a[~np.isfinite(a)] = 0
    a[a < 0] = 0
    rr, cc = np.nonzero(a > 0)
    lon = tr.c + (cc + 0.5) * tr.a
    lat = tr.f + (rr + 0.5) * tr.e
    x, y = L.lonlat_to_xy(lon, lat)
    q, r = axial_np(np.asarray(x), np.asarray(y))
    s = pd.Series(a[rr, cc]).groupby([q, r]).sum()
    hx = L.hex_index()
    pop = {}
    for (qq, rr_), v in s.items():
        h = f"{qq}_{rr_}"
        if h in hx:
            pop[h] = pop.get(h, 0) + v
    print(f"  WorldPop 2021 summed on hexes: {sum(pop.values())/1e6:.2f} M (raw raster total {a.sum()/1e6:.2f} M)")
    return pop


# =================================================================== main
def main():
    print("economy: provincial GDP")
    pg, gdp_2526p, gdp_2324 = provincial_gdp()
    print("economy: census 2021")
    dfc, nat, dfm, unmatched_munis = census()
    pop = dfc["census_pop_size"]
    print(f"  census 2021 population total = {pop.sum():,.0f} (expected 29,164,578)")

    # ---------------- district GVA allocation
    E = section_emp(dfc)
    E["prov"] = [c[:4] for c in E.index]
    gva = pd.DataFrame(index=E.index, columns=SEC_KEYS, dtype=float)
    for pc in PROV_NAMES:
        idx = E.index[E.prov == pc]
        for s in SEC_KEYS:
            if s == "L":
                w = pop[idx] / pop[idx].sum()
            else:
                tot = E.loc[idx, s].sum()
                w = E.loc[idx, s] / tot if tot > 0 else pop[idx] / pop[idx].sum()
            gva.loc[idx, s] = pg.loc[pc, s] * w
    gva_tot = gva.sum(axis=1)
    taxes = pd.Series({d: pg.loc[d[:4], "taxes"] * gva_tot[d] / gva_tot[[x for x in gva.index if x[:4] == d[:4]]].sum()
                       for d in gva.index})
    gdp_d = gva_tot + taxes
    assert abs(gdp_d.sum() - pg["GDP"].sum()) < 10, (gdp_d.sum(), pg["GDP"].sum())

    # ---------------- LQs
    Es = E[SEC_KEYS]
    nat_sec = Es.sum()
    lq = Es.div(Es.sum(axis=1), axis=0) / (nat_sec / nat_sec.sum())

    def civ_scores(Edf, natv):
        sc = pd.DataFrame(index=Edf.index)
        share = Edf.div(Edf.sum(axis=1), axis=0)
        nshare = natv / natv.sum()
        for name, (secs, _) in CIV_DISTRICTS.items():
            sc[name] = share[secs].sum(axis=1) / nshare[secs].sum()
        return sc

    civ = civ_scores(Es, nat_sec)

    def top_civ(row, k=3, thr=1.25):
        r = row.sort_values(ascending=False)
        picks = [n for n, v in r.items() if v >= thr][:k]
        return picks

    # ---------------- NHDR, NLSS, MPI
    nh = expand_old(nhdr(), pop)
    nl = pd.read_csv(os.path.join(RAW, "nlss4_province_income.csv"), skiprows=1)
    nl["province_code"] = nl.Province.map(L.match_province)
    mpi = pd.read_excel(os.path.join(RAW, "subnational_mpi.xlsx"), sheet_name="5.1 MPI Results", header=None)
    mpi = mpi[(mpi[2] == "Nepal")]
    mpi_p = {L.match_province(r[6]): dict(mpi_2025=r[8], mpi_headcount_pct=r[9], mpi_intensity_pct=r[10],
                                          mpi_vulnerable_pct=r[11], mpi_severe_pct=r[12], mpi_survey=f"{r[4]} {r[5]}")
             for _, r in mpi.iterrows()}

    # ---------------- agriculture
    print("economy: agriculture")
    ag = agri_tables()
    agdf = pd.DataFrame.from_dict(ag, orient="index")
    miss_ag = [d for d in DCODES if d not in agdf.index]
    if miss_ag:
        print("  ! districts without agriculture rows:", miss_ag)

    # ---------------- points
    print("economy: OSM + tourism points")
    pts = osm_points()
    vis = pa_visitors()
    pap = pa_points(vis)

    cnt = lambda types: pts[pts.type.isin(types)].groupby("district_code").size()
    fin_types = ["bank", "atm", "money_transfer", "money_exchange", "financial_office"]
    lodge_types = [t for t in pts.type.unique() if t.startswith("lodging_")]

    # ---------------- province table
    prov = pd.DataFrame(index=list(PROV_NAMES))
    prov.index.name = "province_code"
    prov["province_name"] = [PROV_NAMES[p] for p in prov.index]
    prov["gdp_2024_25_npr_m"] = pg["GDP"]
    prov["gdp_2025_26p_npr_m"] = gdp_2526p
    prov["gdp_2023_24_npr_m"] = gdp_2324
    prov["gdp_share_pct"] = 100 * pg["GDP"] / pg["GDP"].sum()
    prov["gdp_growth_nominal_pct"] = 100 * (pg["GDP"] / gdp_2324 - 1)
    ppop = pop.groupby(lambda d: d[:4]).sum()
    prov["population_2021"] = ppop
    prov["gdp_per_capita_npr"] = 1e6 * pg["GDP"] / ppop
    for s, _, _, lab in SECTIONS:
        prov[f"gva_{s}_npr_m"] = pg[s]
        prov[f"gva_{s}_share_pct"] = 100 * pg[s] / pg["GDP_basic"]
    prov["taxes_less_subsidies_npr_m"] = pg["taxes"]
    nli = nl.set_index("province_code")
    prov["nlss_hh_income_mean_npr"] = nli["Household Income Mean"]
    prov["nlss_pc_income_mean_npr"] = nli["Per capita income Mean"]
    prov["nlss_pc_income_median_npr"] = nli["Per capita income Median"]
    for k in ["mpi_2025", "mpi_headcount_pct", "mpi_intensity_pct", "mpi_vulnerable_pct", "mpi_severe_pct"]:
        prov[k] = pd.Series({p: v[k] for p, v in mpi_p.items()})
    prov.round(4).to_csv(os.path.join(OUT_T, "economy_provinces.csv"), encoding="utf-8")

    # ---------------- district table
    dt = DIST[["district_code", "name", "province_code"]].rename(columns={"name": "district_name"}).set_index("district_code")
    dt["population_2021"] = pop
    dt["gdp_est_npr_m"] = gdp_d
    dt["gdp_est_per_capita_npr"] = 1e6 * gdp_d / pop
    dt["gdp_est_per_capita_usd"] = dt.gdp_est_per_capita_npr / 133.0
    dt["gdp_est_share_of_nepal_pct"] = 100 * gdp_d / gdp_d.sum()
    dt["gdp_est_per_km2_npr_m"] = gdp_d / pd.Series(AREA)
    dt["gva_agri_npr_m"] = gva["A"]
    dt["gva_industry_npr_m"] = gva[["B", "C", "D", "E", "F"]].sum(axis=1)
    dt["gva_services_npr_m"] = gva[["G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "RT"]].sum(axis=1)
    for s in SEC_KEYS:
        dt[f"gva_{s}_npr_m"] = gva[s]
    dt["employed_2021"] = Es.sum(axis=1)
    for s in SEC_KEYS:
        dt[f"emp_{s}"] = Es[s]
    for s in SEC_KEYS:
        dt[f"lq_{s}"] = lq[s]
    top = lq.idxmax(axis=1)
    dt["top_sector_lq"] = top
    dt["top_sector_lq_label"] = top.map({s[0]: s[3] for s in SECTIONS})
    dt["top_sector_lq_value"] = lq.max(axis=1)
    nonag = lq.drop(columns="A")
    dt["top_nonag_sector_lq"] = nonag.idxmax(axis=1)
    dt["top_nonag_sector_lq_value"] = nonag.max(axis=1)
    for n in CIV_DISTRICTS:
        dt["civ_" + n.lower().replace(" ", "_")] = civ[n]
    picks = civ.apply(top_civ, axis=1)
    dt["civ_districts"] = picks.map(lambda p: "|".join(p))
    dt["civ_district_primary"] = civ.idxmax(axis=1)
    occ_cols = [c for c in dfc.columns if c.startswith("occ_")]
    for c in occ_cols:
        dt[c] = dfc[c]
    dt["occ_total"] = dfc[occ_cols].sum(axis=1)
    for c in [c for c in dfc.columns if c.startswith("status_") or c.startswith("sector_")]:
        dt[c] = dfc[c]
    dt["unemployed"] = dfc.get("unemployed")
    dt["unemployment_rate_pct"] = 100 * dfc["unemployed"] / (dfc["unemployed"] + dfc["usually_employed"])
    dt["econ_active"] = dfc.get("econ_active")
    dt["employee_share_pct"] = 100 * dfc["status_employee"] / dfc[[c for c in dfc.columns if c.startswith("status_")]].sum(axis=1)
    dt["agri_employment_share_pct"] = 100 * Es["A"] / Es.sum(axis=1)
    for c, nm in [("census_absent_abroad_household", "hh_with_member_abroad_pct"),
                  ("census_absent_abroad_male", "absentees_abroad_male_share_pct"),
                  ("census_absent_abroad_female", "absentees_abroad_female_share_pct"),
                  ("census_absent_country_household", "hh_with_member_elsewhere_in_nepal_pct"),
                  ("census_internet", "hh_internet_pct"), ("census_mobile_phone2", "hh_smartphone_pct"),
                  ("census_owned", "hh_house_owned_pct"), ("census_rented", "hh_house_rented_pct"),
                  ("census_average_household", "avg_household_size"), ("census_pop_literacy_rate", "literacy_rate_pct")]:
        if c in dfc:
            dt[nm] = dfc[c]
    # NHDR 2011
    for f in ["nhdr_gdp_2011_npr_m", "nhdr_pcincome_2011_npr", "nhdr_pcincome_2011_ppp", "nhdr_labour_productivity_2011_npr", "hdi_2011"]:
        dt[f] = pd.Series({d: v.get(f) for d, v in nh.items()})
    # province-level context
    dt["province_gdp_per_capita_npr"] = dt.province_code.map(prov.gdp_per_capita_npr)
    dt["province_nlss_pc_income_npr"] = dt.province_code.map(prov.nlss_pc_income_mean_npr)
    dt["province_mpi_headcount_pct"] = dt.province_code.map(prov.mpi_headcount_pct)
    # agriculture
    agcols = ["cereal_prod_t", "cereal_area_ha", "paddy_prod_t", "maize_prod_t", "wheat_prod_t", "millet_prod_t",
              "potato_prod_t", "sugarcane_prod_t", "oilseed_prod_t", "veg_prod_t", "tea_prod_t", "coffee_prod_t",
              "cardamom_prod_t", "milk_prod_t", "cattle", "buffalo", "goat", "sheep", "pig", "fowl"]
    for c in agcols:
        if c in agdf:
            v = agdf[c].reindex(dt.index)
            # tea/coffee tables list only producing districts
            if c in ("tea_prod_t", "coffee_prod_t"):
                v = v.fillna(0)
            dt[c] = v
    dt["cereal_kg_per_capita"] = 1000 * dt.cereal_prod_t / dt.population_2021
    dt["livestock_units"] = (dt.cattle + dt.buffalo) * 1.0 + (dt.goat + dt.sheep) * 0.1 + dt.pig * 0.3 + dt.fowl * 0.01
    # finance / tourism counts (OSM)
    for nm, types in [("osm_banks", ["bank"]), ("osm_atms", ["atm"]), ("osm_money_transfer", ["money_transfer", "money_exchange"]),
                      ("osm_finance_all", fin_types), ("osm_lodging", lodge_types),
                      ("osm_hotels", ["lodging_hotel", "lodging_resort", "lodging_motel"]),
                      ("osm_guest_houses", ["lodging_guest_house", "lodging_hostel", "lodging_alpine_hut"]),
                      ("osm_industrial_areas", ["industrial_area"]), ("osm_markets", [t for t in pts.type.unique() if t == "marketplace" or t.startswith("shop_")])]:
        dt[nm] = cnt(types).reindex(dt.index).fillna(0).astype(int)
    dt["osm_banks_per_100k"] = 1e5 * dt.osm_banks / dt.population_2021
    if len(pap):
        pv = pap.assign(v=[p.get("foreign_visitors_2023") or 0 for p in pap.props],
                        v19=[p.get("foreign_visitors_2019") or 0 for p in pap.props])
        dt["pa_foreign_visitors_2023"] = pv.groupby("district_code").v.sum().reindex(dt.index).fillna(0)
        dt["pa_foreign_visitors_2019"] = pv.groupby("district_code").v19.sum().reindex(dt.index).fillna(0)

    assert len(dt) == 77 and dt.population_2021.notna().all() and dt.gdp_est_npr_m.notna().all()
    out = dt.reset_index()
    rcols = {c: 4 if (c.startswith("lq_") or c.startswith("civ_") and out[c].dtype != object or c in ("hdi_2011",)) else 1
             for c in out.columns}
    for c in out.columns:
        if out[c].dtype.kind == "f":
            out[c] = out[c].round(rcols[c] if rcols[c] == 4 else 2 if c.endswith("_pct") or c.endswith("_m") else 1)
    out.to_csv(os.path.join(OUT_T, "economy_districts.csv"), index=False, encoding="utf-8")

    # ---------------- municipality table
    Em = section_emp(dfm)
    mm = L.munis().set_index("muni_code")
    mt = pd.DataFrame(index=Em.index)
    mt.index.name = "muni_code"
    mt["muni_name"] = mm.name.reindex(mt.index)
    mt["district_code"] = mm.district_code.reindex(mt.index)
    mt["census_name"] = dfm.census_name
    mt["employed_2021"] = Em.sum(axis=1)
    lqm = Em.div(Em.sum(axis=1), axis=0) / (nat_sec / nat_sec.sum())
    for s in SEC_KEYS:
        mt[f"emp_{s}"] = Em[s]
    for s in SEC_KEYS:
        mt[f"lq_{s}"] = lqm[s].round(3)
    civm = civ_scores(Em, nat_sec)
    mt["civ_district_primary"] = civm.idxmax(axis=1)
    mt["civ_districts"] = civm.apply(top_civ, axis=1).map(lambda p: "|".join(p))
    for n in CIV_DISTRICTS:
        mt["civ_" + n.lower().replace(" ", "_")] = civm[n].round(3)
    mt["agri_employment_share_pct"] = (100 * Em["A"] / Em.sum(axis=1)).round(1)
    occm = [c for c in dfm.columns if c.startswith("occ_")]
    for c in occm:
        mt[c] = dfm[c]
    mt["employee_share_pct"] = (100 * dfm["status_employee"] / dfm[[c for c in dfm.columns if c.startswith("status_")]].sum(axis=1)).round(1)
    mt["unemployment_rate_pct"] = (100 * dfm["unemployed"] / (dfm["unemployed"] + dfm["usually_employed"])).round(1)
    # derived muni GDP: district non-real-estate GVA split by muni employment per section
    gm = pd.Series(0.0, index=mt.index)
    for s in SEC_KEYS:
        if s == "L":
            continue
        dsum = Em[s].groupby(mt.district_code).transform("sum")
        share = (Em[s] / dsum).fillna(0)
        gm += share * mt.district_code.map(gva[s])
    mt["gva_est_excl_real_estate_npr_m"] = gm.round(1)
    for c, mpts in [("osm_banks", ["bank"]), ("osm_atms", ["atm"]), ("osm_lodging", lodge_types)]:
        mt[c] = pts[pts.type.isin(mpts)].groupby("muni_code").size().reindex(mt.index).fillna(0).astype(int)
    mt.reset_index().to_csv(os.path.join(OUT_T, "economy_municipalities.csv"), index=False, encoding="utf-8")

    # ---------------- hex layer
    print("economy: hex layer")
    hexes = L.load_hexes()
    terr = json.load(open(os.path.join(ROOT, "data", "layers", "terrain.json"), encoding="utf-8"))["hexes"]
    hpop = hex_population()
    # weights per (hex, district)
    wpop, wcrop = {}, {}
    for h in hexes:
        sh = h.get("district_shares") or {h["district_code"]: 1.0}
        ssum = sum(sh.values())
        crop = (terr.get(h["id"], {}).get("lc_crop") or 0) * h["area_km2"]
        for d, s in sh.items():
            wpop[(h["id"], d)] = hpop.get(h["id"], 0) * s / ssum
            wcrop[(h["id"], d)] = crop * s / ssum + 1e-6 * h["area_km2"] * s / ssum
    wp = pd.Series(wpop); wc = pd.Series(wcrop)
    wp_d = wp.groupby(level=1).transform("sum"); wc_d = wc.groupby(level=1).transform("sum")
    sp = (wp / wp_d).fillna(0); sc = (wc / wc_d).fillna(0)
    dist_idx = wp.index.get_level_values(1)
    nonag = (gdp_d - gva["A"] - taxes * gva["A"] / gva_tot)
    ag_full = gva["A"] + taxes * gva["A"] / gva_tot
    hex_ag = (sc * ag_full.reindex(dist_idx).values).groupby(level=0).sum()
    hex_non = (sp * nonag.reindex(dist_idx).values).groupby(level=0).sum()
    hex_gdp = hex_ag + hex_non
    print(f"  hex GDP sum = {hex_gdp.sum():,.0f} vs districts {gdp_d.sum():,.0f} Rs m")
    # agriculture per hex: cereals / milk by crop weight, livestock by crop weight too
    def spread(series, w):
        return (w * series.reindex(dist_idx).fillna(0).values).groupby(level=0).sum()
    hex_cereal = spread(dt.cereal_prod_t, sc)
    hex_paddy = spread(dt.paddy_prod_t, sc)
    hex_milk = spread(dt.milk_prod_t, sc)
    hex_veg = spread(dt.veg_prod_t, sc)
    hex_pop = pd.Series(hpop)
    # remittance proxy: district share of households with someone abroad x hex households (pop / hh size)
    hh_abroad = (dt.hh_with_member_abroad_pct / 100.0) * dt.population_2021 / dt.avg_household_size
    hex_hh_abroad = spread(hh_abroad, sp)

    pc = pts.groupby(["hex", "type"]).size().unstack(fill_value=0)
    def pcount(types):
        cols = [t for t in types if t in pc.columns]
        return pc[cols].sum(axis=1) if cols else pd.Series(dtype=float)
    h_bank = pcount(["bank"]); h_atm = pcount(["atm"]); h_fin = pcount(fin_types)
    h_lodge = pcount(lodge_types); h_ind = pcount(["industrial_area"])
    pa_by_hex = {}
    if len(pap):
        for _, r in pap.iterrows():
            if r.hex:
                pa_by_hex[r.hex] = pa_by_hex.get(r.hex, 0) + (r.props.get("foreign_visitors_2023") or 0)

    gpk = hex_gdp / pd.Series({h["id"]: h["area_km2"] for h in hexes})
    # Civ gold: log-scaled GDP per hex, 0..8
    lg = np.log10(hex_gdp.clip(lower=1))
    lo, hi = np.percentile(lg, 5), np.percentile(lg, 99.5)
    gold = ((lg - lo) / (hi - lo) * 6).clip(0, 6).round() + (h_bank.reindex(hex_gdp.index).fillna(0) >= 5).astype(int) \
        + (h_lodge.reindex(hex_gdp.index).fillna(0) >= 20).astype(int)

    dmeta = dt
    layer_hex = {}
    for h in hexes:
        hid = h["id"]; d = h["district_code"]
        v = {
            "gdp_npr_m": rnd(hex_gdp.get(hid, 0), 1),
            "gdp_agri_npr_m": rnd(hex_ag.get(hid, 0), 1),
            "gdp_per_km2_npr_m": rnd(gpk.get(hid, 0), 2),
            "civ_gold": int(gold.get(hid, 0)),
            "pop_worldpop_2021": rnd(hex_pop.get(hid, 0), 0),
            "gdp_per_capita_npr": rnd(dmeta.gdp_est_per_capita_npr[d], 0),
            "cereal_prod_t": rnd(hex_cereal.get(hid, 0), 0),
            "paddy_prod_t": rnd(hex_paddy.get(hid, 0), 0),
            "veg_prod_t": rnd(hex_veg.get(hid, 0), 0),
            "milk_prod_t": rnd(hex_milk.get(hid, 0), 0),
            "hh_abroad_est": rnd(hex_hh_abroad.get(hid, 0), 0),
            "hh_with_member_abroad_pct": rnd(dmeta.hh_with_member_abroad_pct[d], 1),
            "banks": int(h_bank.get(hid, 0)), "atms": int(h_atm.get(hid, 0)), "finance_points": int(h_fin.get(hid, 0)),
            "lodging": int(h_lodge.get(hid, 0)), "industrial_areas": int(h_ind.get(hid, 0)),
            "pa_foreign_visitors_2023": int(pa_by_hex.get(hid, 0)),
            "civ_district": dmeta.civ_district_primary[d],
            "top_sector_lq": dmeta.top_nonag_sector_lq[d],
            "agri_employment_share_pct": rnd(dmeta.agri_employment_share_pct[d], 1),
            "hdi_2011": rnd(dmeta.hdi_2011[d], 3),
        }
        layer_hex[hid] = {k: x for k, x in v.items() if x is not None}

    D = "derived: "
    fields = {
        "gdp_npr_m": dict(label="GDP (est.)", unit="NPR million (2024/25, current prices)", source_id="nso_national_accounts_2025_26",
                          description=D + "NSO provincial GDP 2024/25R by 18 ISIC sections -> districts by census-2021 employment per section "
                                          "(real estate by population; taxes pro rata) -> hexes: agriculture by WorldCover cropland area, other sectors by WorldPop 2021 population."),
        "gdp_agri_npr_m": dict(label="Agriculture GDP (est.)", unit="NPR million", source_id="nso_national_accounts_2025_26",
                               description=D + "agriculture, forestry & fishing share of gdp_npr_m (district value split by cropland area)."),
        "gdp_per_km2_npr_m": dict(label="GDP density", unit="NPR million / km2", source_id="nso_national_accounts_2025_26",
                                  description=D + "gdp_npr_m / hex area in Nepal."),
        "civ_gold": dict(label="Gold yield", unit="yield 0-8", source_id="nso_national_accounts_2025_26",
                         description=D + "0-6 from log10(gdp_npr_m) scaled between 5th and 99.5th percentile, +1 if >=5 OSM banks, +1 if >=20 OSM lodgings."),
        "pop_worldpop_2021": dict(label="Population (WorldPop)", unit="people", source_id="worldpop_2021_constrained",
                                  description="WorldPop 2021 constrained 1 km population summed by pixel centre (used as GDP weight; not census)."),
        "gdp_per_capita_npr": dict(label="GDP per capita (district est.)", unit="NPR", source_id="nso_national_accounts_2025_26",
                                   description=D + "district gdp_est / census 2021 population, for the hex's main district."),
        "cereal_prod_t": dict(label="Cereal production", unit="t", source_id="moald_sina_2078_79",
                              description=D + "MoALD 2021/22 district cereal production (paddy, maize, wheat, millet, barley, buckwheat) split by cropland area."),
        "paddy_prod_t": dict(label="Paddy (rice) production", unit="t", source_id="moald_sina_2078_79", description=D + "district paddy split by cropland area."),
        "veg_prod_t": dict(label="Vegetable production", unit="t", source_id="moald_sina_2078_79", description=D + "district fresh vegetables (sum of Table 7.3 rows) split by cropland area."),
        "milk_prod_t": dict(label="Milk production", unit="t", source_id="moald_sina_2078_79", description=D + "district cow + buffalo milk split by cropland area."),
        "hh_abroad_est": dict(label="Households with a member abroad (est.)", unit="households", source_id="census2021_nso",
                              description=D + "census 2021 district % of households with an absentee abroad x population/household size, split by WorldPop (remittance proxy)."),
        "hh_with_member_abroad_pct": dict(label="Households with member abroad", unit="%", source_id="census2021_nso",
                                          description="Census 2021, district of the hex: % of households with at least one member absent abroad."),
        "banks": dict(label="Bank branches (OSM)", unit="count", source_id="osm_overpass_economy", description="OSM amenity=bank points/areas in the hex (OSM completeness varies)."),
        "atms": dict(label="ATMs (OSM)", unit="count", source_id="osm_overpass_economy", description="OSM amenity=atm in the hex."),
        "finance_points": dict(label="Financial points (OSM)", unit="count", source_id="osm_overpass_economy",
                               description="OSM banks, ATMs, money transfer / exchange, financial offices in the hex."),
        "lodging": dict(label="Hotels & lodges (OSM)", unit="count", source_id="osm_overpass_economy",
                        description="OSM tourism=hotel/guest_house/hostel/resort/motel/alpine_hut/apartment in the hex."),
        "industrial_areas": dict(label="Industrial areas (OSM)", unit="count", source_id="osm_overpass_economy", description="OSM landuse=industrial polygons centred in the hex."),
        "pa_foreign_visitors_2023": dict(label="Protected-area foreign visitors 2023", unit="visitors", source_id="moctca_nts_2023",
                                         description="Foreign visitors to the national park/conservation area whose OSM centre lies in this hex (NTS 2023 Table 5.5)."),
        "civ_district": dict(label="Civ district (district)", unit="", source_id="census2021_nso",
                             description=D + "district type with the highest employment location quotient group in the hex's district (census 2021 industry)."),
        "top_sector_lq": dict(label="Top non-farm sector (LQ)", unit="ISIC section", source_id="census2021_nso",
                              description=D + "non-agricultural ISIC section with the highest employment location quotient in the hex's district."),
        "agri_employment_share_pct": dict(label="Farm employment share", unit="%", source_id="census2021_nso",
                                          description="Census 2021: share of employed persons in agriculture, forestry & fishing (hex's district)."),
        "hdi_2011": dict(label="HDI 2011", unit="index 0-1", source_id="nhdr_2014",
                         description="Nepal Human Development Report 2014 district HDI (2011); old Nawalparasi/Rukum value copied to both halves."),
    }
    sids = ["nso_national_accounts_2025_26", "census2021_nso", "moald_sina_2078_79", "worldpop_2021_constrained",
            "osm_overpass_economy", "moctca_nts_2023", "nhdr_2014", "esa_worldcover_2021"]
    json.dump({"source_ids": sids, "fields": fields, "hexes": layer_hex},
              open(os.path.join(OUT_L, "economy.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    # ---------------- points
    allp = []
    keep = pts[pts.type.isin(["bank", "money_transfer", "industrial_area", "marketplace", "shop_mall"] + lodge_types)
               | ((pts.type == "atm") & False)]
    for _, r in keep.iterrows():
        if not r.hex:
            continue
        if r.type.startswith("lodging_") and not r["name"]:
            continue
        allp.append(dict(id="osm_" + r.osm, name=r["name"], type=r.type, lon=round(r.lon, 5), lat=round(r.lat, 5),
                         hex=r.hex, district_code=r.district_code, props=r.props))
    if len(pap):
        for _, r in pap.iterrows():
            allp.append(dict(id="pa_" + L.norm(r["name"]), name=r["name"], type=r.type, lon=round(r.lon, 5), lat=round(r.lat, 5),
                             hex=r.hex, district_code=r.district_code, props=r.props))
    json.dump(allp, open(os.path.join(OUT_P, "economy.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    # ---------------- sources
    src = [
        dict(id="nso_national_accounts_2025_26", name="National Accounts Statistics of Nepal 2025/26 (Annex II: provincial GDP by industry, current prices)",
             publisher="National Statistics Office (NSO), Government of Nepal",
             url="https://giwmscdnone.gov.np/media/pdf_upload/National%20Accounts%20Statistics%20of%20Nepal%202025_26_oszafcl.pdf",
             license="Government of Nepal public data", year=2026, notes="Tables 1.1-1.7 parsed from the PDF text; 2024/25 revised used, 2025/26 preliminary kept for reference. Madhesh Table 1.2 taxes/GDP rows are misprinted (shifted a year); Madhesh taxes re-derived as GDP_basic x the common provincial taxes/GVA ratio, which reproduces the national 2024/25R GDP of Table 8 (6,199,865 Rs m)."),
        dict(id="census2021_nso", name="National Population and Housing Census 2021 results (economic activity, industry, occupation; household absentees)",
             publisher="National Statistics Office (NSO), Nepal", url="https://censusresults.nsonepal.gov.np/ (API https://censusapi.cbs.gov.np/api/v1)",
             license="Government of Nepal public data", year=2021, notes="District and local-level JSON from the official results API (/economic, /map)."),
        dict(id="moald_sina_2078_79", name="Statistical Information on Nepalese Agriculture 2078/79 (2021/22)",
             publisher="Ministry of Agriculture and Livestock Development (MoALD)",
             url="https://moald.gov.np/wp-content/uploads/2023/08/Statistical-Information-on-Nepalese-Agriculture-2078-79-2021-22.pdf",
             license="Government of Nepal public data", year=2022, notes="Archived copy (web.archive.org); district tables 1.3-1.6, 2.3, 2.8, 2.9, 2.13, 4.3, 4.4, 7.3 parsed from PDF text."),
        dict(id="moctca_nts_2023", name="Nepal Tourism Statistics 2023, Table 5.5 foreign visitors to national parks and conservation areas 2016-2023",
             publisher="Ministry of Culture, Tourism and Civil Aviation (data: DNPWC)", url="https://www.tourism.gov.np/files/statistics/29.pdf",
             license="Government of Nepal public data", year=2024, notes="Archived copy (web.archive.org 2024-08-14). Locations from OSM protected-area centres."),
        dict(id="nhdr_2014", name="Nepal Human Development Report 2014: district GDP/per-capita income and HDI (2011)",
             publisher="National Planning Commission / UNDP, via OpenNepal",
             url="http://data.opennepal.net/content/district-wise-per-capita-gross-national-income-2014",
             license="CC BY (OpenNepal)", year=2014, notes="OpenNepal CSVs retrieved from web.archive.org; 75 old districts, Nawalparasi/Rukum split by 2021 population."),
        dict(id="nlss4_2022_23", name="Nepal Living Standards Survey IV 2022/23: household and per-capita income by province",
             publisher="National Statistics Office (NSO)", url="https://data.nsonepal.gov.np/dataset/b6c3c19b-4b15-44bf-8653-1571e76dad14",
             license="Government of Nepal public data", year=2024, notes="Table 12.1.3 (archived copy; portal unreachable at build time)."),
        dict(id="ophi_global_mpi_2025", name="Global Multidimensional Poverty Index 2025, subnational results (Nepal provinces, MICS 2024-25)",
             publisher="OPHI / UNDP (via HDX)", url="https://data.humdata.org/dataset/global-mpi", license="CC BY 3.0 IGO", year=2025, notes=""),
        dict(id="worldpop_2021_constrained", name="WorldPop Global2 2021 constrained population, Nepal 1 km (R2025A)",
             publisher="WorldPop, University of Southampton",
             url="https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A/2021/NPL/v1/1km_ua/constrained/", license="CC BY 4.0", year=2025,
             notes="Used only as within-district weights."),
        dict(id="osm_overpass_economy", name="OpenStreetMap: banks, ATMs, money transfer, lodging, industrial land use, marketplaces, protected areas",
             publisher="OpenStreetMap contributors (Overpass API)", url="https://overpass-api.de/", license="ODbL 1.0", year=2026,
             notes="Completeness varies strongly by region; counts are a lower bound."),
    ]
    json.dump(src, open(os.path.join(OUT_S, "economy.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ---------------- validation
    print("\nvalidation")
    print(f"  districts in table: {len(dt)}; population 2021 total {dt.population_2021.sum():,.0f}")
    print(f"  Nepal GDP 2024/25R (sum of provinces): {pg['GDP'].sum()/1e6:.3f} trillion NPR; per capita {1e6*pg['GDP'].sum()/pop.sum():,.0f} NPR")
    print(f"  census employed (sum districts) {dt.employed_2021.sum():,.0f} vs nation {nat['employed_total']:,.0f}")
    print(f"  municipalities matched {len(mt)}/753; unmatched: {unmatched_munis}")
    print(f"  agriculture: cereal total {dt.cereal_prod_t.sum():,.0f} t, paddy {dt.paddy_prod_t.sum():,.0f} t, milk {dt.milk_prod_t.sum():,.0f} t, "
          f"missing cereal {dt.cereal_prod_t.isna().sum()}, missing veg {dt.veg_prod_t.isna().sum()}")
    top = dt.sort_values("gdp_est_npr_m", ascending=False).head(5)
    print("  top GDP districts:", [(r.district_name, round(r.gdp_est_npr_m / 1e3), round(r.gdp_est_per_capita_npr)) for r in top.itertuples()])
    print("  civ primary counts:", dt.civ_district_primary.value_counts().to_dict())
    print(f"  hexes with data: {len(layer_hex)}; points: {len(allp)}")


if __name__ == "__main__":
    main()
