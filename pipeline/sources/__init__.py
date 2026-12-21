"""Country adapters. Each module defines META (dict) and build() -> {op: {tech: set(h3)}}.
Add a module and list it in ORDER to add a country."""
import importlib
from pathlib import Path

import h3
import numpy as np
import shapely
import geopandas as gpd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw"
RES = 7
ORDER = ["us", "ca", "fr", "at", "au", "br", "co", "pe", "pl", "pt", "de", "it"]


def params(cc):
    """Details of the newest release found by fetch.py (file names, layer names ...), or {}."""
    import json
    p = ROOT / "data/work/sources.json"
    return (json.loads(p.read_text()).get(cc, {}).get("params") or {}) if p.exists() else {}


def load_all():
    return {m.META["cc"]: m for m in (importlib.import_module(f"sources.{n}") for n in ORDER)}


def candidate_cells(bbox4326):
    """All res-RES cells whose centre lies in a lon/lat box, with their centres."""
    cand = np.array(sorted(h3.geo_to_cells(shapely.box(*bbox4326).__geo_interface__, RES)))
    lat, lng = np.array([h3.cell_to_latlng(c) for c in cand]).T
    return cand, lng, lat


class Grid:
    """Candidate cells in a lon/lat box, indexed for point-in-polygon tests in one CRS."""
    def __init__(self, bbox4326, crs=4326):
        self.cells, lng, lat = candidate_cells(bbox4326)
        pts = gpd.GeoSeries(gpd.points_from_xy(lng, lat), crs=4326)
        self.tree = shapely.STRtree((pts if crs == 4326 else pts.to_crs(crs)).values)

    def covered(self, geoms):
        """Cells whose centre falls inside any polygon (multi-polygons split into parts)."""
        parts = shapely.get_parts(np.asarray([g for g in geoms if g is not None and not g.is_empty]))
        if not len(parts):
            return set()
        _, idx = self.tree.query(parts, predicate="contains")
        return set(self.cells[np.unique(idx)].tolist())


def cells_in_polygons(geoms, crs, bbox4326, cand=None):
    """Cells whose centre falls inside any of the given polygons (any CRS)."""
    g = Grid(bbox4326, crs)
    return g.covered(geoms)


def read_kml(path):
    """All polygon geometries from every layer of a KML file."""
    import pyogrio
    out = []
    for name, _ in pyogrio.list_layers(path):
        df = pyogrio.read_dataframe(path, layer=name, columns=[])
        out.extend(df.geometry.values)
    return out


def read_kml_stream(path):
    """Polygons from a KML file of any size, parsed one Placemark at a time.
    Used where GDAL's KML readers run out of memory (files over ~1 GB)."""
    import xml.etree.ElementTree as ET
    ns = "{http://www.opengis.net/kml/2.2}"

    def ring(el):
        c = el.find(f".//{ns}coordinates")
        if c is None or not c.text:
            return None
        pts = [tuple(map(float, p.split(",")[:2])) for p in c.text.split()]
        return pts if len(pts) >= 4 else None

    out = []
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag != f"{ns}Placemark":
            continue
        for poly in el.iter(f"{ns}Polygon"):
            ob = poly.find(f"{ns}outerBoundaryIs")
            shell = ring(ob) if ob is not None else None
            if shell:
                holes = [h for h in (ring(i) for i in poly.findall(f"{ns}innerBoundaryIs")) if h]
                out.append(shapely.Polygon(shell, holes))
        el.clear()
    return out
