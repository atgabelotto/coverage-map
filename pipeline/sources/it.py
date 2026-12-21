"""Italy: AGCOM Broadband Map, mobile coverage at end of 2025 (CC BY 4.0).

AGCOM publishes, for 4G, 5G (3.4-3.8 GHz) and 5G DSS, how many networks (1 to 4) cover
each spot, as cached web-mercator map tiles. We read zoom 10 (about 115 m per pixel in
Italy), take the number of networks for each H3 cell (reached on at least 3 of 7 sample
points) and let the OpenCelliD towers decide which networks (see checked.py).
5G is the larger of the two 5G layers. AGCOM has no current 2G/3G layer, so 2G/3G stays
the tower estimate.
"""
import numpy as np

from . import RAW, params, raster
from .checked import combine, kept_counts, land_cells

BASE = "https://tiles.arcgis.com/tiles/yx6R8yH6bZXTjlyg/arcgis/rest/services"
LAYERS = {"4G": ["mobile_4G_260127_260206_l14"],
          "5G": ["mobile_5G_260127_260206_l14", "Mobile_5G_DSS_2602_l14"]}
Z = 10
# legend: 1 red, 2 orange, 3 green, 4 blue (edges are blended, so nearest colour wins)
LEGEND = np.array([(255, 36, 0), (255, 187, 0), (55, 168, 0), (0, 133, 168)], float)
RANK = ["it-tim", "it-vodafone", "it-wind-tre", "it-iliad"]

META = {
    "cc": "IT", "name": "Italy", "bounds": [[6.6, 36.6], [18.5, 47.1]],
    "tier": "checked",
    "source": "AGCOM Broadband Map, mobile coverage end of 2025 (CC BY 4.0), with OpenCelliD cell towers (CC BY-SA 4.0)",
    "url": "https://maps.agcom.it/", "date": "2025",
    "tech_note": ("Where coverage exists and how many networks reach it come from AGCOM's official map "
                  "(simulated outdoor coverage reported by the operators). AGCOM does not say which networks, "
                  "so where only some cover a place we pick those seen in OpenCelliD tower data nearby, then the "
                  "largest. 2G/3G is the tower estimate"),
    "official": {},
}


def classify(img):
    rgb, a = img[..., :3].astype(float), img[..., 3]
    d = ((rgb[:, :, None, :] - LEGEND[None, None]) ** 2).sum(-1)
    k = d.argmin(-1) + 1
    k[(a < 128) | (d.min(-1) > 60 ** 2)] = 0
    return {f">={n}": k >= n for n in range(1, 5)}


def build():
    return combine("IT", kept_counts("IT", count), RANK, keep_old_towers=True)


def count():
    cells = land_cells("IT")
    counts = {}
    for tech, names in params("IT").get("layers", LAYERS).items():
        best = {}
        for name in names:
            tiles = raster.fetch_xyz(lambda z, x, y: f"{BASE}/{name}/MapServer/tile/{z}/{y}/{x}",
                                     cells, Z, RAW / "it/tiles" / name)
            got = raster.cells_from_tiles(tiles, classify, None, cand=np.array(cells), merc=True)
            for n in range(1, 5):
                for c in got.get(f">={n}", ()):
                    best[c] = max(best.get(c, 0), n)
            print(f"IT {name}: {len(tiles)} tiles, " + ", ".join(f">={n}: {len(got.get(f'>={n}', ()))}" for n in range(1, 5)), flush=True)
        counts[tech] = best
    return counts
