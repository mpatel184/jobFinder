import html
import re
import httpx
from src.models import Job

def _clean(text: str) -> str:
    text = html.unescape(text or "")          # Greenhouse returns escaped HTML
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def fetch(company: dict) -> list[Job]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{company['board']}/jobs"
    r = httpx.get(url, params={"content": "true"}, timeout=30)
    r.raise_for_status()
    return [
        Job(
            id=f"{company['name']}:{j['id']}",
            company=company["name"],
            title=j["title"],
            location=(j.get("location") or {}).get("name", ""),
            url=j["absolute_url"],
            description=_clean(j.get("content")),
            department=", ".join(d["name"] for d in j.get("departments", [])),
            posted_at=j.get("updated_at", ""),
        )
        for j in r.json()["jobs"]
    ]