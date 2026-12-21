"""Build the coverage test map data.

1. Convert each country's official coverage into H3 cells (resolution 7,
   about 5 km2 each), per operator and technology. Cached in data/work/.
2. Group cells by which networks cover them (and which have 5G), dissolve
   each group into polygons and tile them with tippecanoe into
   web/data/coverage.pmtiles. The page computes any plan from these sets.
3. Write web/data/meta.json: countries, operators, plans and plan stats.

Usage: .venv/bin/python -I pipeline/build.py [--rebuild CC ...]
Countries come from pipeline/sources/ (see ORDER there).
"""
import json, shutil, subprocess, sys, time
from pathlib import Path

import h3

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sources  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW, WORK, BUILD, OUT = (ROOT / p for p in ("data/raw", "data/work", "build", "web/data"))
RES = sources.RES
CELL_KM2 = h3.average_hexagon_area(RES, unit="km^2")
TIPPECANOE = shutil.which("tippecanoe") or ROOT.parent / "tools/tippecanoe/tippecanoe"

# network ids used in plan files -> ids in the coverage data
PLAN_ALIASES = {"gb-three": "gb-3", "gb-o2": "gb-o2-uk", "gb-vodafone": "gb-vodafone-uk", "it-windtre": "it-wind-tre",
                "jp-kddi": "jp-au", "jp-docomo": "jp-ntt-docomo", "jp-rakuten": "jp-rakuten-mobile",
                "nz-one": "nz-one-nz", "mx-altan": "mx-red-compartida", "pe-integra": "pe-movistar"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load(cc, mod, rebuild):
    """operator -> tech -> set of H3 cells, cached in data/work/<cc>.json"""
    path = WORK / f"{cc}.json"
    if path.exists() and cc not in rebuild:
        d = json.loads(path.read_text())
        return {op: {t: set(c) for t, c in techs.items()} for op, techs in d.items()}
    log(f"building {cc} cells")
    cov = mod.build()
    WORK.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({op: {t: sorted(c) for t, c in techs.items()} for op, techs in cov.items()}))
    log(f"{cc}: " + ", ".join(f"{op} {sum(len(c) for c in t.values())}" for op, t in cov.items()))
    return cov


# ---------- combine, dissolve, tile ----------

# zoomed-out stand-ins: (H3 resolution, first zoom, last zoom); detailed cells from DETAIL_FROM
OVERVIEW = [(4, 0, 4), (5, 5, 6)]
DETAIL_FROM = 7


def shape(cells):
    if not cells:
        return None
    return h3.cells_to_h3shape(sorted(cells)).__geo_interface__


def km2(cells):
    return round(sum(h3.cell_area(c, unit="km^2") for c in cells))


def main():
    rebuild = set(sys.argv[sys.argv.index("--rebuild") + 1:]) if "--rebuild" in sys.argv else set()
    rebuild = {c for c in rebuild if not c.startswith("--")}
    ops = json.loads((ROOT / "plans/operators.json").read_text())
    ops.pop("_note", None)
    plans = [json.loads(p.read_text()) for p in sorted((ROOT / "plans").glob("*.json")) if p.name != "operators.json"]
    for plan in plans:  # plan files may name a network differently from the data
        for e in plan["countries"].values():
            for n in e["networks"]:
                n["op"] = PLAN_ALIASES.get(n["op"], n["op"])
    # a plan can reuse another plan's networks for its own list of countries (Bell Ultra uses Bell Roam Better's)
    by_id = {p["id"]: p for p in plans}
    for plan in plans:
        d = plan.get("from")
        if d:
            src = by_id[d["plan"]]["countries"]
            plan["countries"] = {cc: json.loads(json.dumps(src[cc])) for cc in src if cc in d["only"]}
    mods = sources.load_all()
    cov = {}
    for cc, mod in mods.items():
        try:
            cov[cc] = load(cc, mod, rebuild)
        except FileNotFoundError as e:
            log(f"skip {cc}: missing input {e.filename}")
    COUNTRIES = {cc: {k: v for k, v in mods[cc].META.items() if k != "cc"} for cc in cov}
    # dates and source names of the release actually used (written by update.py)
    sj = WORK / "sources.json"
    for cc, i in (json.loads(sj.read_text()) if sj.exists() else {}).items():
        if cc in COUNTRIES:
            COUNTRIES[cc].update({k: i[k] for k in ("date", "source") if i.get(k)})

    # estimated coverage from OpenCelliD towers for every other country
    from sources import opencellid
    if opencellid.available():
        official = {cc for cc in cov if COUNTRIES[cc].get("tier", "official") == "official"}
        for cc, (cmeta, cops, ccov) in opencellid.load_all(official, "OCID" in rebuild).items():
            if cc in cov:
                # towns-only or site-based country: fill the gaps with tower estimates
                c = COUNTRIES[cc]
                added = []
                for op in cov[cc]:  # names and codes for networks a checked country took from the towers
                    if op in cops:
                        ops.setdefault(op, cops[op])
                for op, techs in ccov.items():
                    if op not in cov[cc]:
                        cov[cc][op] = techs; added.append(op)
                        ops.setdefault(op, cops[op])
                    elif c.get("partial"):
                        for t, cells in techs.items():
                            cov[cc][op].setdefault(t, set()).update(cells)
                if c.get("partial"):
                    c.update(tier="mixed", partial=False,
                             tech_note=c["tech_note"].split(";")[0] + "; between towns, estimates from OpenCelliD cell towers (CC BY-SA 4.0)")
                if added:
                    c["tech_note"] += "; " + ", ".join(cops[o]["name"] for o in added) + " estimated from OpenCelliD cell towers"
                log(f"{cc}: filled with tower estimates" + (f", added {added}" if added else ""))
                continue
            cov[cc] = ccov
            COUNTRIES[cc] = cmeta
            for k, v in cops.items():
                ops.setdefault(k, v)
        log(f"with tower estimates: {len(cov)} countries")
    else:
        log("no OpenCelliD file yet: official countries only")

    # plan "default": fill countries the plan does not list, e.g. the 3 largest networks, marked assumed
    def biggest(cc, n):
        size = {op: len(set().union(*t.values())) for op, t in cov[cc].items()}
        return sorted(size, key=size.get, reverse=True)[:n]
    for plan in plans:
        d = plan.get("default")
        if not d:
            continue
        for cc in cov:
            if cc not in plan["countries"] and cc != plan.get("home") and (not d.get("only") or cc in d["only"]):
                plan["countries"][cc] = {"networks": [
                    {"op": op, "tech": d["tech"], "status": d.get("status", "assumed"), "why": d.get("why", "")}
                    for op in biggest(cc, d.get("largest", 3))]}

    # "All networks" pseudo-plan: every operator we have data for
    plans.insert(0, {"id": "all", "name": "All networks", "short": "All", "countries": {
        cc: {"networks": [{"op": op, "tech": ["4G", "5G"], "status": "confirmed"} for op in cov[cc]]}
        for cc in cov}})

    BUILD.mkdir(exist_ok=True); OUT.mkdir(parents=True, exist_ok=True)
    meta = {"res": RES, "cell_km2": round(CELL_KM2, 2), "countries": COUNTRIES, "operators": ops,
            "plans": [], "op_stats": {}}
    # One partition layer: every area carries the networks with 4G or 5G there ("a"), the ones
    # with 5G ("f") and the ones with only 2G/3G ("o"), as "|op|op|" strings.
    # The page works out any plan from these.
    with open(BUILD / "cov.geojsonl", "w") as fc:
        for cc, byop in cov.items():
            est = int(bool(COUNTRIES[cc].get("estimated")))
            names = sorted(byop)
            mask = {}  # cell -> (4G/5G bits, 5G bits, 2G/3G-only bits)
            for i, op in enumerate(names):
                techs = byop[op]
                newc = set().union(*(v for t, v in techs.items() if t != "3G"))
                oldc = techs.get("3G", set()) - newc
                g5 = techs.get("5G", set())
                meta["op_stats"][op] = {"km2_any": km2(newc), "km2_5g": km2(g5), "km2_3g": km2(oldc)}
                for c in newc:
                    a, f, o = mask.get(c, (0, 0, 0))
                    mask[c] = (a | 1 << i, f | (1 << i if c in g5 else 0), o)
                for c in oldc:
                    a, f, o = mask.get(c, (0, 0, 0))
                    mask[c] = (a, f, o | 1 << i)
            groups = {}
            mask = dict(sorted(mask.items()))
            combos = meta.setdefault("combos", {}).setdefault(cc, [])
            for c, k in mask.items():
                groups.setdefault(k, []).append(c)
            bits = lambda m: "|" + "|".join(n for i, n in enumerate(names) if m >> i & 1) + "|" if m else ""
            for (a, f, o), cells in sorted(groups.items()):   # sorted: the same data always gives the same file
                pa, pf, po = bits(a), bits(f), bits(o)
                fc.write(json.dumps({"type": "Feature", "properties": {"cc": cc, "a": pa, "f": pf, "o": po, "est": est},
                                     "geometry": shape(cells), "tippecanoe": {"minzoom": DETAIL_FROM}}) + "\n")
                combos.append([pa, pf, po, len(cells)])
            # Zoomed-out views: patches of a few cells are too small to draw, so coarser hexagons
            # stand in. Each takes the most common network mix among the detailed cells inside it.
            for pres, z0, z1 in OVERVIEW:
                kids = {}
                for c, k in mask.items():
                    kids.setdefault(h3.cell_to_parent(c, pres), []).append(k)
                coarse = {}
                for parent, ks in kids.items():
                    coarse.setdefault(max(sorted(set(ks)), key=ks.count), []).append(parent)
                for (a, f, o), cells in sorted(coarse.items()):
                    fc.write(json.dumps({"type": "Feature", "properties": {"cc": cc, "a": bits(a), "f": bits(f), "o": bits(o), "est": est},
                                         "geometry": shape(cells), "tippecanoe": {"minzoom": z0, "maxzoom": z1}}) + "\n")
            COUNTRIES[cc]["cell_km2"] = round(km2(mask) / len(mask), 3) if mask else round(CELL_KM2, 3)
            log(f"{cc}: {len(groups)} network combinations, {len(mask)} cells")

    # country outlines (only countries with data), so the trip checker can tell
    # "no coverage here" from "no data for this country"
    # 1:50m outlines, plus 1:10m ones for small places the 50m map leaves out (Monaco, Macau ...)
    ne = json.loads((RAW / "naturalearth/ne_50m_admin_0_countries.geojson").read_text())
    ne10 = RAW / "naturalearth/ne_10m_admin_0_countries.geojson"
    seen = set()
    with open(BUILD / "ctry.geojsonl", "w") as fk:
        for src in [ne] + ([json.loads(ne10.read_text())] if ne10.exists() else []):
            for f in src["features"]:
                k = f["properties"].get("ISO_A2_EH")
                if k in cov and (k not in seen or src is ne):
                    fk.write(json.dumps({"type": "Feature", "properties": {"cc": k}, "geometry": f["geometry"]}) + "\n")
            seen |= {f["properties"].get("ISO_A2_EH") for f in src["features"]}

    # plan stats for the sidebar (the map itself is computed in the browser)
    for plan in plans:
        pm = {k: plan.get(k) for k in ("id", "name", "short", "home", "verified", "source", "note", "price")}
        pm["countries"] = {}
        for cc, entry in plan["countries"].items():
            if cc not in cov:
                continue
            byop = cov[cc]
            newc = lambda t: set().union(*(v for k, v in t.items() if k != "3G"))  # 4G/5G cells
            all_any = set().union(*(newc(t) for t in byop.values()))
            entry["networks"] = [n for n in entry["networks"] if n["op"] in byop]
            if not entry["networks"]:
                continue
            c5, cany = set(), set()
            for n in entry["networks"]:
                t = byop[n["op"]]
                cany |= newc(t)
                if "5G" in n["tech"]:
                    c5 |= t.get("5G", set())
            pm["countries"][cc] = {
                "networks": entry["networks"],
                "km2_any": km2(cany), "km2_5g": km2(c5),
                "share_of_all": round(100 * len(cany) / len(all_any), 1) if all_any else None}
        meta["plans"].append(pm)
    log(f"{len(plans)} plans")

    # Starlink Roam: satellite, so coverage is per country (where Starlink lists service as
    # launched), not per network. Facts from starlink.com/map's public availability list.
    sl = RAW / "starlink/availability.json"
    if sl.exists():
        status = {k: v.get("status") for k, v in json.loads(sl.read_text())["admin0"].items()}
        live = sorted(k for k, v in status.items() if v in ("launched", "available") and k in cov)
        meta["plans"].append({
            "id": "starlink-roam", "name": "Starlink Roam", "short": "Starlink", "kind": "satellite",
            "home": None, "verified": time.strftime("%Y-%m-%d", time.localtime(sl.stat().st_mtime)),
            "source": "https://starlink.com/map",
            "note": ("Satellite internet with a portable Starlink dish, shown in every country where Starlink lists "
                     "service as launched (land, inland waters and up to 12 nautical miles offshore). Roam Unlimited "
                     "allows 30 days in a row outside your home country; the 50/100/300 GB plans work only in your home "
                     "country or region (US & Canada, or Europe). Register before travelling. No use while moving on land "
                     "in Mexico, Indonesia, Japan, Malaysia and Jordan. Open sky needed: no coverage indoors or under trees."),
            "no_motion": ["MX", "ID", "JP", "MY", "JO"],
            "countries": {k: {"status": status[k]} for k in live},
            "soon": sorted(k for k, v in status.items() if v in ("coming_soon", "pending_regulatory") and k in cov),
        })
        log(f"Starlink Roam: {len(live)} countries with service")

    out = OUT / "coverage.pmtiles"
    cmd = [str(TIPPECANOE), "-o", str(out), "--force", "-Z0", "-z10",
           "-L", f"cov:{BUILD / 'cov.geojsonl'}", "-L", f"ctry:{BUILD / 'ctry.geojsonl'}",
           "--no-tile-size-limit", "--no-feature-limit", "--simplification=4",
           "--detect-shared-borders", "-q", "-n", "coverage", "-N", "coverage"]
    log("tippecanoe ...")
    subprocess.run(cmd, check=True)
    meta["built"] = time.strftime("%Y-%m-%d")
    meta["pmtiles_mb"] = round(out.stat().st_size / 1e6, 1)
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    log(f"done: {out} {meta['pmtiles_mb']} MB")


if __name__ == "__main__":
    main()
