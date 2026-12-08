import httpx
from src.models import Job
from src.utils import clean_html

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
            description=j.get("descriptionPlain") or clean_html(j.get("descriptionHtml")),
            department=j.get("department", ""),
            remote=j.get("isRemote", False),
            posted_at=j.get("publishedAt", ""),
        )
        for j in r.json()["jobs"]
        if j.get("isListed", True)
    ]