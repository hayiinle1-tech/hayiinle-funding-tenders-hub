"""Prints what each new tender source returns, so problems can be read in the Actions log."""
import json, re, sys, traceback, urllib.request
sys.path.insert(0, "scraper"); sys.path.insert(0, "scraper/sources")
import common
import ungm, somalijobs, findatender, eutenders, grantsgov  # noqa
#, somalijobs, findatender, eutenders, grantsgov  # noqa

def raw(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": common.USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            b = r.read(); print("   status", r.status, "bytes", len(b)); return b.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        b = e.read()[:600].decode("utf-8", "replace"); print("   HTTP", e.code, b.replace("\n", " ")[:600]); return ""
    except Exception as e:
        print("   ERR", repr(e)[:300]); return ""

cfg = json.load(open("sources.json"))
print("== UNGM search page")
h = raw("https://www.ungm.org/Public/Notice")
print("   has form token:", "__RequestVerificationToken" in h, "| search url mentions:", sorted(set(re.findall(r'/Public/Notice/[A-Za-z]+', h)))[:15])
print("   payload field names seen:", sorted(set(re.findall(r'(?:name|id)="([A-Za-z]+)"', h)))[:60])
for name, mod in [("ungm", ungm), ("somalijobs", somalijobs), ("findatender", findatender), ("eutenders", eutenders), ("grantsgov", grantsgov)]:
    print(f"== {name}")
    c = {**cfg.get("defaults", {}), **cfg["sources"].get(name, {})}
    try:
        out = mod.fetch(c)
        n = out["notices"]; print("   notices:", len(n));
        for x in n[:3]: print("    -", x.get("published"), x.get("deadline"), x.get("title", "")[:90])
    except Exception:
        traceback.print_exc(limit=3)
print("== somalijobs raw")
h = raw("https://somalijobs.com/tenders")
print("   cards:", len(somalijobs.CARD.findall(h)), "| snippet:", re.sub(r"\s+", " ", h[:300]))
print("   tender links:", len(re.findall(r'somalijobs\.com/tenders/[^"]+', h)), re.findall(r'<a [^>]*href="[^"]*tenders/[^"]*"[^>]*>', h)[:2])
print("== grants.gov raw")
print("  ", raw("https://api.grants.gov/v1/api/search2", json.dumps({"keyword": "Somalia", "rows": 5}).encode(), {"Content-Type": "application/json"}, "POST")[:700])
print("== find a tender raw (30 days, first page)")
from datetime import datetime, timedelta, timezone
since = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
t = raw(f"https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?updatedFrom={since}&limit=100")
try: d = json.loads(t); print("   releases:", len(d.get("releases", [])), "next:", bool((d.get("links") or {}).get("next")))
except Exception as e: print("   not json", t[:200])
print("== EU raw")
b, ct = eutenders._multipart({"query": eutenders.QUERY, "languages": ["en"]})
t = raw(eutenders.API.format(q="somalia"), b, {"Content-Type": ct}, "POST")
try: d = json.loads(t); print("   totalResults:", d.get("totalResults"), "results:", len(d.get("results", []))); [print("    -", (r.get("metadata") or {}).get("title"), r.get("url")) for r in d.get("results", [])[:3]]
except Exception: print("   not json", t[:300])
