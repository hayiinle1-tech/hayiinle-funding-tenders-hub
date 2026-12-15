"""Probe round 3 (test branch only): run the fixed sources and look at how Somali Jobs loads its list."""
import json, re, sys, urllib.request, urllib.error
sys.path.insert(0, "scraper"); sys.path.insert(0, "scraper/sources")
from common import USER_AGENT
cfg = json.load(open("sources.json"))
for name in ["ungm", "eutenders", "grantsgov"]:
    print("==", name)
    mod = __import__(name)
    try:
        out = mod.fetch({**cfg.get("defaults", {}), **cfg["sources"][name]})
        ns = out["notices"]; print("   notices:", len(ns))
        for n in ns[:8]: print("   -", n.get("deadline"), "|", n.get("organization", "")[:25], "|", n["title"][:90], "|", n["url"][:70])
    except Exception as e:
        print("   FAILED:", e)

def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}), timeout=60) as r:
            b = r.read().decode("utf-8", "replace"); print("   ", url, r.status, len(b)); return b
    except urllib.error.HTTPError as e:
        print("   ", url, "HTTP", e.code); return ""
print("== Somali Jobs listing script")
js = get("https://somalijobs.com/v3/src/editing-js/tenders/listing.js")
for m in sorted(set(re.findall(r'["\'`]([^"\'`\s]*(?:/api|ajax|fetch|load|tenders)[^"\'`\s]*)["\'`]', js)))[:30]: print("   str:", m)
for m in re.findall(r'(?:\$\.(?:ajax|get|post|getJSON)|fetch)\s*\(([^;]{0,300})', js)[:8]: print("   call:", re.sub(r"\s+", " ", m)[:300])
main = get("https://somalijobs.com/v3/src/editing-js/main.js")
for m in sorted(set(re.findall(r'["\'`]([^"\'`\s]*(?:/api|ajax)[^"\'`\s]*)["\'`]', main)))[:20]: print("   main str:", m)
print("== Somali Jobs sitemap")
sm = get("https://somalijobs.com/sitemap.xml")
print("   locs:", re.findall(r"<loc>([^<]+)</loc>", sm)[:10])
