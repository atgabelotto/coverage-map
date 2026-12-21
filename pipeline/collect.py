"""Collect partner-network lists from the providers' own public pages.

collect(provider) -> {"provider", "collected", "countries": {cc: {"networks": [{"name", "tech"}], "source"}}}
in the shape partners.py merges. About one request per second per site, robots.txt is
respected, and a site that refuses automated requests is left alone (the plan keeps its
last good list).
"""
import html, json, re, sys, time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests
import net

LISTS = Path(__file__).resolve().parent / "lists"
load = lambda n: json.loads((LISTS / n).read_text())
PAUSE = 1.1
_robots = {}


class Refused(RuntimeError):
    pass


def page(url):
    host = urlsplit(url).netloc
    if host not in _robots:
        rp = RobotFileParser()
        try:
            rp.parse(net.get(f"https://{host}/robots.txt").text.splitlines())
        except requests.HTTPError as e:
            if e.response.status_code in (401, 403):
                raise Refused(f"{host} refuses automated requests ({e.response.status_code})") from None
            rp.parse([])   # no robots.txt: nothing disallowed
        _robots[host] = rp
    if not _robots[host].can_fetch(net.UA, url):
        raise Refused(f"{host}: robots.txt disallows {url}")
    time.sleep(PAUSE)
    try:
        return net.get(url, tries=3, timeout=40)
    except requests.HTTPError as e:
        if e.response.status_code in (401, 403, 429):
            raise Refused(f"{host} refuses automated requests ({e.response.status_code})") from None
        if e.response.status_code in (404, 410, 422):
            return None
        raise


def clean(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()


# ---------- Airalo ----------
AIRALO_PARTS = {"azores", "madeira", "canary-islands", "scotland", "northern-cyprus", "marie-galante", "saba", "sint-eustatius"}


def airalo():
    sm = page("https://www.airalo.com/sitemap-v2-countries.xml").text
    out = {}
    for slug in sorted(set(re.findall(r"https://www\.airalo\.com/([a-z-]+)-esim<", sm)) - AIRALO_PARTS):
        r = page(f"https://www.airalo.com/api/v4/countries/{slug}")
        if r is None:
            continue
        d = r.json()
        iso = "PR" if slug == "puerto-rico-us" else d.get("apple_locale_region_code")
        if not iso or len(iso) != 2:
            continue
        nets = {}
        for p in d.get("packages") or []:
            o = p["operator"]
            if o.get("type") == "local":
                for n in o.get("networks") or []:
                    nets.setdefault(n["network"].strip(), set()).add((n.get("service_type") or "4G").strip())
        if nets:
            out[iso] = {"networks": [{"name": k, "tech": sorted(v)} for k, v in nets.items()],
                        "source": f"https://www.airalo.com/{slug}-esim"}
    return out


# ---------- Bell ----------
def _bell_json(t):
    lit = t[t.index("(") + 1:t.rindex(")")].strip()[1:-1]
    esc = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f"}
    s = re.sub(r"\\(u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)", lambda m: chr(int(m[1][1:], 16)) if m[1][0] in "ux" and len(m[1]) > 1 else esc.get(m[1], m[1]), lit, flags=re.S)
    return json.loads(s)


def bell():
    keymap = {"USA": "US", "KO": "XK", "ZZ": "IM", "BC": "BQ"}
    out = {}
    for k, i in load("bell_countries.json").items():
        if k in ("EU", "SF", "ZN"):    # Bell lists Statia, Saba and Zanzibar on their own; the map does not
            continue
        r = page(f"https://bellroaming.korem.com/getCountry?countryId={i}&lang=en&callback=cb")
        d = _bell_json(r.text) if r is not None else {}
        if not d.get("success"):
            continue
        nets = []
        for o in d.get("operators", []):
            f = clean(o.get("frequency") or "")
            t = (["4G"] if re.search("4G|LTE", f) else []) + (["5G"] if "5G" in f else [])
            if not t:
                t = ["3G"] if re.search("GSM|3G|HSPA|UMTS|CDMA|EDGE|2G", f) else ["4G"]
            nets.append({"name": o["nameEnglish"].strip(), "tech": t, "data": bool(o.get("hasData"))})
        out[keymap.get(k, k)] = {"networks": nets, "source": "Bell's official roaming coverage tool",
                                 "roam_better": any("Roam Better" in b["name"] for b in d["country"].get("bundleGroups", []))}
    return out


# ---------- Holafly ----------
def holafly():
    out = {}
    for iso, slug in load("holafly_slugs.json").items():
        url = f"https://esim.holafly.com/{slug if slug.startswith('eism') else 'esim-' + slug}/"
        r = page(url)
        if r is None:
            continue
        m = re.search(r"Networks:</span>\s*</div>\s*<ul[^>]*>(.*?)</ul>", r.text, re.S)
        if not m:
            continue
        sp = re.search(r"Speed:</span>\s*</div>\s*(.*?)</div>", r.text, re.S)
        tech = ["4G", "5G"] if sp and "5G" in clean(sp[1]) else ["4G"]
        names = []
        for li in re.findall(r"<li[^>]*>(.*?)</li>", m[1], re.S):
            for p in re.split(r"\s*/\s*|\s*,\s*", clean(li)):
                if p and p not in names:
                    names.append(p)
        if iso == "PS" and len(names) == 1:   # two names run together on the page
            names = ["Ooredoo Palestine", "Jawwal"]
        if names:
            out[iso] = {"networks": [{"name": n, "tech": tech} for n in names], "source": url,
                        "note": 'Holafly says "5G where available" without naming networks' if "5G" in tech else ""}
    return out


# ---------- Ubigi ----------
UBIGI_REGIONS = {"africa", "americas", "asia", "best-africa", "best-asia", "best-caribbean", "best-latam", "best-middle-east",
                 "best-world", "caribbean", "europe", "europe-extended", "middle-east", "north-america", "oceania",
                 "scandinavia-baltic", "world", "australianzl", "japansouth-korea", "malaysia-singapore"}
UBIGI_ORDER = ["10gb-30-days", "unlimited-30-days", "unlimited-15-days", "25gb-30-days", "10gb-7-days", "unlimited-7-days", "3gb-15-days", "1gb-7-days"]


def ubigi_rows(h):
    """(iso3, destination, [(network, tech)]) rows of the page's networks and coverage table."""
    i = h.find('id="networks-coverage"')
    if i < 0:
        return []
    seg = h[i:]
    e = seg.find('<ul class="nav nav-tabs mobile-informationtab">')
    rows = []
    for b in re.split(r'<div class="plan">', seg[:e] if e > 0 else seg)[1:]:
        iso = re.search(r"flags/iso/([a-z]{3})\.svg", b)
        dest = re.search(r'<span class="destination">(.*?)</span>', b, re.S)
        names = [clean(x) for x in re.findall(r'<div class="ff-open_sanslight">(.*?)</div>', b[b.find('<div class="network">'):b.find('<div class="network-types">')], re.S)]
        nets = []
        for k, a in enumerate(re.split(r'<div class="network-alignment">', b[b.find('<div class="network-types">'):])[1:]):
            cells = re.findall(r'<div class="network-type">(.*?)</div>', a, re.S)[:3]
            t = [x for x, c in zip(("3G", "4G", "5G"), cells) if "<svg" in c]
            if k < len(names):
                nets.append((names[k], [x for x in t if x != "3G"] or (["3G"] if t else ["4G"])))
        if iso and nets:
            rows.append((iso[1].upper(), clean(dest[1]) if dest else "", nets))
    return rows


def ubigi():
    iso3 = load("iso3.json")
    idx = page("https://cellulardata.ubigi.com/sitemap_index.xml")
    maps = re.findall(r"<loc>\s*(\S+?-sitemap\d*\.xml)\s*</loc>", idx.text)
    urls = set()
    for m in maps:
        r = page(m)
        if r is not None:
            urls |= set(re.findall(r"https://cellulardata\.ubigi\.com/rates-and-coverage/[a-z-]+-data-plans/[^/<\s]+/", r.text))
    by = {}
    for u in urls:
        slug = u.split("/")[4][:-len("-data-plans")]
        if slug not in UBIGI_REGIONS:
            by.setdefault(slug, []).append(u)
    norm = lambda x: re.sub(r"[^a-z]", "", x.lower())
    own, other = {}, {}
    for slug, us in sorted(by.items()):
        u = min(us, key=lambda u: (next((i for i, k in enumerate(UBIGI_ORDER) if u.rstrip("/").endswith(k)), 99), u))
        r = page(u)
        rows = ubigi_rows(r.text) if r is not None else []
        for code, dest, nets in rows:
            cc = iso3.get(code)
            if cc:
                mine = len(rows) == 1 or norm(dest) in norm(slug) or norm(slug) in norm(dest) or (slug, code) == ("usa", "USA")
                (own if mine else other).setdefault(cc, {"networks": [{"name": n, "tech": t} for n, t in nets], "source": u})
    return {**other, **own}


PROVIDERS = {"airalo": airalo, "bell-roam-better": bell, "holafly": holafly, "ubigi": ubigi}


def collect(pid):
    c = PROVIDERS[pid]()
    return {"provider": pid, "collected": time.strftime("%Y-%m-%d"), "countries": dict(sorted(c.items()))}


if __name__ == "__main__":
    d = collect(sys.argv[1])
    Path(sys.argv[2]).write_text(json.dumps(d, ensure_ascii=False, indent=1))
    print(sys.argv[1], len(d["countries"]), "countries")
