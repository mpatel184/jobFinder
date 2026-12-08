import time

import httpx

from src.models import Job
from src.utils import clean_html

API = "https://api.smartrecruiters.com/v1/companies"


def fetch(company: dict) -> list[Job]:
    ident = company["board"]
    params = {"limit": 100, "offset": 0}
    if company.get("country"):
        params["country"] = company["country"]

    postings = []
    with httpx.Client(timeout=30, headers={"User-Agent": "Mozilla/5.0"}) as c:
        while True:
            r = c.get(f"{API}/{ident}/postings", params=params)
            r.raise_for_status()
            data = r.json()
            batch = data.get("content", [])
            postings += batch
            params["offset"] += len(batch)
            if not batch or params["offset"] >= data.get("totalFound", 0):
                break

        jobs = []
        for p in postings:
            url = f"https://jobs.smartrecruiters.com/{ident}/{p['id']}"
            parts = []
            level = (p.get("experienceLevel") or {}).get("label")
            for attempt in range(2):
                try:
                    d = c.get(f"{API}/{ident}/postings/{p['id']}")
                    d.raise_for_status()
                    dj = d.json()
                    url = dj.get("postingUrl") or url
                    secs = (dj.get("jobAd") or {}).get("sections") or {}
                    for key in ("jobDescription", "qualifications", "additionalInformation"):
                        sec = secs.get(key) or {}
                        if sec.get("text"):
                            parts.append(f"{sec.get('title', '')}\n{clean_html(sec['text'])}")
                    break
                except Exception:
                    if attempt == 0:
                        time.sleep(1)
            if parts and level:
                parts.insert(0, f"Experience level: {level}")

            loc = p.get("location") or {}
            jobs.append(Job(
                id=f"{company['name']}:{p['id']}",
                company=company["name"],
                title=p.get("name", ""),
                location=loc.get("fullLocation") or loc.get("city", ""),
                url=url,
                description="\n".join(parts),
                department=(p.get("department") or {}).get("label", ""),
                remote=bool(loc.get("remote")),
                posted_at=p.get("releasedDate", ""),
            ))
    return jobs
