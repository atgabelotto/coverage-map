"""Poland: estimate from UKE's register of licensed base stations (CC BY 4.0).

Every licensed LTE and 5G station, per operator and band, with coordinates. We
estimate coverage as a disk around each site: about 4 km for low bands
(700/800/900 MHz), 2 km for mid bands, 1 km for 5G at 3.6 GHz ("sites" tier).
Plus (Polkomtel) is left out: almost none of its stations are in this register.
"""
import math
import re
from collections import defaultdict

import h3
import pandas as pd

from . import RAW, RES

META = {
    "cc": "PL", "name": "Poland", "bounds": [[14.1, 49.0], [24.2, 54.9]],
    "tier": "sites", "estimated": True,
    "source": "UKE register of base station permits (dane.gov.pl, CC BY 4.0)",
    "url": "https://dane.gov.pl/en/dataset/1033", "date": "2026-11-25",
    "tech_note": "Estimate from licensed base station locations, not an official coverage map; Plus is missing because its stations are not in the register",
    "official": {"pl-orange": "https://www.orange.pl/mapa-zasiegu", "pl-play": "https://www.play.pl/mapa-zasiegu/",
                 "pl-t-mobile": "https://www.t-mobile.pl/c/mapa-zasiegu"},
}
OPS = {"P4 sp. z o.o.": "pl-play", "Orange Polska S.A.": "pl-orange", "T-Mobile Polska S.A.": "pl-t-mobile"}
RADIUS_KM = {"LTE700": 4, "LTE800": 4, "LTE900": 4, "LTE1800": 2, "LTE2100": 2, "LTE2600": 1.5,
             "5G700": 4, "5G900": 4, "5G1800": 2, "5G2100": 2, "5G2600": 1.5, "5G3600": 1}
SPACING = 2 * h3.average_hexagon_edge_length(RES, unit="km") * math.sqrt(3) / 2


def dms(s):
    m = re.match(r"(\d+)[EN](\d+)'(\d+)", str(s))
    return int(m[1]) + int(m[2]) / 60 + int(m[3]) / 3600 if m else None


def build():
    cov = defaultdict(lambda: {"4G": set(), "5G": set()})
    for band, r_km in RADIUS_KM.items():
        f = next((RAW / "pl/x").glob(f"{band} - *.xlsx"), None)
        if not f:
            continue
        d = pd.read_excel(f)
        d = d[d["Nazwa Operatora"].isin(OPS)]
        tech = "5G" if band.startswith("5G") else "4G"
        k = round(r_km / SPACING)
        for op, lo, la in zip(d["Nazwa Operatora"], d["Dł geogr stacji"].map(dms), d["Szer geogr stacji"].map(dms)):
            if lo is None or la is None:
                continue
            c = h3.latlng_to_cell(la, lo, RES)
            cov[OPS[op]][tech] |= set(h3.grid_disk(c, k)) if k else {c}
    for op in cov:
        cov[op]["4G"] |= cov[op]["5G"]
    return {op: dict(t) for op, t in cov.items()}
