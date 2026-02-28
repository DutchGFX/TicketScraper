#!/usr/bin/env python3
"""
Parses a Ticketmaster event pickle saved by scrape_ticketmaster.py.

The pickle contains three pre-classified XHR intercepts:

  quickpicks      — Ticketmaster's "Best Available" suggestions. Each pick has
                    a section, row, max quantity, and offer ID(s). Paginated at
                    40 results; the full set requires multiple scrape calls.

  facets          — Full section-level inventory. One entry per unique
                    section/offer combination (~125 entries). Each entry has a
                    section name, seat count, availability flag, inventory type
                    (primary/resale), offer type, and offer ID(s).

  totalpricerange — Offer ID → total price mapping. Used to join prices onto
                    the facets entries, since facets only carry offer IDs.

This script joins facets + totalpricerange and prints two tables:

  1. Offer-group detail  — one row per section/offer combination
  2. Section summary     — one row per section with total seats and price range

Usage:
    python scripts/parse_ticketmaster.py                    # newest .pkl in ../.cache/
    python scripts/parse_ticketmaster.py .cache/myfile.pkl  # specific file
"""

import logging
import sys
from pathlib import Path

import pandas as pd

from speclistings.io import load_pickle, pick_newest_pkl

pd.set_option('display.width', 10000, 'display.max_columns', 1000)
logging.basicConfig(level=logging.INFO, format="%(message)s")

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


# ── Intercept accessors ───────────────────────────────────────────────────────

def get_quickpicks(intercepted: dict) -> dict | None:
    """
    Return the quickpicks response body, or None if not captured.

    Contains picks[], places[], sections[], and a total count.
    Each pick has section, row, maxQuantity, and offerGroups[].
    """
    r = intercepted.get("quickpicks")
    return r["body"] if r else None


def get_facets(intercepted: dict) -> list | None:
    """
    Return the facets list from the section inventory response, or None.

    Each entry represents one section/offer combination and includes:
    section, count, available, inventoryTypes, offerTypes, offers[].
    """
    r = intercepted.get("facets")
    if not r:
        return None
    body = r["body"]
    entries = body.get("facets", body) if isinstance(body, dict) else body
    return entries if isinstance(entries, list) else None


def get_price_range(intercepted: dict) -> list | None:
    """
    Return the price range list, or None if not captured.

    Each entry maps one or more offer IDs to a totalPriceRange.
    Pass the result to build_price_df() to get a joinable DataFrame.
    """
    r = intercepted.get("totalpricerange")
    if not r:
        return None
    body = r["body"]
    entries = body.get("facets", body) if isinstance(body, dict) else body
    return entries if isinstance(entries, list) else None


# ── DataFrame builders ────────────────────────────────────────────────────────

def build_price_df(price_range: list) -> pd.DataFrame:
    """
    Build a DataFrame mapping offer_id -> total_price from the price range list.

    Explodes the offers[] array so each row is one offer ID.
    Prices reflect the all-in total (face value + fees) in USD.

    Columns: offer_id, total_price
    """
    rows = []
    for entry in price_range:
        if not isinstance(entry, dict):
            continue
        pr = entry.get("totalPriceRange", [])
        price = (pr[0].get("max") if isinstance(pr, list) and pr
                 else pr.get("max") if isinstance(pr, dict)
        else None)
        for offer_id in entry.get("offers", []):
            rows.append({"offer_id": offer_id, "total_price": price})
    return pd.DataFrame(rows)


def build_facets_df(facets: list) -> pd.DataFrame:
    """
    Build a DataFrame from the section-level facets list.

    Extracts the first offer ID from each entry's offers[] array for joining.
    Only available entries (available=True) are included.

    Returns
    -------
    pd.DataFrame
        Section/offer level data
        Columns: section, count, inv_type, offer_type, offer_id
    """
    return pd.DataFrame(
        {
            "section"   : e.get("section", "?"),
            "count"     : e.get("count", 0),
            "inv_type"  : ", ".join(e.get("inventoryTypes", [])),
            "offer_type": ", ".join(e.get("offerTypes", [])),
            "offer_id"  : (e.get("offers") or [""])[0]
        } for e in facets if e.get('available')
    )


def build_inventory_df(facets_df: pd.DataFrame, price_df: pd.DataFrame) -> pd.DataFrame:
    """
    Join facets and price DataFrames on offer_id.

    Returns
    -------
    pd.DataFrame
        a merged DataFrame sorted by section then total_price.
        Columns: section, count, inv_type, offer_type, offer_id, total_price
    """
    return (
        facets_df
        .merge(price_df, on="offer_id", how="left")
        .sort_values(["section", "total_price"])
        .reset_index(drop=True)
    )


def build_section_summary_df(inventory_df_: pd.DataFrame) -> pd.DataFrame:
    """
    Collapse the inventory DataFrame into a per-section summary.

    Aggregates total seat count and collects all distinct price points per
    section. Multiple prices indicate mixed primary/resale or tiered pricing.

    Columns: section, total_seats, prices
    """

    def fmt_prices(prices):
        return ", ".join(f"${p:.2f}" for p in sorted(prices.dropna().unique()))

    return (
        inventory_df_
        .groupby("section", sort=True)
        .agg(total_seats=("count", "sum"), prices=("total_price", fmt_prices))
        .reset_index()
    )


# ── Printers ──────────────────────────────────────────────────────────────────

def header(title: str):
    logging.info(f"\n{'═' * 60}\n  {title}\n{'═' * 60}")


def print_inventory(inventory_df_: pd.DataFrame):
    """Print the offer-group detail table and a summary footer."""
    header(f"OFFER-GROUP DETAIL  ({len(inventory_df_)} rows)")
    display = inventory_df_.copy()
    display["total_price"] = display["total_price"].apply(lambda p: f"${p:.2f}" if pd.notna(p) else "?")
    logging.info(display.to_string(index=False))
    logging.info(f"\n  Total seats : {inventory_df_['count'].sum()}")
    logging.info(
        f"  Price range : ${inventory_df_['total_price'].min():.2f} – ${inventory_df_['total_price'].max():.2f}")


def print_section_summary(summary_df_: pd.DataFrame):
    """Print the collapsed per-section summary table."""
    header(f"SECTION SUMMARY  ({len(summary_df_)} sections)")
    logging.info(summary_df_.to_string(index=False))


# ── Main ──────────────────────────────────────────────────────────────────────

def load_ticketmaster_pkl(pkl_path_: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Load a pickle, parse its intercepts, and return (inventory_df, summary_df).

    If pkl_path is None, the newest .pkl in CACHE_DIR is used.
    """
    data = load_pickle(pkl_path_)
    intercepted = data["intercepted"]

    price_range = get_price_range(intercepted)
    facets = get_facets(intercepted)

    if price_range is None:
        raise ValueError("Missing: totalpricerange intercept.")
    if facets is None:
        raise ValueError("Missing: facets intercept.")

    price_df = build_price_df(price_range)
    facets_df = build_facets_df(facets)
    inventory_df_ = build_inventory_df(facets_df, price_df)
    summary_df_ = build_section_summary_df(inventory_df_)
    return inventory_df_, summary_df_


if __name__ == "__main__":
    pkl_path = Path(sys.argv[1]) if len(sys.argv) > 1 else pick_newest_pkl()
    inventory_df, summary_df = load_ticketmaster_pkl(pkl_path)
    print_inventory(inventory_df)
    print_section_summary(summary_df)
