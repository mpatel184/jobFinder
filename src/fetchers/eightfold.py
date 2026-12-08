from datetime import datetime, timezone
import time

import httpx

from src.models import Job
from src.utils import clean_html

UA = {"User-Agent": "Mozilla/5.0"}


def _positions(client, host, domain):
    out, start = [], 0
    while True:
        r = client.get(f"{host}/api/apply/v2/jobs",
                       params={"domain": domain, "start": start, "num": 10})
        r.raise_for_status()
        data = r.json()
        batch = data.get("positions", [])
        out += batch
        start += len(batch)
        if not batch or start >= data.get("count", 0):
            break
    return out


def fetch(company: dict) -> list[Job]:
    host, domain = company["host"].rstrip("/"), company["domain"]
    want = (company.get("location_contains") or "").lower()
    jobs = []
    with httpx.Client(timeout=30, headers=UA) as c:
        for p in _positions(c, host, domain):
            locs = p.get("locations") or [p.get("location") or ""]
            loc_text = ", ".join(l for l in locs if l)
            if want and want not in loc_text.lower():
                continue
            pid = p["id"]
            desc = ""
            for attempt in range(2):
                try:
                    d = c.get(f"{host}/api/apply/v2/jobs/{pid}", params={"domain": domain})
                    d.raise_for_status()
                    desc = clean_html(d.json().get("job_description"))
                    break
                except Exception:
                    if attempt == 0:
                        time.sleep(1)
            ts = p.get("t_create") or p.get("t_update")
            posted = (datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                      if isinstance(ts, (int, float)) else "")
            jobs.append(Job(
                id=f"{company['name']}:{pid}",
                company=company["name"],
                title=p.get("name", ""),
                location=loc_text,
                url=p.get("canonicalPositionUrl")
                    or f"{host}/careers/job/{pid}?domain={domain}",
                description=desc,
                department=p.get("department") or "",
                posted_at=posted,
            ))
    return jobs
