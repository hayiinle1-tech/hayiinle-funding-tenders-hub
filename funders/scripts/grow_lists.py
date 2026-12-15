#!/usr/bin/env python3
"""Add new funders and refresh counts in funders/base/ from the fresh cache.

New organisations come from d-portal (IATI publishers active in Africa) and
OCHA FTS (humanitarian donors). Existing rows keep their names and types; their
country lists and counts are refreshed when the same name is found again.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_funders as bf  # noqa: E402

UNK = "Unknown / International"
MIN_ACTIVITIES = 3          # a new IATI publisher needs at least this many activities
MIN_USD = 100_000           # a new FTS donor needs at least this much in the period


def guess_type(ref: str) -> str:
    ref = ref or ""
    if ref.startswith("XM-DAC-4") or ref.startswith("XM-OCHA") or ref.startswith("XI-IATI-"):
        return "Multilateral"
    if "-GOV-" in ref or ref.startswith("XM-DAC-") or ref.count("-") == 1:
        return "Government"
    if "-CHC-" in ref or "-NGO-" in ref or "-COH-" in ref:
        return "International NGO"
    return "Other"


def main():
    base, cache = bf.BASE, bf.HERE
    af = json.loads((base / "af.json").read_text())
    so = json.loads((base / "so.json").read_text())
    known_af = {bf.key(r["n"]): r for r in af}
    known_so = {bf.key(r["n"]): r for r in so}

    countries, acts, names = collections.defaultdict(set), collections.Counter(), {}
    p = cache / "dp_country.json"
    if p.exists():
        for r in json.loads(p.read_text()):
            ref, nm, cc = r.get("reporting_ref"), r.get("reporting"), r.get("country_code")
            if not ref or not nm or not cc:
                continue
            names[ref] = nm
            countries[ref].add(cc)
            acts[(ref, cc == "SO")] += int(r.get("count") or 0)

    added_af = added_so = refreshed = 0
    for ref, nm in names.items():
        k = bf.key(nm)
        cs = sorted(countries[ref] - {"SO"})
        in_so = "SO" in countries[ref]
        a_af, a_so = acts[(ref, False)], acts[(ref, True)]
        if cs:
            row = known_af.get(k)
            if row:
                row["c"] = sorted(set(row.get("c", [])) | set(cs))
                row["a"] = max(row.get("a", 0), a_af)
                row["s"] = "Yes" if in_so or row.get("s") == "Yes" else "No"
                refreshed += 1
            elif a_af >= MIN_ACTIVITIES:
                row = {"n": nm, "t": guess_type(ref), "h": UNK, "c": cs, "a": a_af, "u": 0,
                       "s": "Yes" if in_so else "No", "src": "IATI", "w": ""}
                af.append(row); known_af[k] = row; added_af += 1
        if in_so:
            row = known_so.get(k)
            if row:
                row["a"] = max(row.get("a", 0), a_so)
            elif a_so >= MIN_ACTIVITIES:
                row = {"n": nm, "t": guess_type(ref), "h": UNK, "o": cs, "a": a_so, "u": 0,
                       "src": "IATI", "r": "Reporting org"}
                so.append(row); known_so[k] = row; added_so += 1

    for fname, rows, known, is_so in (("fts_africa.json", af, known_af, False), ("fts_som.json", so, known_so, True)):
        p = cache / fname
        if not p.exists():
            continue
        usd, where = collections.Counter(), collections.defaultdict(set)
        to2 = {v: k for k, v in __import__("fetch_sources").ISO3.items()}
        for f in json.loads(p.read_text()):
            for d in f.get("src") or []:
                usd[d] += int(f.get("usd") or 0)
                if f.get("iso") in to2:
                    where[d].add(to2[f["iso"]])
        for donor, total in usd.items():
            k = bf.key(donor)
            row = known.get(k)
            if row:
                row["u"] = max(row.get("u", 0), total)
                if not is_so and where[donor]:
                    row["c"] = sorted(set(row.get("c", [])) | where[donor])
                if "FTS" not in row.get("src", ""):
                    row["src"] = (row.get("src", "") + " + FTS").strip(" +")
            elif total >= MIN_USD:
                new = {"n": donor, "t": "Other", "h": UNK, "a": 0, "u": total, "src": "FTS"}
                if is_so:
                    new.update({"o": [], "r": "Humanitarian donor"})
                    added_so += 1
                else:
                    new.update({"c": sorted(where[donor]), "s": "No", "w": ""})
                    added_af += 1
                rows.append(new); known[k] = new

    (base / "af.json").write_text(json.dumps(af, ensure_ascii=False, separators=(",", ":")))
    (base / "so.json").write_text(json.dumps(so, ensure_ascii=False, separators=(",", ":")))
    print(f"added {added_af} to Africa, {added_so} to Somalia; refreshed {refreshed}")


if __name__ == "__main__":
    main()
