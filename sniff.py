import asyncio
from playwright.async_api import async_playwright

URLS = [
    "https://www.postman.com/company/careers/open-positions/",
    "https://clevertap.com/current-openings/",
    "https://www.meesho.io/jobs",
    "https://www.zeta.tech/in/careers/work-with-us/?department=AllDepartments",
    "https://atlan.com/careers/#job-list",
]
KEYS = ("job", "career", "opening", "posting", "position", "greenhouse",
        "lever", "ashby", "workable", "smartrecruiters", "graphql")

async def sniff(browser, url):
    hits = set()
    page = await browser.new_page()

    def on_response(resp):
        if resp.request.resource_type in ("xhr", "fetch") and \
           any(k in resp.url.lower() for k in KEYS):
            hits.add((resp.request.method, resp.url))

    page.on("response", on_response)
    try:
        await page.goto(url, wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(3000)
    except Exception as e:
        print(url, "-> ERROR", e)
    frames = [f.url for f in page.frames if f.url.startswith("http") and f.url != url]
    await page.close()

    print("\n" + url)
    for method, u in sorted(hits):
        print("  ", method, u[:150])
    for f in frames:
        print("   iframe:", f[:150])

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for url in URLS:
            await sniff(browser, url)
        await browser.close()

asyncio.run(main())