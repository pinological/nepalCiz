"""
infrastructure_osm.py -- extract infrastructure features from the Geofabrik Nepal OSM extract.

    python pipeline/infrastructure_osm.py          (~3-6 min; needs `pip install --user osmium`)

Input : data/raw/infrastructure/osm/nepal-latest.osm.pbf   (from infrastructure_download.py)
Output: data/raw/infrastructure/cache/
          lines.npz       one row per line SEGMENT (consecutive node pair) of every kept way:
                          mlon, mlat (segment midpoint), len_m (geodesic-ish length, LAEA metres),
                          cls (int code, see LINE_CLASSES), way (index into lines_meta.json)
          lines_meta.json [{osm_id, cls, ref, name, voltage, status}] per way
          features.json   point-like features (nodes, or way centroids) with kind + selected tags
Kept lines : highway roads/tracks/trails, railways, power lines (power=line / minor_line).
Kept points: hospitals, clinics / health posts, pharmacies, schools, colleges, universities,
             banks, ATMs, fuel stations, aerodromes, helipads, power plants / hydro generators,
             substations, border controls, communication masts/towers, dry ports / ICDs, bus stations.
Multipolygon relations are ignored (a handful of hospitals/campuses mapped as relations are missed).
"""
import os, sys, json, re, time
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw", "infrastructure")
PBF = os.path.join(RAW, "osm", "nepal-latest.osm.pbf")
CACHE = os.path.join(RAW, "cache")

# line classes (int code -> name)
LINE_CLASSES = ["trunk", "primary", "secondary", "tertiary", "local", "track", "trail",
                "rail", "power_line", "power_minor_line"]
HWY = {"motorway": "trunk", "motorway_link": "trunk", "trunk": "trunk", "trunk_link": "trunk",
       "primary": "primary", "primary_link": "primary", "secondary": "secondary",
       "secondary_link": "secondary", "tertiary": "tertiary", "tertiary_link": "tertiary",
       "unclassified": "local", "residential": "local", "living_street": "local", "service": "local",
       "road": "local", "busway": "local", "track": "track",
       "path": "trail", "footway": "trail", "bridleway": "trail", "steps": "trail", "pedestrian": "trail"}
CLS_ID = {c: i for i, c in enumerate(LINE_CLASSES)}
KEEP_TAGS = ["name", "name:en", "name:ne", "operator", "ref", "iata", "icao", "aeroway", "amenity",
             "healthcare", "power", "plant:source", "plant:output:electricity", "plant:method",
             "generator:source", "generator:output:electricity", "voltage", "beds", "capacity",
             "operator:type", "isced:level", "barrier", "man_made", "tower:type",
             "communication:mobile_phone", "landuse", "aerodrome:type", "aerodrome", "military",
             "emergency", "start_date", "website", "wikidata", "brand", "bank", "railway", "highway",
             "building", "school:level", "health_facility:type", "healthcare:speciality", "public_transport"]
DRYPORT_RE = re.compile(r"dry ?port|inland container|\bicd\b|container depot|customs", re.I)


def point_kind(t):
    a, hc, pw = t.get("amenity"), t.get("healthcare"), t.get("power")
    if a == "hospital" or hc == "hospital":
        return "hospital"
    if a in ("clinic", "doctors", "health_post") or hc in ("clinic", "centre", "doctor", "health_post",
                                                           "birthing_centre", "community_health_worker"):
        return "health_post"
    if a == "pharmacy" or hc == "pharmacy":
        return "pharmacy"
    if a == "university":
        return "university"
    if a == "college":
        return "college"
    if a == "school":
        return "school"
    if a == "bank":
        return "bank"
    if a == "atm":
        return "atm"
    if a == "fuel":
        return "fuel"
    if a == "bus_station":
        return "bus_station"
    ae = t.get("aeroway")
    if ae in ("aerodrome", "airport", "airstrip"):
        return "aerodrome"
    if ae in ("helipad", "heliport"):
        return "helipad"
    if pw == "plant":
        return "power_plant"
    if pw == "generator" and t.get("generator:source") in ("hydro", "solar", "biomass", "wind", "diesel"):
        return "generator"
    if pw == "substation":
        return "substation"
    if t.get("railway") in ("station", "halt") or (t.get("public_transport") == "station" and t.get("train") == "yes"):
        return "rail_station"
    if t.get("barrier") == "border_control":
        return "border_control"
    if t.get("man_made") in ("mast", "tower") and (t.get("tower:type") == "communication"
                                                    or "communication:mobile_phone" in t):
        return "comm_tower"
    nm = t.get("name", "") + " " + t.get("name:en", "")
    if DRYPORT_RE.search(nm) and (t.get("landuse") or t.get("amenity") or t.get("building")
                                  or t.get("railway") or t.get("barrier")):
        return "dry_port"
    return None


def main():
    import osmium
    t0 = time.time()
    lon, lat, wid = [], [], []
    meta, feats = [], []
    fp = (osmium.FileProcessor(PBF).with_locations()
          .with_filter(osmium.filter.KeyFilter("highway", "railway", "power", "amenity", "healthcare",
                                               "aeroway", "barrier", "man_made", "landuse")))
    nw = 0
    for o in fp:
        t = {k: v for k, v in o.tags}
        if o.is_way():
            cls = None
            hw = t.get("highway")
            if hw in HWY and t.get("area") != "yes":
                cls = HWY[hw]
            elif t.get("railway") in ("rail", "light_rail", "narrow_gauge", "construction", "disused"):
                cls = "rail"
            elif t.get("power") in ("line", "minor_line", "cable"):
                cls = "power_line" if t.get("power") in ("line", "cable") else "power_minor_line"
            if cls is not None:
                xs = [(n.lon, n.lat) for n in o.nodes if n.location.valid()]
                if len(xs) >= 2:
                    k = len(meta)
                    meta.append({"osm_id": o.id, "cls": cls, "ref": t.get("ref"), "name": t.get("name:en") or t.get("name"),
                                 "voltage": t.get("voltage"),
                                 "status": t.get("railway") if cls == "rail" else (t.get("construction") and "construction")})
                    for x, y in xs:
                        lon.append(x); lat.append(y); wid.append(k)
                nw += 1
                if nw % 200000 == 0:
                    print(f"  {nw} ways, {len(lon)} nodes, {time.time()-t0:.0f}s", flush=True)
                continue
            kind = point_kind(t)
            if kind:
                xs = [(n.lon, n.lat) for n in o.nodes if n.location.valid()]
                if xs:
                    a = np.array(xs)
                    if len(a) > 1 and (a[0] == a[-1]).all():
                        a = a[:-1]
                    feats.append({"osm": f"w{o.id}", "kind": kind, "lon": round(float(a[:, 0].mean()), 5),
                                  "lat": round(float(a[:, 1].mean()), 5),
                                  "tags": {k: t[k] for k in KEEP_TAGS if k in t}})
        elif o.is_node():
            kind = point_kind(t)
            if kind and o.location.valid():
                feats.append({"osm": f"n{o.id}", "kind": kind, "lon": round(o.location.lon, 5),
                              "lat": round(o.location.lat, 5), "tags": {k: t[k] for k in KEEP_TAGS if k in t}})
    print(f"read pbf: {len(meta)} ways, {len(lon)} way-nodes, {len(feats)} point features, {time.time()-t0:.0f}s")

    # segments
    from pyproj import Transformer
    tf = Transformer.from_crs("EPSG:4326", "+proj=laea +lat_0=28.3 +lon_0=84.1 +datum=WGS84 +units=m",
                              always_xy=True)
    lon = np.asarray(lon); lat = np.asarray(lat); wid = np.asarray(wid, dtype=np.int32)
    x, y = tf.transform(lon, lat)
    same = wid[1:] == wid[:-1]
    seglen = np.hypot(np.diff(x), np.diff(y))[same]
    mlon = ((lon[1:] + lon[:-1]) / 2)[same]
    mlat = ((lat[1:] + lat[:-1]) / 2)[same]
    sw = wid[1:][same]
    cls = np.array([CLS_ID[m["cls"]] for m in meta], dtype=np.int8)[sw]
    os.makedirs(CACHE, exist_ok=True)
    np.savez_compressed(os.path.join(CACHE, "lines.npz"), mlon=mlon.astype(np.float32), mlat=mlat.astype(np.float32),
                        len_m=seglen.astype(np.float32), cls=cls, way=sw, classes=np.array(LINE_CLASSES))
    with open(os.path.join(CACHE, "lines_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    with open(os.path.join(CACHE, "features.json"), "w", encoding="utf-8") as f:
        json.dump(feats, f, ensure_ascii=False)
    tot = {c: round(float(seglen[cls == i].sum()) / 1000) for i, c in enumerate(LINE_CLASSES)}
    print("km by class:", tot)
    from collections import Counter
    print("features:", Counter(ft["kind"] for ft in feats))
    print(f"done {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
