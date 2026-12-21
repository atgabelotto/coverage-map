"""World cities for the trip checker's stop search.

GeoNames cities15000 (CC BY 4.0, https://www.geonames.org): every place with
15,000+ people. Writes web/data/cities.json as [name, ascii, cc, region, lat, lng, pop].
Usage: .venv/bin/python -I pipeline/cities.py
"""
import csv, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data/raw/geonames"


def main():
    admin1 = {}
    with open(SRC / "admin1CodesASCII.txt", encoding="utf-8") as f:
        for row in csv.reader(f, delimiter="\t"):
            admin1[row[0]] = row[1]
    out = []
    with open(SRC / "cities15000.txt", encoding="utf-8") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            name, ascii_, lat, lng, cc, a1, pop = r[1], r[2], float(r[4]), float(r[5]), r[8], r[10], int(r[14] or 0)
            out.append([name, ascii_ if ascii_ != name else 0, cc, admin1.get(f"{cc}.{a1}", ""),
                        round(lat, 4), round(lng, 4), pop])
    out.sort(key=lambda x: -x[6])
    p = ROOT / "web/data/cities.json"
    p.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(len(out), "cities,", round(p.stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    main()
