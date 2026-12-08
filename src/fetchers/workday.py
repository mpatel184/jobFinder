import html
import re
import time
import httpx
from src.models import Job

def _clean(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def fetch(company: dict) -> list[Job]:
    host, tenant, site = company["host"], company["tenant"], company["site"]
    base = f"https://{host}/wday/cxs/{tenant}/{site}"
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "Mozilla/5.0"}
    postings, offset, total = [], 0, None

    with httpx.Client(timeout=30, headers=headers) as c:
        while True:
            r = c.post(f"{base}/jobs", json={
                "appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""})
            r.raise_for_status()
            data = r.json()
            if total is None:              # Workday only reports total on page 1
                total = data.get("total", 0)
            batch = data.get("jobPostings", [])
            postings += batch
            offset += 20
            if not batch or offset >= total:
                break

        jobs = []
        for p in postings:
            path = p["externalPath"]
            info = {}
            for attempt in range(2):
                try:
                    d = c.get(f"{base}{path}")
                    d.raise_for_status()
                    info = d.json().get("jobPostingInfo", {})
                    break
                except Exception:
                    if attempt == 0:
                        time.sleep(1)
            jobs.append(Job(
                id=f"{company['name']}:{info.get('jobReqId') or path}",
                company=company["name"],
                title=p["title"],
                location=p.get("locationsText") or info.get("location", ""),
                url=info.get("externalUrl") or f"https://{host}/{site}{path}",
                description=_clean(info.get("jobDescription")),
                posted_at=info.get("startDate") or p.get("postedOn", ""),
            ))
    return jobs