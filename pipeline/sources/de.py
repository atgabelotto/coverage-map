"""Germany: Bundesnetzagentur Mobilfunk-Monitoring, end of June 2026 (dl-de/by-2-0).

A 100 m grid (ETRS89 / UTM 32N) giving, per cell, how many of the four networks
(Telekom, Vodafone, Telefonica/O2, 1&1) offer 2G, 4G and 5G there. We add the 100 m
cells up into 500 m blocks, the blocks into H3 cells, and take the number of networks
reached on at least 3/7 of each H3 cell. OpenCelliD towers decide which networks
(see checked.py). 1&1 has too few own sites to show and mostly roams on Vodafone, so
at most the three large networks are drawn.
"""
import time
import zipfile

import h3
import numpy as np
import pandas as pd
from pyproj import Transformer

from . import RAW
from .checked import combine, count_per_cell, kept_counts, land_cells

SRC = RAW / "de/MobilfunkMonitoring.zip"
COLS = {"gsm_out": "3G", "lte": "4G", "nr_gesamt": "5G"}
RANK = ["de-telekom", "de-vodafone", "de-o2"]

META = {
    "cc": "DE", "name": "Germany", "bounds": [[5.9, 47.3], [15.0, 55.1]],
    "tier": "checked",
    "source": "Bundesnetzagentur Mobilfunk-Monitoring, June 2026 (dl-de/by-2-0, © Bundesnetzagentur), with OpenCelliD cell towers (CC BY-SA 4.0)",
    "url": "https://gigabitgrundbuch.bund.de/GIGA/DE/MobilfunkMonitoring/start.html", "date": "2026-06",
    "tech_note": ("Where coverage exists and how many networks reach it come from the Bundesnetzagentur's official "
                  "outdoor coverage grid. It does not say which networks, so where only some cover a place we pick "
                  "those seen in OpenCelliD tower data nearby, then the largest. Germany has no 3G; the slow layer is 2G"),
    "official": {},
}


def build():
    return combine("DE", kept_counts("DE", count), RANK)


def count():
    t0 = time.time()
    parts = []
    with zipfile.ZipFile(SRC) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        with z.open(name) as f:
            for ch in pd.read_csv(f, chunksize=4_000_000, dtype={"id": str, **{c: "int8" for c in ["gsm_out", "lte", "nr_sa", "nr_gesamt"]}}):
                ne = ch["id"].str.extract(r"N(\d+)E(\d+)").astype(np.int32)
                g = pd.DataFrame({"bn": ne[0] // 5, "be": ne[1] // 5, "n": 1})
                for col in COLS:
                    v = ch[col].to_numpy()
                    for k in range(1, 5):
                        g[f"{col}{k}"] = (v >= k).astype(np.int32)
                parts.append(g.groupby(["bn", "be"]).sum())
                print(f"  DE: {sum(len(p) for p in parts):,} block rows ({time.time() - t0:.0f}s)", flush=True)
    b = pd.concat(parts).groupby(level=[0, 1]).sum().reset_index()
    tr = Transformer.from_crs(25832, 4326, always_xy=True)
    lon, lat = tr.transform(b["be"].to_numpy() * 500 + 250, b["bn"].to_numpy() * 500 + 250)
    b["cell"] = [h3.latlng_to_cell(a, o, 7) for a, o in zip(lat, lon)]
    h = b.drop(columns=["bn", "be"]).groupby("cell").sum()
    h = h[h.index.isin(set(land_cells("DE", 0.01)))]  # border cells centred abroad belong to the neighbour
    counts = {}
    for col, tech in COLS.items():
        sh = h[[f"{col}{k}" for k in range(1, 5)]].div(h["n"], axis=0)
        counts[tech] = count_per_cell(dict(zip(sh.index, sh.to_numpy().tolist())))
        print(f"  DE {tech}: " + ", ".join(f">={k}: {sum(v >= k for v in counts[tech].values())}" for k in range(1, 5))
              + f" of {len(h)} cells", flush=True)
    return counts
