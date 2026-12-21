"""Find and download the newest official data for each country.

CHECK[cc]() -> {"version", "date", "source", "params"}: a cheap look at what the
regulator offers now. If "version" differs from the stored one, GET[cc](info)
downloads the files into data/raw/<cc>/ and the country's module in sources/ is run.
Nothing here guesses: when a page no longer looks as expected, the check raises and
the country keeps its last good data.
"""
import calendar, hashlib, io, re, zipfile
from concurrent.futures import ThreadPoolExecutor

import net
from sources import RAW

MON = [None, "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS = {m: i for i, m in enumerate(calendar.month_name) if m}


def info(version, date, source, **params):
    return {"version": str(version), "date": date, "source": source, "params": params}


def month_end(y, m):
    return f"{y}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"


def unzip(path, dest, keep=lambda n: True):
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if keep(n) and not n.endswith("/"):
                (dest / n.replace("\\", "/").rsplit("/", 1)[-1]).write_bytes(z.read(n))


# ---- United States: Esri Living Atlas copy of the FCC data
US = ("https://services8.arcgis.com/peDZJliSvYims39Q/arcgis/rest/services/"
      "FCC_Mobile_Broadband_Data_Collection_(Latest)/FeatureServer")


def us():
    svc = net.get(US + "?f=json").json()
    item = net.get(f"https://www.arcgis.com/sharing/rest/content/items/{svc['serviceItemId']}?f=json").json()
    m = re.search(r"for the\s+(\w+)\s+(20\d\d)\s+(?:data )?vintage", re.sub("<[^>]+>", " ", item.get("description") or "") + (item.get("snippet") or ""))
    y, mo = int(m[2]), MONTHS[m[1]]
    return info(f"{y}-{mo:02d}", month_end(y, mo), f"FCC Broadband Data Collection, {m[1]} {y} (via Esri Living Atlas H3 copy)")


def get_us(i):
    import fetch_us
    fetch_us.main()


# ---- Canada: ISED
CA = "https://ised-isde.canada.ca/app/scr/sittibc/web/api/openData/"


def ca():
    b = net.get(CA + "Map_Data_CSV.zip").content
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        d = max(x.date_time for x in z.infolist())
        crc = next(x.CRC for x in z.infolist() if x.filename.endswith("ISP_Hex_FSI.csv"))
    return info(f"{crc:08x}", f"{d[0]}-{d[1]:02d}-{d[2]:02d}", f"ISED National Broadband Data, {MON[d[1]]} {d[0]} (25 km2 hexagons)")


def get_ca(i):
    for f, sub, keep in (("Map_Data_CSV.zip", "csv", lambda n: n.endswith("ISP_Hex_FSI.csv")),
                         ("Map_Data_Shapefile.zip", "hex", lambda n: "Data_Hex_Donn" in n)):
        unzip(net.download(CA + f, RAW / "ca" / f), RAW / "ca" / sub, keep)


# ---- France: ARCEP
FR = "https://arcep.s3.rbx.io.cloud.ovh.net/mobile/couvertures_theoriques/{q}/Metropole/00_Metropole/{q}_couv_Metropole_{op}_4G_data.gpkg.7z"
FR_OPS = ("OF", "SFR0", "BOUY", "FREE")


def fr():
    page = net.get("https://data.arcep.fr/mobile/couvertures_theoriques/index.html").text
    for q in sorted(set(re.findall(r"20\d\d_T[1-4]", page)), reverse=True)[:4]:
        if all(net.exists(FR.format(q=q, op=o)) for o in FR_OPS):
            y, t = int(q[:4]), int(q[-1])
            return info(q, month_end(y, t * 3), f"ARCEP Mon Réseau Mobile, Q{t} {y} theoretical coverage", q=q)
    raise LookupError("no complete ARCEP quarter found")


def get_fr(i):
    import py7zr

    def one(op):
        p = net.download(FR.format(q=i["params"]["q"], op=op), RAW / "fr" / f"{op}.7z")
        with py7zr.SevenZipFile(p) as z:
            z.extractall(RAW / "fr/gpkg")
        p.unlink()
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(one, FR_OPS))


# ---- Austria: Breitbandatlas
def at():
    t = net.get("https://www.data.gv.at/api/hub/search/datasets/588b9fdc-d2dd-4628-b186-f7b974065d40").text
    u = max(set(re.findall(r'https?://[^" ]*Mobilfunknetz-Verfuegbarkeit_20\d\dq\d[^" ]*\.parquet', t)),
            key=lambda s: re.search(r"(20\d\dq\d)", s)[1])
    q = re.search(r"(20\d\d)q(\d)", u)
    y, n = int(q[1]), int(q[2])
    return info(u.rsplit("/", 1)[-1], month_end(y, n * 3), f"Breitbandatlas (BMWKMS / RTR), Q{n} {y} mobile availability, CC BY 3.0 AT", url=u)


def get_at(i):
    net.download(i["params"]["url"], RAW / "at" / "mobilfunk.parquet")


# ---- Australia: ACCC
AU_FILES = [f"{o}-{t}" for o in ("telstra", "optus", "tpg", "optus-tpg-mocn") for t in ("4g", "5g")]


def au():
    d = net.get("https://data.gov.au/data/api/3/action/package_show?id=accc-mobile-infrastructure-report-data-release").json()["result"]
    by = {}
    for r in d["resources"]:
        m = re.search(r"/coverage-map-(.+)-outdoor-(20\d\d)(?:-v\d)?\.(kml|zip)$", (r.get("url") or "").lower())
        if m and m[1] in AU_FILES:
            by.setdefault(m[2], {})[m[1]] = (r["url"], r.get("last_modified") or r.get("created") or "")
    y = max(y for y, f in by.items() if len(f) == len(AU_FILES))
    ver = y + "-" + hashlib.sha256(repr(sorted(by[y].items())).encode()).hexdigest()[:8]
    return info(ver, y, f"ACCC Mobile Infrastructure Report data release {y}, CC BY 2.5 AU", files={k: v[0] for k, v in by[y].items()})


def get_au(i):
    def one(kv):
        name, url = kv
        ext = url.rsplit(".", 1)[-1].lower()
        p = net.download(url, RAW / "au" / f"{name}.{ext}")
        if ext == "zip":
            with zipfile.ZipFile(p) as z:
                n = next(n for n in z.namelist() if n.lower().endswith(".kml") and "/." not in n and "__MACOSX" not in n)
                with z.open(n) as a, open(RAW / "au" / f"{name}.kml", "wb") as b:
                    while chunk := a.read(1 << 22):
                        b.write(chunk)
            p.unlink()
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(one, i["params"]["files"].items()))


# ---- Brazil: Anatel (read single files out of the 3.7 GB zip)
BR = "https://www.anatel.gov.br/dadosabertos/paineis_de_dados/infraestrutura/areas_cobertas.zip"


def br():
    from email.utils import parsedate_to_datetime
    h = net.head(BR)
    d = parsedate_to_datetime(h["Last-Modified"])
    return info(f"{d:%Y%m%d}-{h['Content-Length']}", f"{d:%Y-%m-%d}", f"Anatel Dados Abertos, areas cobertas ({MON[d.month]} {d.year}), CC BY")


def get_br(i):
    from remotezip import RemoteZip
    pat = re.compile(r"(?:^|/)((?:4G|5G)_(?:CLARO|TIM|VIVO)_[a-z]{2}_municipio_simple\.kml)$")
    dest = RAW / "br/kml"; dest.mkdir(parents=True, exist_ok=True)
    kw = {"headers": {"User-Agent": net.UA}, "initial_buffer_size": 1 << 20}
    with RemoteZip(BR, **kw) as z:
        names = [n for n in z.namelist() if pat.search(n)]
    if len(names) < 100:
        raise LookupError(f"Anatel zip: only {len(names)} matching files")

    def part(ns):
        with RemoteZip(BR, **kw) as z:
            for n in ns:
                (dest / pat.search(n)[1]).write_bytes(z.read(n))
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(part, [names[k::4] for k in range(4)]))


# ---- Colombia: CRC map images
def co():
    x = net.get("https://gis.postdata.gov.co/geoserver/wms?service=WMS&request=GetCapabilities").text
    from sources import co as m
    need = [f"{op}_{t}" for op, ts in m.LAYERS.items() for t in ts]
    for q in sorted(set(re.findall(r"Cobertura_20\d\d_[1-4]T", x)), reverse=True):
        if all(f"{q}:{n}<" in x or f">{n}<" in x and q in x for n in need):
            return info(q, f"{q[10:14]} Q{q[15]}", None, quarter=q)
    raise LookupError("no complete CRC quarter")


# ---- Peru: OSIPTEL
def pe():
    t = net.get("https://www.gob.pe/institucion/osiptel/informes-publicaciones/5683634").text
    rom = {"i": 1, "ii": 2, "iii": 3, "iv": 4}
    by = {}
    for u in re.findall(r'https?://[^"\s]*listado-de-cobertura-20\d\d-[iv]+-parte-\d[^"\s]*\.xlsx', t):
        m = re.search(r"cobertura-(20\d\d)-([iv]+)-parte-(\d)", u)
        by.setdefault((int(m[1]), rom[m[2]], m[2].upper()), {})[m[3]] = u
    k = max(by)
    return info(f"{k[0]}-{k[2]}-{len(by[k])}", f"{k[0]}-{k[2]}", f"OSIPTEL, listado de centros poblados con cobertura móvil {k[0]}-{k[2]}", files=by[k])


def get_pe(i):
    for n, u in i["params"]["files"].items():
        net.download(u, RAW / "pe" / f"listado-de-cobertura-parte-{n}.xlsx")


# ---- Poland: UKE station lists (UKE's own page; the dane.gov.pl entry was withdrawn in Dec 2026)
PL = "https://bip.uke.gov.pl/pozwolenia-radiowe/wykaz-pozwolen-radiowych-tresci/stacje-gsm-umts-lte-5gnr-oraz-cdma,12,0.html"


def pl():
    from sources import pl as m
    from urllib.parse import urljoin
    by = {}
    for u in re.findall(r'href="([^"]+\.xlsx)"', net.get(PL).text):
        f = re.search(r"/([a-z0-9]+)_-_stan_na_(20\d\d-\d\d-\d\d)", u.lower())
        if f and f[1].upper() in m.RADIUS_KM:
            by.setdefault(f[2], {})[f[1].upper()] = urljoin(PL, u)
    d = max((d for d, f in by.items() if len(f) >= len(m.RADIUS_KM) - 1), default=None)
    if not d:
        raise LookupError("UKE page: no complete set of station lists")
    return info(d, d, "UKE register of base station permits (bip.uke.gov.pl)", files=by[d])


def get_pl(i):
    for band, u in i["params"]["files"].items():
        net.download(u, RAW / "pl/x" / f"{band} - x.xlsx")


# ---- Portugal: ANACOM map service (layers found by name)
PT = "https://geo.anacom.pt/server/rest/services/publico/CoberturaQoS_Pub/MapServer"


def pt():
    d = net.get("https://dados.gov.pt/api/1/datasets/cobertura-da-rede-movel-de-comunicacoes-eletronicas/").json()
    L = {x["id"]: x for x in net.get(PT + "?f=json").json()["layers"]}
    ops = {"DIGI": "pt-digi-pt", "MEO": "pt-meo", "NOS": "pt-nos", "VODAFONE": "pt-vodafone"}
    layers = {}
    for k, l in L.items():
        p = L.get(l["parentLayerId"], {})
        if L.get(p.get("parentLayerId"), {}).get("name") == "Rede Móvel" and p["name"] in ops and l["name"][:2] in ("4G", "5G"):
            layers[f"{ops[p['name']]} {l['name'][:2]}"] = k
    if len(layers) != 8:
        raise LookupError(f"ANACOM layers changed: {layers}")
    ver = d["last_modified"][:10]
    return info(ver, ver[:7], None, layers=layers)


# ---- Germany: Bundesnetzagentur
def de():
    t = net.get("https://gigabitgrundbuch.bund.de/GIGA/DE/MobilfunkMonitoring/Downloads/start.html").text
    u = max(re.findall(r'https://[^" ]*/MobilfunkMonitoring/\d{4}/\d{6}_MobilfunkMonitoring\.zip', t))
    m = re.search(r"/(\d\d)(\d\d)/(\d{6})_", u)
    y, mo = 2000 + int(m[1]), int(m[2])
    return info(u.rsplit("/", 1)[-1], f"{y}-{mo:02d}", f"Bundesnetzagentur Mobilfunk-Monitoring, {calendar.month_name[mo]} {y} (dl-de/by-2-0, © Bundesnetzagentur), with OpenCelliD cell towers (CC BY-SA 4.0)", url=u)


def get_de(i):
    net.download(i["params"]["url"], RAW / "de" / "MobilfunkMonitoring.zip")


# ---- Italy: AGCOM tiles
def it():
    names = [s["name"].rsplit("/", 1)[-1] for s in net.get("https://tiles.arcgis.com/tiles/yx6R8yH6bZXTjlyg/arcgis/rest/services?f=json").json()["services"]]
    new = lambda pat: max((m[1], n) for n in names if (m := re.fullmatch(pat, n, re.I)))
    d4, g4 = new(r"mobile_4G_(\d{6})_\d{6}_l14")
    _, g5 = new(r"mobile_5G_(\d{6})_\d{6}_l14")
    _, dss = new(r"mobile_5G_DSS_(\d{4})_l14")
    y, mo = 2000 + int(d4[:2]), int(d4[2:4])
    return info(f"{g4}+{g5}+{dss}", f"{y}-{mo:02d}", f"AGCOM Broadband Map, mobile coverage published {MON[mo]} {y} (CC BY 4.0), with OpenCelliD cell towers (CC BY-SA 4.0)", layers={"4G": [g4], "5G": [g5, dss]})


CHECK = {"US": us, "CA": ca, "FR": fr, "AT": at, "AU": au, "BR": br, "CO": co, "PE": pe, "PL": pl, "PT": pt, "DE": de, "IT": it}
nothing = lambda i: None   # map images are fetched by the country module itself
GET = {"US": get_us, "CA": get_ca, "FR": get_fr, "AT": get_at, "AU": get_au, "BR": get_br, "CO": nothing, "PE": get_pe,
       "PL": get_pl, "PT": nothing, "DE": get_de, "IT": nothing}


def starlink():
    net.download("https://starlink.com/public-files/availability.json", RAW / "starlink/availability.json")


def opencellid(token):
    """Full OpenCelliD tower list. The key comes from the OPENCELLID_KEY secret and is never printed."""
    dest = RAW / "opencellid/cell_towers.csv.gz"
    try:
        net.download("https://opencellid.org/ocid/downloads?token=" + token + "&type=full&file=cell_towers.csv.gz", dest)
    except Exception as e:
        raise RuntimeError(f"OpenCelliD download failed ({type(e).__name__})") from None
    if dest.stat().st_size < 20e6 or dest.read_bytes()[:2] != b"\x1f\x8b":
        msg = dest.read_bytes()[:120].decode("utf8", "replace").replace(token, "***")
        dest.unlink()
        raise RuntimeError(f"OpenCelliD sent something other than the tower file: {msg}")


if __name__ == "__main__":
    import json, sys
    def run(cc):
        try:
            return cc, CHECK[cc]()
        except Exception as e:
            return cc, f"{type(e).__name__}: {e}"
    want = sys.argv[1:] or list(CHECK)
    with ThreadPoolExecutor(12) as ex:
        for cc, r in ex.map(run, want):
            print(cc, json.dumps(r, ensure_ascii=False)[:300])
