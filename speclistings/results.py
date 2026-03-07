import asyncio
import logging
import pickle
from pathlib import Path
from typing import Protocol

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
    """Writes scraped results to a database. Not yet implemented."""

    async def handle(self, url: str, result: dict) -> None:
        raise NotImplementedError("DBResultHandler is not yet configured.")


class CompositeResultHandler:
    """Fans out to multiple handlers, running them concurrently."""

    def __init__(self, *handlers: ResultHandler):
        self.handlers = handlers

    async def handle(self, url: str, result: dict) -> None:
        await asyncio.gather(*(h.handle(url, result) for h in self.handlers))
