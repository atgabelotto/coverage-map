"""Fetch US coverage (FCC BDC, June 2026) per H3 cell from Esri's public
Living Atlas copy of the FCC data. Writes data/raw/us/fcc_res{N}.jsonl,
one row per cell: h3 id plus which carrier/tech has coverage.

Usage: python -I pipeline/fetch_us.py [resolution 6|7|8]
"""
import json, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SVC = ("https://services8.arcgis.com/peDZJliSvYims39Q/arcgis/rest/services/"
       "FCC_Mobile_Broadband_Data_Collection_(Latest)/FeatureServer")
LAYER = {6: 0, 7: 1, 8: 2}
FIELDS = {  # output key -> source field (non-null means covered)
    "att_4g": "ATT_4GLTE_minsignal", "att_5g": "ATT_5GNR_7_1_minsignal",
    "tmo_4g": "TMobile_4GLTE_minsignal", "tmo_5g": "TMobile_5GNR_7_1_minsignal",
    "vzw_4g": "Verizon_4GLTE_minsignal", "vzw_5g": "Verizon_5GNR_7_1_minsignal",
}
PAGE = 2000


def get(url, tries=5):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return json.load(r)
        except Exception as e:  # retry with backoff
            if i == tries - 1:
                raise
            time.sleep(2 ** i)


def page(layer, offset):
    q = urllib.parse.urlencode({
        "where": "1=1", "outFields": "h3_id," + ",".join(FIELDS.values()),
        "returnGeometry": "false", "orderByFields": "OBJECTID",
        "resultOffset": offset, "resultRecordCount": PAGE, "f": "json"})
    d = get(f"{SVC}/{layer}/query?{q}")
    if "error" in d:
        raise RuntimeError(d["error"])
    out = []
    for f in d["features"]:
        a = f["attributes"]
        cov = [k for k, src in FIELDS.items() if a.get(src) is not None]
        if cov:
            out.append({"h3": a["h3_id"], "cov": cov})
    return out


def main(res=7):
    layer = LAYER[res]
    n = get(f"{SVC}/{layer}/query?where=1%3D1&returnCountOnly=true&f=json")["count"]
    offsets = list(range(0, n, PAGE))
    dest = ROOT / "data/raw/us" / f"fcc_res{res}.jsonl"
    dest.parent.mkdir(parents=True, exist_ok=True)
    done = 0
    with open(dest, "w") as fh, ThreadPoolExecutor(4) as ex:
        for rows in ex.map(lambda o: page(layer, o), offsets):
            for r in rows:
                fh.write(json.dumps(r) + "\n")
            done += 1
            if done % 50 == 0:
                print(f"{done}/{len(offsets)} pages", flush=True)
    print(f"done: {n} cells queried -> {dest}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 7)
