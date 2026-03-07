#!/usr/bin/env python3
"""
Scrape ticket inventory concurrently using a browser pool.

Loads a discover pickle, selects N future events, and feeds them into a
ScrapingPool where each slot runs independently with its own browser context.

Usage
-----
python scripts/pool_scrape_events_from_discover.py --num-events 50
python scripts/pool_scrape_events_from_discover.py --num-events 100 --slots 10 --random
python scripts/pool_scrape_events_from_discover.py --num-events 50 --filter "NBA"
python scripts/pool_scrape_events_from_discover.py --num-events 50 .cache/discover_api_all.pkl
"""

import argparse
import asyncio
import logging
from pathlib import Path

import pandas as pd

from speclistings.io import load_pickle, load_newest_pkl
from speclistings.parsers import parse_discover_data
from speclistings.pool import ScrapingPool
from speclistings.results import FileResultHandler

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def load_discover_urls(
        path: Path | None = None,
        n: int | None = None,
        filter_str: str | None = None,
        use_random: bool = True,
) -> pd.Series:
    data = load_pickle(path or load_newest_pkl("discover_*.pkl"))
    df = parse_discover_data(data)
    future = df[df["start_date"] > pd.Timestamp.now(tz="America/New_York")]

    if filter_str:
        future = future[future["title"].str.contains(filter_str, case=False, na=False)]

    urls = future["url"].dropna()
    urls = urls[urls.str.startswith("https://www.ticketmaster.com/")]
    return (urls.sample(n) if use_random else urls.head(n)) if n else urls


def add_discover_args(parser: argparse.ArgumentParser) -> None:
    """Add the shared discover-pickle selection arguments to a parser."""
    parser.add_argument("pkl", nargs="?", default=None, help="Path to discover pickle (default: newest discover_*.pkl)")
    parser.add_argument("--num-events", "-n", type=int, required=True, help="Number of events to scrape")
    parser.add_argument("--filter", default=None, help="Case-insensitive substring filter on event title")
    parser.add_argument("--random", action="store_true", help="Pick events at random instead of first N")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    add_discover_args(parser)
    parser.add_argument("--slots", type=int, default=5, help="Number of concurrent browser contexts")
    parser.add_argument("--max-retries", type=int, default=3, help="Max retries per URL")
    parser.add_argument("--headed", action="store_true", help="Run browser in headed mode")
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    urls = load_discover_urls(
        path=Path(args.pkl) if args.pkl else None,
        n=args.num_events,
        filter_str=args.filter,
        use_random=args.random,
    )
    logging.info(f"Selected {len(urls)} event(s) to scrape across {args.slots} slot(s)")

    async with ScrapingPool(
            num_slots=args.slots,
            max_retries=args.max_retries,
            headless=not args.headed,
            result_handler=FileResultHandler(CACHE_DIR),
    ) as pool:
        for url in urls:
            await pool.enqueue(url)
        await pool.join()


if __name__ == "__main__":
    asyncio.run(main())
