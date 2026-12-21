"""Merge partner-network lists collected from providers' own pages into plans/*.json.

Input: a JSON file per provider (see the collection notes in docs/), shaped
  {"provider": "<plan id>", "collected": "YYYY-MM-DD",
   "countries": {"FR": {"networks": [{"name": "Orange", "tech": ["4G", "5G"]}], "source": "<url>", "note": "..."}}}
Network names as the provider writes them are matched to the map's network ids for
that country. Names that match nothing are reported and left out (never guessed).
Used by update.py; see refresh() for what is kept and what is replaced.
"""
import json, re, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# words that carry no brand meaning
STOP = {"mobile", "mobil", "movil", "móvil", "telecom", "telecommunications", "communications", "communication",
        "wireless", "cellular", "network", "networks", "group", "the", "sa", "s", "a", "ltd", "limited", "plc",
        "inc", "co", "corp", "company", "gmbh", "ag", "spa", "bv", "nv", "as", "ab", "oy", "llc", "jsc", "pjsc",
        "ojsc", "telecomunicaciones", "telecomunicacoes", "comunicaciones", "de", "del", "la", "le", "and", "plus"}
# brand names that differ between providers and the network register: name word -> word in the map's name
SYN = {"three": "3", "tre": "3", "etisalat": "e", "deutsche": "telekom", "telefonica": "movistar",
       "kddi": "au", "docomo": "docomo", "dtac": "true", "truemove": "true", "truemoveh": "true",
       "windtre": "wind", "magenta": "telekom", "t": "t", "a1": "a1", "vivo": "vivo"}
# per-country fixes: normalised provider name -> map network id
FIX = {
    "DE": {"o2": "de-o2", "telefonica": "de-o2", "telefonica germany": "de-o2", "e plus": "de-o2"},
    "IT": {"wind tre": "it-wind-tre", "windtre": "it-wind-tre", "wind": "it-wind-tre", "3": "it-wind-tre"},
    "GB": {"o2": "gb-o2-uk", "vodafone": "gb-vodafone-uk", "3": "gb-3", "three": "gb-3"},
    "JP": {"kddi": "jp-au", "au": "jp-au", "docomo": "jp-ntt-docomo", "ntt docomo": "jp-ntt-docomo", "softbank": "jp-softbank"},
    "TH": {"advanced wireless network company limited": "th-ais", "advanced wireless network": "th-ais", "awn": "th-ais", "dtac": "th-truemove-h", "true": "th-truemove-h", "truemove": "th-truemove-h", "truemove h": "th-truemove-h"},
    # brand renames and parent companies (provider name -> the network's own brand on the map)
    "AD": {"andorra telecom": "ad-som-mobiland"}, "BE": {"telenet": "be-base", "telenet group nv": "be-base"}, "CV": {"cvtelecom": "cv-cvmovel", "unitel": "cv-t"},
    "DK": {"norlys": "dk-telia", "nuuday": "dk-tdc"}, "ET": {"safaricom": "et-safari"}, "GA": {"moov africa": "ga-libertis", "gabon telecom": "ga-libertis", "moov africa gabon telecom": "ga-libertis"},
    "GE": {"silknet": "ge-geocell", "magticom ltd": "ge-magti", "magticom": "ge-magti", "beeline georgia": "ge-cellfie", "beeline": "ge-cellfie"}, "HK": {"hong kong telecommunications hkt": "hk-1o1o", "hkt": "hk-1o1o", "csl": "hk-1o1o", "china mobile": "hk-cmcc-hk"}, "KG": {"mega": "kg-megacom"},
    "LA": {"lao telecom": "la-laotel", "ltc": "la-laotel"}, "LI": {"telecom liechtenstein": "li-fl1", "telecom liechtenstein ag": "li-fl1", "telekom liechtenstein ag": "li-fl1"}, "LK": {"mobitel": "lk-sltmobitel", "mobitel pvt ltd": "lk-sltmobitel"},
    "MG": {"yas": "mg-telma"}, "NC": {"opt": "nc-mobilis"}, "NP": {"nepal telecom": "np-namaste"},
    "PA": {"cable wireless": "pa-movil", "movil c w pan": "pa-movil", "plus movil cw pan": "pa-movil"}, "PF": {"onati": "pf-vini"},
    "BG": {"telenor bulgarie": "bg-yettel", "telenor": "bg-yettel"}, "BY": {"fe velcom": "by-a1", "velcom": "by-a1", "mtc": "by-mts"},
    "CG": {"warid congo": "cg-airtel"}, "CN": {"cmcc": "cn-china-mobile"},
    "CY": {"cyprus telecommunications authority": "cy-cytamobile-vodafone", "cyta": "cy-cytamobile-vodafone"},
    "FO": {"faroese telecom": "fo-froya-tele", "ft samskifti": "fo-froya-tele"}, "GI": {"gibtelecom": "gi-gibtel"}, "GL": {"tele greenland": "gl-tusass"},
    "GT": {"telecomunicaciones de guatemala": "gt-claro"}, "HN": {"servicios de comunicaciones de honduras s a de c v": "hn-claro", "celtel": "hn-tigo"},
    "HU": {"vodafone hungary": "hu-one", "vodafone": "hu-one", "t mobile": "hu-telekom"}, "IR": {"mci": "ir-ir-tci-hamrah-e-avval"},
    "LU": {"proximus luxembourg s a": "lu-tango", "proximus": "lu-tango"}, "LV": {"latvijas mobilais telefons": "lv-lmt", "tele 2 lettonie": "lv-tele2"},
    "PK": {"cmpak": "pk-zong", "mobilink": "pk-jazz"}, "RS": {"telekom srbija a d": "rs-mt-s", "telekom srbija": "rs-mt-s"},
    "SI": {"telekom slovenije": "si-mobitel"}, "SV": {"cte telecom personal": "sv-claro"},
    "TR": {"tt mobil iletisim hizmetleri a s": "tr-turk-telekom", "tt mobil": "tr-turk-telekom"},
    "XK": {"monaco telecom s a m": "xk-ipko", "monaco telecom": "xk-ipko"},
    # older brand names in carrier roaming lists
    "AF": {"afghan wireless": "af-awcc"}, "AL": {"albtelecom": "al-one"}, "EE": {"emt": "ee-telia", "tele 2 estonie": "ee-tele2"}, "FI": {"sonera": "fi-telia"},
    "LT": {"omnitel": "lt-telia", "tele 2 lituanie": "lt-tele2"}, "GH": {"telecel": "gh-vodafone"}, "KW": {"viva": "kw-stc"}, "ME": {"t mobile": "me-telekom-me"}, "MK": {"t mobile": "mk-telekom-mk", "a1 telekom": "mk-a1-mk"},
    "MZ": {"mcel": "mz-tmcel"}, "OM": {"oman mobile": "om-omantel"}, "PG": {"telikom": "pg-citifon"},
    "RW": {"tigo": "rw-airtel", "tigo ruwanda": "rw-airtel"}, "SB": {"our telekom": "sb-breeze"}, "SD": {"sudatel": "sd-sudani-one"},
    "TD": {"moov africa chad": "td-tigo"}, "TG": {"togocel": "tg-togo-cell", "yas": "tg-togo-cell"}, "TN": {"tuntel": "tn-tunicell"},
    "TZ": {"yas": "tz-tigo"}, "UZ": {"unitel": "uz-beeline", "beelines": "uz-beeline", "uztelecom": "uz-uzmobile"},
    "AM": {"armenia telecom": "am-team", "mts vivacell": "am-viva-armenia", "vivacell": "am-viva-armenia"}, "BO": {"nuevatel": "bo-viva"},
    "EC": {"otecel": "ec-movistar"}, "ID": {"h3g cp": "id-3", "h3g": "id-3"},
    "IS": {"simmin": "is-siminn", "vodafone": "is-syn"}, "KZ": {"tele 2": "kz-tele2-kz", "tele2": "kz-tele2-kz"}, "NE": {"celtel": "ne-airtel"},
    "PL": {"p4": "pl-play"}, "UA": {"astelit": "ua-lifecell"}, "VN": {"vnpt": "vn-vinaphone"},
    "VG": {"cable and wireless bvi ltd": "vg-flow", "cable wireless bvi ltd": "vg-flow"},
    "MA": {"maroc telecom": "ma-iam"}, "MT": {"gomobile": "mt-go"},
    "MU": {"cellplus": "mu-my-t"}, "MY": {"ytl": "my-yes"}, "TW": {"fet": "tw-fareastone"},
    "KR": {"kt": "kr-olleh", "ktf": "kr-olleh", "sk": "kr-sktelecom", "kt corporation": "kr-olleh", "olleh": "kr-olleh"},
    "AE": {"etisalat": "ae-etisalat", "e": "ae-etisalat", "etisalat by e": "ae-etisalat"},
}


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", "").replace("+", " plus ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


LEGAL = {"sh", "dooel", "doo", "ad", "d", "o", "pvt", "sam", "ohg", "kg", "hizmetleri", "iletisim", "sas", "srl",
         "sarl", "spa", "ltda", "cv", "c", "v", "de", "p", "l", "nv", "authority", "corporation", "operator", "services"}


def words(s, cc=None):
    w = [SYN.get(x, x) for x in norm(s).split()]
    drop = STOP | LEGAL | COUNTRY_WORDS.get(cc, set())
    k = [x for x in w if x not in drop]
    return set(k or w)


COUNTRY_WORDS = {}  # cc -> words of the country's names, filled from meta.json in merge()
EXTRA_NAMES = {"CZ": "czech republic czechia", "CI": "cote d ivoire ivory coast", "CG": "congo brazzaville brazaville",
               "GB": "uk united kingdom", "US": "usa", "ZA": "south africa", "KG": "kyrgyzstan kyrgystan",
               "BG": "bulgarie bulgaria", "MK": "makedonija macedonia", "GN": "guinee conakry", "CF": "central african republic",
               "PF": "french polynesia", "SV": "el salvador", "SR": "suriname", "DO": "dominican republic",
               "LK": "sri lanka", "LI": "liechtenstein", "ME": "podgorica montenegro", "RS": "srbija serbia",
               "SI": "slovenije slovenia", "BF": "burkina faso", "LR": "liberia", "LU": "luxembourg", "GE": "georgia",
               "VG": "british virgin islands", "VC": "st vincent grenadines", "KN": "st kitts nevis", "PS": "palestine"}


def match(cc, name, ops):
    """Map network id for a provider-written name, or None."""
    n = norm(name)
    fix = {norm(k): v for k, v in FIX.get(cc, {}).items()}
    if n in fix and fix[n] in ops:
        return fix[n]
    want = words(name, cc)
    hits = {}
    for op, o in ops.items():
        have = words(o["name"], cc) | words(op.split("-", 1)[-1] if "-" in op else op, cc)
        squash = norm(o["name"]).replace(" ", "")
        if n.replace(" ", "") == squash or (squash and squash in want):
            return op
        common = want & have
        if common:
            hits[op] = len(common)
    if not hits:
        return None
    top = max(hits.values())
    best = [op for op, v in hits.items() if v == top]
    return best[0] if len(best) == 1 else None   # a tie is ambiguous: leave it out


def tech_of(t):
    t = ["4G" if x.upper() in ("LTE", "4G+", "LTE-A") else x.upper() for x in (t or [])]
    if "5G" in t:
        return ["4G", "5G"]
    if t and "4G" not in t:
        return ["3G"]          # partner offers only 2G/3G
    return ["4G"]


def entry(cc, e, ops, raw):
    """(networks for the plan file, names that matched nothing) for one collected country."""
    nets, seen, missed = [], set(), []
    for n in e["networks"]:
        if n.get("data") is False:   # voice and text only
            continue
        op = match(cc, n["name"], ops)
        if not op:
            missed.append(f"{cc}: {n['name']}"); continue
        if op in seen:
            continue
        seen.add(op)
        tech = tech_of(n.get("tech"))
        label = {"5G": "4G and 5G", "4G": "4G", "3G": "2G/3G only"}[tech[-1]]
        why = f'Listed as "{n["name"]}" on {e.get("source", raw["provider"])} ({label}; collected {raw["collected"]})'
        if e.get("note"):
            why += f'. {e["note"]}'
        nets.append({"op": op, "tech": tech, "status": "confirmed", "why": why})
    return nets, missed


sig = lambda nets: sorted([n["op"], n["tech"]] for n in nets)
is_auto = lambda e: any("; collected 2" in n.get("why", "") for n in e["networks"])


def refresh(raw, meta, seen):
    """Bring plans/<provider>.json up to date with a freshly collected list.

    seen: {plan id: {cc: signature}} from the last collection, updated in place. An entry is
    rewritten only when the provider's list for that country changed; hand-checked entries
    therefore stay until then. Returns (changed countries, unmatched names)."""
    pid = raw["provider"]
    for cc, c in meta["countries"].items():
        COUNTRY_WORDS[cc] = set(norm(c.get("name", "")).split()) | set(EXTRA_NAMES.get(cc, "").split())
    by_cc = {}
    for op, o in meta["operators"].items():
        by_cc.setdefault(o.get("cc"), {})[op] = o
    pf = ROOT / "plans" / f"{pid}.json"
    plan = json.loads(pf.read_text())
    old = plan["countries"]
    last = seen.get(pid, {})
    now, new, unmatched = {}, {}, []
    for cc, e in sorted(raw["countries"].items()):
        if e.get("roam_better") is False or cc not in by_cc:
            continue
        nets, missed = entry(cc, e, by_cc[cc], raw)
        unmatched += missed
        if not nets:
            continue
        now[cc] = sig(nets)
        keep = cc in old and (now[cc] == sig(old[cc]["networks"]) or
                              (not is_auto(old[cc]) and last.get(cc, now[cc]) == now[cc]))
        new[cc] = old[cc] if keep else {"networks": nets}
    # countries the provider no longer lists are dropped, unless hand-checked and never seen in its list
    for cc, e in old.items():
        if cc not in new and not is_auto(e) and cc not in last:
            new[cc] = e
    if len(new) < 0.85 * len(old):
        raise ValueError(f"{pid}: only {len(new)} countries matched, {len(old)} before; keeping the old list")
    changed = sorted(cc for cc in set(old) | set(new) if old.get(cc) != new.get(cc))
    plan["countries"] = {cc: new[cc] for cc in [*(c for c in old if c in new), *(c for c in new if c not in old)]}
    plan["verified"] = raw["collected"]
    pf.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    seen[pid] = now
    return changed, unmatched
