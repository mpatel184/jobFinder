from concurrent.futures import ThreadPoolExecutor
import json
import time
from urllib.parse import urlparse

import httpx

from src import matcher
from src.models import Job
from src.utils import clean_html

UA = "Mozilla/5.0"
PAGE_SIZE = 50


def _extract_ph_json(html_text: str, marker: str):
    """Decode the JSON literal assigned to a `phApp.<prop> = ...` variable."""
    idx = html_text.find(marker)
    if idx == -1:
        return None
    val, _ = json.JSONDecoder().raw_decode(html_text, idx + len(marker))
    return val


def _format_location(posting: dict, detail: dict) -> str:
    for src in (posting, detail):
        for key in ("cityStateCountry", "location"):
            val = (src.get(key) or "").strip()
            if val:
                return val
    parts = [
        detail.get("city") or posting.get("city"),
        detail.get("state") or posting.get("state"),
        detail.get("country") or posting.get("country"),
    ]
    return ", ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())


def _post_widget(
    client: httpx.Client,
    widgets_url: str,
    payload: dict,
    headers: dict,
    retries: int = 2,
) -> dict:
    for attempt in range(retries + 1):
        try:
            r = client.post(widgets_url, json=payload, headers=headers)
            r.raise_for_status()
            return r.json()
        except Exception:
            if attempt >= retries:
                raise
            time.sleep(1.0 * (attempt + 1))
    return {}


def fetch(company: dict) -> list[Job]:
    search_url = company["url"]
    parsed = urlparse(search_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    widgets_url = f"{origin}/widgets"

    selected_fields = {}
    if company.get("country"):
        c_val = company["country"]
        selected_fields["country"] = c_val if isinstance(c_val, list) else [c_val]
    if company.get("categories"):
        cats = company["categories"]
        selected_fields["category"] = cats if isinstance(cats, list) else [cats]

    want = (company.get("location_contains") or "").lower()
    filters = company.get("_filters")
    seen = company.get("_seen_ids") or set()

    limits = httpx.Limits(max_connections=12, max_keepalive_connections=12)
    with httpx.Client(
        timeout=30,
        follow_redirects=True,
        headers={"User-Agent": UA},
        limits=limits,
    ) as client:
        page_resp = client.get(search_url)
        page_resp.raise_for_status()
        html_text = page_resp.text

        session_params = _extract_ph_json(html_text, "phApp.sessionParams = ") or {}
        page_id = _extract_ph_json(html_text, "phApp.pageId = ") or "page11-ds"
        ddo = _extract_ph_json(html_text, "phApp.ddo = ") or {}
        site_data = (ddo.get("siteConfig") or {}).get("data") or {}

        csrf_token = session_params.get("csrfToken", "")
        ref_num = company.get("ref_num") or site_data.get("refNum", "")
        site_type = company.get("site_type") or site_data.get("siteType", "external")
        locale = company.get("locale") or site_data.get("locale", "en_us")
        site_country = company.get("site_country") or site_data.get("country", "us")

        api_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Referer": search_url,
            "Origin": origin,
        }
        if csrf_token:
            api_headers["X-CSRF-TOKEN"] = csrf_token

        postings = []
        offset = 0
        total_hits = None
        while True:
            payload = {
                "lang": locale,
                "deviceType": "desktop",
                "country": site_country,
                "pageName": "search-results",
                "refNum": ref_num,
                "siteType": site_type,
                "pageId": page_id,
                "ddoKey": "refineSearch",
                "sortBy": "",
                "subsearch": "",
                "from": offset,
                "jobs": True,
                "counts": True,
                "all_fields": ["category", "country", "state", "city", "jobType"],
                "size": PAGE_SIZE,
                "clearAll": False,
                "jdsource": "facets",
                "isSliderEnable": False,
                "keywords": company.get("keywords", ""),
                "global": True,
                "selected_fields": selected_fields,
                "locationData": {},
            }
            data = _post_widget(client, widgets_url, payload, api_headers)
            refine = data.get("refineSearch") or {}
            if total_hits is None:
                total_hits = refine.get("totalHits", 0)
            batch = (refine.get("data") or {}).get("jobs") or []
            postings.extend(batch)
            offset += len(batch)
            if not batch or offset >= total_hits:
                break

        filtered_postings = []
        seen_ids = set()
        for p in postings:
            seq = p.get("jobSeqNo") or ""
            job_id = p.get("reqId") or seq or p.get("jobId")
            if not job_id or job_id in seen_ids:
                continue
            seen_ids.add(job_id)

            loc_preview = _format_location(p, {})
            if want and want not in loc_preview.lower():
                continue
            filtered_postings.append((p, seq, job_id, loc_preview))

        def _build_job(item: tuple[dict, str, str, str]) -> Job | None:
            p, seq, job_id, loc_preview = item
            full_id = f"{company['name']}:{job_id}"
            preview_title = (p.get("title") or "").strip()
            skip_detail = (full_id in seen) or (
                filters is not None
                and not matcher.passes_header(preview_title, loc_preview, filters)
            )
            detail = {}
            if seq and not skip_detail:
                try:
                    detail_resp = _post_widget(
                        client,
                        widgets_url,
                        {
                            "lang": locale,
                            "deviceType": "desktop",
                            "country": site_country,
                            "pageName": "job",
                            "refNum": ref_num,
                            "siteType": site_type,
                            "ddoKey": "jobDetail",
                            "jobSeqNo": seq,
                        },
                        api_headers,
                    )
                    detail = ((detail_resp.get("jobDetail") or {}).get("data") or {}).get("job") or {}
                except Exception:
                    detail = {}

            loc = _format_location(p, detail)
            if want and want not in loc.lower():
                return None

            desc = clean_html(detail.get("description") or p.get("description"))
            apply_url = (
                detail.get("applyUrl")
                or p.get("applyUrl")
                or f"{origin}/{site_country}/en/job/{seq}"
            )
            title = (detail.get("title") or preview_title).strip()
            if not title:
                return None

            return Job(
                id=full_id,
                company=company["name"],
                title=title,
                location=loc,
                url=apply_url,
                description=desc,
                department=detail.get("category") or p.get("category") or "",
                remote=bool(
                    detail.get("isRemote")
                    or p.get("isRemote")
                    or "remote" in loc.lower()
                ),
                posted_at=detail.get("postedDate") or p.get("postedDate") or p.get("dateCreated") or "",
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = [j for j in pool.map(_build_job, filtered_postings) if j is not None]
    return jobs

