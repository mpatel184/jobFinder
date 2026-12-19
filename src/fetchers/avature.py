from concurrent.futures import ThreadPoolExecutor
import json
import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from src.models import Job
from src.utils import clean_html

UA = {"User-Agent": "Mozilla/5.0"}
LINK = re.compile(r'/careers/JobDetail/[^"\'\s<>?#]+')
PAGE = 12
MAX_PAGES = 15


def _links(client, base):
    seen, order = set(), []
    for page in range(MAX_PAGES):
        sep = "&" if "?" in base else "?"
        r = client.get(f"{base}{sep}jobOffset={page * PAGE}")
        r.raise_for_status()
        new = [l for l in dict.fromkeys(LINK.findall(r.text)) if l not in seen]
        if not new:
            break
        seen.update(new)
        order += new
    return order


def _ld(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text() or "", strict=False)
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
    return ", ".join(p for p in parts
                     if isinstance(p, str) and p.strip().lower() not in ("", "none", "null"))


CITIES = {"pune", "mumbai", "bengaluru", "bangalore", "hyderabad", "london",
          "singapore", "tokyo", "sydney", "frankfurt", "paris", "princeton"}


def _city_from_slug(slug: str) -> str:
    last = slug.split("-")[-1]
    return last if last.lower() in CITIES else ""


def fetch(company: dict) -> list[Job]:
    base = company["url"]
    seen = company.get("_seen_ids") or set()

    def _fetch_one(c: httpx.Client, path: str) -> Job | None:
        url = urljoin(base, path)
        head, _, jid = path.rstrip("/").rpartition("/")
        slug = head.rsplit("/", 1)[-1]
        full_id = f"{company['name']}:{jid}"
        if full_id in seen:
            return Job(
                id=full_id,
                company=company["name"],
                title=slug.replace("-", " ").strip(),
                location=_city_from_slug(slug),
                url=url,
                description="",
            )
        try:
            r = c.get(url)
            r.raise_for_status()
        except Exception:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        ld = _ld(soup)
        og = soup.find("meta", property="og:title")
        h1 = soup.find("h1")
        title = (ld.get("title")
                 or (og["content"] if og and og.get("content") else "")
                 or (h1.get_text(strip=True) if h1 else "")
                 or slug.replace("-", " "))
        desc = clean_html(ld.get("description"))
        if not desc:
            for t in soup(["script", "style", "nav", "header", "footer"]):
                t.decompose()
            desc = soup.get_text(" ", strip=True)[:8000]
        return Job(
            id=full_id,
            company=company["name"],
            title=title.strip(),
            location=_location(ld) or _city_from_slug(slug),
            url=url,
            description=desc,
            posted_at=ld.get("datePosted", ""),
        )

    limits = httpx.Limits(max_connections=12, max_keepalive_connections=12)
    with httpx.Client(timeout=30, follow_redirects=True, headers=UA, limits=limits) as c:
        paths = _links(c, base)
        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = [j for j in pool.map(lambda p: _fetch_one(c, p), paths) if j is not None]
    return jobs
