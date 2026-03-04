#!/usr/bin/env python3
"""
Scrape ticket inventory for events from a discovery pickle.

Loads a discover pickle, selects N events (first or random), and runs
scrape_multiple_events to collect ticket data for each.

Usage
-----
python scripts/scrape_events_from_discover.py --num-events 10
python scripts/scrape_events_from_discover.py --num-events 20 --random
python scripts/scrape_events_from_discover.py --num-events 5 .cache/discover_api_all.pkl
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
from speclistings.scraping import scrape_multiple_events

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pkl", nargs="?", default=None, help="Path to discover pickle (default: newest discover_*.pkl)")
    parser.add_argument("--num-events", '-n', type=int, required=True, help="Number of events to scrape")
    parser.add_argument("--random", action="store_true", help="Pick N events at random instead of the first N")
    parser.add_argument("--max-retries", type=int, default=3, help="Max retries per event (default: 3)")
    parser.add_argument("--headed", action="store_true", help="Run browser in headed (visible) mode")
    return parser.parse_args()


def get_urls(data: dict, n: int, use_random: bool) -> pd.Series:
    df = parse_discover_data(data)
    future = df[df["start_date"] > pd.Timestamp.now(tz="America/New_York")]["url"].dropna()
    return future.sample(n) if use_random else future.head(n)


async def main() -> None:
    args = parse_args()

    pkl_path = Path(args.pkl) if args.pkl else load_newest_pkl("discover_*.pkl")
    data = load_pickle(pkl_path)
    selected = get_urls(data, args.num_events, args.random)

    results = await scrape_multiple_events(selected.tolist(), max_retries=args.max_retries, headless=not args.headed)

    out_path = CACHE_DIR / f"events_batch_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.pkl"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_bytes(pickle.dumps(results))
    logging.info(f"Saved results to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
