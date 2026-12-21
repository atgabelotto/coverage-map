import csv
import h3
import geopandas as gpd
from . import RAW, RES

META = {
    "cc": "CA", "name": "Canada", "bounds": [[-141, 41.6], [-52, 70]],
    "source": "ISED National Broadband Data, Dec 2026 (25 km2 hexagons)",
    "url": "https://open.canada.ca/data/en/dataset/00a331db-121b-445d-b119-35dbbe3eedd9", "date": "2026-12-03",
    "tech_note": "Mobile wireless by provider; ISED does not split 4G and 5G, shown as 4G",
    "official": {"rogers": "https://www.rogers.com/mobility/network-coverage-map",
                 "bell": "https://www.bell.ca/Mobility/Our_network_coverage",
                 "telus": "https://www.telus.com/en/mobility/network/coverage-map"},
}
NAMES = {"Rogers": "rogers", "Bell": "bell", "Telus": "telus", "Freedom Mobile": "freedom",
         "Vidéotron": "videotron", "Sasktel": "sasktel", "Eastlink": "eastlink"}


def build():
    """Needs ISED Map_Data_CSV.zip (ISP_Hex_FSI.csv) and Map_Data_Shapefile.zip (Data_Hex_Donnees.*)."""
    hexes = gpd.read_file(RAW / "ca/hex/Data_Hex_Donnees.SHP", columns=["HEXuid_HEX"]).to_crs(4326)
    cells_of = {u: h3.geo_to_cells(g.__geo_interface__, RES)
                for u, g in zip(hexes["HEXuid_HEX"], hexes.geometry) if g is not None and not g.is_empty}
    cov = {}
    with open(RAW / "ca/csv/ISP_Hex_FSI.csv", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            op = NAMES.get(row["Name_Nom"])
            if row["Technology"] == "Mobile Wireless" and op and row["HEXuid_HEXidu"] in cells_of:
                cov.setdefault(op, {}).setdefault("4G", set()).update(cells_of[row["HEXuid_HEXidu"]])
    return cov
