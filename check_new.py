import re
import httpx

H = {"User-Agent": "Mozilla/5.0"}


def greenhouse(board):
    r = httpx.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
                  headers=H, timeout=30)
    if r.status_code != 200:
        return f"HTTP {r.status_code}"
    jobs = r.json()["jobs"]
    india = [j for j in jobs if "india" in (j.get("location") or {}).get("name", "").lower()]
    return f"{len(jobs)} jobs, {len(india)} in India, e.g. {[j['title'] for j in india[:3]]}"


def eightfold():
    r = httpx.get("https://career.mlp.com/api/apply/v2/jobs",
                  params={"domain": "mlp.com", "start": 0, "num": 10},
                  headers=H, timeout=30)
    if r.status_code != 200:
        return f"HTTP {r.status_code}"
    d = r.json()
    return f"{d.get('count')} jobs total, e.g. {[p.get('name') for p in d.get('positions', [])[:3]]}"


def avature():
    url = ("https://bloomberg.avature.net/careers/SearchJobs/"
           "?1845=%5B162478%2C162575%2C162477%5D&1845_format=3996"
           "&listFilterMode=1&jobRecordsPerPage=12")
    r = httpx.get(url, headers=H, timeout=30, follow_redirects=True)
    if "just a moment" in r.text.lower()[:2000]:
        return "blocked by a bot check"
    links = list(dict.fromkeys(re.findall(r'/careers/JobDetail/[^"\'\s<>]+', r.text)))
    return f"HTTP {r.status_code}, {len(links)} job links, e.g. {links[:2]}"


for name, fn in [("Databricks (greenhouse)", lambda: greenhouse("databricks")),
                 ("Rubrik (greenhouse)", lambda: greenhouse("rubrik")),
                 ("Millennium (eightfold)", eightfold),
                 ("Bloomberg (avature)", avature)]:
    try:
        print(name, "->", fn())
    except Exception as e:
        print(name, "-> ERROR", e)
