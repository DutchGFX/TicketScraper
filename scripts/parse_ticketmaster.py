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

Interactive use (all module-level vars available after the script runs):
    python -i scripts/parse_ticketmaster.py
"""

import logging
import sys
from collections import defaultdict
from pathlib import Path

from speclistings.io import load_pickle, pick_newest_pkl

SCRIPT_DIR = Path(__file__).resolve().parent
CACHE_DIR = SCRIPT_DIR.parent / ".cache"

logging.basicConfig(level=logging.INFO, format="%(message)s")


# ── I/O helpers ───────────────────────────────────────────────────────────────

def header(title: str):
    """Print a bold section header."""
    logging.info(f"\n{'═' * 60}")
    logging.info(f"  {title}")
    logging.info(f"{'═' * 60}")


# ── Intercept accessors ───────────────────────────────────────────────────────
# The pickle stores intercepts as a dict keyed by endpoint name, so these are
# simple lookups rather than URL-pattern searches.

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
    Use build_price_lookup() to convert this into an offer_id -> price dict.
    """
    r = intercepted.get("totalpricerange")
    if not r:
        return None
    body = r["body"]
    entries = body.get("facets", body) if isinstance(body, dict) else body
    return entries if isinstance(entries, list) else None


# ── Data builders ─────────────────────────────────────────────────────────────

def build_price_lookup(price_range: list) -> dict:
    """
    Build and return a dict mapping offer_id -> total price (float).

    Iterates the price range list and indexes every offer ID present.
    Prices reflect the all-in total (face value + fees) in USD.
    """
    lookup = {}
    for entry in price_range:
        if not isinstance(entry, dict):
            continue
        pr = entry.get("totalPriceRange", [])
        price = (pr[0].get("max") if isinstance(pr, list) and pr
                 else pr.get("max") if isinstance(pr, dict)
        else None)
        for offer_id in entry.get("offers", []):
            lookup[offer_id] = price
    return lookup


def build_section_summary(facets: list, price_lookup: dict) -> dict:
    """
    Collapse the per-offer-group facets into a per-section summary:
      { section_name: { "count": int, "prices": set[float] } }

    Only available entries (available=True) are included.
    A section may have multiple price points if it has both primary
    and resale inventory, or multiple price levels.
    """
    summary: dict = defaultdict(lambda: {"count": 0, "prices": set()})
    for e in facets:
        if not e.get("available"):
            continue
        sec = e.get("section", "?")
        price = price_lookup.get((e.get("offers") or [""])[0])
        summary[sec]["count"] += e.get("count", 0)
        if price is not None:
            summary[sec]["prices"].add(price)
    return dict(summary)


# ── Printers ──────────────────────────────────────────────────────────────────

def print_offer_group_table(facets: list, price_lookup: dict):
    """
    Print the detailed offer-group table.

    One row per section/offer combination, sorted by section then price.
    Shows seat count, availability, inventory type (primary/resale),
    offer type (standard/platinum/etc.), and all-in total price.
    """
    header(f"OFFER-GROUP DETAIL  ({len(facets)} rows)")
    logging.info(f"  {'Section':<12} {'Count':<7} {'Avail':<7} {'Inv Type':<12} {'Offer Type':<12} {'Total Price'}")
    logging.info(f"  {'-' * 12} {'-' * 7} {'-' * 7} {'-' * 12} {'-' * 12} {'-' * 11}")

    def sort_key(e):
        return (e.get("section", ""), price_lookup.get((e.get("offers") or [""])[0]) or 0)

    for e in sorted(facets, key=sort_key):
        offer_id = (e.get("offers") or [""])[0]
        price = price_lookup.get(offer_id)
        logging.info(
            f"  {e.get('section', '?'):<12}"
            f" {str(e.get('count', '?')):<7}"
            f" {str(e.get('available', '?')):<7}"
            f" {', '.join(e.get('inventoryTypes', [])):<12}"
            f" {', '.join(e.get('offerTypes', [])):<12}"
            f" {'$' + f'{price:.2f}' if price is not None else '?'}"
        )

    avail = [e for e in facets if e.get("available")]
    total = sum(e.get("count", 0) for e in avail)
    prices = [p for p in (price_lookup.get((e.get("offers") or [""])[0]) for e in avail) if p]
    logging.info(f"\n  Available seat-slots : {total}")
    if prices:
        logging.info(f"  Price range          : ${min(prices):.2f} – ${max(prices):.2f}")


def print_section_summary_table(section_summary: dict):
    """
    Print a collapsed per-section table.

    Shows total seat count and all distinct price points available in each
    section. Multiple prices indicate mixed primary/resale or multi-level
    pricing within the same section.
    """
    header(f"SECTION SUMMARY  ({len(section_summary)} sections)")
    logging.info(f"  {'Section':<12} {'Seats':<8} {'Price(s)'}")
    logging.info(f"  {'-' * 12} {'-' * 8} {'-' * 30}")
    for sec, info in sorted(section_summary.items()):
        price_strs = ", ".join(f"${p:.2f}" for p in sorted(info["prices"]))
        logging.info(f"  {sec:<12} {info['count']:<8} {price_strs}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    logging.info(f"Scraped at : {data.get('scraped_at', 'unknown')}")
    logging.info(f"URL        : {data.get('url', 'unknown')}")

    if not intercepted:
        logging.info("\nNo intercepts found in this pickle.")
        logging.info("Re-run the scraper — the page may have loaded before intercepts were registered.")
        return

    price_range = get_price_range(intercepted)
    facets = get_facets(intercepted)

    if price_range is None:
        logging.info("\nMissing: totalpricerange intercept.")
        return
    if facets is None:
        logging.info("\nMissing: facets intercept.")
        return

    price_lookup = build_price_lookup(price_range)
    section_summary = build_section_summary(facets, price_lookup)

    print_offer_group_table(facets, price_lookup)
    print_section_summary_table(section_summary)


# ── Module-level load ─────────────────────────────────────────────────────────

if len(sys.argv) > 1:
    _pkl_path = Path(sys.argv[1])
else:
    _pkl_path = pick_newest_pkl()

data = load_pickle(_pkl_path)

# Support both old pickle format (intercepted_api_responses list) and new
# format (intercepted dict keyed by endpoint name).
_raw = data.get("intercepted")
if isinstance(_raw, dict):
    intercepted = _raw
else:
    # Legacy: convert list to dict using URL-based classification
    intercepted = {}
    for r in (data.get("intercepted_api_responses") or []):
        url = r.get("url", "").lower()
        if "quickpicks" in url:
            intercepted["quickpicks"] = r
        elif "totalpricerange" in url:
            intercepted["totalpricerange"] = r
        elif "facets" in url and "compress=places" in url and len(r["body"].get("facets", [])) > 10:
            intercepted["facets"] = r

if __name__ == "__main__":
    main()
