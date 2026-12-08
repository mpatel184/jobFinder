import httpx
from src.models import Job
from src.utils import clean_html

API = "https://careers.kula.ai/api/internal/ats_job_posts"
PAGE = 99

def fetch(company: dict) -> list[Job]:
    account = company["account"]
    jobs, page = [], 1
    with httpx.Client(timeout=30, headers={"User-Agent": "Mozilla/5.0"}) as c:
        while True:
            r = c.get(API, params={"accountName": account, "page": page,
                                   "type": "ats_job_post.index", "items": PAGE})
            r.raise_for_status()
            data = r.json().get("data", [])
            for j in data:
                if not j.get("listed", True):
                    continue
                a = j.get("ats_job") or {}
                offices = a.get("offices") or []
                jobs.append(Job(
                    id=f"{company['name']}:{j['id']}",
                    company=company["name"],
                    title=j["title"],
                    location=" / ".join(
                        o.get("location") or o.get("city", "") for o in offices),
                    url=f"https://careers.kula.ai/{account}/{j['id']}",
                    description=clean_html(a.get("job_description") or j.get("description")),
                    department=(a.get("ats_department") or {}).get("name", ""),
                    remote=a.get("workplace") == "remote"
                           or any(o.get("remote") for o in offices),
                    posted_at=j.get("launch_at") or "",
                ))
            if len(data) < PAGE:
                break
            page += 1
    return jobs