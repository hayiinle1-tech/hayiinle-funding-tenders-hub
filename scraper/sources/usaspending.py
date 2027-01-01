"""USAspending.gov (official US federal spending data, free API, no key): US government grants
and cooperative agreements carried out in Somalia, with recipient, agency, amount and dates.
Active awards only (end date today or later), so the tracker shows current US-funded work."""
from __future__ import annotations

import json
from datetime import date, timedelta

from common import clean, http_post, iso_date, log

API = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
FIELDS = ["Award ID", "Recipient Name", "Award Amount", "Awarding Agency", "Awarding Sub Agency",
          "Start Date", "End Date", "Description", "generated_internal_id"]


def fetch(cfg: dict) -> dict:
    iso3 = cfg.get("iso3", "SOM")
    years = cfg.get("years_back", 6)
    start = (date.today() - timedelta(days=365 * years)).isoformat()
    projects, page = [], 1
    while page <= cfg.get("max_pages", 20):
        body = {"filters": {"place_of_performance_locations": [{"country": iso3}],
                            "award_type_codes": cfg.get("award_types", ["02", "03", "04", "05"]),
                            "time_period": [{"start_date": start, "end_date": date.today().isoformat()}]},
                "fields": FIELDS, "page": page, "limit": 100, "sort": "Award Amount", "order": "desc"}
        data = json.loads(http_post(API, json.dumps(body).encode(), "application/json", timeout=90).decode("utf-8"))
        rows = data.get("results") or []
        for r in rows:
            end = iso_date(r.get("End Date"))
            if end and end < date.today().isoformat():
                continue  # finished awards are left out
            award = clean(r.get("Award ID"))
            gid = r.get("generated_internal_id") or award
            agency = clean(r.get("Awarding Sub Agency") or r.get("Awarding Agency"))
            desc = clean(r.get("Description"), 500)
            projects.append({
                "source": "USAspending.gov", "source_id": str(gid), "ids": [award] if award else [],
                "title": desc[:160] or f"{agency} award {award}", "description": desc, "status": "Active",
                "funders": [f"United States ({agency})" if agency else "United States"],
                "implementers": [clean(r.get("Recipient Name"))] if r.get("Recipient Name") else [],
                "start": iso_date(r.get("Start Date")), "end": end,
                "commitment_usd": float(r.get("Award Amount") or 0), "sectors": [],
                "url": f"https://www.usaspending.gov/award/{gid}",
            })
        if not (data.get("page_metadata") or {}).get("hasNext"):
            break
        page += 1
    log(f"  USAspending active US awards in {iso3}: {len(projects)}")
    return {"projects": projects, "notices": [], "news": []}
