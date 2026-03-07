#!/usr/bin/env python3
"""
Scrape ticket inventory for events from a discovery pickle.

Loads a discover pickle, selects N events (first or random), and runs
scrape_multiple_events to collect ticket data for each.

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

from pool_scrape_events_from_discover import add_discover_args, load_discover_urls
from speclistings.scraping import scrape_multiple_events

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    add_discover_args(parser)
    parser.add_argument("--max-retries", type=int, default=3, help="Max retries per event")
    parser.add_argument("--headed", action="store_true", help="Run browser in headed (visible) mode")
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    selected = load_discover_urls(
        path=Path(args.pkl) if args.pkl else None,
        n=args.num_events,
        filter_str=args.filter,
        use_random=args.random,
    )
    logging.info(f"Selected {len(selected)} event(s) to scrape")

    results = await scrape_multiple_events(selected.tolist(), max_retries=args.max_retries, headless=not args.headed)

    out_path = CACHE_DIR / f"events_batch_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.pkl"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_bytes(pickle.dumps(results))
    logging.info(f"Saved results to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
