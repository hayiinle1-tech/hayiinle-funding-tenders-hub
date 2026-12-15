#!/usr/bin/env python3
"""Add each funder's official website, from Wikidata's "official website" (P856).

funders/websites_checked.json holds sites already confirmed; those always win.
For the rest, a website is kept only when the funder's exact name matches a
Wikidata organisation (or country) and every match points to the same domain.
Anything unclear stays blank rather than guessed.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("FUNDERS_OUT", ROOT / "out"))
CACHE_FILE = ROOT / "cache" / "websites_wikidata.json"
UA = "hayiinle-funders-hub/1.0 (+https://github.com)"
QUERY = """SELECT ?name ?w WHERE {
 VALUES ?name { %s }
 ?item rdfs:label|skos:altLabel ?name ; wdt:P856 ?w .
 FILTER NOT EXISTS { ?item wdt:P31 wd:Q5 }
 { ?item wdt:P31/wdt:P279* wd:Q43229 } UNION { ?item wdt:P31/wdt:P279* wd:Q6256 } UNION { ?item wdt:P31 wd:Q3624078 }
}"""


def domain(u: str) -> str:
    h = urllib.parse.urlparse(u).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def lookup(names: list[str]) -> dict[str, str] | None:
    vals = " ".join('"%s"@en' % n.replace("\\", "").replace('"', "") for n in names)
    data = urllib.parse.urlencode({"query": QUERY % vals, "format": "json"}).encode()
    for i in range(4):
        try:
            req = urllib.request.Request("https://query.wikidata.org/sparql", data=data,
                                         headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                rows = json.loads(r.read())["results"]["bindings"]
            break
        except Exception as e:  # noqa: BLE001
            print(f"  wikidata try {i + 1}: {e}", file=sys.stderr)
            time.sleep(10 * (i + 1))
    else:
        return None
    found: dict[str, set] = {}
    for b in rows:
        found.setdefault(b["name"]["value"], set()).add(b["w"]["value"])
    out = {}
    for n, urls in found.items():
        if len({domain(u) for u in urls}) == 1:      # one clear answer only
            out[n] = sorted(urls, key=len)[0]
    return out


def main():
    checked = json.loads((ROOT / "websites_checked.json").read_text())
    cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
    files = [OUT / "af.json", OUT / "so.json"]
    lists = [json.loads(f.read_text()) for f in files]
    todo = sorted({r["n"] for rows in lists for r in rows if r["n"] not in checked and r["n"] not in cache
                   and not r.get("unnamed")})
    for i in range(0, len(todo), 80):
        chunk = todo[i:i + 80]
        got = lookup(chunk)
        if got is None:
            continue
        for n in chunk:
            cache[n] = got.get(n, "")
        time.sleep(2)
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
    for f, rows in zip(files, lists):
        n_web = 0
        for r in rows:
            r["web"] = checked.get(r["n"]) or cache.get(r["n"]) or ""
            if not r["web"]:
                for a in r.get("aka", []):
                    if checked.get(a) or cache.get(a):
                        r["web"] = checked.get(a) or cache.get(a)
                        break
            n_web += bool(r["web"])
        f.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
        print(f"{f.name}: {n_web} of {len(rows)} have a website")


if __name__ == "__main__":
    main()
