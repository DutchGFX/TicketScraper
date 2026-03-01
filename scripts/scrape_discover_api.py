#!/usr/bin/env python3
"""
Scrape events from the Ticketmaster Discovery API (fast, no browser).

Requires TICKETMASTER_API_KEY environment variable.
Get a free key at: https://developer.ticketmaster.com/

By default, fetches up to 1000 events. Pass --num-events -1 to fetch all events.

Usage
-----
python scripts/scrape_discover_api.py
python scripts/scrape_discover_api.py --postal-code 02101 --radius 50
python scripts/scrape_discover_api.py --num-events -1
python scripts/scrape_discover_api.py --num-events -1 --end-date 2026-06-01
"""

import argparse
import asyncio
import logging
import pickle
from pathlib import Path

from speclistings.scraping import discover_all_events, discover_events_api

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)-8s  %(message)s")

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--postal-code", default=None, help="Postal code to search near")
    parser.add_argument("--radius", type=int, default=None, help="Search radius in miles")
    parser.add_argument("--end-date", default=None, help="End date (YYYY-MM-DD)")
    parser.add_argument("--page", type=int, default=None, help="Fetch a single page (0-indexed)")
    parser.add_argument("--num-events", type=int, default=1000,
                        help="Number of events to fetch (default: 1000, -1 for all)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    end_datetime = f"{args.end_date}T23:59:59Z" if args.end_date else None
    num_events = None if args.num_events == -1 else args.num_events

    if num_events is None:
        result = asyncio.run(discover_all_events(
            postal_code=args.postal_code,
            radius=args.radius,
            end_datetime=end_datetime,
        ))
    else:
        result = asyncio.run(discover_events_api(
            postal_code=args.postal_code,
            radius=args.radius,
            end_datetime=end_datetime,
            num_events=num_events,
            page=args.page,
        ))

    label = args.postal_code or "all"
    out_path = CACHE_DIR / f"discover_api_{label}.pkl"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_bytes(pickle.dumps(result))

    logging.info(f"Saved {len(result['events'])} events to {out_path}")


if __name__ == "__main__":
    main()
