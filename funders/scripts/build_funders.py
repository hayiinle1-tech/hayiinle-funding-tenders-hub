#!/usr/bin/env python3
"""Clean and enrich the funders lists.

Inputs (all in this folder):
  af.json, so.json          current Africa and Somalia funders lists
  dp_reporting.json         IATI (d-portal) activity counts by publisher and sector group, Africa
  dp_funder.json            IATI activity counts by funding organisation code and sector group
  dp_protect.json           IATI counts for protection, gender and human rights sector codes
  fts_som.json              OCHA FTS humanitarian flows to Somalia (donor, cluster)

Outputs:
  out/af.json, out/so.json  one row per funder (duplicates merged, affiliates grouped),
                            with aliases, offices and areas of work
  out/report.json           before and after counts
"""
from __future__ import annotations

import collections
import json
import re
import unicodedata
from pathlib import Path

import os
ROOT = Path(__file__).resolve().parent.parent
HERE = Path(os.environ.get("FUNDERS_CACHE", ROOT / "cache"))
BASE = Path(os.environ.get("FUNDERS_BASE", ROOT / "base"))
OUT = Path(os.environ.get("FUNDERS_OUT", ROOT / "out"))

# ---------------------------------------------------------------- areas of work
AREA_BY_GROUP = {
    **dict.fromkeys(["111", "112", "113", "114"], "Education"),
    **dict.fromkeys(["121", "122", "123", "130"], "Health and nutrition"),
    "140": "Water and sanitation",
    "151": "Governance and civil society",
    "152": "Peace and security",
    "160": "Social protection and jobs",
    **dict.fromkeys(["311", "312", "313", "520"], "Agriculture and food security"),
    **dict.fromkeys(["210", "220", "230", "231", "232", "233", "234", "235", "236"], "Infrastructure and energy"),
    **dict.fromkeys(["240", "250", "320", "321", "322", "323", "331", "332"], "Economic growth and trade"),
    "410": "Environment and climate",
    "430": "Rural and urban development",
    **dict.fromkeys(["720", "730", "740"], "Humanitarian and emergency"),
}
AREA_BY_CLUSTER = {
    "Food Security": "Agriculture and food security", "Agriculture": "Agriculture and food security",
    "Health": "Health and nutrition", "Nutrition": "Health and nutrition",
    "Water Sanitation Hygiene": "Water and sanitation", "Education": "Education",
    "Protection": "Protection, gender and rights", "Protection - Gender-Based Violence": "Protection, gender and rights",
    "Protection - Child Protection": "Protection, gender and rights", "Protection - Mine Action": "Protection, gender and rights",
    "Protection - Housing, Land and Property": "Protection, gender and rights",
    "Emergency Shelter and NFI": "Humanitarian and emergency", "Multipurpose Cash": "Humanitarian and emergency",
    "Camp Coordination / Management": "Humanitarian and emergency", "Logistics": "Humanitarian and emergency",
    "Coordination and support services": "Humanitarian and emergency", "Early Recovery": "Social protection and jobs",
}
ALL_AREAS = ["Education", "Health and nutrition", "Water and sanitation", "Protection, gender and rights",
             "Humanitarian and emergency", "Agriculture and food security", "Governance and civil society",
             "Peace and security", "Social protection and jobs", "Economic growth and trade",
             "Infrastructure and energy", "Environment and climate", "Rural and urban development"]

# ---------------------------------------------------------------- names
STOP = {"the", "of", "for", "and", "inc", "ltd", "limited", "gmbh", "ev", "asbl", "aisbl", "vzw", "a", "de", "du", "la", "le"}


def fold(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def key(s: str) -> str:
    s = fold(s).lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(w for w in s.split() if w not in STOP)


CODE = re.compile(r"^(XM-DAC-\d+|XI-IATI-[\w.-]+|[A-Z]{2}-[A-Z]{2,5}-[\w./-]+|[A-Z]{2}-\d+|[A-Z]{2}-GOV-\d+|\d{5}|"
                  r"[A-Z]{2}-[A-Z0-9]{2,5}-[A-Z]{2}-[A-Z0-9-]+)$")

COUNTRY = {
    "AE": "United Arab Emirates", "AL": "Albania", "AR": "Argentina", "AT": "Austria", "AU": "Australia", "AZ": "Azerbaijan",
    "BD": "Bangladesh", "BE": "Belgium", "BG": "Bulgaria", "BH": "Bahrain", "BR": "Brazil", "CA": "Canada", "CH": "Switzerland",
    "CL": "Chile", "CN": "China", "CY": "Cyprus", "CZ": "Czech Republic", "DE": "Germany", "DK": "Denmark", "EE": "Estonia",
    "EG": "Egypt", "ES": "Spain", "FI": "Finland", "FR": "France", "GB": "United Kingdom", "GR": "Greece", "HR": "Croatia",
    "HU": "Hungary", "ID": "Indonesia", "IE": "Ireland", "IL": "Israel", "IN": "India", "IS": "Iceland", "IT": "Italy",
    "JP": "Japan", "KR": "Korea", "KW": "Kuwait", "KZ": "Kazakhstan", "LI": "Liechtenstein", "LT": "Lithuania", "LU": "Luxembourg",
    "LV": "Latvia", "MA": "Morocco", "MC": "Monaco", "MT": "Malta", "MX": "Mexico", "MY": "Malaysia", "NL": "Netherlands",
    "NO": "Norway", "NZ": "New Zealand", "OM": "Oman", "PH": "Philippines", "PK": "Pakistan", "PL": "Poland", "PT": "Portugal",
    "QA": "Qatar", "RO": "Romania", "RU": "Russia", "SA": "Saudi Arabia", "SE": "Sweden", "SG": "Singapore", "SI": "Slovenia",
    "SK": "Slovakia", "TH": "Thailand", "TR": "Turkey", "US": "United States", "ZA": "South Africa", "KE": "Kenya",
    "NG": "Nigeria", "ET": "Ethiopia", "GY": "Guyana", "LK": "Sri Lanka", "LR": "Liberia", "PE": "Peru", "SO": "Somalia",
    "VC": "Saint Vincent and the Grenadines",
}
DAC_DONOR = {"1": "AT", "2": "BE", "3": "DK", "4": "FR", "5": "DE", "6": "IT", "7": "NL", "8": "NO", "9": "PT", "10": "SE",
             "11": "CH", "12": "GB", "18": "FI", "20": "IS", "21": "IE", "22": "LU", "40": "GR", "50": "ES", "61": "SI",
             "68": "CZ", "69": "SK", "75": "HU", "76": "PL", "82": "EE", "83": "LV", "84": "LT", "301": "CA", "302": "US",
             "701": "JP", "742": "KR", "801": "AU", "820": "NZ"}
DAC_MULTI = {"918": "European Union", "41114": "United Nations Development Programme", "41122": "UNICEF",
             "41140": "World Food Programme", "41301": "Food and Agriculture Organization", "44000": "World Bank",
             "46002": "African Development Bank", "47045": "The Global Fund", "47122": "Gavi, the Vaccine Alliance",
             "41121": "UNHCR", "41119": "United Nations Population Fund", "41143": "World Health Organization",
             "41127": "UN OCHA", "41AAA": "UNOPS", "47066": "International Organization for Migration"}

# curated canonical names: canonical -> variants (matched on key())
CURATED = {
    "World Bank": ["world bank", "ibrd international bank reconstruction development", "international bank reconstruction development",
                   "international development association", "ida international development association", "world bank group"],
    "African Development Bank": ["afdb african development bank", "african development bank group", "african development fund"],
    "UK Foreign, Commonwealth and Development Office (FCDO)": [
        "fcdo foreign commonwealth development office", "uk foreign commonwealth development office", "foreign commonwealth development office",
        "dfid department international development", "uk department international development", "department international development",
        "united kingdom government", "government united kingdom", "united kingdom foreign commonwealth development office"],
    "European Commission": ["ec european commission other", "european commission", "eu commission european communities",
                            "european union", "european commission directorate general international partnerships",
                            "european commission humanitarian aid civil protection", "echo european civil protection humanitarian aid operations",
                            "european commission s civil protection humanitarian aid operations dg echo"],
    "USAID (United States Agency for International Development)": ["usaid united states agency international development",
                                                                  "united states agency international development usaid",
                                                                  "united states agency international development", "usaid"],
    "US Department of State": ["usdos united states department state", "united states department state", "us department state",
                               "department state", "u s department state"],
    "UN OCHA": ["office coordination humanitarian affairs", "un ocha office coordination humanitarian affairs",
                "united nations office coordination humanitarian affairs"],
    "The Global Fund to Fight AIDS, Tuberculosis and Malaria": ["gfatm global fund fight aids tuberculosis malaria",
                                                               "global fund fight aids tuberculosis malaria"],
    "UN Peacebuilding Fund": ["united nations peacebuilding fund", "unpbf united nations peacebuilding fund", "peacebuilding fund"],
    "Green Climate Fund": ["gcf green climate fund", "green climate fund"],
    "Global Environment Facility": ["global environment facility", "gef global environment facility"],
    "Swedish International Development Cooperation Agency (Sida)": ["sida swedish international development cooperation agency",
                                                                    "swedish international development cooperation agency",
                                                                    "sweden swedish international development cooperation agency"],
}
CURATED_KEY = {key(v): c for c, vs in CURATED.items() for v in vs}

# affiliates of one organisation: shown as one funder with several offices
FAMILIES = [
    ("UNICEF national committees", r"unicef national committee|committee for unicef|unicef national committees"),
    ("Save the Children", r"^save the children\b"), ("Action Against Hunger", r"action (?:against|contre (?:la )?) ?(?:hunger|faim)|^accion contra el hambre"),
    ("World Vision", r"^world vision\b"), ("Plan International", r"^plan international\b"),
    ("International Rescue Committee", r"international rescue committee"), ("Concern Worldwide", r"^concern worldwide\b"),
    ("Near East Foundation", r"^near east foundation\b"), ("ActionAid", r"^action ?aid\b"), ("Oxfam", r"^oxfam\b"),
    ("CARE International", r"^care (?:international|usa|uk|deutschland|france|nederland|danmark|norge|österreich|osterreich|canada|australia)\b|^care$"),
    ("Médecins Sans Frontières", r"medecins sans frontieres|doctors without borders|artsen zonder grenzen|arzte ohne grenzen"),
    ("Médecins du Monde", r"medecins du monde|medicos del mundo|medicos do mundo|doctors of the world"),
    ("Islamic Relief", r"^islamic relief\b"), ("Mercy Corps", r"^mercy corps\b"), ("Christian Aid", r"^christian aid\b"),
    ("Tearfund", r"^tearfund\b"), ("Handicap International / Humanity & Inclusion", r"handicap international|humanity (?:and|&) inclusion"),
    ("Welthungerhilfe", r"welthungerhilfe"), ("Caritas", r"^caritas\b"), ("SOS Children's Villages", r"sos children|sos kinderdorf|sos-kinderdorf"),
    ("Habitat for Humanity", r"habitat for humanity"), ("Terre des Hommes", r"terre des hommes"),
]


def canonical(name: str, code_names: dict) -> tuple[str, list[str], bool]:
    """Return (display name, aliases, resolved_from_code)."""
    n = re.sub(r"\s+", " ", name).strip()
    aliases, from_code = [], False
    if CODE.match(n):
        m = re.match(r"XM-DAC-(\d+)$", n)
        g = re.match(r"([A-Z]{2})-(?:GOV-)?1$", n) or re.match(r"([A-Z]{2})-\d+$", n)
        if m and m.group(1) in DAC_DONOR:
            resolved = f"Government of {COUNTRY[DAC_DONOR[m.group(1)]]}"
        elif m and m.group(1) in DAC_MULTI:
            resolved = DAC_MULTI[m.group(1)]
        elif g and g.group(1) in COUNTRY:
            resolved = f"Government of {COUNTRY[g.group(1)]}"
        else:
            resolved = code_names.get(n) or code_names.get(n.replace("-", "")) or ""
        if resolved:
            aliases.append(n)
            n, from_code = resolved, True
    m = re.match(r"^(.*\S)\s*\(([A-Za-z][A-Za-z&. -]{1,12})\)$", n)       # "Name (ACR)"
    if m:
        n, acr = m.group(1), m.group(2)
        aliases.append(acr)
    words = n.split()
    if len(words) >= 3 and re.fullmatch(r"[A-Z][A-Za-z]{1,7}", words[0]) and words[0].isupper() \
            and words[1][:1].upper() == words[0][0] and words[0].lower() not in ("care", "unicef", "usaid"):
        aliases.append(words[0])                                         # "UNDP United Nations Development Programme"
        n = " ".join(words[1:])
    m = re.match(r"^([A-Z][\w .'-]+), Government of$", n)               # "Austria, Government of"
    if m:
        n = f"Government of {m.group(1)}"
    n = re.sub(r"\s+-\s+", " - ", n)
    if n.isupper() and len(n) > 6 and not CODE.match(n):
        n = n.title()
    cur = CURATED_KEY.get(key(n))
    if cur:
        if cur != n:
            aliases.append(n)
        n = cur
    return n, aliases, from_code


KNOWN_REFS = [  # (pattern on folded lower-case name, IATI refs)
    (r"usaid|agency for international development", ["US-GOV-1"]), (r"department of state", ["US-GOV-11"]),
    (r"sweden|swedish international development|\bsida\b", ["SE-0", "XM-DAC-10"]), (r"swiss agency|\bsdc\b", ["CH-4"]),
    (r"irish aid|ireland.*foreign affairs|government of ireland", ["XM-DAC-21-1"]),
    (r"economic cooperation and development|\bbmz\b", ["DE-1"]), (r"germany.*federal foreign office|auswartiges", ["XM-DAC-5-7"]),
    (r"agence francaise|\bafd\b", ["FR-3"]), (r"denmark.*foreign|danida", ["XM-DAC-3-1"]), (r"finland.*foreign", ["FI-3"]),
    (r"norad|norwegian agency for development", ["NO-BRC-971277882"]), (r"netherlands.*foreign affairs", ["XM-DAC-7"]),
    (r"global affairs canada|foreign affairs, trade and development canada|government of canada", ["CA-3"]),
    (r"australia.*foreign affairs|australia aid|government of australia", ["AU-5"]),
    (r"japan international cooperation|\bjica\b", ["XM-DAC-701-8"]), (r"gates foundation", ["DAC-1601"]),
    (r"european commission|european union", ["XI-IATI-EC_INTPA", "XI-IATI-EC_ECHO"]),
    (r"italian agency for (?:development )?cooperation|\baics\b", ["XM-DAC-6-4"]),
    (r"world health organization", ["XM-DAC-928"]), (r"enabel|belgian development agency", ["BE-BCE_KBO-0264814354"]),
    (r"king salman", ["XM-OCHA-HPC6770"]), (r"islamic development bank", ["XM-DAC-46025"]),
    (r"foreign, commonwealth|department for international development", ["GB-GOV-1"]),
    (r"central emergency response fund|\bcerf\b", ["XM-OCHA-CERF"]), (r"country based pooled fund|somalia humanitarian fund", ["XM-OCHA-CBPF"]),
    (r"food and agriculture organization", ["XM-DAC-41301"]), (r"african development foundation", ["US-GOV-13"]),
    (r"international development research centre", ["XM-DAC-301-2"]), (r"health and human services", ["US-GOV-14"]),
    (r"department of defense", ["US-GOV-7"]), (r"peace corp", ["US-GOV-10"]), (r"department of (?:the )?interior", ["US-GOV-9"]),
    (r"united states department of agriculture", ["US-GOV-2"]), (r"france.*europe and foreign affairs|\bmaedi\b", ["FR-6"]),
    (r"global environment facility|gef secretariat", ["XI-BRIDGE-6385676864"]), (r"ministry of foreign affairs (?:of|in) japan", ["XM-DAC-701-2"]),
    (r"^government of germany$", ["DE-1", "XM-DAC-5-7"]), (r"international finance corporation", ["XM-DAC-903"]),
]


def family_of(name: str) -> str | None:
    k = fold(name).lower()
    for fam, pat in FAMILIES:
        if re.search(pat, k):
            return fam
    return None


# ---------------------------------------------------------------- area evidence
def load_evidence():
    rep = json.loads((HERE / "dp_reporting.json").read_text())
    fun = json.loads((HERE / "dp_funder.json").read_text())
    pro = json.loads((HERE / "dp_protect.json").read_text())
    fts = json.loads((HERE / "fts_som.json").read_text())
    if (HERE / "fts_africa.json").exists():
        fts += json.loads((HERE / "fts_africa.json").read_text())
    code_names, by_ref, by_name = {}, collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for r in rep:
        if not r.get("reporting_ref") or not r.get("sector_group"):
            continue
        code_names.setdefault(r["reporting_ref"], r.get("reporting") or "")
        area = AREA_BY_GROUP.get(r["sector_group"])
        if area:
            by_ref[r["reporting_ref"]][area] += int(r["count"])
            by_name[key(r.get("reporting") or "")][area] += int(r["count"])
    for r in fun:
        area = AREA_BY_GROUP.get(r.get("sector_group") or "")
        if r.get("funder_ref") and area:
            by_ref[r["funder_ref"]][area] += int(r["count"])
    for r in pro:
        for ref in {r.get("reporting_ref"), r.get("funder_ref")} - {None}:
            by_ref[ref]["Protection, gender and rights"] += int(r["count"])
    fts_by_name = collections.defaultdict(collections.Counter)
    for f in fts:
        for donor in f["src"]:
            for cl in f["cl"]:
                area = AREA_BY_CLUSTER.get(cl)
                if area:
                    fts_by_name[key(donor)][area] += 1
            fts_by_name[key(donor)]["Humanitarian and emergency"] += 1
    name_refs = collections.defaultdict(set)
    for ref, nm in code_names.items():
        name_refs[key(nm)].add(ref)
    return code_names, by_ref, by_name, fts_by_name, name_refs


def pick_areas(counter: collections.Counter) -> list[str]:
    total = sum(counter.values())
    if not total:
        return []
    ranked = [a for a, c in counter.most_common() if c >= 2 and c / total >= 0.05]
    return ranked[:6] or [counter.most_common(1)[0][0]]


# ---------------------------------------------------------------- merge
def merge_rows(rows: list[dict], list_name: str, ev) -> list[dict]:
    code_names, by_ref, by_name, fts_by_name, name_refs = ev
    clist = "c" if list_name == "af" else "o"
    groups: dict[str, dict] = {}
    for r in rows:
        disp, aliases, from_code = canonical(r["n"], code_names)
        fam = family_of(disp)
        gkey = f"family:{fam}" if fam else key(disp)
        g = groups.setdefault(gkey, {"n": fam or disp, "members": [], "aliases": set(), "family": bool(fam)})
        g["members"].append({**r, "_disp": disp, "_code": from_code})
        g["aliases"].update(a for a in aliases + [r["n"]] if a != g["n"])
    out = []
    for g in groups.values():
        ms = g["members"]
        lead = max(ms, key=lambda m: m.get("a", 0))
        homes = collections.Counter(m["h"] for m in ms if m["h"] and not m["h"].startswith("Unknown"))
        row = {
            "n": g["n"], "t": lead["t"],
            "h": homes.most_common(1)[0][0] if homes else lead["h"],
            clist: sorted({c for m in ms for c in m.get(clist, [])}),
            "a": sum(m.get("a", 0) for m in ms), "u": sum(m.get("u", 0) for m in ms),
            "src": "; ".join(sorted({s.strip() for m in ms for s in re.split(r";", m.get("src", "")) if s.strip()})),
        }
        if "s" in lead:
            row["s"] = "Yes" if any(m.get("s") == "Yes" for m in ms) else "No"
        if "r" in lead:
            row["r"] = "; ".join(sorted({x.strip() for m in ms for x in m.get("r", "").split(";") if x.strip()}))
        if "w" in lead:
            row["w"] = next((m["w"] for m in ms if m.get("w")), "")
        if g["family"]:
            row["offices"] = sorted({f"{m['_disp']} ({m['h']})" if not m["h"].startswith("Unknown") else m["_disp"] for m in ms})
        aliases = sorted(a for a in g["aliases"] if key(a) != key(g["n"]))
        if aliases:
            row["aka"] = aliases[:12]
        # areas of work
        counter = collections.Counter()
        names = {key(g["n"])} | {key(m["_disp"]) for m in ms} | {key(m["n"]) for m in ms} | {key(a) for a in g["aliases"]}
        refs = {m["n"] for m in ms if CODE.match(m["n"])} | {ref for nm in names for ref in name_refs.get(nm, ())}
        folded = " | ".join(fold(x).lower() for x in [g["n"]] + [m["n"] for m in ms] + list(g["aliases"]))
        for pat, rs in KNOWN_REFS:
            if re.search(pat, folded):
                refs.update(rs)
        # also try names without a leading "Country - " and without "(ACR)"
        for x in [g["n"]] + [m["n"] for m in ms]:
            y = re.sub(r"\(.*?\)", "", re.sub(r"^[A-Z][\w .']+ - ", "", x))
            refs.update(name_refs.get(key(y), ()))
            names.add(key(y))
        for ref in refs:
            counter.update(by_ref.get(ref, {}))
        for nm in names:
            counter.update(by_name.get(nm, {}))
            if list_name == "so":
                counter.update(fts_by_name.get(nm, {}))
        row["w_areas"] = pick_areas(counter)
        row["unnamed"] = all(CODE.match(m["n"]) and not m["_code"] for m in ms)
        out.append(row)
    out.sort(key=lambda r: (-r["a"], r["n"]))
    return out


def main():
    OUT.mkdir(exist_ok=True)
    ev = load_evidence()
    report = {}
    for name in ("af", "so"):
        rows = json.loads((BASE / f"{name}.json").read_text())
        merged = merge_rows(rows, name, ev)
        (OUT / f"{name}.json").write_text(json.dumps(merged, ensure_ascii=False, separators=(",", ":")))
        report[name] = {
            "before": len(rows), "after": len(merged),
            "merged_duplicates": sum(1 for r in merged if r.get("aka") and not r.get("offices")),
            "families": sum(1 for r in merged if r.get("offices")),
            "offices_grouped": sum(len(r["offices"]) for r in merged if r.get("offices")),
            "codes_resolved": sum(1 for r in rows if CODE.match(r["n"])) - sum(1 for r in merged if r["unnamed"]),
            "still_unnamed": sum(1 for r in merged if r["unnamed"]),
            "with_areas": sum(1 for r in merged if r["w_areas"]),
            "areas": collections.Counter(a for r in merged for a in r["w_areas"]).most_common(),
        }
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
