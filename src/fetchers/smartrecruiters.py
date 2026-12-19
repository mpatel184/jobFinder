from concurrent.futures import ThreadPoolExecutor
import time

import httpx

from src import matcher
from src.models import Job
from src.utils import clean_html

API = "https://api.smartrecruiters.com/v1/companies"


def fetch(company: dict) -> list[Job]:
    ident = company["board"]
    params = {"limit": 100, "offset": 0}
    if company.get("country"):
        params["country"] = company["country"]

    filters = company.get("_filters")
    seen = company.get("_seen_ids") or set()

    def _build_job(c: httpx.Client, p: dict) -> Job:
        full_id = f"{company['name']}:{p['id']}"
        title = p.get("name", "")
        loc = p.get("location") or {}
        loc_text = loc.get("fullLocation") or loc.get("city", "")
        url = f"https://jobs.smartrecruiters.com/{ident}/{p['id']}"
        skip_detail = (full_id in seen) or (
            filters is not None and not matcher.passes_header(title, loc_text, filters)
        )
        parts = []
        level = (p.get("experienceLevel") or {}).get("label")
        if not skip_detail:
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

        return Job(
            id=full_id,
            company=company["name"],
            title=title,
            location=loc_text,
            url=url,
            description="\n".join(parts),
            department=(p.get("department") or {}).get("label", ""),
            remote=bool(loc.get("remote")),
            posted_at=p.get("releasedDate", ""),
        )

    postings = []
    limits = httpx.Limits(max_connections=12, max_keepalive_connections=12)
    with httpx.Client(timeout=30, headers={"User-Agent": "Mozilla/5.0"}, limits=limits) as c:
        while True:
            r = c.get(f"{API}/{ident}/postings", params=params)
            r.raise_for_status()
            data = r.json()
            batch = data.get("content", [])
            postings += batch
            params["offset"] += len(batch)
            if not batch or params["offset"] >= data.get("totalFound", 0):
                break

        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = list(pool.map(lambda p: _build_job(c, p), postings))
    return jobs
