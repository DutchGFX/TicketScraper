#!/usr/bin/env python3
"""
Scrapes ticket inventory from a Ticketmaster event page using Playwright.

Intercepts three XHR calls made during page load and saves them to a pickle:
  - quickpicks      — best available picks (section/row/qty, paginated)
  - facets          — full section inventory with availability and offer IDs
  - totalpricerange — offer ID → total price mapping

Usage:
    python scripts/scrape_ticketmaster.py [URL]

Requires:
    pip install playwright && playwright install chromium
"""

import asyncio
import logging
import pickle
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright, Response

from speclistings.io import slugify

logging.basicConfig(level=logging.INFO, format="%(message)s")

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# ORDER MATTERS: totalpricerange before facets — its URL contains both keywords.
TARGET_ENDPOINTS = [
    ("totalpricerange", lambda u: "totalpricerange" in u),
    ("quickpicks", lambda u: "quickpicks" in u),
    ("facets", lambda u: "facets" in u and "compress=places" in u and "show=places" in u and "by=section" in u),
]
TARGET_KEYS = {key for key, _ in TARGET_ENDPOINTS}


def classify_url(url: str) -> str | None:
    """Return the endpoint key for the first matching rule, or None to ignore."""
    url_lower = url.lower()
    for key, predicate in TARGET_ENDPOINTS:
        if predicate(url_lower):
            return key
    return None


async def scrape(url: str) -> dict:
    """
    Navigate to *url* in a Chromium browser and intercept the three target
    XHR responses. Closes the browser as soon as all three arrive (or after
    a 20s timeout). Returns a dict with the URL, timestamp, and intercepts.
    """
    intercepted: dict[str, dict] = {}
    all_received = asyncio.Event()

    async def handle_response(response: Response):
        if "json" not in response.headers.get("content-type", ""):
            return
        key = classify_url(response.url)
        if key is None:
            return
        try:
            body = await response.json()
            intercepted[key] = {"url": response.url, "status": response.status, "body": body}
            logging.info(f"  [✓] {key:<20} {response.status}  {response.url[:70]}")
            if intercepted.keys() >= TARGET_KEYS:
                all_received.set()
        except Exception as exc:
            logging.warning(f"  [!] {response.url[:60]}: {exc}")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            timezone_id="America/New_York",
        )
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        page = await context.new_page()
        page.on("response", handle_response)

        logging.info(f"Navigating → {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)

        try:
            await asyncio.wait_for(all_received.wait(), timeout=20)
            logging.info("  All intercepts received.")
        except asyncio.TimeoutError:
            missing = TARGET_KEYS - intercepted.keys()
            logging.warning(f"  Timeout — missing: {missing}")
            await page.wait_for_timeout(3_000)

        await browser.close()

    return {"url": url, "scraped_at": datetime.utcnow().isoformat(), "intercepted": intercepted}


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else (
        "https://www.ticketmaster.com/wwe-monday-night-raw-boston-massachusetts-03-23-2026/event/0100635FC1A1BF4B"
    )

    data = asyncio.run(scrape(url))

    out_path = CACHE_DIR / f"{slugify(url)}_{int(time.time())}.pkl"
    with open(out_path, "wb") as fh:
        pickle.dump(data, fh)

    logging.info(f"\nSaved → {out_path}")
    for key, r in data["intercepted"].items():
        body = r["body"]
        count = len(body) if isinstance(body, list) else len(body.get("facets", body.get("picks", [])))
        logging.info(f"  {key:<20} ({count} entries)")
    if missing := TARGET_KEYS - data["intercepted"].keys():
        logging.warning(f"  Missing: {missing}")
