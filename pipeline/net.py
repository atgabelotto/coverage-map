"""Small HTTP helpers: polite user agent, retries, streamed downloads."""
import time
from pathlib import Path

import requests

UA = "coverage-map-pipeline/1.0 (non-commercial open data map)"
S = requests.Session()
S.headers["User-Agent"] = UA


def req(method, url, tries=4, **kw):
    kw["timeout"] = (15, kw.get("timeout", 90))   # give up quickly on a server that does not answer at all
    for i in range(tries):
        try:
            r = S.request(method, url, **kw)
            if r.status_code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(10 * (i + 1)); continue
            r.raise_for_status()
            if "charset" not in r.headers.get("Content-Type", "").lower():
                r.encoding = "utf-8"   # requests would otherwise assume Latin-1
            return r
        except (requests.ConnectionError, requests.Timeout) as e:
            if i == tries - 1 or (isinstance(e, requests.ConnectTimeout) and i >= 1):
                raise
            time.sleep(5 * (i + 1))


def get(url, **kw):
    return req("GET", url, **kw)


def head(url, **kw):
    return req("HEAD", url, allow_redirects=True, **kw).headers


def exists(url):
    try:
        head(url, tries=2); return True
    except requests.HTTPError as e:
        if e.response.status_code in (403, 404):
            return False
        raise


def download(url, dest: Path, tries=3):
    """Stream to disk; the finished file only appears when its size is right."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    for i in range(tries):
        try:
            with get(url, stream=True, timeout=180, headers={"Accept-Encoding": "identity"}) as r:
                want = int(r.headers.get("Content-Length") or 0)
                with open(tmp, "wb") as f:
                    for b in r.iter_content(1 << 20):
                        f.write(b)
            if want and tmp.stat().st_size != want:
                raise IOError(f"short download: {tmp.stat().st_size} of {want}")
            tmp.rename(dest)
            return dest
        except (IOError, requests.RequestException):
            if i == tries - 1:
                raise
            time.sleep(10 * (i + 1))
