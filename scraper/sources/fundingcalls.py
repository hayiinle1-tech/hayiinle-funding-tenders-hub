"""Open funding calls from grant-listing websites and donor portals.

Every source below is read with a free public feed, API or plain web page (no login,
no key). Each call is tagged with the African countries it names. Two outputs:

  * calls that name Somalia (or Somaliland, Mogadishu...) become notices on the
    Somalia projects & tenders tracker, like every other source;
  * every open call that names an African country, Africa as a whole, or is open to
    applicants worldwide goes to data/calls.json, shown on the funders finder page
    under "Open funding calls".

Source types (set "type" on each entry in sources.json -> fundingcalls.sources):
  rss       any RSS/Atom feed. "must" = words an item needs (e.g. grant, fund) to count
  unpp      UN Partner Portal public list of open calls for expression of interest
  govuk     GOV.UK international development funding finder (FCDO and other UK departments)
  grantsgov US Grants.gov search API, by keyword
  eu        EU Funding & Tenders portal search API, by keyword
  ngofinder ngofinder.co.za open calls list (South Africa)
  page      one programme page (a standing fund, award or challenge); the page is read
            on every run and the entry is kept while the page loads
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from html import unescape
import urllib.parse
from pathlib import Path

from common import SOMALI_PLACES, clean, get_json, http_get, http_post, iso_date, log

ROOT = Path(__file__).resolve().parent.parent.parent
DATA = ROOT / "data"

AFRICA = {
    "DZ": "Algeria", "AO": "Angola", "BJ": "Benin", "BW": "Botswana", "BF": "Burkina Faso", "BI": "Burundi",
    "CV": "Cabo Verde|Cape Verde", "CM": "Cameroon", "CF": "Central African Republic", "TD": "Chad",
    "KM": "Comoros", "CG": "Republic of (?:the )?Congo|Congo-Brazzaville|Congo Brazzaville",
    "CD": "Democratic Republic of (?:the )?Congo|DR Congo|DRC", "CI": "C[oô]te d.Ivoire|Ivory Coast",
    "DJ": "Djibouti", "EG": "Egypt", "GQ": "Equatorial Guinea", "ER": "Eritrea", "SZ": "Eswatini|Swaziland",
    "ET": "Ethiopia", "GA": "Gabon", "GM": "Gambia", "GH": "Ghana", "GN": "Guinea(?!-Bissau| Bissau)",
    "GW": "Guinea-Bissau|Guinea Bissau", "KE": "Kenya", "LS": "Lesotho", "LR": "Liberia", "LY": "Libya",
    "MG": "Madagascar", "MW": "Malawi", "ML": "Mali", "MR": "Mauritania", "MU": "Mauritius", "MA": "Morocco",
    "MZ": "Mozambique", "NA": "Namibia", "NE": "Niger(?!ia)", "NG": "Nigeria", "RW": "Rwanda",
    "ST": "S[aã]o Tom[eé]", "SN": "Senegal", "SC": "Seychelles", "SL": "Sierra Leone",
    "SO": "Somalia|Somaliland|Mogadishu|Puntland|Jubaland|Hargeisa", "ZA": "South Africa",
    "SS": "South Sudan", "SD": "(?<!South )Sudan", "TZ": "Tanzania", "TG": "Togo", "TN": "Tunisia",
    "UG": "Uganda", "ZM": "Zambia", "ZW": "Zimbabwe",
}
_COUNTRY_RE = {cc: re.compile(rf"\b(?:{pat})\b", re.I) for cc, pat in AFRICA.items()}
# GOV.UK finder uses lower-case slugs such as "south-sudan"
_SLUG = {re.sub(r"[^a-z]+", "-", v.split("|")[0].lower()).strip("-"): k for k, v in AFRICA.items()}
_SLUG.update({"cote-d-ivoire": "CI", "democratic-republic-of-the-congo": "CD", "congo": "CG", "the-gambia": "GM"})
AFRICA_WORDS = re.compile(r"\b(africa|african|sub-saharan|pan-african|sahel|horn of africa|east africa|west africa|"
                          r"igad|ecowas|sadc|eac|african union)\b", re.I)
GLOBAL_WORDS = re.compile(r"\b(worldwide|all countries|any country|global(?:ly)? open|open globally|international applicants|"
                          r"developing countries|low- and middle-income|low and middle income|lmics?|global south|"
                          r"global call|global challenge|all nationalities|eligible countries)\b", re.I)
FUND_WORDS = re.compile(r"\b(grants?|fund|funds|funding|call for (?:proposals|applications|concept notes|expressions? of interest)|"
                        r"rfp|request for proposals|award|awards|prize|challenge|fellowship|accelerator|seed|"
                        r"sub-grants?|small grants|expression of interest)\b", re.I)
_DEADLINE = re.compile(r"(?:deadline|closing date|closes?|apply by|applications? (?:close|due)|submission[^.]{0,30}?"
                       r"(?:by|before|on)|due date|(?:proposals|applications|interest|submissions|bids) by|apply before)[^0-9A-Za-z]{0,12}(?:is|on|:)?\s*"
                       r"(\d{1,2}(?:st|nd|rd|th)?[ -](?:\w{3,9})[ -,]*\d{4}|\w{3,9} \d{1,2}(?:st|nd|rd|th)?,? \d{4}|\d{4}-\d{2}-\d{2})", re.I)
_AMOUNT = re.compile(r"((?:US\$|USD|\$|€|EUR|£|GBP|R)\s?\d[\d,.]*(?:\s?(?:million|m|k|bn|billion))?)", re.I)


def countries_in(text: str) -> list[str]:
    return sorted(cc for cc, rx in _COUNTRY_RE.items() if rx.search(text or ""))


def scope_of(text: str, countries: list[str], default: str = "") -> str:
    if "SO" in countries:
        return "Somalia"
    if countries:
        return "Named African countries"
    if AFRICA_WORDS.search(text or ""):
        return "Africa-wide"
    if GLOBAL_WORDS.search(text or ""):
        return "Open worldwide"
    return default


def guess_deadline(text: str) -> str | None:
    found = []
    for m in _DEADLINE.finditer(text or ""):  # e.g. EOI by one date, full proposals by a later one: keep the last
        s = re.sub(r"(\d)(st|nd|rd|th)", r"\1", m.group(1)).replace(",", "")
        d = iso_date(s) or iso_date(s.replace("-", " ")) or _short_month(s)
        if d:
            found.append(d)
    return max(found) if found else None


def _short_month(s: str) -> str | None:
    """Dates such as '5 Jan 2027', 'Sept 30 2027' or '30 Sept 2027'."""
    s = re.sub(r"\bSept\b", "Sep", s.replace("-", " ").strip(), flags=re.I)
    for fmt in ("%d %b %Y", "%b %d %Y", "%d %B %Y", "%B %d %Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def _gbp_band(slug: str) -> str:
    """GOV.UK value bands such as 'more-than-1000000' or '100001-500000' -> readable pounds."""
    nums = [f"£{int(n):,}" for n in re.findall(r"\d+", slug)]
    if slug.startswith("more-than") and nums:
        return f"more than {nums[0]}"
    if slug.startswith(("up-to", "less-than")) and nums:
        return f"up to {nums[0]}"
    return " to ".join(nums) if nums else slug.replace("-", " ")


def guess_amount(text: str) -> str:
    m = _AMOUNT.search(text or "")
    return m.group(1).strip() if m else ""


def item(src: dict, **kw) -> dict:
    text = " ".join(str(kw.get(k) or "") for k in ("title", "summary", "eligibility"))
    if src.get("region"):  # a home-country fund (UK, US, Canada, Australia): no Africa tagging
        rec = {"id": kw.get("url") or kw.get("title"), "title": "", "url": "", "source": src["name"],
               "funder": src.get("funder", ""), "type": src.get("call_type", "Funding call"), "published": None,
               "deadline": None, "amount": "", "summary": "", "eligibility": src.get("eligibility", "")}
        kw.pop("countries", None); kw.pop("scope", None)
        rec.update({k: v for k, v in kw.items() if v not in (None, "")})
        rec["deadline"] = rec["deadline"] or guess_deadline(rec["summary"])
        rec["amount"] = rec["amount"] or guess_amount(f"{rec['title']} {rec['summary']}")
        rec["region"], rec["countries"], rec["scope"] = src["region"], [], "Home-country fund"
        return rec
    cs = sorted(set(kw.pop("countries", None) or []) | set(countries_in(text)))
    rec = {"id": kw.get("url") or kw.get("title"), "title": "", "url": "", "source": src["name"],
           "funder": src.get("funder", ""), "type": src.get("call_type", "Funding call"), "published": None,
           "deadline": None, "amount": "", "summary": "", "eligibility": ""}
    rec.update({k: v for k, v in kw.items() if v not in (None, "")})
    rec["deadline"] = rec["deadline"] or guess_deadline(rec["summary"]) or guess_deadline(rec["title"])
    rec["amount"] = rec["amount"] or guess_amount(f"{rec['title']} {rec['summary']}")
    rec["countries"] = cs
    rec["scope"] = kw.get("scope") or scope_of(text, cs, src.get("default_scope", ""))
    return rec



# Funding categories (a call can have several). Read from the call's title, summary, eligibility and sectors.
CATEGORIES = [
    ("Nutrition", r"nutrition|malnutrition|stunting|wasting|micronutrient|infant (?:and young child )?feeding|\biycf\b|\bcmam\b|\bsam\b treatment|food fortification"),
    ("WASH", r"\bwash\b|water,? sanitation|sanitation|hygiene|clean water|drinking water|safe water|water supply|boreholes?|latrines?|water access|\bwater\b"),
    ("Protection", r"protection|child rights|children's rights|gender[- ]based violence|\bgbv\b|\bsgbv\b|violence against (?:women|children)|trafficking|refugees?|displaced|\bidps?\b|asylum|migrants?|psychosocial|\bmhpss\b|safeguarding|mine action|landmines?"),
    ("MEAL", r"(?-i:\bMEAL\b)|monitoring|evaluation|\bm ?& ?e\b|accountability to affected|learning agenda|baseline|endline|impact assessment|data collection|third[- ]party monitoring"),
    ("Research", r"research|scientific|scientists?|postdoc|ph\.?d|academic|fellowship|study grants?"),
    ("Health", r"health|medical|disease|hiv|aids|malaria|tuberculosis|\btb\b|vaccin|immunis|immuniz|maternal|reproductive|\bsrhr\b|mental health|cancer|clinical|hospital|pandemic|epidemic"),
    ("Education", r"education|school|literacy|learning|teachers?|students?|scholarship|bursary|university|training|skills|tvet|vocational|early childhood"),
    ("Food security & livelihoods", r"food security|livelihoods?|cash transfer|cash assistance|income generation|resilience|social protection|safety nets?|\bfsl\b|hunger"),
    ("Agriculture", r"agricultur|farm|farmers|crops?|livestock|pastoral|fisher|fisheries|agri-?food|food systems?|seeds?"),
    ("Climate & environment", r"climate|environment|conservation|biodiversity|forest|wildlife|species|nature-based|renewable|clean energy|energy access|solar|carbon|ocean|marine|pollution|green transition|adaptation"),
    ("Women & gender", r"women|girls|gender|feminist|female"),
    ("Youth", r"youth|young people|young leaders|adolescen"),
    ("Governance, rights & democracy", r"governance|democracy|human rights|civic|civil society|rule of law|justice|accountab|anti-corruption|elections?|media freedom|journalis|freedom of expression|advocacy"),
    ("Peace & security", r"peace|conflict|stabili[sz]ation|security sector|violent extremism|reconciliation|social cohesion|mediation"),
    ("Humanitarian & emergency", r"humanitarian|emergency|crisis|disaster|drought|flood|famine|relief|shelter|\bnfi\b|cholera outbreak|response"),
    ("Economic development & enterprise", r"entrepreneur|start-?ups?|small business|\bsmes?\b|msmes?|enterprise|economic|jobs|employment|private sector|financial inclusion|fintech|investment|accelerator|incubat|market"),
    ("Technology & innovation", r"technolog|digital|innovation|\bai\b|artificial intelligence|\bict\b|data science|software|civic tech"),
    ("Arts & culture", r"\barts?\b|culture|cultural|heritage|film|music|museum|creative|storytelling|literature|media production"),
    ("Disability & inclusion", r"disabilit|inclusion|inclusive|marginali[sz]ed|minorit"),
]
_CAT_RE = [(name, re.compile(rf"(?:{pat})", re.I)) for name, pat in CATEGORIES]


def categories_of(r: dict) -> list[str]:
    text = " ".join(str(r.get(k) or "") for k in ("title", "summary", "eligibility", "type"))
    found = [name for name, rx in _CAT_RE if rx.search(text)]
    return found[:4] or ["General / any sector"]

# ---------------------------------------------------------------------------- fetchers
def _rss(src: dict) -> list[dict]:
    from sources.rss import _items  # reuse the tracker's feed reader
    must = re.compile(src["must"], re.I) if src.get("must") else None
    skip = re.compile(src["skip"], re.I) if src.get("skip") else None
    out, items = [], []
    for n in range(1, src.get("pages", 1) + 1):  # WordPress feeds: ?paged=2, 3... give older posts
        url = src["url"] if n == 1 else f"{src['url']}{'&' if '?' in src['url'] else '?'}paged={n}"
        try:
            items.extend(_items(http_get(url, timeout=45)))
        except Exception:
            if n == 1:
                raise
            break
    for it in items:
        title = clean(it.get("title"))
        summary = clean(it.get("description") or it.get("summary") or it.get("content"), 600)
        if must and not must.search(f"{title} {summary}"):
            continue
        if skip and skip.search(title):
            continue
        funder = src.get("funder", "")
        if src.get("funder_prefix") and ": " in title:  # "Funder: Call name" titles
            funder, title = title.split(": ", 1)
        out.append(item(src, title=title, summary=summary, url=it.get("link") or it.get("guid") or it.get("id"), funder=funder,
                        published=iso_date(it.get("pubdate") or it.get("published") or it.get("updated") or it.get("date")),
                        countries=src.get("countries") or []))
    return out


def _unpp(src: dict) -> list[dict]:
    out, url, pages = [], "https://www.unpartnerportal.org/api/public/projects/", 0
    name_to_cc = {v.split("|")[0].lower(): k for k, v in AFRICA.items()}
    name_to_cc.update({"democratic republic of the congo": "CD", "congo": "CG", "côte d'ivoire": "CI",
                       "cote d'ivoire": "CI", "united republic of tanzania": "TZ", "cabo verde": "CV"})
    while url and pages < src.get("max_pages", 20):
        page = get_json(url, timeout=60)
        pages += 1
        for r in page.get("results", []):
            names = r.get("countries") or []
            cs = sorted({name_to_cc[n.lower()] for n in names if n.lower() in name_to_cc})
            sectors = sorted({s.get("category", "").strip() for s in r.get("specializations") or [] if s.get("category")})
            pdf = r.get("pdf_export_url") or ""
            out.append(item(src, title=clean(r.get("title")), url=("https://www.unpartnerportal.org" + pdf) if pdf else src.get("home"),
                            funder=clean(r.get("agency_name")), type="Call for Expression of Interest",
                            published=iso_date(r.get("date_created")), deadline=iso_date(r.get("deadline_date")),
                            reference=clean(r.get("displayID")), summary="Sectors: " + ", ".join(sectors) if sectors else "",
                            eligibility="Countries: " + ", ".join(names), countries=cs,
                            scope=None if cs else ("Outside Africa" if names else "")))
        url = page.get("next")
    return out


def _govuk(src: dict) -> list[dict]:
    fields = "title,description,link,public_timestamp,fund_state,location,value_of_funding,eligible_entities"
    out, start = [], 0
    while True:
        d = get_json("https://www.gov.uk/api/search.json",
                     {"filter_format": "international_development_fund", "filter_fund_state": "open",
                      "count": 100, "start": start, "fields": fields, "order": "-public_timestamp"}, timeout=60)
        rows = d.get("results") or []
        for r in rows:
            locs = r.get("location") or []
            cs = sorted({_SLUG[l] for l in locs if l in _SLUG})
            desc = clean(r.get("description"))
            value = "; ".join(_gbp_band(v) for v in r.get("value_of_funding") or [])
            who = ", ".join(v.replace("-", " ") for v in r.get("eligible_entities") or [])
            scope = None
            if not cs:
                scope = "Outside Africa" if locs else "Check eligibility"
            out.append(item(src, title=clean(r.get("title")), url="https://www.gov.uk" + r.get("link", ""),
                            published=iso_date(r.get("public_timestamp")), summary=desc, amount=value,
                            eligibility=(f"Who can apply: {who}. " if who else "") +
                                        (f"Locations: {', '.join(l.replace('-', ' ') for l in locs)}" if locs else ""),
                            countries=cs, scope=scope))
        start += len(rows)
        if not rows or start >= (d.get("total") or 0):
            break
    return out


def _grantsgov(src: dict) -> list[dict]:
    out = {}
    for kw in src.get("keywords", ["Africa"]):
        body = json.dumps({"keyword": kw, "oppStatuses": "forecasted|posted", "rows": 200}).encode()
        data = json.loads(http_post("https://api.grants.gov/v1/api/search2", body, "application/json").decode("utf-8"))
        for h in (data.get("data") or {}).get("oppHits", []):
            title = clean(h.get("title"))
            if src.get("require_africa") and not (countries_in(title) or AFRICA_WORDS.search(title)):
                continue  # e.g. US embassy grants: keep only those for African countries
            out[str(h.get("id"))] = item(src, title=title, url=f"https://www.grants.gov/search-results-detail/{h.get('id')}",
                                         funder=clean(h.get("agencyName") or h.get("agencyCode")) or "United States",
                                         type="Call for Proposals" if h.get("oppStatus") == "posted" else "Forecast",
                                         published=iso_date(h.get("openDate")), deadline=iso_date(h.get("closeDate")),
                                         reference=clean(h.get("number")), summary=f"Matched search: {kw}",
                                         scope=None if countries_in(title) else "Africa-wide" if AFRICA_WORDS.search(title)
                                         else "Check eligibility")
    return list(out.values())


def _eu(src: dict) -> list[dict]:
    from sources.eutenders import API, QUERY, _first, _multipart
    out = {}
    for q in src.get("keywords", ["africa"]):
        body, ctype = _multipart({"query": QUERY, "languages": ["en"]})
        data = json.loads(http_post(API.format(q=q), body, ctype).decode("utf-8"))
        for r in data.get("results", []):
            m = r.get("metadata") or {}
            title = clean(_first(m, "title") or r.get("summary") or r.get("content"))
            text = f"{title} {clean(r.get('summary'))} {clean(r.get('content'), 2000)}"
            if not (AFRICA_WORDS.search(text) or countries_in(text)):
                continue
            url = r.get("url") or ""
            kind = str(_first(m, "type") or "")
            out[url or title] = item(src, title=title, url=url, funder="European Union",
                                     type="Invitation to Tender" if kind == "0" else "Call for Proposals",
                                     published=iso_date(_first(m, "startDate")), deadline=iso_date(_first(m, "deadlineDate")),
                                     reference=clean(_first(m, "identifier") or _first(m, "callIdentifier")),
                                     summary=clean(r.get("summary") or r.get("content"), 400),
                                     countries=countries_in(text), scope=None)
    return list(out.values())


def _ngofinder(src: dict) -> list[dict]:
    html = http_get(src.get("url", "https://ngofinder.co.za/funding/"), timeout=45).decode("utf-8", "replace")
    out = []
    for li in re.findall(r'<li id="call-\d+".*?</li>', html, re.S):
        title = clean((re.search(r"<h3[^>]*>(.*?)</h3>", li, re.S) or [None, ""])[1])
        funder = clean((re.search(r"<p[^>]*>\s*<a [^>]*>(.*?)</a>", li, re.S) or [None, ""])[1])
        dl = re.search(r'Deadline:\s*<time datetime="([\d-]+)"', li)
        link = re.search(r'Source:\s*<a href="([^"]+)"', li) or re.search(r'<a href="(https?://[^"]+)"', li)
        out.append(item(src, title=title or funder, funder=funder, url=unescape(link.group(1)) if link else src["url"],
                        deadline=dl.group(1) if dl else None, countries=["ZA"], scope="Named African countries",
                        summary="Rolling / any time" if not dl else ""))
    return out


def _aventis(src: dict) -> list[dict]:
    """Aventis West open calls list: calls open to organisations registered in African countries."""
    html = http_get(src.get("url", "https://aventiswest.com/open-calls-africa.html"), timeout=45).decode("utf-8", "replace")
    name_to_cc = {v.split("|")[0].lower(): k for k, v in AFRICA.items()}
    name_to_cc.update({"dr congo": "CD", "côte d'ivoire": "CI", "cote d'ivoire": "CI", "congo": "CG"})
    out = []
    for li in re.findall(r'<li class="call"(.*?)</li>', html, re.S):
        a = re.search(r'<h3>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', li, re.S)
        if not a:
            continue
        dd = {clean(k): clean(v) for k, v in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", li, re.S)}
        places = (re.search(r'data-countries="([^"]*)"', li) or [None, ""])[1]
        cs = sorted({name_to_cc[p.strip().lower()] for p in places.split("|") if p.strip().lower() in name_to_cc})
        dl = (re.search(r'data-deadline="([\d-]+)"', li) or [None, None])[1]
        out.append(item(src, title=clean(a.group(2)), url=unescape(a.group(1)),
                        funder=clean((re.search(r'class="call-funder">(.*?)</p>', li, re.S) or [None, ""])[1]),
                        type=clean((re.search(r'class="call-type">(.*?)<', li, re.S) or [None, ""])[1]) or "Funding call",
                        deadline=dl, amount=dd.get("Amount", "")[:120], summary=dd.get("Deadline", "")[:300],
                        eligibility=dd.get("Who can apply", "")[:400], countries=cs,
                        scope=None if cs else "Africa-wide"))
    return out


def _page(src: dict) -> list[dict]:
    html = http_get(src["url"], timeout=45).decode("utf-8", "replace")
    title = clean((re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I) or [None, ""])[1])
    desc = ""
    for pat in (r'<meta[^>]+name="description"[^>]+content="([^"]*)"', r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"',
                r'<meta[^>]+content="([^"]*)"[^>]+name="description"'):
        m = re.search(pat, html, re.I)
        if m:
            desc = clean(m.group(1), 400)
            break
    body = clean(re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I), 20000)
    dl = guess_deadline(body)
    if dl and dl < date.today().isoformat():
        dl = None  # an old deadline on a standing page says nothing about the next round
    status = "Check page for the current round"
    if re.search(r"\b(now open|applications? (?:are )?open|open for applications|call for (?:proposals|applications) (?:is )?open|apply now)\b", body, re.I):
        status = "Page says applications are open"
    elif re.search(r"\b(applications? (?:are |have )?closed|currently closed|not accepting|opens? (?:again|in|soon))\b", body, re.I):
        status = "Page says applications are closed for now"
    return [item(src, title=src.get("title") or title, url=src["url"], type="Programme (standing fund or award)",
                 summary=(src.get("about") or desc) + f" — {status}.", deadline=dl, amount=src.get("amount", ""),
                 eligibility=src.get("eligibility", ""), countries=src.get("countries") or [],
                 scope=src.get("scope") or None, status=status)]


def _findagrant(src: dict) -> list[dict]:
    """GOV.UK Find a grant (UK government grants for UK applicants): every results page."""
    out, page = [], 1
    while page <= src.get("max_pages", 30):
        html = http_get("https://www.find-government-grants.service.gov.uk/grants",
                        {"skip": (page - 1) * 10, "limit": 10, "page": page}, timeout=45).decode("utf-8", "replace")
        blocks = re.findall(r"<li id=.*?</dl>", html, re.S)
        if not blocks:
            break
        for b in blocks:
            a = re.search(r'data-cy="cyGrantNameAndLink" href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
            if not a:
                continue
            rows = {clean(k): clean(v) for k, v in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", b, re.S)}
            close = rows.get("Closing date", "")
            dl = iso_date(re.sub(r",.*", "", close)) if close else None
            desc = clean((re.search(r'<p class="govuk-body"[^>]*>(.*?)</p>', b, re.S) or [None, ""])[1], 400)
            link = urllib.parse.urljoin("https://www.find-government-grants.service.gov.uk/", unescape(a.group(1)))
            out.append(item(src, title=clean(a.group(2)), url=link, funder=rows.get("Funding organisation", ""),
                            deadline=dl, amount=rows.get("How much you can get", ""), summary=desc,
                            eligibility="; ".join(x for x in (f"Who can apply: {rows['Who can apply']}" if rows.get("Who can apply") else "",
                                                              f"Location: {rows['Location']}" if rows.get("Location") else "") if x)))
        page += 1
    return out


def _cagrants(src: dict) -> list[dict]:
    """California Grants Portal open data (State Library, updated daily): active and forecasted grants."""
    import csv
    import io
    url = src.get("csv", "https://data.ca.gov/dataset/e1b1c799-cdd4-4219-af6d-93b79747fffb/resource/"
                         "111c8c88-21f6-453c-ae2c-b4785a0624f5/download/california-grants-portal-data.csv")
    text = http_get(url, timeout=120).decode("utf-8-sig", "replace")
    out = []

    def pick(row, *names):
        for n in names:
            for k, v in row.items():
                if k and k.strip().lower() == n.lower() and v:
                    return v.strip()
        return ""
    for row in csv.DictReader(io.StringIO(text)):
        status = pick(row, "Status").lower()
        if status and status not in ("active", "forecasted"):
            continue
        dl = pick(row, "ApplicationDeadline", "Application Deadline")
        out.append(item(src, title=clean(pick(row, "Title")), url=pick(row, "GrantURL", "Grant URL", "LinkToAgencyWebsite") or pick(row, "AgencyURL"),
                        funder=clean(pick(row, "AgencyDept", "Agency")), deadline=iso_date(dl[:10]) if dl and dl[:1].isdigit() else iso_date(dl),
                        amount=clean(pick(row, "EstAvailFunds", "EstAmounts")), published=iso_date(pick(row, "OpenDate")[:10]),
                        summary=clean(pick(row, "Purpose", "Description"), 300),
                        eligibility=clean("Who can apply: " + pick(row, "ApplicantType"), 200) if pick(row, "ApplicantType") else "",
                        type="Forecast" if status == "forecasted" else "Funding call"))
    return out


FETCHERS = {"aventis": _aventis, "findagrant": _findagrant, "cagrants": _cagrants, "rss": _rss, "unpp": _unpp, "govuk": _govuk, "grantsgov": _grantsgov, "eu": _eu,
            "ngofinder": _ngofinder, "page": _page}


# ---------------------------------------------------------------------------- main
def _keep_old(fresh: list[dict], keep_days: int) -> list[dict]:
    """Keep calls found on earlier runs while still open, so short feeds don't drop them."""
    path = DATA / "cache_calls.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = []
    today = date.today().isoformat()
    cutoff = (date.today() - timedelta(days=keep_days)).isoformat()
    merged = {r["id"]: r for r in fresh}
    for r in old:
        if r["id"] in merged:
            continue
        if r.get("type", "").startswith("Programme") and r["source"] not in _FAILED:
            continue  # programme pages are re-read each run; keep the old entry only if the page failed this time
        if r["source"] not in _CONFIGURED:
            continue  # source removed from sources.json
        if r["source"] not in _FAILED and _TYPES.get(r["source"]) not in ("rss", None):
            continue  # full listings (portals, APIs) are read whole each run; only short feeds need old items
        if (r.get("deadline") and r["deadline"] >= today) or (not r.get("deadline") and (r.get("published") or "") >= cutoff):
            merged[r["id"]] = r
    rows = list(merged.values())
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


_FAILED: set[str] = set()
_CONFIGURED: set[str] = set()
_TYPES: dict[str, str] = {}


def fetch(cfg: dict) -> dict:
    today = date.today().isoformat()
    keep_days = cfg.get("keep_days", 45)
    found, status = [], []
    _CONFIGURED.update(s["name"] for s in cfg.get("sources", []) if s.get("enabled", True) is not False)
    _TYPES.update({s["name"]: s.get("type") for s in cfg.get("sources", [])})
    for src in cfg.get("sources", []):
        if src.get("enabled", True) is False:
            continue
        try:
            rows = FETCHERS[src["type"]](src)
            found.extend(rows)
            status.append({"source": src["name"], "ok": True, "found": len(rows)})
            log(f"  {src['name']}: {len(rows)} calls")
        except Exception as e:  # one broken site must not stop the others
            _FAILED.add(src["name"])
            status.append({"source": src["name"], "ok": False, "error": str(e)[:200]})
            log(f"  ! {src['name']} failed: {e}")

    rows = _keep_old(found, keep_days)
    cutoff = (date.today() - timedelta(days=keep_days)).isoformat()
    open_rows = [r for r in rows if (r.get("deadline") and r["deadline"] >= today)
                 or (not r.get("deadline") and (r.get("type", "").startswith("Programme") or (r.get("published") or "") >= cutoff))]

    # home-country funds (UK, US, Canada, Australia) get their own list on the funders page
    abroad = sorted((r for r in open_rows if r.get("region")), key=lambda r: (r["region"], r.get("deadline") or "9999", r["title"]))
    DATA.mkdir(exist_ok=True)
    (DATA / "calls_abroad.json").write_text(json.dumps(abroad, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"  home-country funds (UK, US, Canada, Australia): {len(abroad)} written to data/calls_abroad.json")
    open_rows = [r for r in open_rows if not r.get("region")]

    # funders finder: anything tied to Africa, Somalia or open worldwide
    relevant = [r for r in open_rows if r.get("scope") in ("Somalia", "Named African countries", "Africa-wide",
                                                          "Open worldwide", "Check eligibility")]
    uniq = {}
    for r in relevant:  # the same call often appears on several listing sites
        k = re.sub(r"[^a-z0-9]", "", r["title"].lower())[:90]
        if k in uniq:
            uniq[k]["also_on"] = sorted(set(uniq[k].get("also_on", [])) | {r["source"]})
            continue
        uniq[k] = dict(r)
    calls = sorted(uniq.values(), key=lambda r: (r.get("deadline") or "9999", r["title"]))
    for r in calls:
        r["categories"] = categories_of(r)
    DATA.mkdir(exist_ok=True)
    (DATA / "calls.json").write_text(json.dumps(calls, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (DATA / "calls_meta.json").write_text(json.dumps({
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "calls": len(calls),
        "somalia": sum(1 for r in calls if r["scope"] == "Somalia"), "abroad": len(abroad),
        "sources": status}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    log(f"  funding calls: {len(found)} found, {len(calls)} open and relevant to Africa written to data/calls.json")

    # Somalia tracker: calls that name Somalia become notices
    notices = []
    for r in open_rows:
        if "SO" not in r.get("countries", []) and not SOMALI_PLACES.search(f"{r['title']} {r.get('summary', '')}"):
            continue
        notices.append({
            "source": r["source"], "source_id": r["id"], "title": r["title"], "type": r.get("type") or "Funding call",
            "published": r.get("published"), "deadline": r.get("deadline"), "deadline_time": "",
            "organization": r.get("funder") or r["source"], "funder": r.get("funder", ""),
            "reference": r.get("reference", ""), "project_ids": [], "project_name": "", "method": "",
            "contact": {}, "url": r.get("url"), "description": r.get("summary", ""),
        })
    log(f"  funding calls naming Somalia: {len(notices)}")
    return {"projects": [], "notices": notices, "news": []}
