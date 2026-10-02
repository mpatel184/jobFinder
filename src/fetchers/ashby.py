import httpx
from src.models import Job

def fetch(company: dict) -> list[Job]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{company['board']}"
    r = httpx.get(url, timeout=30)
    r.raise_for_status()
    return [
        Job(
            id=f"{company['name']}:{j['id']}",
            company=company["name"],
            title=j["title"],
            location=j.get("location", ""),
            url=j["jobUrl"],
            description=j.get("descriptionPlain", ""),
            department=j.get("department", ""),
            remote=j.get("isRemote", False),
            posted_at=j.get("publishedAt", ""),
        )
        for j in r.json()["jobs"]
        if j.get("isListed", True)
    ]