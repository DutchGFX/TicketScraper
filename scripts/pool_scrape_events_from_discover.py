#!/usr/bin/env python3
"""
Scrape ticket inventory concurrently using a browser pool.

By default, reads events with scrape_tickets=True from the database.
Pass a discover pickle path (or --pickle) to load from a pickle instead.

Usage
-----
python scripts/pool_scrape_events_from_discover.py                          # DB, all scrape_tickets=True
python scripts/pool_scrape_events_from_discover.py --slots 10
python scripts/pool_scrape_events_from_discover.py --pickle                 # newest discover_*.pkl
python scripts/pool_scrape_events_from_discover.py --pickle .cache/foo.pkl
python scripts/pool_scrape_events_from_discover.py --pickle --num-events 50 --filter "NBA" --random
"""

import argparse
import asyncio
import logging
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

from speclistings.io import load_pickle, load_newest_pkl
from speclistings.parsers import parse_discover_data
from speclistings.pool import ScrapingPool
from speclistings.results import FileResultHandler
from server import create_app
from server.models import Event

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)s  %(message)s")
logger = logging.getLogger(__name__)


def load_urls_from_db() -> list[str]:
    app = create_app()
    with app.app_context():
        events = Event.query.filter_by(scrape_tickets=True).order_by(Event.event_date.asc()).all()
        urls = [e.url for e in events if e.url]
    logger.info(f"Loaded {len(urls)} event(s) from DB (scrape_tickets=True)")
    return urls


def load_urls_from_pickle(
        path: Path | None = None,
        n: int | None = None,
        filter_str: str | None = None,
        use_random: bool = False,
) -> list[str]:
    data = load_pickle(path or load_newest_pkl("discover_*.pkl"))
    df = parse_discover_data(data)
    future = df[df["start_date"] > pd.Timestamp.now(tz="America/New_York")]

    if filter_str:
        future = future[future["title"].str.contains(filter_str, case=False, na=False)]

    urls = future["url"].dropna()
    urls = urls[urls.str.startswith("https://www.ticketmaster.com/")]
    if n:
        urls = urls.sample(n) if use_random else urls.head(n)

    logger.info(f"Loaded {len(urls)} event(s) from pickle")
    return urls.tolist()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)

    parser.add_argument("--pickle", nargs="?", const=True, default=False, metavar="PATH",
                        help="Load from pickle instead of DB. Optionally specify path; defaults to newest discover_*.pkl")
    parser.add_argument("--num-events", "-n", type=int, default=None, help="Max events to scrape (pickle mode only)")
    parser.add_argument("--filter", default=None, help="Case-insensitive substring filter on title (pickle mode only)")
    parser.add_argument("--random", action="store_true", help="Pick events at random instead of first N (pickle mode only)")

    parser.add_argument("--slots", type=int, default=5, help="Number of concurrent browser contexts")
    parser.add_argument("--max-retries", type=int, default=3, help="Max retries per URL")
    parser.add_argument("--headed", action="store_true", help="Run browser in headed mode")
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    if args.pickle is not False:
        pkl_path = Path(args.pickle) if isinstance(args.pickle, str) else None
        urls = load_urls_from_pickle(pkl_path, args.num_events, args.filter, args.random)
    else:
        urls = load_urls_from_db()

    logger.info(f"Scraping {len(urls)} event(s) across {args.slots} slot(s)")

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
