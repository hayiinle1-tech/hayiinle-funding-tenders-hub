#!/usr/bin/env python3
"""Join the Africa and Somalia lists into one file for the site: data/funders.json.

One row per funder. "c" lists the African countries it works in, with SO for
Somalia; "sr" is its role in Somalia; "w" areas of work; "web" official site;
"k" other names; "o" country offices grouped under it.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_funders as bf  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("FUNDERS_OUT", ROOT / "out"))
SITE = Path(os.environ.get("SITE_DATA", ROOT.parent / "data"))
JUNK_ALIAS = re.compile(r"^(UK|USA|US|[A-Z]{2}-[A-Z0-9-]+|Confidential|Kenya|Uganda|Tanzania|Ethiopia|Nigeria|Somalia|Sudan|"
                        r"Germany|France|Netherlands|Canada|Switzerland|Australia|Sweden|Norway|Denmark|Belgium|Italy|"
                        r"Spain|Japan|Ireland|South Africa|Ghana|Malawi|Zambia|Rwanda)$")


def slim(r: dict) -> dict:
    o = {"n": r["n"], "t": r.get("t") or "Other", "h": r.get("h") or "Unknown / International",
         "a": int(r.get("a") or 0), "u": int(r.get("u") or 0), "src": r.get("src") or ""}
    if r.get("w_areas"):
        o["w"] = r["w_areas"]
    aka = [a for a in r.get("aka", []) if not JUNK_ALIAS.match(a)]
    if aka:
        o["k"] = aka
    if r.get("offices"):
        o["o"] = r["offices"]
    if r.get("web"):
        o["web"] = r["web"]
    return o


def main():
    af = [r for r in json.loads((OUT / "af.json").read_text()) if not r.get("unnamed")]
    so = [r for r in json.loads((OUT / "so.json").read_text()) if not r.get("unnamed")]
    rows = {}
    for r in af:
        o = slim(r)
        o["c"] = sorted(set(r.get("c") or []) | ({"SO"} if r.get("s") == "Yes" else set()))
        rows[bf.key(r["n"])] = o
    for r in so:
        k = bf.key(r["n"])
        o = rows.get(k)
        if o is None:
            for a in r.get("aka", []):
                o = rows.get(bf.key(a))
                if o:
                    break
        if o is None:
            o = slim(r)
            o["c"] = sorted(set(r.get("o") or []))
            rows[k] = o
        else:
            o["a"] += int(r.get("a") or 0)
            o["u"] += int(r.get("u") or 0)
            for f in ("w", "k", "o"):
                extra = slim(r).get(f) or []
                if extra:
                    o[f] = list(dict.fromkeys((o.get(f) or []) + extra))
            if not o.get("web") and r.get("web"):
                o["web"] = r["web"]
            if "FTS" in (r.get("src") or "") and "FTS" not in o["src"]:
                o["src"] = (o["src"] + " + FTS").strip(" +")
        o["c"] = sorted(set(o["c"]) | {"SO"})
        if r.get("r"):
            o["sr"] = r["r"]
    out = sorted(rows.values(), key=lambda x: (-len(x["c"]), -x["a"], x["n"]))
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "funders.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    meta = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "funders": len(out),
            "in_somalia": sum("SO" in x["c"] for x in out), "with_areas": sum(bool(x.get("w")) for x in out),
            "with_website": sum(bool(x.get("web")) for x in out)}
    (SITE / "funders_meta.json").write_text(json.dumps(meta))
    print(meta)


if __name__ == "__main__":
    main()
