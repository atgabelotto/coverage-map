"""Regulator-checked tower estimates, for countries whose regulator publishes HOW MANY
networks cover each spot but not WHICH (Germany, Italy).

For every H3 cell and technology the regulator gives a count k (0 = no network).
  k = 0            -> no network there, whatever the tower data says
  k >= networks    -> every network
  in between       -> k networks: first those the OpenCelliD tower data sees in or next
                      to the cell, then the rest in order of national network size
The result replaces the tower estimate for that country (tier "checked").
"""
import json

import h3

from . import ROOT

OCID = ROOT / "data/work/ocid"
NEED = 3 / 7   # share of a cell that must be covered, same rule as the map-image sources


def count_per_cell(shares):
    """shares: {cell: [share covered by >=1, >=2, ...]} -> {cell: k}, the largest k whose
    share reaches NEED (cells with k = 0 left out)."""
    out = {}
    for c, s in shares.items():
        k = 0
        for i, v in enumerate(s):
            if v >= NEED:
                k = i + 1
        if k:
            out[c] = k
    return out


def kept_counts(cc, count):
    """The regulator's counts, kept in data/work/counts so the network split can be redone
    with newer tower data without downloading the regulator's files again."""
    p = ROOT / f"data/work/counts/{cc}.json"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(count()))
    return json.loads(p.read_text())


def towers(cc):
    p = OCID / f"{cc}.json"
    if not p.exists():
        raise FileNotFoundError(2, "OpenCelliD cache missing (run build.py --rebuild OCID first)", str(p))
    return {op: {t: set(c) for t, c in v.items()} for op, v in json.loads(p.read_text()).items()}


def combine(cc, counts, rank, keep_old_towers=False):
    """counts: {tech: {cell: k}} for tech in "3G" (meaning 2G/3G), "4G", "5G".
    rank: operator ids, largest network first. Returns {op: {tech: set(cells)}}.
    keep_old_towers: no regulator 2G/3G layer, so keep the tower data's 2G/3G as it is."""
    ocid = towers(cc)
    near = {op: {t: {n for c in cells for n in h3.grid_disk(c, 1)} for t, cells in v.items()}
            for op, v in ocid.items()}
    cov = {op: {} for op in rank}
    for tech, kc in counts.items():
        for c, k in kc.items():
            k = min(k, len(rank))
            if k == len(rank):
                pick = rank
            else:
                # seen by the towers with this tech, then with 4G, then national size
                pick = sorted(rank, key=lambda op: (c not in near.get(op, {}).get(tech, ()),
                                                    c not in near.get(op, {}).get("4G", ()),
                                                    rank.index(op)))[:k]
            for op in pick:
                cov[op].setdefault(tech, set()).add(c)
    for op in rank:
        v = cov[op]
        v.setdefault("4G", set()).update(v.get("5G", set()))  # 5G areas also have 4G
        if keep_old_towers and ocid.get(op, {}).get("3G"):
            v["3G"] = set(ocid[op]["3G"])
        if "3G" in v:  # 2G/3G only where the same network has no 4G/5G
            v["3G"] -= v["4G"]
            if not v["3G"]:
                del v["3G"]
    return cov


def land_cells(cc, buffer_deg=0.03):
    """H3 cells whose centre lies in the country (Natural Earth 1:10m, ~3 km margin for coasts)."""
    import geopandas as gpd
    from . import RAW
    ne = gpd.read_file(RAW / "naturalearth/ne_10m_admin_0_countries.geojson", columns=["ISO_A2_EH"])
    geom = ne[ne["ISO_A2_EH"] == cc].geometry.union_all().buffer(buffer_deg)
    return sorted(h3.geo_to_cells(geom.__geo_interface__, 7))
