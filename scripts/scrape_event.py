#!/usr/bin/env python3
"""
Scrapes ticket inventory from a Ticketmaster event page using Playwright.

Intercepts three XHR calls made during page load, then paginates through all
quickpicks by injecting fetch() calls into the page context to reuse its
cookies and auth headers:

  - quickpicks      — all available picks (section/row/seats, paginated)
  - facets          — full section inventory with availability and offer IDs
  - totalpricerange — offer ID → total price mapping

Usage
-----
python scripts/scrape_ticketmaster.py [URL]

Requirements
------------
pip install playwright && playwright install chromium
"""

import argparse
import asyncio
import logging
import pickle
import time
from pathlib import Path

from speclistings.io import slugify
from speclistings.scraping import scrape_event, TARGET_KEYS

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def parse_args():
    parser = argparse.ArgumentParser(description="Scrape a Ticketmaster event page.")
    parser.add_argument(
        "url",
        nargs="?",
        default="https://www.ticketmaster.com/wwe-monday-night-raw-boston-massachusetts-03-23-2026/event/0100635FC1A1BF4B",
        help="Ticketmaster event page URL",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    url = args.url

    # actual scraping
    data = asyncio.run(scrape_event(url))

    # save to file
    out_path = CACHE_DIR / f"{slugify(url)}_{int(time.time())}.pkl"
    with open(out_path, "wb") as fh:
        pickle.dump(data, fh)

    # log the results
    logging.info(f"\nSaved → {out_path}")
    for key, r in data["intercepted"].items():
        body = r["body"]
        count = len(body) if isinstance(body, list) else len(body.get("picks", body.get("facets", [])))
        logging.info(f"  {key:<20} ({count} entries)")
    if missing := TARGET_KEYS - data["intercepted"].keys():
        logging.warning(f"  Missing: {missing}")
