"""Colombia: CRC Postdata mobile coverage maps, per operator and technology.

Coverage areas declared by each operator to the regulator (Res. CRC 5050, art.
5.1.3.9), published as images on CRC's public map service (gis.postdata.gov.co, the
DaTIC viewer). We read the latest quarter at about 330 m per pixel; high, medium and
low-medium signal count as coverage, the weakest (blue) fringe does not. 2G and 3G become "3G" (slow). The older town-by-town CSV reader
(build_towns) is kept for reference.
"""
import csv
import math
from collections import defaultdict

import h3

from . import RAW, RES, candidate_cells, params
from .raster import fetch_tiles, cells_from_tiles

META = {
    "cc": "CO", "name": "Colombia", "bounds": [[-79.1, -4.3], [-66.8, 12.5]],
    "source": "CRC Postdata, mobile coverage maps declared by operators (DaTIC)",
    "url": "https://datic.postdata.gov.co/", "date": "2026 Q2",
    "tech_note": "Coverage areas each operator declares to the regulator, high to medium signal (the weakest fringe is left out); 2G/3G shown where an operator has no 4G",
    "official": {"co-claro": "https://www.claro.com.co/personas/servicios/servicios-moviles/cobertura/",
                 "co-movistar": "https://www.movistar.co/cobertura",
                 "co-tigo": "https://www.tigo.com.co/cobertura"},
}
QUARTER = "Cobertura_2026_2T"
LAYERS = {"claro": ["2g", "3g", "4g", "5g"], "movistar": ["3g", "4g", "5g"], "tigo": ["3g", "4g", "5g"], "wom": ["3g", "4g"]}
WMS = "https://gis.postdata.gov.co/geoserver/wms"
BBOX = (-81.8, -4.8, -66.1, 13.5)
STEP = 0.003


def usable(img):
    """Signal is drawn red (high), yellow, green, blue (low). The blue fringe is left out."""
    r, g, b, a = (img[..., i].astype(int) for i in range(4))
    blue = (b > 180) & (r < 80) & (g < 80)
    return {"cov": (a > 0) & ~blue}


def build():
    QUARTER = params("CO").get("quarter", globals()["QUARTER"])
    cand = candidate_cells(BBOX)[0]
    cov = {}
    for op, techs in LAYERS.items():
        for t in techs:
            layer = f"{QUARTER}:{op}_{t}"
            url = lambda w, s, e, n, W, H, layer=layer: (
                f"{WMS}?service=WMS&version=1.1.1&request=GetMap&layers={layer}&styles=&srs=EPSG:4326"
                f"&bbox={w},{s},{e},{n}&width={W}&height={H}&format=image/png&transparent=true")
            tiles = fetch_tiles(url, BBOX, STEP, 1500, RAW / f"co/tiles/{QUARTER}/{op}_{t}")
            got = cells_from_tiles(tiles, usable, BBOX, need=3, cand=cand).get("cov", set())
            tech = {"2g": "3G", "3g": "3G", "4g": "4G", "5g": "5G"}[t]
            cov.setdefault(f"co-{op}", {}).setdefault(tech, set()).update(got)
    for o in cov:  # 5G areas also count as 4G-capable coverage
        cov[o]["4G"] = cov[o].get("4G", set()) | cov[o].get("5G", set())
    print("CO:", ", ".join(f"{o} " + " ".join(f"{t} {len(c)}" for t, c in v.items()) for o, v in cov.items()))
    return cov


OPS = {"AREA_COB_CLARO": "co-claro", "AREA_COB_MOVISTAR": "co-movistar", "AREA_COB_TIGO": "co-tigo", "AREA_COB_WOM": "co-wom"}
SPACING = 2 * h3.average_hexagon_edge_length(RES, unit="km") * math.sqrt(3) / 2  # centre to centre


def num(s):
    return float(s.replace(",", ".")) if s else 0.0


def coord(s, lo, hi):
    """Coordinates come as '-75,523505', '6.246631' or mangled '6.246.631': rebuild from digits."""
    s = (s or "").strip()
    neg, digits = s.startswith("-"), "".join(ch for ch in s if ch.isdigit())
    for i in (1, 2, 3):
        if len(digits) > i:
            v = float(digits[:i] + "." + digits[i:]) * (-1 if neg else 1)
            if lo <= v <= hi:
                return v
    return None


def build_towns():
    pts = {}
    with open(RAW / "co/dane_cpob.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            la, lo = coord(r["latitud"], -4.5, 13.5), coord(r["longitud"], -82, -66)
            if la is not None and lo is not None:
                pts[r["codigo_centro_poblado"].zfill(8)] = (la, lo)
    with open(RAW / "co/crc_cobertura.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    last = max((int(r["ANNO"]), int(r["TRIMESTRE"])) for r in rows)
    META["date"] = f"{last[0]} Q{last[1]}"
    area = defaultdict(float)  # (cpob, op, tech) -> km2 covered
    size = {}
    for r in rows:
        if (int(r["ANNO"]), int(r["TRIMESTRE"])) != last or r["TECNOLOGIA"] not in ("4G", "5G"):
            continue
        k = r["ID_CPOB"].zfill(8)
        size[k] = num(r["AREA_CPOB"])
        for col, op in OPS.items():
            area[(k, op, r["TECNOLOGIA"])] += num(r[col])
    cov = defaultdict(lambda: {"4G": set(), "5G": set()})
    missing = set()
    for (k, op, tech), a in area.items():
        if a < max(0.05, 0.2 * size.get(k, 0)) or k not in pts:
            missing.add(k) if k not in pts else None
            continue
        lat, lng = pts[k]
        ring = round(math.sqrt(a / math.pi) / SPACING)
        c = h3.latlng_to_cell(lat, lng, RES)
        cells = set(h3.grid_disk(c, ring)) if ring else {c}
        cov[op][tech] |= cells
    for op in cov:  # 5G areas also count as 4G-capable coverage
        cov[op]["4G"] |= cov[op]["5G"]
    print(f"CO {META['date']}: {len(size)} places, {len(missing)} without coordinates")
    return {op: dict(t) for op, t in cov.items()}
