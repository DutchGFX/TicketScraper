#!/usr/bin/env python3
"""
Scrape the Ticketmaster concerts discovery page.

Fetches all events for a given region by:
  1. Loading the page and extracting page 0 from __NEXT_DATA__ (SSR, free)
  2. Replaying the categoryEvents API for pages 1..N using session cookies

Output is saved to .cache/discover_concerts_<region>.pkl

Usage
-----
python scripts/scrape_discover_concerts.py            # default region 200
python scripts/scrape_discover_concerts.py --region 202
python scripts/scrape_discover_concerts.py --max-pages 5
"""

import argparse
import asyncio
import logging
import pickle
from pathlib import Path

from speclistings.scraping import scrape_discover

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--region", default="200", help="DMA region code (default: 200 = Boston)")
    parser.add_argument("--max-pages", type=int, default=5, help="Stop after this many pages")
    parser.add_argument("--category", type=str, default='sports', help="One of concerts, sports, theater, or family")
    return parser.parse_args()


def main() -> None:
    args_ = _parse_args()
    result_ = asyncio.run(scrape_discover(region=args_.region, max_pages=args_.max_pages, category=args_.category))
    out_path_ = CACHE_DIR / f"discover_{args_.category}_{args_.region}.pkl"
    out_path_.parent.mkdir(exist_ok=True)
    out_path_.write_bytes(pickle.dumps(result_))
    logging.info(f"Saved → {out_path_}")


if __name__ == "__main__":
    main()
