import asyncio
import logging
import re
from datetime import datetime
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Page, Response, async_playwright

logger = logging.getLogger(__name__.split(".")[-1])

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

QUICKPICKS_PAGE_SIZE = 40

# ORDER MATTERS: totalpricerange before facets — its URL contains both keywords.
TARGET_ENDPOINTS = [
    ("totalpricerange", lambda u: "totalpricerange" in u and "by=offers" in u),
    ("quickpicks", lambda u: "quickpicks" in u),
    ("facets", lambda u: "facets" in u and "compress=places" in u and "show=places" in u and "by=section" in u),
]
TARGET_KEYS = {key for key, _ in TARGET_ENDPOINTS}


def classify_url(url_: str) -> str | None:
    """
    Return the endpoint key for the first matching rule, or None to ignore.

    Parameters
    ----------
    url_ : str
        The full request URL to classify.

    Returns
    -------
    str or None
        The matched TARGET_ENDPOINTS key, or None if no rule matches.
    """
    lower = url_.lower()
    for key, predicate in TARGET_ENDPOINTS:
        if predicate(lower):
            return key
    return None


async def make_browser(pw_, headless: bool = True) -> tuple[Browser, BrowserContext]:
    """
    Launch Chromium with a realistic context to reduce bot detection.

    Parameters
    ----------
    pw_ : Playwright
        The Playwright instance from async_playwright().__aenter__().\
    headless : bool, default=True
        if True, will launch a headless browser

    Returns
    -------
    tuple[Browser, BrowserContext]
        The launched browser and configured context.
    """
    browser = await pw_.chromium.launch(
        headless=headless,
        args=["--disable-blink-features=AutomationControlled"],
    )
    context = await browser.new_context(
        viewport={"width": 1280, "height": 900},
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        locale="en-US",
        timezone_id="America/New_York",
    )
    await context.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined });")
    return browser, context


async def wait_for_intercepts(page_: Page, intercepted_: dict, timeout: float = 20.0):
    """
    Attach a response listener and wait until all TARGET_KEYS are captured.

    Parameters
    ----------
    page_ : Page
        The Playwright page to listen on.
    intercepted_ : dict
        Mutable dict that receives ``{key: {url, status, body}}`` entries.
    timeout : float, optional
        Seconds to wait before giving up. Defaults to 20.0.
    """
    all_received = asyncio.Event()

    def check():
        if intercepted_.keys() >= TARGET_KEYS:
            all_received.set()

    check()  # in case intercepts already arrived

    async def handle_response(response_: Response):
        if "json" not in response_.headers.get("content-type", ""):
            return
        key = classify_url(response_.url)
        if key is None:
            return
        try:
            body = await response_.json()
            req_headers = await response_.request.all_headers()
            intercepted_[key] = {"url"            : response_.url, "status": response_.status, "body": body,
                                 "request_headers": req_headers}
            logger.info(f"  [✓] {key:<20} {response_.status}  {response_.url[:70]}")
            check()
        except Exception as exc:
            logging.warning(f"  [!] {response_.url[:60]}: {exc}")

    page_.on("response", handle_response)

    try:
        await asyncio.wait_for(all_received.wait(), timeout=timeout)
        logger.info("  All intercepts received.")
    except asyncio.TimeoutError:
        missing = TARGET_KEYS - intercepted_.keys()
        logging.warning(f"  Timeout — missing: {missing}")
        await page_.wait_for_timeout(3_000)


async def fetch_quickpicks_page(context_: BrowserContext, base_url_: str, offset: int, request_headers_: dict) -> dict:
    """
    Fetch one page of quickpicks via Playwright's API request context.

    Uses ``context_.request.get()`` with the exact headers captured from the
    original intercepted request, replaying them verbatim. This avoids CORS
    restrictions and ensures TM's server-side validation accepts the call.

    Parameters
    ----------
    context_ : BrowserContext
        The browser context used to make the request.
    base_url_ : str
        The original offset=0 quickpicks URL to use as a template.
    offset : int
        The offset value to substitute into base_url_.
    request_headers_ : dict
        The exact headers from the original intercepted quickpicks request,
        replayed verbatim so TM treats this as a legitimate browser call.

    Returns
    -------
    dict
        Parsed JSON response body.
    """
    url_ = re.sub(r"offset=\d+", f"offset={offset}", base_url_)
    # Replay the original request headers, filtering out HTTP/2 pseudo-headers
    # (e.g. :authority, :method) which are invalid in outgoing requests.
    headers_ = {k: v for k, v in request_headers_.items() if not k.startswith(":")}
    response_ = await context_.request.get(url_, headers=headers_)
    body_ = await response_.json()
    return body_


async def fetch_all_quickpicks(context_: BrowserContext, base_url_: str, first_body_: dict, request_headers_: dict):
    """
    Paginate through all quickpicks using Playwright's API request context.

    Parameters
    ----------
    context_ : BrowserContext
        The browser context used to make requests.
    base_url_ : str
        The original offset=0 quickpicks URL to use as a template.
    first_body_ : dict
        The already-intercepted first page body containing picks[] and total.
    request_headers_ : dict
        The exact headers from the original intercepted quickpicks request,
        replayed verbatim so TM treats each call as a legitimate browser call.

    Returns
    -------
    list[dict]
        Flat list of all pick dicts across all pages.
    """
    total = first_body_.get("total", 0)
    all_picks = list(first_body_.get("picks", []))
    pages_needed = (total - len(all_picks) + QUICKPICKS_PAGE_SIZE - 1) // QUICKPICKS_PAGE_SIZE
    logger.info(f"  Quickpicks: {len(all_picks)}/{total} — fetching {pages_needed} more page(s)")

    for i in range(pages_needed):
        offset = (i + 1) * QUICKPICKS_PAGE_SIZE
        body_ = await fetch_quickpicks_page(context_, base_url_, offset, request_headers_)
        picks = body_.get("picks", [])
        all_picks.extend(picks)
        logger.info(f"  [+] offset={offset}  got {len(picks)}  total so far={len(all_picks)}")

    return all_picks


async def scrape(url_: str) -> dict:
    """
    Navigate to a Ticketmaster event page and collect all ticket inventory.

    Intercepts three target XHR responses during page load, then paginates
    through all quickpicks using in-page fetch() calls that reuse the browser's
    session. The quickpicks body's picks[] is replaced with the full list.

    Parameters
    ----------
    url_ : str
        The Ticketmaster event page URL to scrape.

    Returns
    -------
    dict
        Keys: url, scraped_at, intercepted.
        intercepted is a dict keyed by endpoint name (quickpicks, facets,
        totalpricerange), each containing url, status, and body.
    """
    intercepted: dict[str, dict] = {}

    async with async_playwright() as pw_:
        browser, context = await make_browser(pw_)
        page = await context.new_page()

        logger.info(f"Navigating → {url_}")
        await page.goto(url_, wait_until="domcontentloaded", timeout=60_000)
        await wait_for_intercepts(page, intercepted)

        if "quickpicks" in intercepted:
            qp = intercepted["quickpicks"]
            all_picks = await fetch_all_quickpicks(context, qp["url"], qp["body"], qp["request_headers"])
            qp["body"]["picks"] = all_picks
            logger.info(f"  Quickpicks complete: {len(all_picks)} total picks")

        await browser.close()

    return {"url": url_, "scraped_at": datetime.utcnow().isoformat(), "intercepted": intercepted}
