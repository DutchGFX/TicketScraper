#!/usr/bin/env python3
"""
Parses a Ticketmaster discover pickle saved by scrape_discover_concerts.py.

The pickle contains:
  - url        : The discover page URL
  - scraped_at : ISO timestamp
  - region     : DMA region code
  - total      : Total event count reported by API
  - events     : List of event dicts from categoryEvents API

This script builds a DataFrame with one row per event and prints it.

Usage
-----
python scripts/parse_discover_pickle.py                       # newest .pkl
python scripts/parse_discover_pickle.py .cache/discover.pkl   # specific file
"""

import logging
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from speclistings.io import load_pickle, load_newest_pkl
from speclistings.parsers import parse_discover_data


def header(title: str):
    """Print a section header."""
    logging.info(f"\n{'=' * 60}\n  {title}\n{'=' * 60}")


def print_events(events_df: pd.DataFrame):
    """Print the events table and summary."""
    header(f"DISCOVERED EVENTS  ({len(events_df)} events)")
    display_cols = ["start_date", "title", "venue", "city", "state", "sold_out", "url"]
    display = events_df[[c for c in display_cols if c in events_df.columns]].copy()
    logging.info(f"\n{display}")


if __name__ == "__main__":
    pkl_path = Path(sys.argv[1]) if len(sys.argv) > 1 else load_newest_pkl("discover_*.pkl")

    data = load_pickle(pkl_path)
    logging.info(f"Region: {data.get('region')}")
    scraped_at = data.get("scraped_at")
    if scraped_at:
        scraped_at = datetime.fromisoformat(scraped_at).astimezone(ZoneInfo("America/New_York"))
    logging.info(f"Scraped at: {scraped_at}")
    logging.info(f"Total reported: {data.get('total')}")

    events_df_ = parse_discover_data(data)
    print_events(events_df_)
