from concurrent.futures import ThreadPoolExecutor
import json
import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from src.models import Job
from src.utils import clean_html

UA = {"User-Agent": "Mozilla/5.0"}

def _jobposting_ld(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw, strict=False)   # allow raw newlines in strings
        except Exception:
            continue
        for item in (data if isinstance(data, list) else [data]):
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return {}

def _location(ld: dict) -> str:
    loc = ld.get("jobLocation")
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    addr = (loc or {}).get("address", {})
    if not isinstance(addr, dict):
        return str(addr or "")
    parts = [addr.get("addressLocality"), addr.get("addressRegion"),
             addr.get("addressCountry")]
    return ", ".join(p for p in parts if isinstance(p, str) and p.strip().lower() not in ("", "none", "null"))

def fetch(company: dict) -> list[Job]:
    base = company["url"].split("#")[0]
    seen = company.get("_seen_ids") or set()

    def _fetch_one(c: httpx.Client, path: str) -> Job | None:
        full_id = f"{company['name']}:{path.strip('/').split('/')[-1]}"
        url = urljoin(base, path)
        if full_id in seen:
            return Job(
                id=full_id,
                company=company["name"],
                title="",
                location="",
                url=url,
                description="",
            )
        try:
            d = c.get(url)
            d.raise_for_status()
        except Exception:
            return None
        soup = BeautifulSoup(d.text, "html.parser")
        ld = _jobposting_ld(soup)
        og_title = soup.find("meta", property="og:title")
        page_title = soup.find("title")
        title = (
            ld.get("title")
            or (og_title["content"] if og_title and og_title.get("content") else "")
            or (page_title.get_text(strip=True).split(" - ")[0] if page_title else "")
        )
        desc = clean_html(ld.get("description"))
        if not desc:
            for t in soup(["script", "style", "nav", "header", "footer"]):
                t.decompose()
            desc = soup.get_text(" ", strip=True)[:6000]
        if not title:
            return None
        return Job(
            id=full_id,
            company=company["name"],
            title=title,
            location=_location(ld),
            url=url,
            description=desc,
            posted_at=ld.get("datePosted", ""),
        )

    limits = httpx.Limits(max_connections=12, max_keepalive_connections=12)
    with httpx.Client(timeout=30, follow_redirects=True, headers=UA, limits=limits) as c:
        r = c.get(base)
        r.raise_for_status()
        paths = list(dict.fromkeys(re.findall(r'href="(/jobs/[^"]+)"', r.text)))
        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = [j for j in pool.map(lambda p: _fetch_one(c, p), paths) if j is not None]

    return jobs