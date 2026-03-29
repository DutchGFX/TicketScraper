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
import os
import time
from pathlib import Path

import requests
import pandas as pd
from dotenv import load_dotenv

load_dotenv()

from speclistings.io import load_pickle, load_newest_pkl
from speclistings.parsers import parse_discover_data
from speclistings.pool import ScrapingPool
from speclistings.results import DBResultHandler

DEFAULT_API_URL = os.getenv("FLASK_API_URL", "http://127.0.0.1:5000")

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)-8s %(name)s  %(message)s")
logging.getLogger().setLevel(logging.DEBUG)  # override if basicConfig was a no-op due to prior imports

_log_path = Path(__file__).parent.parent / "logs" / "pool_scrape.log"
_log_path.parent.mkdir(exist_ok=True)
_fh = logging.FileHandler(_log_path, encoding="utf-8", mode="w")
_fh.setFormatter(logging.root.handlers[0].formatter)
logging.root.addHandler(_fh)
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


def load_urls_from_api() -> list[str]:
    r = requests.get(f"{DEFAULT_API_URL}/api/events/scrape-urls", timeout=10)
    r.raise_for_status()
    data = r.json()
    urls, skipped = data["urls"], data["skipped"]
    logger.info(f"Loaded {len(urls)} event(s) from API ({skipped} skipped — ok with 0 seats)")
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
                        help="Load from file instead of DB. Optionally specify path; defaults to newest discover_*.pkl")
    parser.add_argument("--num-events", "-n", type=int, default=None, help="Max events to scrape")
    parser.add_argument("--filter", default=None, help="Case-insensitive substring filter on title (pickle mode only)")
    parser.add_argument("--random", action="store_true", help="Pick random events instead of first N (file mode only)")
    parser.add_argument("--slots", type=int, default=10, help="Number of concurrent browser contexts")
    parser.add_argument("--browsers", type=int, default=1, help="Number of browser processes to distribute slots across")
    parser.add_argument("--max-retries", type=int, default=5, help="Max retries per URL")
    parser.add_argument("--headed", action="store_true", help="Run browser in headed mode")
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    if args.pickle is not False:
        pkl_path = Path(args.pickle) if isinstance(args.pickle, str) else None
        urls = load_urls_from_pickle(pkl_path, args.num_events, args.filter, args.random)
    else:
        urls = load_urls_from_api()
        if args.num_events:
            urls = urls[:args.num_events]

    logger.info(f"Scraping {len(urls)} event(s) across {args.slots} slot(s)")
    logger.info(f"Posting results to {DEFAULT_API_URL}")

    start = time.perf_counter()
    async with ScrapingPool(
            slots=args.slots,
            browsers=args.browsers,
            max_retries=args.max_retries,
            headless=not args.headed,
            result_handler=DBResultHandler(DEFAULT_API_URL),
    ) as pool:
        for url in urls:
            await pool.enqueue(url)
        await pool.join()
    elapsed = time.perf_counter() - start

    logger.info(f"\nDone — {len(urls)} events in {int(elapsed // 60)}m {int(elapsed % 60)}s "
                f"({elapsed / len(urls):.1f} s/event)")


if __name__ == "__main__":
    asyncio.run(main())
