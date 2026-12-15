"""Probe round 5 (test branch only): the fixed Somali Jobs source."""
import json, sys
sys.path.insert(0, "scraper"); sys.path.insert(0, "scraper/sources")
cfg = json.load(open("sources.json"))
import somalijobs
ns = somalijobs.fetch({**cfg.get("defaults", {}), **cfg["sources"]["somalijobs"]})["notices"]
print("== somalijobs notices:", len(ns), "| with deadline:", sum(1 for n in ns if n["deadline"]))
for n in ns[:8]: print("   -", n["published"], n["deadline"], "|", n["organization"][:25], "|", n["title"][:80], "|", n["url"][:60])
