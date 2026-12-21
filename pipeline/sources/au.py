from . import RAW, Grid, read_kml, read_kml_stream

META = {
    "cc": "AU", "name": "Australia", "bounds": [[112.5, -44], [154, -10]],
    "source": "ACCC Mobile Infrastructure Report data release 2026, CC BY 2.5 AU",
    "url": "https://data.gov.au/data/dataset/accc-mobile-infrastructure-report-data-release", "date": "2026",
    "tech_note": "4G and 5G outdoor coverage; Optus and TPG include the regional network they share",
    "official": {"telstra": "https://www.telstra.com.au/coverage-networks/our-coverage",
                 "optus": "https://www.optus.com.au/mobile/network/coverage",
                 "tpg": "https://www.tpg.com.au/mobile/coverage"},
}
BBOX = (112.5, -44.0, 154.0, -10.0)


def files(name):
    return [RAW / "au" / f"{name}.kml"]


def build():
    """Needs ACCC outdoor 4G/5G KMLs (and the optus-tpg-mocn shared network) in data/raw/au/."""
    grid = Grid(BBOX)
    cells = {}
    for op in ("telstra", "optus", "tpg", "optus-tpg-mocn"):
        for tech in ("4g", "5g"):
            geoms = [g for f in files(f"{op}-{tech}")
                     for g in (read_kml_stream(f) if f.stat().st_size > 8e8 else read_kml(f))]
            cells[(op, tech.upper())] = grid.covered(geoms)
    cov = {"telstra": {t: cells[("telstra", t)] for t in ("4G", "5G")}}
    for op in ("optus", "tpg"):
        cov[op] = {t: cells[(op, t)] | cells[("optus-tpg-mocn", t)] for t in ("4G", "5G")}
    return cov
