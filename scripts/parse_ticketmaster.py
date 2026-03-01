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

pd.set_option("display.width", 10000, "display.max_columns", 1000)
logging.basicConfig(level=logging.INFO, format="%(message)s")

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


# ── Intercept accessors ───────────────────────────────────────────────────────

def get_quickpicks(intercepted_: dict) -> list | None:
    """
    Return the picks list from the quickpicks response, or None.

    Each pick contains section, row, maxQuantity, type, and offerGroups[],
    where each offerGroup has offers[] (offer IDs) and seats[] (seat labels).

    Parameters
    ----------
    intercepted_ : dict
        The intercepted dict from the pickle.

    Returns
    -------
    list or None
        List of pick dicts, or None if not captured.
    """
    r = intercepted_.get("quickpicks")
    return r["body"].get("picks") if r else None


def get_facets(intercepted_: dict) -> list | None:
    """
    Return the facets list from the section inventory response, or None.

    Each entry represents one section/offer combination and includes:
    section, count, available, inventoryTypes, offerTypes, offers[].

    Parameters
    ----------
    intercepted_ : dict
        The intercepted dict from the pickle.

    Returns
    -------
    list or None
        List of facet dicts, or None if not captured.
    """
    r = intercepted_.get("facets")
    if not r:
        return None
    body = r["body"]
    entries = body.get("facets", body) if isinstance(body, dict) else body
    return entries if isinstance(entries, list) else None


def get_price_range(intercepted_: dict) -> list | None:
    """
    Return the price range list, or None if not captured.

    Each entry maps one or more offer IDs to a totalPriceRange.
    Pass the result to build_price_df() to get a joinable DataFrame.

    Parameters
    ----------
    intercepted_ : dict
        The intercepted dict from the pickle.

    Returns
    -------
    list or None
        List of price range dicts, or None if not captured.
    """
    r = intercepted_.get("totalpricerange")
    if not r:
        return None
    body = r["body"]
    entries = body.get("facets", body) if isinstance(body, dict) else body
    return entries if isinstance(entries, list) else None


# ── DataFrame builders ────────────────────────────────────────────────────────

def build_price_df(price_range_: list[dict]) -> pd.DataFrame:
    """
    Build a DataFrame mapping offer_id -> price.

    Explodes the offers[] array so each row is one offer ID.
    Prices reflect the all-in total (face value + fees) in USD.

    Parameters
    ----------
    price_range_ : list[dict]
        Each price range is {'offers': list[str], count: int, totalPriceRange : list[dict]}
        but each range actually only has a single value (min and max are equal)

    Returns
    -------
    pd.DataFrame
        Columns: offer_id, price
    """
    rows = []
    for entry in price_range_:
        if not isinstance(entry, dict):
            continue
        pr = entry.get("totalPriceRange", [])
        price = (pr[0].get("max") if isinstance(pr, list) and pr else pr.get("max") if isinstance(pr, dict)
        else None)
        for oid in entry.get("offers", []):
            rows.append({"offer_id": oid, "price": price})
    return pd.DataFrame(rows) if rows else pd.DataFrame(columns=["offer_id", "price"])


def build_picks_df(picks_: list, price_df_: pd.DataFrame) -> pd.DataFrame:
    """
    Build a flat DataFrame from the quickpicks list, joined with prices.

    Explodes offerGroups[] so each row represents one contiguous seat group
    within a pick, with its specific seats, offer ID, and total price.

    Parameters
    ----------
    picks_ : list
        The list returned by get_quickpicks().
    price_df_ : pd.DataFrame
        with columns offer_id and price

    Returns
    -------
    pd.DataFrame
        Sorted by [section, row, price]
        Columns: section, row, seats, qty, inv_type, offer_id, price
    """
    rows = []
    for pick in picks_:
        section = pick.get("section", "?")
        row = pick.get("row", "?")
        qty = pick.get("maxQuantity", "?")
        inv_type = pick.get("type", "?")
        for og in pick.get("offerGroups", []):
            oid = (og.get("offers") or [""])[0]
            seat_list = og.get("seats") or []
            seats = ", ".join(seat_list)
            rows.append({
                "section"  : section,
                "row"      : row,
                "seats"    : seats,
                "num_seats": len(seat_list),
                "max_qty"  : qty,
                "inv_type" : inv_type,
                "offer_id" : oid,
            })

    if not rows:
        return pd.DataFrame(columns=["section", "row", "seats", "num_seats",
                                     "max_qty", "inv_type", "offer_id", "price"])

    return (
        pd.DataFrame(rows)
        .merge(price_df_, on="offer_id", how="left")
        .sort_values(["section", "row", "price"])
        .reset_index(drop=True)
    )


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

def load_ticketmaster_pkl(pkl_path: Path) -> pd.DataFrame:
    """
    Load a pickle, parse its intercepts, and return the picks DataFrame.

    Parameters
    ----------
    pkl_path : Path
        Path to the pickle file saved by scrape_ticketmaster.py.

    Returns
    -------
    pd.DataFrame
        The picks detail DataFrame from build_picks_df().
    """
    data_ = load_pickle(pkl_path)
    intercepted_ = data_["intercepted"]
    price_range_ = get_price_range(intercepted_)
    picks_ = get_quickpicks(intercepted_)

    if price_range_ is None:
        raise ValueError("Missing: totalpricerange intercept.")
    if picks_ is None:
        raise ValueError("Missing: quickpicks intercept.")

    return build_picks_df(picks_, build_price_df(price_range_))


if __name__ == "__main__":
    pkl_path_ = Path(sys.argv[1]) if len(sys.argv) > 1 else pick_newest_pkl()
    picks_df_ = load_ticketmaster_pkl(pkl_path_)
    summary_df_ = build_section_summary_df(picks_df_)
    print_picks(picks_df_)
    print_section_summary(summary_df_)
