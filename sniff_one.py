import asyncio
import sys
from playwright.async_api import async_playwright

URL = sys.argv[1]
KEYS = ("job", "career", "opening", "position", "posting", "ajax", "wp-json", "graphql", "algolia")


async def main():
    hits = []

    async def on_resp(resp):
        if resp.request.resource_type in ("xhr", "fetch") and \
           any(k in resp.url.lower() for k in KEYS):
            try:
                body = (await resp.text())[:300].replace("\n", " ")
            except Exception:
                body = ""
            hits.append((resp.request.method, resp.url,
                         resp.request.post_data, body))

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        page.on("response", on_resp)
        await page.goto(URL, wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(4000)
        await browser.close()

    for method, url, post_data, body in hits:
        print(method, url[:160])
        if post_data:
            print("  POST DATA:", post_data[:300])
        print("  BODY:", body)


asyncio.run(main())
