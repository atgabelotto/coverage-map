import pyogrio
from . import RAW, Grid

META = {
    "cc": "FR", "name": "France (mainland)", "bounds": [[-5.3, 41.2], [9.7, 51.2]],
    "source": "ARCEP Mon Réseau Mobile, Q3 2026 theoretical coverage",
    "url": "https://www.data.gouv.fr/fr/datasets/mon-reseau-mobile/", "date": "2026-09-30",
    "tech_note": "4G outdoor, all three ARCEP signal levels; ARCEP publishes 5G only as site locations",
    "official": {"orange": "https://reseaux.orange.fr/cartes-de-couverture/mobile",
                 "sfr": "https://www.sfr.fr/couverture-reseau",
                 "bouygues": "https://www.bouyguestelecom.fr/reseau/couverture-reseau",
                 "free": "https://mobile.free.fr/couverture"},
}
FILES = {"orange": "OF", "sfr": "SFR0", "bouygues": "BOUY", "free": "FREE"}
BBOX = (-5.3, 41.2, 9.7, 51.2)


def build():
    """Needs data/raw/fr/gpkg/*_<OP>_4G_data.gpkg from data.arcep.fr couvertures_theoriques."""
    grid = Grid(BBOX, 2154)
    cov = {}
    for op, code in FILES.items():
        f = next((RAW / "fr/gpkg").glob(f"*_{code}_4G_data.gpkg"))
        geoms = pyogrio.read_dataframe(f, columns=[]).geometry.values
        cov[op] = {"4G": grid.covered(geoms)}
    return cov
