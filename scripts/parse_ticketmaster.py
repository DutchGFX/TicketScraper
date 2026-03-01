#!/usr/bin/env python3
"""
Parses a Ticketmaster event pickle saved by scrape_ticketmaster.py.

The pickle contains three pre-classified XHR intercepts:

  quickpicks      — All available picks (section/row/seats, paginated).
                    Each pick has a section, row, max quantity, and
                    offerGroups[] containing specific seat IDs and offer IDs.

  facets          — Full section-level inventory. One entry per unique
                    section/offer combination (~125 entries). Each entry has a
                    section name, seat count, availability flag, inventory type
                    (primary/resale), offer type, and offer ID(s).

  totalpricerange — Offer ID → total price mapping. Used to join prices onto
                    both quickpicks and facets entries.

This script builds two DataFrames and prints them:

  1. Picks detail    — one row per seat group (section/row/seats/qty/price)
  2. Section summary — one row per section with total seats and price range

Usage
-----
python scripts/parse_ticketmaster.py                    # newest .pkl in ../.cache/
python scripts/parse_ticketmaster.py .cache/myfile.pkl  # specific file
"""

import logging
import sys
from pathlib import Path

import pandas as pd

from speclistings.io import load_pickle, pick_newest_pkl
from speclistings.parsers import (parse_ticketmaster_data)

pd.set_option("display.width", 10000, "display.max_columns", 1000)
logging.basicConfig(level=logging.INFO, format="%(message)s")

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def build_section_summary_df(picks_df: pd.DataFrame) -> pd.DataFrame:
    """
    Collapse the picks DataFrame into a per-section summary.

    Aggregates total seat count and collects all distinct price points per
    section. Multiple prices indicate mixed primary/resale or tiered pricing.

    Parameters
    ----------
    picks_df : pd.DataFrame
        The DataFrame returned by build_picks_df().

    Returns
    -------
    pd.DataFrame
        Columns: section, total_seats, prices
    """

    def fmt_prices(series_: pd.Series) -> str:
        return ", ".join(f"${p:.2f}" for p in sorted(series_.dropna().unique()))

    return (
        picks_df
        .groupby("section", sort=True)
        .agg(total_seats=("num_seats", "sum"), prices=("price", fmt_prices))
        .reset_index()
    )


# ── Printers ──────────────────────────────────────────────────────────────────

def header(title_: str):
    """Print a section header."""
    logging.info(f"\n{'═' * 60}\n  {title_}\n{'═' * 60}")


def print_picks(picks_df: pd.DataFrame):
    """
    Print the picks detail table and a summary footer.

    Parameters
    ----------
    picks_df : pd.DataFrame
        The DataFrame returned by build_picks_df().
    """
    header(f"PICKS DETAIL  ({len(picks_df)} rows)")
    display_ = picks_df.drop(columns=["offer_id"], errors="ignore").copy()
    logging.info(display_.to_string(index=False))
    logging.info(f"\n  Total seats : {picks_df['num_seats'].sum()}")
    logging.info(f"  Price range : ${picks_df['price'].min():.2f} – ${picks_df['price'].max():.2f}")


def print_section_summary(summary_df: pd.DataFrame):
    """
    Print the collapsed per-section summary table.

    Parameters
    ----------
    summary_df : pd.DataFrame
        The DataFrame returned by build_section_summary_df().
    """
    header(f"SECTION SUMMARY  ({len(summary_df)} sections)")
    logging.info(summary_df.to_string(index=False))


# ── Entry point ───────────────────────────────────────────────────────────────


if __name__ == "__main__":
    pkl_path_ = Path(sys.argv[1]) if len(sys.argv) > 1 else pick_newest_pkl()

    data_ = load_pickle(pkl_path_)
    picks_df_ = parse_ticketmaster_data(data_)

    print_picks(picks_df_)
    # summary_df_ = build_section_summary_df(picks_df_)
    # print_section_summary(summary_df_)
