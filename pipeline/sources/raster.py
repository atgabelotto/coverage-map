"""Coverage published as map images (WMS / ArcGIS export) turned into H3 cells.

fetch_tiles() downloads a lon/lat box as a grid of PNG tiles in EPSG:4326 (cached on
disk, polite one-at-a-time requests). cells_from_tiles() then tests 7 points in every
candidate hexagon (centre plus halfway to each corner) against the "covered" pixels and
keeps a cell when at least `need` of them are covered.
"""
import io
import math
import time
import urllib.request
from pathlib import Path

import h3
import numpy as np
from PIL import Image

from . import RES, candidate_cells

UA = "coverage-map-pipeline/1.0 (non-commercial open data map)"


def fetch_tiles(url_for, bbox, step, tile_px, cache: Path, pause=0.3):
    """url_for(w, s, e, n, width, height) -> URL. Returns [(w, s, e, n, path)]."""
    cache.mkdir(parents=True, exist_ok=True)
    w0, s0, e0, n0 = bbox
    span = step * tile_px
    out = []
    nx, ny = math.ceil((e0 - w0) / span), math.ceil((n0 - s0) / span)
    for i in range(nx):
        for j in range(ny):
            w, s = w0 + i * span, s0 + j * span
            e, n = min(w + span, e0), min(s + span, n0)
            wpx, hpx = max(1, round((e - w) / step)), max(1, round((n - s) / step))
            p = cache / f"{w:.4f}_{s:.4f}_{e:.4f}_{n:.4f}_{wpx}x{hpx}.png"
            if not p.exists():
                url = url_for(w, s, e, n, wpx, hpx)
                for attempt in range(4):
                    try:
                        req = urllib.request.Request(url, headers={"User-Agent": UA})
                        data = urllib.request.urlopen(req, timeout=180).read()
                        Image.open(io.BytesIO(data)).verify()  # an error page is not a PNG
                        p.write_bytes(data)
                        break
                    except Exception as ex:  # noqa: BLE001
                        if attempt == 3:
                            raise RuntimeError(f"tile failed: {url}") from ex
                        time.sleep(5 * (attempt + 1))
                time.sleep(pause)
            out.append((w, s, e, n, p))
    return out


def _merc(lat):
    return np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))


def fetch_xyz(url_for, cells, z, cache: Path, pause=0.15):
    """Web-mercator map tiles (url_for(z, x, y) -> URL) covering the given H3 cells.
    Missing tiles (404) count as empty. Returns [(w, s, e, n, path or None)]."""
    import urllib.error
    cache.mkdir(parents=True, exist_ok=True)
    nt = 2 ** z
    need = set()
    for c in cells:
        la, lo = h3.cell_to_latlng(c)
        need.add((int((lo + 180) / 360 * nt), int((1 - _merc(la) / np.pi) / 2 * nt)))
    out = []
    for x, y in sorted(need):
        w, e = x / nt * 360 - 180, (x + 1) / nt * 360 - 180
        n = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / nt))))
        s = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / nt))))
        p, empty = cache / f"{z}_{x}_{y}.png", cache / f"{z}_{x}_{y}.empty"
        if not p.exists() and not empty.exists():
            url = url_for(z, x, y)
            for attempt in range(4):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": UA})
                    data = urllib.request.urlopen(req, timeout=60).read()
                    Image.open(io.BytesIO(data)).verify()
                    p.write_bytes(data)
                    break
                except urllib.error.HTTPError as ex:
                    if ex.code == 404:
                        empty.touch(); break
                    if attempt == 3:
                        raise RuntimeError(f"tile failed: {url}") from ex
                    time.sleep(5 * (attempt + 1))
                except Exception as ex:  # noqa: BLE001
                    if attempt == 3:
                        raise RuntimeError(f"tile failed: {url}") from ex
                    time.sleep(5 * (attempt + 1))
            time.sleep(pause)
        out.append((w, s, e, n, p if p.exists() else None))
    return out


def _samples(cells):
    """7 sample points per cell: centre and halfway to each corner (pentagons: 6)."""
    lat = np.empty((len(cells), 7)); lng = np.empty((len(cells), 7))
    for k, c in enumerate(cells):
        cy, cx = h3.cell_to_latlng(c)
        b = h3.cell_to_boundary(c)
        lat[k, 0], lng[k, 0] = cy, cx
        for v in range(6):
            vy, vx = b[v % len(b)]
            lat[k, v + 1], lng[k, v + 1] = (cy + vy) / 2, (cx + vx) / 2
    return lat, lng


def cells_from_tiles(tiles, classify, bbox, need=3, cand=None, merc=False):
    """classify(rgba uint8 array HxWx4) -> {label: bool mask}. Returns {label: set(cells)}.
    merc: tiles are web-mercator (rows spaced by mercator y, not by latitude)."""
    cells = cand if cand is not None else candidate_cells(bbox)[0]
    lat, lng = _samples(cells)
    hits = {}
    for w, s, e, n, p in tiles:
        if p is None:
            continue
        inbox = (lng >= w) & (lng < e) & (lat > s) & (lat <= n)
        rows = np.where(inbox.any(axis=1))[0]
        if not len(rows):
            continue
        img = np.asarray(Image.open(p).convert("RGBA"))
        H, W = img.shape[:2]
        masks = classify(img)
        sub = inbox[rows]
        px = np.clip(((lng[rows] - w) / (e - w) * W).astype(int), 0, W - 1)
        if merc:
            fy = (_merc(n) - _merc(lat[rows])) / (_merc(n) - _merc(s))
        else:
            fy = (n - lat[rows]) / (n - s)
        py = np.clip((fy * H).astype(int), 0, H - 1)
        for label, m in masks.items():
            got = m[py, px] & sub
            acc = hits.setdefault(label, np.zeros(lat.shape, bool))
            acc[rows] |= got
    return {label: set(np.asarray(cells)[acc.sum(axis=1) >= need].tolist()) for label, acc in hits.items()}
