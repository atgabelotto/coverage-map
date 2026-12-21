"""Turn a finished build into release files: every site file under a flat name plus
manifest.json (path, size and sha256 of each), and state.tar.gz for the next run.

Usage: python -I pipeline/release.py <tag> <out folder>
"""
import hashlib, json, sys, tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
STATE = ["data/work", "data/raw/naturalearth", "data/raw/mccmnc", "data/raw/starlink", "web/data/meta.json"]


def main(tag, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    tiles = (WEB / "data/coverage.pmtiles").read_bytes()
    name = f"coverage.{hashlib.sha256(tiles).hexdigest()[:10]}.pmtiles"
    meta = json.loads((WEB / "data/meta.json").read_text())
    meta["tiles"] = name
    files = {f"data/{name}": tiles, "data/meta.json": json.dumps(meta, ensure_ascii=False).encode()}
    for p in ("data/cities.json", "sw.js", "og.png", "index.html"):
        files[p] = (WEB / p).read_bytes()
    man = {"version": tag, "built": meta["built"], "files": []}
    for p, b in files.items():
        asset = p.rsplit("/", 1)[-1]
        (out / asset).write_bytes(b)
        man["files"].append({"path": p, "asset": asset, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()})
    (out / "manifest.json").write_text(json.dumps(man, indent=1))
    with tarfile.open(out / "state.tar.gz", "w:gz", compresslevel=6) as t:
        for s in STATE:
            if (ROOT / s).exists():
                t.add((ROOT / s).resolve(), s, filter=lambda m: None if "/new" in m.name or m.name.endswith((".lock", ".DS_Store")) else m)
    for f in man["files"]:
        print(f["path"], f["size"], f["sha256"][:12])
    print("state.tar.gz", (out / "state.tar.gz").stat().st_size)


if __name__ == "__main__":
    main(*sys.argv[1:3])
