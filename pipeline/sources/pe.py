"""Peru: OSIPTEL list of populated places (centros poblados) within mobile coverage.

For each place OSIPTEL gives the share of its area inside each operator's coverage
footprint, per technology: guaranteed coverage (CG) and CG plus additional network
capacity (CG+CAR). We count a place as covered when CG+CAR covers half of it, and
mark one H3 cell (rural) or a 7-cell area (urban) at its coordinates ("towns" tier).
"""
import h3
import pandas as pd

from . import RAW, RES

META = {
    "cc": "PE", "name": "Peru", "bounds": [[-81.4, -18.4], [-68.6, -0.03]],
    "tier": "towns", "partial": True,
    "source": "OSIPTEL, listado de centros poblados con cobertura móvil 2026-II",
    "url": "https://www.gob.pe/institucion/osiptel/informes-publicaciones/5683634", "date": "2026-II",
    "tech_note": "Coverage at populated places only (at least half of the place covered, including additional network capacity); roads and countryside between places have no data",
    "official": {"pe-claro": "https://www.claro.com.pe/personas/movil/cobertura/",
                 "pe-movistar": "https://www.movistar.com.pe/cobertura",
                 "pe-entel": "https://www.entel.pe/cobertura/",
                 "pe-bitel": "https://bitel.com.pe/cobertura"},
}
OPS = {"Bitel": "pe-bitel", "Claro": "pe-claro", "Entel": "pe-entel", "Integratel": "pe-movistar"}


def build():
    files = sorted((RAW / "pe").glob("*listado-de-cobertura*.xlsx"))
    d = pd.concat([pd.read_excel(f, sheet_name="Listado") for f in files], ignore_index=True)
    d = d.dropna(subset=["LAT_Y", "LON_X"])
    cov = {op: {"4G": set(), "5G": set()} for op in OPS.values()}
    cells = [h3.latlng_to_cell(la, lo, RES) for la, lo in zip(d["LAT_Y"], d["LON_X"])]
    urban = (d["Clasificacion"].astype(str).str.upper() == "URBANO").tolist()
    area = [set(h3.grid_disk(c, 1)) if u else {c} for c, u in zip(cells, urban)]
    for name, op in OPS.items():
        for tech in ("4G", "5G"):
            col = f"{name}_{tech}_CG+CAR"
            if col not in d:
                continue
            hit = (d[col].fillna(0) >= 0.5).tolist()
            for a, h in zip(area, hit):
                if h:
                    cov[op][tech] |= a
        cov[op]["4G"] |= cov[op]["5G"]
    print(f"PE: {len(d)} places, {sum(urban)} urban")
    return cov
