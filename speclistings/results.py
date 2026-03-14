import asyncio
import logging
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import httpx
import pandas as pd

from speclistings.io import slugify
from speclistings.parsers import get_quickpicks, get_price_range, build_price_df, build_picks_df

logger = logging.getLogger(__name__.split(".")[-1])

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def _build_offers(intercepted: dict) -> list[dict]:
    picks = get_quickpicks(intercepted) or []
    price_range = get_price_range(intercepted)
    price_df = build_price_df(price_range) if price_range else pd.DataFrame(columns=["offer_id", "price"])
    df = build_picks_df(picks, price_df).drop(columns=["max_qty"])
    df = df.replace([float("inf"), float("-inf"), float("nan")], None)
    return df.to_dict(orient="records")


class ResultHandler(Protocol):
    async def handle(self, url: str, result: dict) -> None: ...


class FileResultHandler:
    """Saves each scraped result as a pickle file in the cache directory."""

    def __init__(self, output_dir: Path = CACHE_DIR):
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    async def handle(self, url: str, result: dict) -> None:
        path = self.output_dir / f"{slugify(url)}.pkl"
        path.write_bytes(pickle.dumps(result))
        logger.info(f"Saved → {path.name}")


class DBResultHandler:
    """Updates the Event row via HTTP POST to the local Flask API."""

    def __init__(self, base_url: str = "http://127.0.0.1:5000"):
        self.base_url = base_url.rstrip("/")
        self._client: httpx.AsyncClient | None = None

    async def _client_(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10)
        return self._client

    async def load_session(self) -> dict | None:
        try:
            r = await (await self._client_()).get(f"{self.base_url}/api/cache/quickpicks_session")
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            logger.warning(f"Could not load session cache: {exc}")
            return None

    async def save_session(self, session: dict) -> None:
        try:
            r = await (await self._client_()).post(f"{self.base_url}/api/cache/quickpicks_session", json=session)
            r.raise_for_status()
            logger.debug("Session cache saved.")
        except Exception as exc:
            logger.warning(f"Could not save session cache: {exc}")

    async def handle(self, url: str, result: dict) -> None:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10)
        intercepted = result.get("intercepted", {})

        if failure_reason := result.get("failure_reason"):
            status = failure_reason
            seat_count = 0
            offers = None
        elif "quickpicks" in intercepted:
            offers = _build_offers(intercepted) if "totalpricerange" in intercepted else None
            status = "ok"
            seat_count = len(get_quickpicks(intercepted) or [])  # picks = seat groups
        else:
            status = "no_quickpicks"
            seat_count = 0
            offers = None

        scraped_at = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
        payload = {"url"       : url, "status": status, "seat_count": seat_count,
                   "scraped_at": scraped_at, "offers": offers}

        try:
            r = await self._client.post(f"{self.base_url}/api/events/scrape-result", json=payload)
            r.raise_for_status()
            offer_str = f", {len(offers)} offer rows" if offers else ""
            logger.info(f"DB updated: {status}, {seat_count} seat groups{offer_str}  [{url}]")
        except Exception as exc:
            logger.error(f"DBResultHandler: failed to update {url}: {exc}")


class CompositeResultHandler:
    """Fans out to multiple handlers, running them concurrently."""

    def __init__(self, *handlers: ResultHandler):
        self.handlers = handlers

    async def handle(self, url: str, result: dict) -> None:
        await asyncio.gather(*(h.handle(url, result) for h in self.handlers))
