"""Probe round 4 (test branch only): UNGM with both token headers; Somali Jobs list request as its page makes it."""
import http.cookiejar, json, re, sys, urllib.parse, urllib.request, urllib.error
sys.path.insert(0, "scraper"); sys.path.insert(0, "scraper/sources")
from common import USER_AGENT
cfg = json.load(open("sources.json"))
print("== ungm")
import ungm
try:
    ns = ungm.fetch({**cfg.get("defaults", {}), **cfg["sources"]["ungm"]})["notices"]
    print("   notices:", len(ns))
    for n in ns[:6]: print("   -", n["deadline"], "|", n["organization"][:20], "|", n["title"][:90])
except Exception as e:
    print("   FAILED:", e)
print("== somalijobs page tokens")
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
page = op.open(urllib.request.Request("https://somalijobs.com/tenders", headers={"User-Agent": USER_AGENT}), timeout=60).read().decode("utf-8", "replace")
for m in re.findall(r'(?:api_token|csrf)[^\n]{0,80}', page, re.I)[:6]: print("   tok line:", re.sub(r'([A-Za-z0-9_-]{6})[A-Za-z0-9_-]{10,}', r'\1…', m))
print("   sortby:", re.findall(r'<option[^>]*value="([^"]*)"', page[page.find('id="sortby"'):page.find('id="sortby"') + 800])[:6])
tok = re.search(r'api_token\s*=\s*["\']([^"\']+)', page)
data = urllib.parse.urlencode({"page": 1, "filter_locations": "[]", "filter_dateposted": "[]", "filter_search": "", "sortby": ""}).encode()
h = {"User-Agent": USER_AGENT, "Referer": "https://somalijobs.com/tenders", "X-Requested-With": "XMLHttpRequest",
     "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "Accept": "*/*"}
if tok: h["CSRF-Token"] = tok.group(1)
try:
    b = op.open(urllib.request.Request("https://somalijobs.com/tenders/fetch/", data=data, headers=h), timeout=60).read().decode("utf-8", "replace")
    print("   fetch bytes", len(b), "| tender links", len(re.findall(r'/tenders/[a-z0-9-]+/\d+/', b)))
    print("   head:", re.sub(r"\s+", " ", b)[:1800])
except urllib.error.HTTPError as e:
    print("   fetch HTTP", e.code, e.read()[:300])
