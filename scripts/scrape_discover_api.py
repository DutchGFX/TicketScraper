#!/usr/bin/env python3
"""
Scrape events from the Ticketmaster Discovery API (fast, no browser).
Saves results to a pickle and optionally upserts them into the database.

Requires TICKETMASTER_API_KEY environment variable.
Get a free key at: https://developer.ticketmaster.com/

By default, fetches 1000 events. Pass --num-events -1 to fetch all.
Pass --no-db to skip the database upsert and produce a pickle only.

Usage
-----
python scripts/scrape_discover_api.py --no-db
python scripts/scrape_discover_api.py --no-db --postal-code 02101 --radius 50
python scripts/scrape_discover_api.py --num-events 5000
python scripts/scrape_discover_api.py --num-events -1 --end-date 2026-06-01
"""

import argparse
import asyncio
import logging
import pickle
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

from speclistings.scraping import discover_all_events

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
    parser.add_argument("--no-db", action="store_true", help="Skip database upsert (pickle only)")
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
    valid = [e for e in events if e.get("id")]
    if not valid:
        return 0, 0

    df = pd.json_normalize(valid, errors="ignore")

    # Extract nested classifications
    clf = df.get("classifications", pd.Series([[]] * len(df), index=df.index))
    clf = clf.apply(lambda x: (x or [{}])[0] if isinstance(x, list) else {})
    df["segment"] = clf.apply(lambda c: c.get("segment", {}).get("name"))
    df["genre"] = clf.apply(lambda c: c.get("genre", {}).get("name"))
    df["subgenre"] = clf.apply(lambda c: c.get("subGenre", {}).get("name"))

    df["status"] = df.get("dates.status.code")
    df["event_date"] = [_parse_event_date(e) for e in valid]

    cols = ["id", "name", "url", "event_date", "status", "segment", "genre", "subgenre"]
    df = df[cols].where(df[cols].notna(), other=None)

    # Find existing IDs (chunked for SQLite variable limit)
    ids = df["id"].tolist()
    existing_ids = set()
    for i in range(0, len(ids), 999):
        existing_ids.update(r.id for r in Event.query.filter(Event.id.in_(ids[i:i + 999])).with_entities(Event.id))

    mask = df["id"].isin(existing_ids)
    to_insert = df[~mask].to_dict(orient="records")
    to_update = df[mask].assign(updated_at=datetime.now(timezone.utc).replace(tzinfo=None)).to_dict(orient="records")

    if to_insert:
        db.session.bulk_insert_mappings(Event, to_insert)
    if to_update:
        db.session.bulk_update_mappings(Event, to_update)
    db.session.commit()
    return len(to_insert), len(to_update)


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
    if not args.no_db:
        from server import create_app, db  # noqa: PLC0415
        from server.models import Event    # noqa: PLC0415
        app = create_app()
        with app.app_context():
            inserted, updated = upsert_events(events)
            logger.info(f"DB upsert complete: {inserted} inserted, {updated} updated ({len(events)} total)")


if __name__ == "__main__":
    main()
