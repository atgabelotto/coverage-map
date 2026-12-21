import h3
import numpy as np
import pyarrow.parquet as pq
from pyproj import Transformer
from . import RAW, RES

META = {
    "cc": "AT", "name": "Austria", "bounds": [[9.5, 46.3], [17.2, 49.1]],
    "source": "Breitbandatlas (BMWKMS / RTR), Q2 2026 mobile availability, CC BY 3.0 AT",
    "url": "https://www.data.gv.at/katalog/dataset/588b9fdc-d2dd-4628-b186-f7b974065d40", "date": "2026-06-30",
    "tech_note": "4G and 5G on a 100 m grid; a map cell counts as covered when half its 100 m squares are",
    "official": {"a1": "https://www.a1.net/netz", "magenta": "https://www.magenta.at/netzabdeckung",
                 "drei": "https://www.drei.at/de/info/netzabdeckung/"},
}
OPS = {"A1 Telekom Austria Aktiengesellschaft": "a1", "T-Mobile Austria GmbH": "magenta",
       "Hutchison Drei Austria GmbH": "drei"}
SHARE = 0.5  # fraction of a res-7 cell's 100 m squares that must be covered


def build():
    """Needs data/raw/at/mobilfunk.parquet (Breitbandatlas Mobilfunknetz-Verfuegbarkeit)."""
    t = pq.read_table(RAW / "at/mobilfunk.parquet",
                      columns=["l000100v3", "infrastrukturanbieterin", "technik"]).to_pandas()
    t = t[t["technik"].isin(["4G", "5G"]) & t["infrastrukturanbieterin"].isin(OPS)]
    ids = t["l000100v3"].astype("category")
    uniq = ids.cat.categories
    # "100mN25951E46721" -> LAEA (EPSG:3035) centre in metres
    n = uniq.str.slice(5, 10).astype(int).to_numpy() * 100 + 50
    e = uniq.str.slice(11, 16).astype(int).to_numpy() * 100 + 50
    lng, lat = Transformer.from_crs(3035, 4326, always_xy=True).transform(e, n)
    parent = np.array([h3.latlng_to_cell(la, lo, RES) for la, lo in zip(lat, lng)])
    t["cell"] = parent[ids.cat.codes.to_numpy()]
    need = SHARE * h3.average_hexagon_area(RES, unit="m^2") / 10_000
    cov = {}
    for (name, tech), g in t.groupby(["infrastrukturanbieterin", "technik"]):
        counts = g["cell"].value_counts()
        cov.setdefault(OPS[name], {})[tech] = set(counts[counts >= need].index)
    return cov
