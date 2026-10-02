import re
import httpx

URLS = [
    "https://www.postman.com/company/careers/open-positions/",
    "https://clevertap.com/current-openings/",
    "https://www.meesho.io/jobs",
    "https://www.zeta.tech/in/careers/work-with-us/?department=AllDepartments",
    "https://atlan.com/careers/#job-list",
]

MARKERS = {
    "greenhouse": r"greenhouse\.io",
    "lever": r"lever\.co",
    "ashby": r"ashbyhq\.com",
    "workable": r"workable\.com",
    "workday": r"myworkdayjobs\.com",
    "trakstar": r"trakstar\.com",
    "smartrecruiters": r"smartrecruiters\.com",
    "freshteam": r"freshteam\.com",
    "zoho": r"zohorecruit|zoho\.com/recruit",
    "darwinbox": r"darwinbox",
    "keka": r"keka\.com",
}

for url in URLS:
    try:
        r = httpx.get(url, follow_redirects=True, timeout=20,
                      headers={"User-Agent": "Mozilla/5.0"})
        found = [k for k, p in MARKERS.items() if re.search(p, r.text)]
        print(url, "->", found or "unknown")
    except Exception as e:
        print(url, "-> ERROR", e)