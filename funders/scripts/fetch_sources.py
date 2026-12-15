#!/usr/bin/env python3
"""Download fresh funder evidence into funders/cache/.

IATI activity counts come from d-portal (q.json), humanitarian flows from
UN OCHA FTS. Runs on GitHub Actions every week. Standard library only.
Each file is written only when its download worked, so a failed source keeps
last week's copy instead of emptying the list.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

CACHE = Path(os.environ.get("FUNDERS_CACHE", Path(__file__).resolve().parent.parent / "cache"))
UA = "hayiinle-funders-hub/1.0 (+https://github.com)"
AFRICA = ("AO BF BI BJ BW CD CF CG CI CM CV DJ DZ EG ER ET GA GH GM GN GQ GW KE KM LR LS LY MA "
          "MG ML MR MU MW MZ NA NE NG RW SC SD SL SN SS ST SZ TD TG TN TZ UG ZA ZM ZW").split()
ISO3 = {"AO": "AGO", "BF": "BFA", "BI": "BDI", "BJ": "BEN", "BW": "BWA", "CD": "COD", "CF": "CAF", "CG": "COG",
        "CI": "CIV", "CM": "CMR", "CV": "CPV", "DJ": "DJI", "DZ": "DZA", "EG": "EGY", "ER": "ERI", "ET": "ETH",
        "GA": "GAB", "GH": "GHA", "GM": "GMB", "GN": "GIN", "GQ": "GNQ", "GW": "GNB", "KE": "KEN", "KM": "COM",
        "LR": "LBR", "LS": "LSO", "LY": "LBY", "MA": "MAR", "MG": "MDG", "ML": "MLI", "MR": "MRT", "MU": "MUS",
        "MW": "MWI", "MZ": "MOZ", "NA": "NAM", "NE": "NER", "NG": "NGA", "RW": "RWA", "SC": "SYC", "SD": "SDN",
        "SL": "SLE", "SN": "SEN", "SS": "SSD", "ST": "STP", "SZ": "SWZ", "TD": "TCD", "TG": "TGO", "TN": "TUN",
        "TZ": "TZA", "UG": "UGA", "ZA": "ZAF", "ZM": "ZMB", "ZW": "ZWE"}
PROTECTION = "15160|15170|15180|15190|15261|15240|16010"


def get_json(url: str, tries: int = 4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"  try {i + 1} failed: {e}", file=sys.stderr)
            time.sleep(5 * (i + 1))
    return None


def dportal(params: dict):
    url = "https://d-portal.org/q.json?" + urllib.parse.urlencode(params, safe="|,")
    d = get_json(url)
    return d.get("rows") if isinstance(d, dict) else None


def save(name: str, rows) -> bool:
    if not rows:
        print(f"{name}: no data, keeping the old copy")
        return False
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    print(f"{name}: {len(rows)} rows")
    return True


def fts(iso3: str, years: str):
    flows, page = [], 1
    while True:
        d = get_json(f"https://api.hpc.tools/v1/public/fts/flow?countryISO3={iso3}&year={years}&limit=1000&page={page}")
        if not d:
            return None if page == 1 else flows
        for f in d.get("data", {}).get("flows", []):
            src = [o.get("name") for o in f.get("sourceObjects", []) if o.get("type") == "Organization" and o.get("name")]
            cl = [o.get("name") for o in f.get("destinationObjects", []) if o.get("type") == "GlobalCluster" and o.get("name")]
            flows.append({"src": src, "cl": cl, "usd": int(f.get("amountUSD") or 0), "iso": iso3})
        nxt = (d.get("meta") or {}).get("nextLink")
        if not nxt:
            return flows
        page += 1


def main():
    africa = "|".join(AFRICA)
    ok = 0
    ok += save("dp_reporting", dportal({"from": "act,sector,country", "country_code": africa,
                                        "select": "reporting_ref,reporting,sector_group,count",
                                        "groupby": "reporting_ref,reporting,sector_group", "limit": "-1"}))
    ok += save("dp_funder", dportal({"from": "act,sector,country", "country_code": africa,
                                     "select": "funder_ref,sector_group,count",
                                     "groupby": "funder_ref,sector_group", "limit": "-1"}))
    ok += save("dp_protect", dportal({"from": "act,sector,country", "country_code": africa, "sector_code": PROTECTION,
                                      "select": "reporting_ref,funder_ref,sector_code,count",
                                      "groupby": "reporting_ref,funder_ref,sector_code", "limit": "-1"}))
    ok += save("dp_country", dportal({"from": "act,country", "country_code": africa + "|SO",
                                      "select": "reporting_ref,reporting,country_code,count",
                                      "groupby": "reporting_ref,reporting,country_code", "limit": "-1"}))
    year = dt.date.today().year
    years = f"{year - 2},{year - 1},{year}"
    som = fts("SOM", years)
    ok += save("fts_som", som)
    rest = []
    for c in AFRICA:
        flows = fts(ISO3[c], years)
        if flows:
            rest += flows
    ok += save("fts_africa", rest)
    print(f"{ok} of 6 sources refreshed")
    if ok == 0:
        sys.exit("No source could be reached")


if __name__ == "__main__":
    main()
