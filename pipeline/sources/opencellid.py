"""Estimated coverage from OpenCelliD cell towers, for countries without
official per-operator coverage data.

Each tower becomes a disc of H3 cells around it. The radius comes from
OpenCelliD's own range estimate, clamped to conservative limits. LTE is 4G, NR
is 5G; GSM, UMTS and CDMA towers become "3G" (meaning 2G or 3G, slow), kept only
where the same network has no 4G/5G. Towers outside their network's country are
dropped, with a 10 km margin for coasts and islands (Natural Earth 1:10m).
Operators are grouped by brand within a country, using the public MCC-MNC list.

Input: data/raw/opencellid/cell_towers.csv.gz (downloaded by hand from
opencellid.org; CC BY-SA 4.0). Output cache: data/work/ocid/<CC>.json.
"""
import json, re, time
from pathlib import Path

import h3
import numpy as np
import pandas as pd
import geopandas as gpd
from . import RAW, ROOT, RES

SRC = RAW / "opencellid/cell_towers.csv.gz"
CACHE = ROOT / "data/work/ocid"
MIN_UPDATED = pd.Timestamp("2022-01-01").timestamp()   # towers seen in the last ~5 years
SPACING_M = h3.average_hexagon_edge_length(RES, unit="m") * 3 ** 0.5  # distance between cell centres
RADIUS = {"4G": (1500, 5000, 2500), "5G": (500, 1500, 800), "3G": (2000, 6000, 3000)}  # min, max, default (metres)
RADIO = {"LTE": "4G", "NR": "5G", "GSM": "3G", "UMTS": "3G", "CDMA": "3G"}
MIN_TOWERS = 3   # drop operators with fewer towers than this (test networks, bad data)
COAST_DEG = 0.09  # ~10 km: towers this close to their own country (offshore, small islands) are kept
NO_OLD = {"JP", "TW", "SG"}  # 2G and 3G fully switched off: don't draw them from old tower records
NE10 = RAW / "naturalearth/ne_10m_admin_0_countries.geojson"

# Per-country fixes for estimated countries.
#   shared: operator -> host operators whose towers it also uses (national roaming / network sharing)
#   names: display names; official: links to each carrier's own map; note: added to tech_note
OVERRIDES = {
    "MX": {
        "shared": {"mx-movistar": ["mx-at-t"]},
        "alias": {"mx-unefon": "mx-at-t", "mx-pegaso-pcs-s-a-de-c-v-movistar": "mx-movistar", "mx-334-3": "mx-movistar"},
        "names": {"mx-red-compartida": "Altán Red Compartida"},
        "codes": {"mx-at-t": "334-090"},
        "note": "Movistar customers use AT&T's network since 2019, so Movistar includes AT&T's towers",
        "official": {"mx-telcel": "https://www.telcel.com/mundo_telcel/quienes-somos/corporativo/mapas-cobertura",
                     "mx-at-t": "https://www.att.com.mx/cobertura",
                     "mx-movistar": "https://www.movistar.com.mx/cobertura"},
    },
    "JP": {  # Y!Mobile and Wireless City Planning are SoftBank network codes
        "alias": {"jp-y-mobile": "jp-softbank", "jp-wireless-city-planning-inc": "jp-softbank"},
    },
    "TH": {  # "-T" codes are AIS/True service on NT's spectrum; dtac's network merged into True in 2023
        "alias": {"th-ais-t": "th-ais", "th-dtac-t-true-t": "th-truemove-h", "th-truemove": "th-truemove-h", "th-dtac": "th-truemove-h"},
        "names": {"th-truemove-h": "True (TrueMove H, dtac)"},
        "drop": ["th-royal-thai-police"],
    },
    "ZA": {"alias": {"za-telkom-sa-ltd": "za-telkom"}},
}

META_BASE = {
    "source": "Estimated from OpenCelliD cell towers (CC BY-SA 4.0)",
    "url": "https://opencellid.org", "date": "",
    "tech_note": "Estimate: a disc around each tower seen recently. 2G/3G is shown only where that network has no 4G/5G and may have been switched off since. Not official coverage; gaps and overreach are likely",
    "official": {}, "estimated": True,
}


def available():
    return SRC.exists() or (CACHE / "index.json").exists()   # the raw file is only needed to rebuild the cache


def slug(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def registry():
    """(mcc, mnc) -> (cc, operator id, name) and mcc -> most common cc."""
    rows = json.loads((RAW / "mccmnc/mcc-mnc-list.json").read_text())
    by, mcc_cc = {}, {}
    for r in rows:
        cc = (r.get("countryCode") or "").split("-")[0].upper()
        if len(cc) != 2 or r.get("type") != "National" or not (r["mcc"].isdigit() and r["mnc"].isdigit()):
            continue
        brand = (r.get("brand") or r.get("operator") or f"{r['mcc']}-{r['mnc']}").split("/")[0].strip()
        by[(int(r["mcc"]), int(r["mnc"]))] = (cc, f"{cc.lower()}-{slug(brand)}", brand, f"{r['mcc']}-{r['mnc']}")
        mcc_cc.setdefault(int(r["mcc"]), []).append(cc)
    mcc_cc = {m: max(set(v), key=v.count) for m, v in mcc_cc.items()}
    return by, mcc_cc


def read_towers():
    cols = ["radio", "mcc", "net", "lon", "lat", "range", "samples", "updated"]
    parts = []
    for chunk in pd.read_csv(SRC, usecols=cols, chunksize=2_000_000, dtype={"radio": "category"}):
        c = chunk[chunk["radio"].isin(RADIO) & (chunk["updated"] >= MIN_UPDATED) & (chunk["samples"] >= 2)]
        parts.append(c)
    return pd.concat(parts, ignore_index=True)


def build_all(skip):
    """Returns {cc: (meta, operators, cov)} for every country not in `skip`."""
    t0 = time.time()
    by, mcc_cc = registry()
    t = read_towers()
    print(f"  opencellid: {len(t):,} recent towers (2G-5G) ({time.time() - t0:.0f}s)", flush=True)

    keys = list(zip(t["mcc"], t["net"]))
    info = [by.get(k) for k in keys]
    t["cc"] = [i[0] if i else mcc_cc.get(m) for i, (m, _) in zip(info, keys)]
    t["op"] = [i[1] if i else f"{(mcc_cc.get(m) or 'xx').lower()}-{m}-{n}" for i, (m, n) in zip(info, keys)]
    t = t[t["cc"].notna() & ~t["cc"].isin(skip)]
    t = t[~(t["cc"].isin(NO_OLD) & ~t["radio"].isin(["LTE", "NR"]))]
    alias = {a: b for fix in OVERRIDES.values() for a, b in fix.get("alias", {}).items()}
    t["op"] = t["op"].replace(alias)
    t = t[~t["op"].isin({o for fix in OVERRIDES.values() for o in fix.get("drop", [])})]

    # drop towers that sit outside their network's country
    ne = gpd.read_file(NE10 if NE10.exists() else RAW / "naturalearth/ne_50m_admin_0_countries.geojson", columns=["ISO_A2_EH"])
    ne = ne.rename(columns={"ISO_A2_EH": "iso"}).to_crs(4326)
    pts = gpd.GeoDataFrame(t[["cc"]], geometry=gpd.points_from_xy(t["lon"], t["lat"]), crs=4326)
    j = gpd.sjoin(pts, ne, how="left", predicate="within")
    j = j[~j.index.duplicated()]
    inside = (j["iso"] == j["cc"])
    # not on land at all (offshore, or an islet too small for the map): keep if its own country is within ~10 km
    sea = j[j["iso"].isna()][["cc", "geometry"]]
    if len(sea):
        near = gpd.sjoin_nearest(sea, ne, how="left", max_distance=COAST_DEG, distance_col="d")
        near = near[near["iso"] == near["cc"]]
        inside.loc[near.index.unique()] = True
    t = t[inside.reindex(t.index, fill_value=False)]
    print(f"  opencellid: {len(t):,} towers inside (or just off the coast of) their own country", flush=True)

    t["tech"] = t["radio"].map(RADIO).astype(str)
    lo = t["tech"].map(lambda x: RADIUS[x][0]); hi = t["tech"].map(lambda x: RADIUS[x][1])
    dflt = t["tech"].map(lambda x: RADIUS[x][2])
    r = t["range"].where(t["range"] > 0, dflt).clip(lo, hi)
    t["k"] = (r / SPACING_M).round().astype(int)
    t["cell"] = [h3.latlng_to_cell(a, b, RES) for a, b in zip(t["lat"], t["lon"])]
    u = t.groupby(["cc", "op", "tech", "cell"], observed=True)["k"].max().reset_index()
    towers = t.groupby(["cc", "op"], observed=True).size().to_dict()

    names = {}
    for k in sorted(by):  # lowest network code first, so each operator shows its main code
        names.setdefault(by[k][1], (by[k][2], by[k][3]))
    out = {}
    for cc, g in u.groupby("cc"):
        cov, ops = {}, {}
        for (op, tech), gg in g.groupby(["op", "tech"]):
            cells = set()
            for c, k in zip(gg["cell"], gg["k"]):
                cells.update(h3.grid_disk(c, int(k)) if k else (c,))
            cov.setdefault(op, {})[tech] = cells
        for op, v in cov.items():  # 2G/3G only where the same network has no 4G/5G
            if "3G" in v:
                v["3G"] -= v.get("4G", set()) | v.get("5G", set())
                if not v["3G"]:
                    del v["3G"]
        fix = OVERRIDES.get(cc, {})
        for op, hosts in fix.get("shared", {}).items():
            for h in hosts:
                for tech, cells in cov.get(h, {}).items():
                    cov.setdefault(op, {}).setdefault(tech, set()).update(cells)
        size = {op: len(set().union(*v.values())) for op, v in cov.items()}
        biggest = max(size.values(), default=0)
        # drop networks with a handful of towers, private networks (<1% of the country's largest) and unnamed codes
        cov = {op: v for op, v in cov.items()
               if towers.get((cc, op), 0) >= MIN_TOWERS and size[op] >= 0.01 * biggest and not re.fullmatch(r"[a-z]{2}-\d+-\d+", op)}
        if not cov:
            continue
        for op in cov:
            nm, code = names.get(op, (op, op.split("-", 1)[-1]))
            ops[op] = {"mccmnc": fix.get("codes", {}).get(op, code), "name": fix.get("names", {}).get(op, nm), "cc": cc}
        allc = np.array([h3.cell_to_latlng(c) for v in cov.values() for s in v.values() for c in list(s)[::50]])
        la, lg = np.percentile(allc[:, 0], [1, 99]), np.percentile(allc[:, 1], [1, 99])
        name = ne_name(cc)
        meta = dict(META_BASE, name=name, bounds=[[float(lg[0]), float(la[0])], [float(lg[1]), float(la[1])]])
        if fix.get("official"):
            meta["official"] = fix["official"]
        if fix.get("note"):
            meta["tech_note"] = META_BASE["tech_note"] + ". " + fix["note"]
        out[cc] = (meta, ops, cov)
    print(f"  opencellid: {len(out)} countries ({time.time() - t0:.0f}s)", flush=True)
    return out


_NAMES = None


def ne_name(cc):
    global _NAMES
    if _NAMES is None:
        _NAMES = {}
        for f in (NE10, RAW / "naturalearth/ne_50m_admin_0_countries.geojson"):
            if f.exists():
                ne = gpd.read_file(f, columns=["ISO_A2_EH", "NAME"])
                _NAMES.update(zip(ne["ISO_A2_EH"], ne["NAME"]))
    return _NAMES.get(cc, cc)


def load_all(skip, rebuild=False):
    """Cached wrapper around build_all: {cc: (meta, operators, cov)}."""
    idx = CACHE / "index.json"
    if idx.exists() and not rebuild:
        out = {}
        for cc, (meta, ops) in json.loads(idx.read_text()).items():
            if cc in skip:
                continue
            d = json.loads((CACHE / f"{cc}.json").read_text())
            out[cc] = (meta, ops, {op: {t: set(c) for t, c in v.items()} for op, v in d.items()})
        return out
    out = build_all(skip)
    CACHE.mkdir(parents=True, exist_ok=True)
    for cc, (meta, ops, cov) in out.items():
        (CACHE / f"{cc}.json").write_text(json.dumps({op: {t: sorted(c) for t, c in v.items()} for op, v in cov.items()}))
    idx.write_text(json.dumps({cc: (meta, ops) for cc, (meta, ops, _) in out.items()}, ensure_ascii=False))
    return out
