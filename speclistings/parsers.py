import logging

import pandas as pd

logger = logging.getLogger(__name__.split(".")[-1])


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


def parse_discover_data(data: dict) -> pd.DataFrame:
    """
    Parse the events from a Ticketmaster Discovery API pickle into a DataFrame.

    Parameters
    ----------
    data : dict
        The dict loaded from a discover pickle, containing 'events' list.

    Returns
    -------
    pd.DataFrame
        One row per event with relevant fields flattened.
    """
    events = data.get("events", [])
    if not events:
        return pd.DataFrame()

    df = pd.json_normalize(events)
    df = df.rename(columns={
        "name"                : "title",
        "dates.start.dateTime": "start_date",
        "dates.status.code"   : "status",
        "_embedded.venues"    : "venues",
    })

    if "venues" in df.columns:
        df["venue"] = df["venues"].apply(lambda v: v[0].get("name") if v else None)
        df["city"]  = df["venues"].apply(lambda v: v[0].get("city", {}).get("name") if v else None)
        df["state"] = df["venues"].apply(lambda v: v[0].get("state", {}).get("stateCode") if v else None)

    if "start_date" in df.columns:
        df["start_date"] = pd.to_datetime(df["start_date"], utc=True).dt.tz_convert("America/New_York")

    return df.sort_values("start_date").reset_index(drop=True)


def parse_ticketmaster_data(data_: dict) -> pd.DataFrame:
    """
    Parse the intercepts from a Ticketmaster scrape

    Parameters
    ----------
    data_ : dict
        Path to the pickle file saved by scrape_ticketmaster.py.

    Returns
    -------
    pd.DataFrame
        The picks detail DataFrame from build_picks_df().
    """
    intercepted_ = data_["intercepted"]

    if (price_range_ := get_price_range(intercepted_)) is None:
        raise ValueError("Missing: totalpricerange intercept.")
    if (picks_ := get_quickpicks(intercepted_)) is None:
        raise ValueError("Missing: quickpicks intercept.")

    return build_picks_df(picks_, build_price_df(price_range_))
