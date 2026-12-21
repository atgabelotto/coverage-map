import json
from . import RAW

META = {
    "cc": "US", "name": "United States", "bounds": [[-125, 24], [-66, 50]],
    "source": "FCC Broadband Data Collection, June 2026 (via Esri Living Atlas H3 copy)",
    "url": "https://broadbandmap.fcc.gov", "date": "2026-06-30",
    "tech_note": "4G LTE and 5G-NR 7/1 Mbps, outdoor stationary, carrier-modelled",
    "official": {"att": "https://www.att.com/maps/wireless-coverage.html",
                 "tmobile": "https://www.t-mobile.com/coverage/coverage-map",
                 "verizon": "https://www.verizon.com/coverage-map/"},
}
KEY = {"att": "att", "tmo": "tmobile", "vzw": "verizon"}


def build():
    """Needs data/raw/us/fcc_res7.jsonl from pipeline/fetch_us.py."""
    cov = {}
    with open(RAW / "us/fcc_res7.jsonl") as fh:
        for line in fh:
            r = json.loads(line)
            for k in r["cov"]:
                op, tech = k.split("_")
                cov.setdefault(KEY[op], {}).setdefault(tech.upper(), set()).add(r["h3"])
    return cov
