"""EU Funding & Tenders portal (search API used by the portal itself): open and forthcoming
EU calls for proposals and tenders that mention Somalia."""
from __future__ import annotations

import json
import uuid
from datetime import date

from common import SOMALI_PLACES, clean, http_post, iso_date, log

API = "https://api.tech.ec.europa.eu/search-api/prod/rest/search?apiKey=SEDIA&text={q}&pageSize=100&pageNumber=1"
QUERY = {"bool": {"must": [{"terms": {"type": ["0", "1", "2", "8"]}},         # 0 tenders, 1-2 grants, 8 cascade calls
                           {"terms": {"status": ["31094501", "31094502"]}}]}}  # forthcoming, open


def _multipart(fields: dict) -> tuple[bytes, str]:
    b = uuid.uuid4().hex
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="blob"\r\n'
             f"Content-Type: application/json\r\n\r\n{json.dumps(v)}\r\n" for k, v in fields.items()]
    return ("".join(parts) + f"--{b}--\r\n").encode(), f"multipart/form-data; boundary={b}"


def _first(meta: dict, key: str):
    v = meta.get(key)
    return v[0] if isinstance(v, list) and v else v


def fetch(cfg: dict) -> dict:
    today = date.today().isoformat()
    notices: dict[str, dict] = {}
    for q in cfg.get("keywords", ["somalia", "somaliland"]):
        body, ctype = _multipart({"query": QUERY, "languages": ["en"]})
        data = json.loads(http_post(API.format(q=q), body, ctype).decode("utf-8"))
        for r in data.get("results", []):
            m = r.get("metadata") or {}
            title = clean(_first(m, "title") or r.get("summary") or r.get("content"))
            if not SOMALI_PLACES.search(f"{title} {r.get('summary', '')} {r.get('content', '')}"):
                continue
            url = r.get("url") or ""
            key = url or _first(m, "identifier") or title
            kind = str(_first(m, "type") or "")
            deadline = iso_date(_first(m, "deadlineDate"))
            prev = notices.get(key)
            if prev:  # the portal lists some calls twice; keep the latest deadline it gives
                if deadline and (not prev["deadline"] or deadline > prev["deadline"]):
                    prev["deadline"] = deadline
                continue
            ident = _first(m, "identifier") or _first(m, "callIdentifier") or _first(m, "reference") or ""
            notices[key] = {
                "source": "EU Funding & Tenders", "source_id": key, "title": title,
                "type": "Invitation to Tender" if kind == "0" else "Call for Proposals",
                "published": iso_date(_first(m, "startDate")), "deadline": deadline,
                "deadline_time": "", "organization": clean(_first(m, "frameworkProgramme")) or "European Union",
                "funder": "European Union", "reference": clean(ident), "project_ids": [], "project_name": "", "method": "",
                "contact": {}, "url": url, "description": "",
            }
    # the portal still marks some long-closed calls as open; drop any whose deadline has passed
    kept = [n for n in notices.values() if not n["deadline"] or n["deadline"] >= today]
    log(f"  EU Funding & Tenders Somalia calls: {len(kept)} open ({len(notices) - len(kept)} past deadline dropped)")
    return {"projects": [], "notices": kept, "news": []}
