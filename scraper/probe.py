"""Probe round 2 (test branch only): find why each tender source returns nothing."""
import http.cookiejar, json, re, sys, urllib.request, urllib.error, uuid
from datetime import date, timedelta
sys.path.insert(0, "scraper"); sys.path.insert(0, "scraper/sources")
from common import USER_AGENT, SOMALI_PLACES

jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

def go(url, data=None, headers=None, show=400):
    h = {"User-Agent": USER_AGENT, "Accept": "*/*"}; h.update(headers or {})
    try:
        with op.open(urllib.request.Request(url, data=data, headers=h, method="POST" if data else "GET"), timeout=60) as r:
            b = r.read(); print("   status", r.status, "bytes", len(b)); return b.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        b = e.read().decode("utf-8", "replace"); print("   HTTP", e.code, re.sub(r"\s+", " ", b)[:show]); return ""

print("== UNGM with page token and cookie")
page = go("https://www.ungm.org/Public/Notice")
tok = re.search(r'name="__RequestVerificationToken"[^>]*value="([^"]+)"', page)
print("   token found:", bool(tok), "| cookies:", [c.name for c in jar])
for m in re.findall(r'(?:url|href|action)\s*[:=]\s*["\']([^"\']*Notice[^"\']*)["\']', page)[:15]:
    print("   ref:", m)
payload = {"PageIndex": 0, "PageSize": 15, "Title": "", "Description": "", "Reference": "", "PublishedFrom": "",
           "PublishedTo": "", "DeadlineFrom": "", "DeadlineTo": "", "Countries": ["2480"], "Agencies": [], "UNSPSCs": [],
           "NoticeTypes": [], "SortField": "Deadline", "SortAscending": True, "isPicker": False, "IsSustainable": False,
           "IsActive": True, "NoticeDisplayType": None, "NoticeSearchTotalLabelId": "noticeSearchTotal", "TypeOfCompetitions": []}
hdr = {"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest", "Referer": "https://www.ungm.org/Public/Notice"}
if tok: hdr["__RequestVerificationToken"] = tok.group(1); hdr["RequestVerificationToken"] = tok.group(1)
html = go("https://www.ungm.org/Public/Notice/Search", json.dumps(payload).encode(), hdr, show=1500)
print("   rows:", len(re.findall(r'data-noticeid="\d+"', html)))
for t in re.findall(r'class="ungm-title[^"]*">\s*(.*?)\s*</span>', html, re.S)[:5]: print("   -", t[:120])

print("== Somali Jobs raw page structure")
sj = go("https://somalijobs.com/tenders")
print("   /tenders/ hrefs:", len(re.findall(r'/tenders/[a-z0-9-]+/\d+/', sj)))
print("   scripts:", re.findall(r'<script[^>]*src="([^"]+)"', sj)[:12])
print("   api mentions:", sorted(set(re.findall(r'["\'](/?api/[^"\']{0,80}|https?://[^"\']*api[^"\']{0,80})["\']', sj)))[:12])
print("   __NEXT_DATA__/json blobs:", [m[:60] for m in re.findall(r'<script[^>]*type="application/(?:json|ld\+json)"[^>]*>(.{0,200})', sj, re.S)][:4])
body = re.sub(r"<script.*?</script>|<style.*?</style>", "", sj, flags=re.S)
print("   visible text:", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))[:700])

print("== EU search variants")
def eu(text, query):
    b = uuid.uuid4().hex
    parts = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="blob"\r\nContent-Type: application/json\r\n\r\n{json.dumps(v)}\r\n'
                    for k, v in {"query": query, "languages": ["en"]}.items() if v is not None) + f"--{b}--\r\n"
    url = f"https://api.tech.ec.europa.eu/search-api/prod/rest/search?apiKey=SEDIA&text={text}&pageSize=50&pageNumber=1"
    raw = go(url, parts.encode(), {"Content-Type": f"multipart/form-data; boundary={b}", "Accept": "application/json"})
    try: d = json.loads(raw)
    except Exception: print("   not json:", raw[:300]); return
    res = d.get("results", [])
    print(f"   text={text} q={json.dumps(query)[:120]} total={d.get('totalResults')} got={len(res)}")
    for r in res[:6]:
        m = r.get("metadata") or {}
        f = lambda k: (m.get(k) or [""])[0] if isinstance(m.get(k), list) else m.get(k)
        print("     -", f("type"), f("status"), f("deadlineDate"), (f("title") or r.get("summary") or "")[:90], "|", (r.get("url") or "")[:90])
eu("somalia", None)
eu("somalia", {"bool": {"must": [{"terms": {"status": ["31094501", "31094502"]}}]}})
eu("somalia", {"bool": {"must": [{"terms": {"type": ["0", "1", "2", "8"]}}]}})
eu("*", {"bool": {"must": [{"terms": {"type": ["1", "2", "8"]}}, {"terms": {"status": ["31094501", "31094502"]}}]}})

print("== Find a Tender, 30 days")
url = f"https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?updatedFrom={(date.today()-timedelta(days=30)).isoformat()}T00:00:00&limit=100"
pages = hits = rel = 0
while url and pages < 120:
    raw = go(url); pages += 1
    if not raw: break
    d = json.loads(raw); rs = d.get("releases", []); rel += len(rs)
    for r in rs:
        s = json.dumps(r)
        if SOMALI_PLACES.search(s):
            hits += 1; t = r.get("tender", {}); print("   hit:", r.get("date", "")[:10], (t.get("title") or "")[:100], "| status", t.get("status"))
    url = (d.get("links") or {}).get("next")
print(f"   pages {pages} releases {rel} somalia hits {hits}")

print("== Grants.gov variants")
for kw in ["Somalia", "Somali", "Horn of Africa", "East Africa"]:
    raw = go("https://api.grants.gov/v1/api/search2", json.dumps({"keyword": kw, "oppStatuses": "forecasted|posted", "rows": 5}).encode(), {"Content-Type": "application/json"})
    try: d = json.loads(raw)["data"]; print(f"   {kw}: open hits {d.get('hitCount')}", [h.get("title", "")[:70] for h in d.get("oppHits", [])[:3]])
    except Exception as e: print("   ", kw, e)
