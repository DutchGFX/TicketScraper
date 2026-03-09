import asyncio
import logging
from playwright.async_api import async_playwright, Browser, BrowserContext

from speclistings.results import ResultHandler
from speclistings.scraping import _launch_browser, make_context, scrape_event, ForbiddenError

logger = logging.getLogger(__name__.split(".")[-1])


class ScrapingPool:
    """
    A pool of persistent browser contexts that scrape URLs concurrently.

    One browser process is shared across all slots. Each slot owns an isolated
    BrowserContext so that a 403 on one slot can be handled by replacing just
    that context (getting a fresh session/IP) without affecting others.

    Usage
    -----
    async with ScrapingPool(num_slots=5, result_handler=handler) as pool:
        for url in urls:
            await pool.enqueue(url)
        await pool.join()   # wait for all queued URLs to finish

    Parameters
    ----------
    num_slots : int
        Number of concurrent scraping slots (browser contexts). Default 5.
    max_retries : int
        Max failures per URL before giving up. Default 3.
    headless : bool
        Whether to run the browser headlessly. Default True.
    result_handler : ResultHandler, optional
        Called with (url, result) after each successful scrape.
    """

    def __init__(
            self,
            num_slots: int = 5,
            max_retries: int = 3,
            headless: bool = True,
            result_handler: ResultHandler | None = None,
    ):
        self.num_slots = num_slots
        self.max_retries = max_retries
        self.headless = headless
        self.result_handler = result_handler

        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._failures: dict[str, int] = {}
        self._pw = None
        self._browser: Browser | None = None
        self._worker_tasks: list[asyncio.Task] = []

    async def __aenter__(self):
        self._pw = await async_playwright().start()
        self._browser = await _launch_browser(self._pw, self.headless)
        self._worker_tasks = [asyncio.create_task(self._worker(i)) for i in range(self.num_slots)]
        logger.info(f"Pool started: {self.num_slots} slot(s)")
        return self

    async def __aexit__(self, *_):
        for _ in range(self.num_slots):
            await self._queue.put(None)     # sentinel — tells each worker to stop
        await asyncio.gather(*self._worker_tasks)
        await self._browser.close()
        await self._pw.stop()
        logger.info("Pool stopped.")

    async def enqueue(self, url: str) -> None:
        """Add a URL to the scraping queue."""
        await self._queue.put(url)

    async def join(self) -> None:
        """Block until all queued URLs have been processed."""
        await self._queue.join()

    async def _worker(self, slot_id: int) -> None:
        context = await make_context(self._browser)
        cached_qp: dict = {}
        logger.info(f"[slot {slot_id}] Ready.")

        try:
            while True:
                url = await self._queue.get()
                if url is None:             # shutdown sentinel
                    self._queue.task_done()
                    break

                attempt = self._failures.get(url, 0) + 1
                retry_str = f"  (retry {attempt - 1}/{self.max_retries})" if attempt > 1 else ""
                logger.info(f"[slot {slot_id}] {url}{retry_str}")

                try:
                    result = await scrape_event(url, context=context, cached_qp=cached_qp)
                    self._failures.pop(url, None)
                    if self.result_handler:
                        await self.result_handler.handle(url, result)

                except ForbiddenError:
                    self._failures[url] = n = self._failures.get(url, 0) + 1
                    logger.warning(f"[slot {slot_id}] 403 — replacing context (failure {n}/{self.max_retries})")
                    await context.close()
                    context = await make_context(self._browser)
                    cached_qp.clear()  # session is dead; next event must do a full browser load
                    if n < self.max_retries:
                        await self._queue.put(url)
                    else:
                        logger.error(f"[slot {slot_id}] Giving up after {n} blocked attempt(s): {url}")
                        self._failures.pop(url, None)

                except Exception as exc:
                    self._failures[url] = n = self._failures.get(url, 0) + 1
                    logger.warning(
                        f"[slot {slot_id}] Error (failure {n}/{self.max_retries}): {exc!s}\n"
                        f"  url={url}"
                    )
                    if n < self.max_retries:
                        await self._queue.put(url)
                    else:
                        logger.error(f"[slot {slot_id}] Giving up after {n} failed attempt(s): {url}")
                        self._failures.pop(url, None)

                finally:
                    self._queue.task_done()

        finally:
            await context.close()
            logger.info(f"[slot {slot_id}] Stopped.")
