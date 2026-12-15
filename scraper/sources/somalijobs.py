"""Somali Jobs (somalijobs.com) tenders: NGOs, UN agencies, donors and Somali governments.

The tenders page lists the newest ~20 notices. Each run reads the first page(s) and
keeps earlier finds in data/cache_somalijobs.json, so notices stay listed after they
drop off the site's first page. Listing pages show no deadline, only the posting day.
"""
from __future__ import annotations

import http.cookiejar
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import unescape
from pathlib import Path

from common import USER_AGENT, clean, iso_date, log

SITE = "https://somalijobs.com"
BASE = f"{SITE}/tenders"
LIST = f"{SITE}/tenders/fetch/"  # the tenders page fills its list from this request after it loads
CACHE = Path(__file__).resolve().parents[2] / "data" / "cache_somalijobs.json"
CARD = re.compile(r'<a href="((?:https://somalijobs\.com)?/tenders/[^"]+)" class="jobs-listing-container">(.*?)</a>', re.S)
TITLE = re.compile(r'<h2 class="jobs-listing-title">(.*?)</h2>', re.S)
META = re.compile(r'<p class="jobs-listing-multiple-items[^"]*">(.*?)</p>', re.S)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _posted(text: str, today: date) -> str | None:
    t = text.strip().lower()
    if t in ("today", "just now") or "hour" in t or "minute" in t:
        return today.isoformat()
    if t == "yesterday":
        return (today - timedelta(days=1)).isoformat()
    m = re.match(r"(\d+)\s+days?\s+ago", t)
    if m:
        return (today - timedelta(days=int(m.group(1)))).isoformat()
    m = re.match(r"([a-z]{3})[a-z]*,?\s*(\d{1,2})(?:,?\s*(\d{4}))?", t)
    if m and m.group(1) in MONTHS:
        mon, day = MONTHS[m.group(1)], int(m.group(2))
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            d = date(year, mon, day)
        except ValueError:
            return None
        if not m.group(3) and d > today + timedelta(days=2):  # "Dec, 28" seen in January
            d = date(year - 1, mon, day)
        return d.isoformat()
    return None


def _type(title: str) -> str:
    t = title.lower()
    for key, label in (("expression of interest", "Request for Expression of Interest"), ("eoi", "Request for Expression of Interest"),
                       ("request for quotation", "Request for Quotation"), ("rfq", "Request for Quotation"),
                       ("request for proposal", "Request for Proposals"), ("rfp", "Request for Proposals"),
                       ("pre-qualification", "Prequalification"), ("prequalification", "Prequalification"),
                       ("annulment", "Cancellation"), ("addendum", "Addendum"), ("award", "Contract Award"),
                       ("call for proposal", "Call for Proposals")):
        if re.search(rf"\b{re.escape(key)}\b", t):
            return label
    return "Invitation to Tender"


DATE_TXT = (r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"
            r"|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{4}-\d{2}-\d{2})")
DEADLINE = re.compile(r"(?:deadline|closing date|closes on|submission date|due date|on or before)[^0-9A-Za-z]{0,20}?(?:[A-Za-z]+[\s,:-]+){0,6}?" + DATE_TXT, re.I)


def deadline_from(html: str) -> str | None:
    """Best effort: first date written after 'deadline' / 'closing date' on a notice page."""
    m = DEADLINE.search(clean(html))
    if not m:
        return None
    raw = re.sub(r"(\d)(st|nd|rd|th)", r"\1", m.group(1)).replace(",", "")
    for fmt in ("%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            pass
    return iso_date(raw)


def parse(html: str, today: date | None = None) -> list[dict]:
    today = today or datetime.now(timezone.utc).date()
    out = []
    for url, body in CARD.findall(html):
        title = clean(TITLE.search(body).group(1)) if TITLE.search(body) else ""
        meta = META.search(body)
        parts = [clean(p) for p in re.split(r"<span>\s*•\s*</span>", meta.group(1))] if meta else []
        org, when, place = (parts + ["", "", ""])[:3]
        sid = re.search(r"/tenders/[^/]+/(\d+)/", url)
        if not title or not sid:
            continue
        out.append({
            "source": "Somali Jobs", "source_id": sid.group(1), "title": title[:1].upper() + title[1:],
            "type": _type(title), "published": _posted(when, today), "deadline": None, "deadline_time": "",
            "organization": org.title(), "funder": org.title(), "reference": "", "project_ids": [],
            "project_name": "", "method": "", "contact": {}, "url": unescape(url if url.startswith("http") else SITE + url),
            "description": f"Location: {place}" if place else "",
        })
    return out


class _Site:
    """Reads the tenders list the way the page itself does: open the page, then ask for
    the list with the page's own token and cookie."""

    def __init__(self, timeout: int = 45):
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        page = self.get(BASE)
        tok = re.search(r'api_token\s*=\s*["\']([^"\']+)', page)
        self.token = tok.group(1) if tok else ""

    def get(self, url: str, timeout: int | None = None) -> str:
        url = urllib.parse.quote(url, safe=":/?&=%#,()+;@!$'*~")  # notice links can hold dashes and spaces
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
        with self.opener.open(req, timeout=timeout or self.timeout) as r:
            return r.read().decode("utf-8", "replace")

    def listing(self, page: int) -> str:
        data = urllib.parse.urlencode({"page": page, "filter_locations": "[]", "filter_dateposted": "[]",
                                       "filter_search": "", "sortby": "newest"}).encode()
        headers = {"User-Agent": USER_AGENT, "Referer": BASE, "X-Requested-With": "XMLHttpRequest", "Accept": "*/*",
                   "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"}
        if self.token:
            headers["CSRF-Token"] = self.token
        last = None
        for attempt in range(3):  # the site's server is slow and often answers 522 or times out
            try:
                with self.opener.open(urllib.request.Request(LIST, data=data, headers=headers), timeout=self.timeout) as r:
                    return r.read().decode("utf-8", "replace")
            except Exception as e:  # noqa: BLE001
                last = e
                if getattr(e, "code", 500) in (400, 401, 403, 404, 429):
                    break
                time.sleep(10 * (attempt + 1))
        raise RuntimeError(last)


def fetch(cfg: dict) -> dict:
    pages = int(cfg.get("pages", 3))
    keep_days = int(cfg.get("keep_days", 45))
    found: dict[str, dict] = {}
    site = None
    try:
        site = _Site()
    except Exception as e:  # site often times out; keep the cache
        log(f"  Somali Jobs page failed: {e}")
    for p in range(1, pages + 1 if site else 1):
        try:
            rows = parse(site.listing(p))
        except Exception as e:
            log(f"  Somali Jobs list page {p} failed: {e}")
            break
        if not rows:
            break
        for r in rows:
            found.setdefault(r["source_id"], r)
        time.sleep(1)
    cache = {}
    try:
        cache = {r["source_id"]: r for r in json.loads(CACHE.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        pass
    # read the deadline from each new notice's own page (a few per run; the site is slow)
    for r in list(found.values())[: int(cfg.get("detail_pages", 25))]:
        if r["source_id"] in cache:
            r["deadline"] = cache[r["source_id"]].get("deadline")
            continue
        try:
            r["deadline"] = deadline_from(site.get(r["url"], timeout=30))
        except Exception as e:
            log(f"  Somali Jobs detail failed: {e}")
        time.sleep(1)
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=keep_days)).isoformat()
    for sid, r in cache.items():
        if sid not in found and (r.get("published") or "") >= cutoff:
            found[sid] = r
    notices = sorted(found.values(), key=lambda r: r.get("published") or "", reverse=True)
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(notices, ensure_ascii=False), encoding="utf-8")
    log(f"  Somali Jobs tenders: {len(notices)} ({len(notices) - len(cache)} new vs cache)")
    return {"projects": [], "notices": notices, "news": []}
