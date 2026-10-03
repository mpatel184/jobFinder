import asyncio
import json
import sys
from playwright.async_api import async_playwright

URL = sys.argv[1]


def short(o, n=150):
    if isinstance(o, dict):
        return {k: short(v, n) for k, v in o.items()}
    if isinstance(o, list):
        return [short(v, n) for v in o[:2]]
    return o[:n] if isinstance(o, str) else o


async def main():
    found = {}

    async def on_resp(resp):
        if "algolia" in resp.url and "/queries" in resp.url and "url" not in found:
            try:
                data = await resp.json()
            except Exception:
                return
            found["url"] = resp.url
            found["headers"] = resp.request.headers
            found["post"] = resp.request.post_data
            found["data"] = data

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        page.on("response", on_resp)
        await page.goto(URL, wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(4000)
        await browser.close()

    if not found:
        print("No Algolia request captured")
        return
    print("URL:", found["url"])
    print("HEADERS:", {k: v for k, v in found["headers"].items() if "algolia" in k.lower()})
    print("POST:", (found["post"] or "")[:1200])
    res = found["data"]["results"][0]
    print("nbHits:", res.get("nbHits"), "nbPages:", res.get("nbPages"),
          "hitsPerPage:", res.get("hitsPerPage"))
    print("FIRST HIT:")
    print(json.dumps(short(res["hits"][0]), indent=1))


asyncio.run(main())
