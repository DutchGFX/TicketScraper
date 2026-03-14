#!/usr/bin/env python3
"""
Scrape events from the Ticketmaster Discovery API (fast, no browser)
and upsert them into the database.

Requires TICKETMASTER_API_KEY environment variable.
Get a free key at: https://developer.ticketmaster.com/

By default, fetches 1000 events. Pass --num-events -1 to fetch all.

Usage
-----
python scripts/scrape_discover_api.py
python scripts/scrape_discover_api.py --postal-code 02101 --radius 50
python scripts/scrape_discover_api.py --num-events 5000
python scripts/scrape_discover_api.py --num-events -1 --end-date 2026-06-01
"""

import argparse
import asyncio
import logging
import pickle
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from speclistings.scraping import discover_all_events
from server import create_app, db
from server.models import Event

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)s  %(message)s")
logger = logging.getLogger(__name__)

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--postal-code", metavar='XXXXX', default=None, help="Postal code to search near")
    parser.add_argument("--radius", type=int, default=None, help="Search radius in miles")
    parser.add_argument("--end-date", default=None, metavar='YYYY-MM-DD', help="Include events up to this date")
    parser.add_argument("--num-events", type=int, default=1000, metavar='N', help="# of events to fetch (-1 for all)")
    parser.add_argument("--no-pickle", action="store_true", help="Skip saving the pickle cache file")
    return parser.parse_args()


def _parse_event_date(event: dict) -> datetime | None:
    start = event.get("dates", {}).get("start", {})
    raw = start.get("dateTime") or start.get("localDate")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def upsert_events(events: list[dict]) -> tuple[int, int]:
    """
    Upsert a list of TM API events into the database.

    Inserts new events and updates metadata on existing ones,
    preserving scrape_tickets for events already in the DB.

    Returns
    -------
    tuple[int, int]
        (inserted, updated) counts
    """
    inserted = updated = 0
    incoming_ids = [raw["id"] for raw in events if raw.get("id")]
    existing = {}
    for i in range(0, len(incoming_ids), 999):
        chunk = incoming_ids[i:i + 999]
        for e in Event.query.filter(Event.id.in_(chunk)).all():
            existing[e.id] = e

    for raw in events:
        event_id = raw.get("id")
        if not event_id:
            continue

        name       = raw.get("name", "")
        url        = raw.get("url")
        event_date = _parse_event_date(raw)
        status     = raw.get("dates", {}).get("status", {}).get("code")
        clf        = (raw.get("classifications") or [{}])[0]
        segment    = clf.get("segment", {}).get("name")
        genre      = clf.get("genre", {}).get("name")
        subgenre   = clf.get("subGenre", {}).get("name")

        if event_id in existing:
            event            = existing[event_id]
            event.name       = name
            event.url        = url
            event.event_date = event_date
            event.status     = status
            event.segment    = segment
            event.genre      = genre
            event.subgenre   = subgenre
            updated += 1
        else:
            db.session.add(Event(
                id=event_id, name=name, url=url, event_date=event_date, status=status,
                segment=segment, genre=genre, subgenre=subgenre,
            ))
            inserted += 1

    db.session.commit()
    return inserted, updated


def main() -> None:
    args = parse_args()
    end_datetime = f"{args.end_date}T23:59:59Z" if args.end_date else None
    max_events = None if args.num_events == -1 else args.num_events

    result = asyncio.run(discover_all_events(args.postal_code, args.radius, end_datetime, max_events))
    events = result["events"]

    # Save pickle cache
    if not args.no_pickle:
        label = args.postal_code or "all"
        out_path = CACHE_DIR / f"discover_api_{label}.pkl"
        out_path.parent.mkdir(exist_ok=True)
        out_path.write_bytes(pickle.dumps(result))
        logger.info(f"Pickle saved → {out_path}")

    # Upsert into DB
    app = create_app()
    with app.app_context():
        inserted, updated = upsert_events(events)
        logger.info(f"DB upsert complete: {inserted} inserted, {updated} updated ({len(events)} total)")


if __name__ == "__main__":
    main()
