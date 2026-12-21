"""One unattended update: check every source, rebuild what changed, refuse anything odd.

1. Each official source: compare its version with the one in use; download and rebuild only
   countries with something new. The new coverage must pass guard() or the old one stays.
2. OpenCelliD towers (needs the OPENCELLID_KEY secret), checked country by country.
3. Starlink availability and the providers' partner lists.
4. Build the map file and meta.json, compare the whole result with what is live now.

A problem with one source never blocks the others: it is written to state/status.json and
the last good data for that source stays in use. Exit code 1 means nothing may be published.
Usage: python -I pipeline/update.py [--only CC,CC] [--force CC,CC or all] [--no-partners]
--force downloads and rebuilds those countries even when nothing is new (tests a source end to end).
"""
import json, os, shutil, signal, sys, time, traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build, collect, fetch, partners, sources  # noqa: E402
from sources import opencellid  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WORK, RAW, META = ROOT / "data/work", ROOT / "data/raw", ROOT / "web/data/meta.json"
STATUS = ROOT / "state/status.json"
log = build.log
read = lambda p, d: json.loads(p.read_text()) if p.exists() else d


def dump(p, d, **kw):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, **kw))


def pack(cov):
    return {op: {t: sorted(c) for t, c in v.items()} for op, v in cov.items()}


def guard(cc, old, new, low=0.8, high=2.0):
    """Reason to refuse new coverage {op: {tech: cells}}, or None. Real updates change a
    country by a few percent; a broken file or a changed format loses networks or area."""
    size = lambda v, t=None: len(set().union(*(c for k, c in v.items() if t is None or k == t), ()))
    tot = lambda d: len(set().union(*(c for v in d.values() for c in v.values()), ()))
    a, b = tot(old), tot(new)
    if not a:
        return None
    if not low * a <= b <= high * a:
        return f"covered area went from {a} to {b} cells"
    for op, v in old.items():
        if size(v) > 0.1 * a and size(new.get(op, {})) < 0.6 * size(v):
            return f"{op} went from {size(v)} to {size(new.get(op, {}))} cells"
    for t in ("4G", "5G"):
        x, y = max(size(v, t) for v in old.values()), max((size(v, t) for v in new.values()), default=0)
        if x > 0.1 * a and y < 0.6 * x:
            return f"largest {t} network went from {x} to {y} cells"
    return None


def too_slow(*_):
    raise TimeoutError("took more than 2 hours")


signal.signal(signal.SIGALRM, too_slow)


def official(only, issues, done, force=()):
    sj = WORK / "sources.json"
    have = read(sj, {})
    todo = [cc for cc in fetch.CHECK if not only or cc in only]

    def check(cc):
        try:
            return cc, fetch.CHECK[cc](), None
        except Exception as e:  # noqa: BLE001
            return cc, None, f"{type(e).__name__}: {e}"[:300]
    with ThreadPoolExecutor(12) as ex:
        found = list(ex.map(check, todo))
    for cc, i, err in found:
        if err:
            issues[cc] = "could not check for new data: " + err; log(cc, issues[cc]); continue
        if i["version"] == have.get(cc, {}).get("version") and not {cc, "ALL"} & set(force):
            continue
        log(f"{cc}: new release {i['version']} (was {have.get(cc, {}).get('version')})")
        counts, kept = WORK / f"counts/{cc}.json", None
        signal.alarm(2 * 3600)   # one very slow server must not use up the whole run
        try:
            dump(sj, {**have, cc: i}, indent=1)
            shutil.rmtree(RAW / cc.lower(), ignore_errors=True)
            if counts.exists():
                kept = counts.read_bytes(); counts.unlink()
            fetch.GET[cc](i)
            new = pack(sources.load_all()[cc].build())
            why = guard(cc, read(WORK / f"{cc}.json", {}), new)
            if why:
                raise ValueError("new release refused: " + why)
            dump(WORK / f"{cc}.json", new)
            have[cc] = i
            done.append(f"{cc}: {i['source'] or i['version']}")
            log(f"{cc}: updated")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            issues[cc] = f"{type(e).__name__}: {e}"[:300]
            if kept:
                counts.write_bytes(kept)
        finally:
            signal.alarm(0)
            dump(sj, have, indent=1)
            shutil.rmtree(RAW / cc.lower(), ignore_errors=True)


def towers(issues, done):
    key = os.environ.get("OPENCELLID_KEY", "").strip()
    if not key:
        issues["OpenCelliD"] = "no key: add the OPENCELLID_KEY secret"; log(issues["OpenCelliD"]); return
    try:
        fetch.opencellid(key)
        skip = {cc for cc, m in sources.load_all().items() if m.META.get("tier", "official") == "official"}
        fresh = opencellid.build_all(skip)
        cache = opencellid.CACHE
        idx = read(cache / "index.json", {})
        bad = {cc: guard(cc, read(cache / f"{cc}.json", {}), pack(fresh[cc][2]), 0.7, 3) if cc in fresh else "no towers any more" for cc in idx}
        bad = {cc: w for cc, w in bad.items() if w}
        if len(bad) > 0.2 * max(len(idx), 1):
            raise ValueError(f"{len(bad)} of {len(idx)} countries look wrong, e.g. {list(bad.items())[:3]}")
        for cc, (meta, ops, cov) in fresh.items():
            if cc not in bad:
                dump(cache / f"{cc}.json", pack(cov)); idx[cc] = (meta, ops)
        dump(cache / "index.json", idx)
        for cc in ("DE", "IT"):   # redo the network split with the new towers
            if (WORK / f"counts/{cc}.json").exists():
                new = pack(sources.load_all()[cc].build())
                if not guard(cc, read(WORK / f"{cc}.json", {}), new):
                    dump(WORK / f"{cc}.json", new)
        done.append(f"OpenCelliD towers: {len(fresh) - len(bad)} countries" + (f", kept the old data for {sorted(bad)}" if bad else ""))
    except Exception as e:  # noqa: BLE001
        issues["OpenCelliD"] = f"{type(e).__name__}: {e}"[:300].replace(key, "***")
        log("OpenCelliD:", issues["OpenCelliD"])
    finally:
        shutil.rmtree(RAW / "opencellid", ignore_errors=True)


def plan_lists(meta, issues, done):
    seen_f = WORK / "partners_seen.json"
    seen = read(seen_f, {})

    def one(pid):
        try:
            return pid, collect.collect(pid), None
        except Exception as e:  # noqa: BLE001
            return pid, None, f"{type(e).__name__}: {e}"[:300]
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(one, collect.PROVIDERS))
    for pid, raw, err in got:
        try:
            if err:
                raise RuntimeError(err)
            changed, unmatched = partners.refresh(raw, meta, seen)
            done.append(f"{pid}: list checked, {len(changed)} countries changed" + (f" ({', '.join(changed[:30])})" if changed else ""))
            log(f"{pid}: {len(raw['countries'])} countries collected, changed {changed}, {len(unmatched)} names not on the map")
        except Exception as e:  # noqa: BLE001
            issues[pid] = str(e)[:300]; log(pid, issues[pid])
    dump(seen_f, seen)


def whole_map(old, new):
    """Last check before publishing: the finished map against the one that is live."""
    bad = []
    lost = set(old["countries"]) - set(new["countries"])
    if lost:
        bad.append(f"countries missing: {sorted(lost)}")
    po, pn = ({p["id"]: p for p in m["plans"]} for m in (old, new))
    for pid, p in po.items():
        a, b = len(p["countries"]), len(pn.get(pid, {"countries": {}})["countries"])
        if b < 0.85 * a:
            bad.append(f"plan {pid}: {a} -> {b} countries")
    area = lambda m: sum(c.get("km2_any", 0) for p in m["plans"] if p["id"] == "all" for c in p["countries"].values())
    if area(new) < 0.9 * area(old):
        bad.append(f"total area {area(old)} -> {area(new)} km2")
    if new["pmtiles_mb"] < 0.7 * old["pmtiles_mb"]:
        bad.append(f"map file {old['pmtiles_mb']} -> {new['pmtiles_mb']} MB")
    return bad


def main():
    arg = lambda n: sys.argv[sys.argv.index(n) + 1] if n in sys.argv else ""
    only = set(filter(None, arg("--only").split(",")))
    issues, done = {}, []
    old = read(META, None)
    if old is None:
        raise SystemExit("no earlier meta.json: restore the state bundle first")
    official(only, issues, done, [c.strip().upper() for c in arg("--force").split(",") if c.strip()])
    if not only:
        towers(issues, done)
        try:
            keep = RAW / "starlink/availability.json"
            b = keep.read_bytes() if keep.exists() else None
            fetch.starlink()
            n = sum(v.get("status") in ("launched", "available") for v in json.loads(keep.read_text())["admin0"].values())
            if n < 80:
                raise ValueError(f"only {n} countries with service")
            done.append(f"Starlink availability: {n} countries")
        except Exception as e:  # noqa: BLE001
            issues["Starlink"] = f"{type(e).__name__}: {e}"[:300]
            if b:
                keep.write_bytes(b)
        if "--no-partners" not in sys.argv:
            plan_lists(old, issues, done)
    sys.argv = ["build.py"]
    build.main()
    bad = whole_map(old, json.loads(META.read_text()))
    # status: how many runs in a row each problem has lasted (mail on the 1st, then every 6th)
    prev = read(STATUS, {}).get("problems", {})
    problems = {k: {"what": v, "runs": prev.get(k, {}).get("runs", 0) + 1} for k, v in issues.items()}
    dump(STATUS, {"checked": time.strftime("%Y-%m-%d"), "updated": done, "problems": problems, "refused": bad,
                  "sources": {cc: i["version"] for cc, i in read(WORK / "sources.json", {}).items()}}, indent=1)
    for d in done:
        log("OK ", d)
    for k, v in problems.items():
        log("PROBLEM", k, v)
    if bad:
        log("NOT PUBLISHING:", bad); raise SystemExit(1)


if __name__ == "__main__":
    main()
