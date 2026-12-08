from datetime import datetime, timezone
import httpx
from src.models import Job
from src.utils import clean_html

def fetch(company: dict) -> list[Job]:
    url = f"https://api.lever.co/v0/postings/{company['board']}"
    r = httpx.get(url, params={"mode": "json"}, timeout=30)
    r.raise_for_status()
    jobs = []
    for j in r.json():
        cats = j.get("categories") or {}
        created = j.get("createdAt")
        posted = (
            datetime.fromtimestamp(created / 1000, tz=timezone.utc).isoformat()
            if created else ""
        )
        jobs.append(Job(
            id=f"{company['name']}:{j['id']}",
            company=company["name"],
            title=j["text"],
            location=cats.get("location") or ", ".join(cats.get("allLocations", [])),
            url=j["hostedUrl"],
            description=j.get("descriptionPlain") or clean_html(j.get("description")),
            department=cats.get("team") or cats.get("department") or "",
            remote=(j.get("workplaceType") == "remote"),
            posted_at=posted,
        ))
    return jobs