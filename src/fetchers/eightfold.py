from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import time

import httpx

from src import matcher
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
    filters = company.get("_filters")
    seen = company.get("_seen_ids") or set()

    def _build_job(c: httpx.Client, p: dict, loc_text: str) -> Job:
        pid = p["id"]
        job_id = f"{company['name']}:{pid}"
        title = p.get("name", "")
        skip_detail = (job_id in seen) or (
            filters is not None and not matcher.passes_header(title, loc_text, filters)
        )
        desc = ""
        if not skip_detail:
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
        return Job(
            id=job_id,
            company=company["name"],
            title=title,
            location=loc_text,
            url=p.get("canonicalPositionUrl")
                or f"{host}/careers/job/{pid}?domain={domain}",
            description=desc,
            department=p.get("department") or "",
            posted_at=posted,
        )

    limits = httpx.Limits(max_connections=12, max_keepalive_connections=12)
    with httpx.Client(timeout=30, headers=UA, limits=limits) as c:
        matching = []
        for p in _positions(c, host, domain):
            locs = p.get("locations") or [p.get("location") or ""]
            loc_text = ", ".join(l for l in locs if l)
            if want and want not in loc_text.lower():
                continue
            matching.append((p, loc_text))
        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = list(pool.map(lambda item: _build_job(c, item[0], item[1]), matching))
    return jobs
