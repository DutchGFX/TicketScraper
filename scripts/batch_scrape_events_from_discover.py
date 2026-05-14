#!/usr/bin/env python3
"""
Scrape ticket inventory for events from a discovery pickle.

Loads a discover pickle, selects N events (first or random), and scrapes
ticket data for each using the same browser pool as pool_scrape_events_from_discover.

Usage
-----
python scripts/batch_scrape_events_from_discover.py --num-events 10
python scripts/batch_scrape_events_from_discover.py --num-events 20 --random
python scripts/batch_scrape_events_from_discover.py --num-events 5 --filter "NBA"
python scripts/batch_scrape_events_from_discover.py --num-events 5 .cache/discover_api_all.pkl
"""

import argparse
import asyncio
import logging
import pickle
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from speclistings.io import load_pickle, load_newest_pkl
from speclistings.parsers import parse_discover_data
from speclistings.pool import ScrapingPool

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)s  %(message)s")


class _CollectingHandler:
    """Accumulates scrape results in memory for batch pickle output."""

    def __init__(self):
        self.results: dict[str, dict] = {}

    async def handle(self, url: str, result: dict) -> None:
        self.results[url] = result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("pkl", nargs="?", default=None, help="Path to discover pickle (default: newest discover_*.pkl)")
    parser.add_argument("--num-events", "-n", type=int, default=10, help="Number of events to scrape")
    parser.add_argument("--filter", default=None, help="Case-insensitive substring filter on event title")
    parser.add_argument("--random", action="store_true", help="Pick random events instead of first N")
    parser.add_argument("--slots", type=int, default=3, help="Number of concurrent browser contexts")
    parser.add_argument("--max-retries", type=int, default=3, help="Max retries per event")
    parser.add_argument("--headed", action="store_true", help="Run browser in headed (visible) mode")
    return parser.parse_args()


def load_discover_urls(path: Path | None, n: int, filter_str: str | None, use_random: bool) -> list[str]:
    data = load_pickle(path or load_newest_pkl("discover_*.pkl"))
    df = parse_discover_data(data)
    future = df[df["start_date"] > pd.Timestamp.now(tz="America/New_York")]

    if filter_str:
        future = future[future["title"].str.contains(filter_str, case=False, na=False)]

    urls = future["url"].dropna()
    urls = urls[urls.str.startswith("https://www.ticketmaster.com/")]
    urls = urls.sample(n) if use_random else urls.head(n)
    return urls.tolist()


async def main() -> None:
    args = parse_args()

    selected = load_discover_urls(
        path=Path(args.pkl) if args.pkl else None,
        n=args.num_events,
        filter_str=args.filter,
        use_random=args.random,
    )
    logging.info(f"Selected {len(selected)} event(s) to scrape")

    collector = _CollectingHandler()
    async with ScrapingPool(
        slots=args.slots,
        max_retries=args.max_retries,
        headless=not args.headed,
        result_handler=collector,
    ) as pool:
        for url in selected:
            await pool.enqueue(url)
        await pool.join()

    out_path = CACHE_DIR / f"events_batch_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.pkl"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_bytes(pickle.dumps(collector.results))
    logging.info(f"Saved {len(collector.results)} result(s) to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())