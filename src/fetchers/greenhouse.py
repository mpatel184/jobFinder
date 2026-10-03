import httpx

from src.models import Job
from src.utils import clean_html


def fetch(company: dict) -> list[Job]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{company['board']}/jobs"
    r = httpx.get(url, params={"content": "true"}, timeout=90)
    r.raise_for_status()
    want = (company.get("location_contains") or "").lower()
    jobs = []
    for j in r.json()["jobs"]:
        loc = (j.get("location") or {}).get("name", "")
        if want and want not in loc.lower():
            continue
        jobs.append(Job(
            id=f"{company['name']}:{j['id']}",
            company=company["name"],
            title=j["title"],
            location=loc,
            url=j["absolute_url"],
            description=clean_html(j.get("content")),
            department=", ".join(d["name"] for d in j.get("departments", [])),
            posted_at=j.get("updated_at", ""),
        ))
    return jobs
