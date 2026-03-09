import asyncio
import logging
import pickle
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import httpx

from speclistings.io import slugify

logger = logging.getLogger(__name__.split(".")[-1])

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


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

    async def handle(self, url: str, result: dict) -> None:
        intercepted = result.get("intercepted", {})
        qp = intercepted.get("quickpicks", {})
        picks = qp.get("body", {}).get("picks", []) if qp else []

        status = "ok" if "quickpicks" in intercepted else "no_quickpicks"
        seat_count = len(picks) if "quickpicks" in intercepted else 0
        scraped_at = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()

        payload = {"url": url, "status": status, "seat_count": seat_count, "scraped_at": scraped_at}
        api_url = f"{self.base_url}/api/events/scrape-result"

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.post(api_url, json=payload)
                r.raise_for_status()
            logger.info(f"DB updated: {status}, {seat_count} seat groups  [{url}]")
        except Exception as exc:
            logger.error(f"DBResultHandler: failed to update {url}: {exc}")


class CompositeResultHandler:
    """Fans out to multiple handlers, running them concurrently."""

    def __init__(self, *handlers: ResultHandler):
        self.handlers = handlers

    async def handle(self, url: str, result: dict) -> None:
        await asyncio.gather(*(h.handle(url, result) for h in self.handlers))
