from concurrent.futures import ThreadPoolExecutor
import json
import time

import httpx
from bs4 import BeautifulSoup

from src import matcher
from src.models import Job
from src.utils import clean_html

UA = "Mozilla/5.0"


def _search(client: httpx.Client, cfg: dict, page: int) -> dict:
    app = cfg["app_id"]
    req = {"indexName": cfg["index"], "hitsPerPage": 50, "page": page, "query": ""}
    if cfg.get("department"):
        req["facetFilters"] = [[f"departmentName:{cfg['department']}"]]
    r = client.post(
        f"https://{app.lower()}-dsn.algolia.net/1/indexes/*/queries",
        json={"requests": [req]},
        headers={
            "X-Algolia-Application-Id": app,
            "X-Algolia-API-Key": cfg["api_key"],
            "Referer": "https://www.rippling.com/",   # the key may be limited to this site
            "Origin": "https://www.rippling.com",
        },
    )
    r.raise_for_status()
    return r.json()["results"][0]


def _flatten(v) -> str:
    if isinstance(v, str):
        return clean_html(v)
    if isinstance(v, dict):
        return "\n".join(t for t in (_flatten(x) for x in v.values()) if t)
    if isinstance(v, list):
        return "\n".join(t for t in (_flatten(x) for x in v) if t)
    return ""


def _from_json(obj) -> str:
    """Longest text stored under any key containing 'description'."""
    best, stack = "", [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            for k, v in o.items():
                if "description" in k.lower():
                    t = _flatten(v)
                    if len(t) > len(best):
                        best = t
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(o, list):
            stack.extend(o)
    return best


def _description(client: httpx.Client, url: str) -> str:
    r = None
    for attempt in range(2):
        try:
            r = client.get(url, headers={"User-Agent": UA})
            r.raise_for_status()
            break
        except Exception:
            r = None
            if attempt == 0:
                time.sleep(1)
    if r is None:
        return ""
    soup = BeautifulSoup(r.text, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if tag and tag.string:
        try:
            text = _from_json(json.loads(tag.string))
            if len(text) > 200:
                return text
        except Exception:
            pass
    for t in soup(["script", "style", "nav", "header", "footer"]):
        t.decompose()
    text = soup.get_text(" ", strip=True)[:30_000]
    if "just a moment" in text.lower()[:200]:     # bot-check page, not a real description
        return ""
    return text


def fetch(company: dict) -> list[Job]:
    country = company.get("country")              # e.g. "IN"; leave out for all countries
    filters = company.get("_filters")
    seen = company.get("_seen_ids") or set()
    found: dict[str, dict] = {}

    limits = httpx.Limits(max_connections=12, max_keepalive_connections=12)
    with httpx.Client(timeout=30, limits=limits) as c:
        page = 0
        while True:
            res = _search(c, company, page)
            for h in res.get("hits", []):
                locs = [l for l in h.get("locations") or []
                        if not country or l.get("countryCode") == country]
                if not locs:
                    continue
                jid = h["jobId"]
                names = [l.get("name", "") for l in locs]
                if jid in found:                  # same job listed once per location
                    for n in names:
                        if n not in found[jid]["locs"]:
                            found[jid]["locs"].append(n)
                    continue
                found[jid] = {
                    "title": (h.get("name") or "").strip(),
                    "url": h.get("url") or f"https://ats.rippling.com/rippling/jobs/{jid}",
                    "dept": h.get("departmentName", ""),
                    "locs": names,
                    "remote": bool(h.get("isRemote")),
                }
            page += 1
            if page >= res.get("nbPages", 0):
                break

        def _build_job(item: tuple[str, dict]) -> Job:
            jid, j = item
            full_id = f"{company['name']}:{jid}"
            loc_text = ", ".join(j["locs"])
            skip_detail = (full_id in seen) or (
                filters is not None and not matcher.passes_header(j["title"], loc_text, filters)
            )
            return Job(
                id=full_id,
                company=company["name"],
                title=j["title"],
                location=loc_text,
                url=j["url"],
                description="" if skip_detail else _description(c, j["url"]),
                department=j["dept"],
                remote=j["remote"],
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = list(pool.map(_build_job, found.items()))
    return jobs
