"""Portugal: ANACOM (GEO.ANACOM) mobile coverage reported by the operators.

A 100 m grid of potential coverage by download-speed class, per operator and
technology, published quarterly under CC BY (dados.gov.pt, "Cobertura da rede movel
de comunicacoes eletronicas"). We read the public ArcGIS map service as images
(EPSG:4326), whose palette maps exactly to the speed classes, and count a place as
covered from 2 Mbit/s up. Mainland, Azores and Madeira.
"""
import numpy as np

from . import RAW, candidate_cells, params
from .raster import fetch_tiles, cells_from_tiles

META = {
    "cc": "PT", "name": "Portugal", "bounds": [[-9.6, 36.9], [-6.1, 42.2]],
    "source": "ANACOM (GEO.ANACOM), mobile network coverage reported by operators, CC BY",
    "url": "https://dados.gov.pt/pt/datasets/cobertura-da-rede-movel-de-comunicacoes-eletronicas/", "date": "2026-09",
    "tech_note": "4G and 5G on a 100 m grid, as reported by each operator to ANACOM; counted as covered from 2 Mbit/s. 5G figures are provisional",
    "official": {"pt-meo": "https://www.meo.pt/servicos/mais-servicos/cobertura-rede",
                 "pt-nos": "https://www.nos.pt/particulares/cobertura",
                 "pt-vodafone": "https://www.vodafone.pt/cobertura.html",
                 "pt-digi-pt": "https://www.digi.pt/cobertura"},
}
SERVICE = "https://geo.anacom.pt/server/rest/services/publico/CoberturaQoS_Pub/MapServer/export"
LAYERS = {("pt-digi-pt", "4G"): 171, ("pt-digi-pt", "5G"): 172, ("pt-meo", "4G"): 176, ("pt-meo", "5G"): 177,
          ("pt-nos", "4G"): 180, ("pt-nos", "5G"): 181, ("pt-vodafone", "4G"): 186, ("pt-vodafone", "5G"): 187}
REGIONS = {"mainland": (-9.6, 36.9, -6.1, 42.2), "azores": (-31.4, 36.8, -24.9, 39.8), "madeira": (-17.4, 32.3, -16.2, 33.2)}
STEP = 0.002  # degrees per pixel (~200 m)
# palette: >=1000, >=300, >=100, >=30, >=2 Mbit/s are coverage; red (>0 Mbit/s) and transparent are not
GOOD = np.array([(223, 115, 255), (28, 193, 218), (126, 213, 0), (255, 255, 0), (255, 170, 0)])


def covered(img):
    rgb, a = img[..., :3].astype(int), img[..., 3]
    m = np.zeros(img.shape[:2], bool)
    for c in GOOD:
        m |= (np.abs(rgb - c).sum(axis=2) <= 6)
    return {"cov": m & (a > 0)}


def build():
    found = {tuple(k.split()): v for k, v in params("PT").get("layers", {}).items()}
    layers = found or LAYERS
    cov = {}
    for name, bbox in REGIONS.items():
        cand = candidate_cells(bbox)[0]
        for (op, tech), layer in layers.items():
            url = lambda w, s, e, n, W, H, layer=layer: (
                f"{SERVICE}?bbox={w},{s},{e},{n}&bboxSR=4326&imageSR=4326&size={W},{H}"
                f"&layers=show:{layer}&format=png32&transparent=true&f=image")
            tiles = fetch_tiles(url, bbox, STEP, 2000, RAW / f"pt/tiles/{name}/{layer}")
            got = cells_from_tiles(tiles, covered, bbox, need=3, cand=cand).get("cov", set())
            cov.setdefault(op, {}).setdefault(tech, set()).update(got)
    for op in cov:  # 5G areas also count as 4G-capable coverage
        cov[op]["4G"] = cov[op].get("4G", set()) | cov[op].get("5G", set())
    print("PT:", ", ".join(f"{op} 4G {len(t['4G'])} 5G {len(t.get('5G', ()))}" for op, t in cov.items()))
    return cov
