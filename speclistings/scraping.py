import asyncio
import json
import logging
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Page, Response, async_playwright

logger = logging.getLogger(__name__.split(".")[-1])

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

BASE_URL = "https://www.ticketmaster.com"

QUICKPICKS_PAGE_SIZE = 40

# ORDER MATTERS: totalpricerange before facets — its URL contains both keywords.
TARGET_ENDPOINTS = [
    ("totalpricerange", lambda u: "totalpricerange" in u and "by=offers" in u),
    ("quickpicks", lambda u: "quickpicks" in u),
    ("facets", lambda u: "facets" in u and "compress=places" in u and "show=places" in u and "by=section" in u),
]
TARGET_KEYS = {key for key, _ in TARGET_ENDPOINTS}

# Headers required by the API (cookies added separately from session)
STATIC_HEADERS_FOR_DISCOVER_EVENTS = {
    "accept"         : "*/*",
    "accept-language": "en-US",
    "referer"        : None,
    "x-tmclient-app" : "marketplace_fe",
    "x-tmlangcode"   : "en-us",
    "x-tmplatform"   : "global",
}

CATEGORY_IDS = {
    "concerts": "KZFzniwnSyZfZ7v7nJ",
    "sports"  : "KZFzniwnSyZfZ7v7nE",
    "theater" : "KZFzniwnSyZfZ7v7na",
    "family"  : "family",
}


def classify_url(url: str) -> str | None:
    """
    Return the endpoint key for the first matching rule, or None to ignore.

    Parameters
    ----------
    url : str
        The full request URL to classify.

    Returns
    -------
    str or None
        The matched TARGET_ENDPOINTS key, or None if no rule matches.
    """
    lower = url.lower()
    for key, predicate in TARGET_ENDPOINTS:
        if predicate(lower):
            return key
    return None


async def make_browser(pw, headless: bool = True) -> tuple[Browser, BrowserContext]:
    """
    Launch Chromium with a realistic context to reduce bot detection.

    Parameters
    ----------
    pw : Playwright
        The Playwright instance from async_playwright().__aenter__().\
    headless : bool, default=True
        if True, will launch a headless browser

    Returns
    -------
    tuple[Browser, BrowserContext]
        The launched browser and configured context.
    """
    browser = await pw.chromium.launch(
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


async def wait_for_intercepts(page: Page, intercepted: dict, timeout: float = 20.0):
    """
    Attach a response listener and wait until all TARGET_KEYS are captured.

    Parameters
    ----------
    page : Page
        The Playwright page to listen on.
    intercepted : dict
        Mutable dict that receives ``{key: {url, status, body}}`` entries.
    timeout : float, optional
        Seconds to wait before giving up. Defaults to 20.0.
    """
    all_received = asyncio.Event()

    def check():
        if intercepted.keys() >= TARGET_KEYS:
            all_received.set()

    check()  # in case intercepts already arrived

    async def handle_response(response: Response):
        if "json" not in response.headers.get("content-type", ""):
            return
        key = classify_url(response.url)
        if key is None:
            return
        try:
            body = await response.json()
            req_headers = await response.request.all_headers()
            intercepted[key] = {"url"            : response.url, "status": response.status, "body": body,
                                "request_headers": req_headers}
            logger.info(f"[✓] {key:<20} {response.status}  {response.url[:70]}")
            check()
        except Exception as exc:
            logger.warning(f"[!] {response.url[:60]}: {exc}")

    page.on("response", handle_response)

    try:
        await asyncio.wait_for(all_received.wait(), timeout=timeout)
        logger.info("All intercepts received.")
    except asyncio.TimeoutError:
        missing = TARGET_KEYS - intercepted.keys()
        logger.warning(f"Timeout — missing: {missing}")
        await page.wait_for_timeout(3_000)


async def fetch_quickpicks_page(context: BrowserContext, base_url: str, offset: int, request_headers: dict) -> dict:
    """
    Fetch one page of quickpicks via Playwright's API request context.

    Uses ``context.request.get()`` with the exact headers captured from the
    original intercepted request, replaying them verbatim. This avoids CORS
    restrictions and ensures TM's server-side validation accepts the call.

    Parameters
    ----------
    context : BrowserContext
        The browser context used to make the request.
    base_url : str
        The original offset=0 quickpicks URL to use as a template.
    offset : int
        The offset value to substitute into base_url.
    request_headers : dict
        The exact headers from the original intercepted quickpicks request,
        replayed verbatim so TM treats this as a legitimate browser call.

    Returns
    -------
    dict
        Parsed JSON response body.
    """
    url = re.sub(r"offset=\d+", f"offset={offset}", base_url)
    # Replay the original request headers, filtering out HTTP/2 pseudo-headers
    # (e.g. :authority, :method) which are invalid in outgoing requests.
    headers = {k: v for k, v in request_headers.items() if not k.startswith(":")}
    response = await context.request.get(url, headers=headers)
    body = await response.json()
    return body


async def fetch_all_quickpicks(context: BrowserContext, base_url: str, first_body: dict, request_headers: dict):
    """
    Paginate through all quickpicks using Playwright's API request context.

    Parameters
    ----------
    context : BrowserContext
        The browser context used to make requests.
    base_url : str
        The original offset=0 quickpicks URL to use as a template.
    first_body : dict
        The already-intercepted first page body containing picks[] and total.
    request_headers : dict
        The exact headers from the original intercepted quickpicks request,
        replayed verbatim so TM treats each call as a legitimate browser call.

    Returns
    -------
    list[dict]
        Flat list of all pick dicts across all pages.
    """
    total = first_body.get("total", 0)
    all_picks = list(first_body.get("picks", []))
    pages_needed = (total - len(all_picks) + QUICKPICKS_PAGE_SIZE - 1) // QUICKPICKS_PAGE_SIZE
    logger.info(f"  Quickpicks: {len(all_picks)}/{total} — fetching {pages_needed} more page(s)")

    for i in range(pages_needed):
        offset = (i + 1) * QUICKPICKS_PAGE_SIZE
        body = await fetch_quickpicks_page(context, base_url, offset, request_headers)
        picks = body.get("picks", [])
        all_picks.extend(picks)
        logger.info(f"[+] offset={offset}  got {len(picks)}  total so far={len(all_picks)}")

    return all_picks


async def scrape_event(url: str) -> dict:
    """
    Navigate to a Ticketmaster event page and collect all ticket inventory.

    Intercepts three target XHR responses during page load, then paginates
    through all quickpicks using in-page fetch() calls that reuse the browser's
    session. The quickpicks body's picks[] is replaced with the full list.

    Parameters
    ----------
    url : str
        The Ticketmaster event page URL to scrape.

    Returns
    -------
    dict
        Keys: url, scraped_at, intercepted.
        intercepted is a dict keyed by endpoint name (quickpicks, facets,
        totalpricerange), each containing url, status, and body.
    """
    intercepted: dict[str, dict] = {}

    async with async_playwright() as pw:
        browser, context = await make_browser(pw)
        page = await context.new_page()

        logger.info(f"Navigating → {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        await wait_for_intercepts(page, intercepted)

        if "quickpicks" in intercepted:
            qp = intercepted["quickpicks"]
            all_picks = await fetch_all_quickpicks(context, qp["url"], qp["body"], qp["request_headers"])
            qp["body"]["picks"] = all_picks
            logger.info(f"Quickpicks complete: {len(all_picks)} total picks")

        await browser.close()

    return {"url": url, "scraped_at": datetime.now(timezone.utc).isoformat(), "intercepted": intercepted}


# ==========================================================================
#       Discover Events
# ==========================================================================
async def _fetch_categoryEvents_page(context, category: str, pagenum: int, region: str,
                                     retries: int = 3, base_delay: float = 3.0):
    """
    Fetch a single page from the categoryEvents API via the Playwright context.

    Parameters
    ----------
    context : playwright BrowserContext
        Authenticated browser context with session cookies.
    category : str
        Category name (concerts, sports, theater, family).
    pagenum : int
        Page number (0-indexed; page 0 should come from __NEXT_DATA__).
    region : str
        DMA region code.
    retries : int
        Number of retry attempts on 403/429 before raising.
    base_delay : float
        Seconds to wait on first retry; doubles each attempt.

    Returns
    -------
    dict
        Parsed JSON response body.
    """
    category_id = CATEGORY_IDS[category]
    logger.info(f'Fetching for category {category}')
    discover_url = f"{BASE_URL}/discover/{category}"
    url = f"{BASE_URL}/api/search/events/category/{category_id}?page={pagenum}&region={region}"
    headers = {**STATIC_HEADERS_FOR_DISCOVER_EVENTS, "x-tmregion": region, 'referer': discover_url}
    delay = base_delay
    for attempt in range(retries + 1):
        resp = await context.request.get(url, headers=headers)
        if resp.status == 200:
            return await resp.json()
        if resp.status in (403, 429) and attempt < retries:
            logger.warning(f"  HTTP {resp.status} on page {pagenum} "
                           f"(attempt {attempt + 1}/{retries}) — sleeping {delay:.0f}s")
            await asyncio.sleep(delay)
            delay *= 2
        else:
            raise RuntimeError(f"page {pagenum}: HTTP {resp.status} after {attempt + 1} attempt(s)")
    raise RuntimeError('Ended loop without fetching any events')


async def scrape_discover(region: str = "200",
                          max_pages: int | None = 5,
                          category: str = "sports") -> dict:
    """
    Scrape all concert events from the Ticketmaster discovery page.

    Parameters
    ----------
    region : str
        DMA region code. Default ``"200"`` (Boston).
    max_pages : int or None
        Maximum number of pages to fetch. ``None`` fetches all.
    category : str
        Category name (concerts, sports, theater, family).

    Returns
    -------
    dict
        ``{"url": str, "scraped_at": str, "region": str,
           "total": int, "events": list[dict]}``
    """
    async with async_playwright() as pw:
        browser, context = await make_browser(pw, headless=True)
        page = await context.new_page()

        # ── Page load: get page 0 from __NEXT_DATA__ ──────────────────────
        discover_url = f"{BASE_URL}/discover/{category}"
        logger.info(f"Navigating → {discover_url}")
        await page.goto(discover_url, wait_until="domcontentloaded", timeout=60_000)
        await page.wait_for_selector("a[href*='/event/']", timeout=15_000)

        next_data_raw = await page.evaluate(
            "() => { const el = document.getElementById('__NEXT_DATA__'); "
            "return el ? el.textContent : null; }"
        )
        nd = json.loads(next_data_raw)
        queries = nd["props"]["pageProps"]["initialReduxState"]["api"]["queries"]
        page0 = next((v["data"] for k, v in queries.items() if k.startswith("categoryEvents")), None)
        if page0 is None:
            raise RuntimeError("categoryEvents not found in __NEXT_DATA__")

        total = page0["total"]
        all_events = list(page0.get("events", []))
        page_size = len(all_events)
        logger.info(f"Page 0 (SSR): {page_size} events  (total={total:,})")

        # ── Paginate pages 1..N via API replay ────────────────────────────
        n_pages = math.ceil(total / page_size) if page_size else 1
        if max_pages is not None:
            n_pages = min(n_pages, max_pages)

        for p in range(1, n_pages):
            await asyncio.sleep(1.0)  # ~1 req/s to avoid 403s
            body = await _fetch_categoryEvents_page(context, category, p, region)
            events = body.get("events", [])
            all_events += events
            logger.info(f"Page {p:>4}: {len(events):>3} events (running total: {len(all_events):,} / {total:,})")
            if not events:
                logger.info("  Empty page — stopping early.")
                break

        await browser.close()

    result = {
        "url"       : discover_url,
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "region"    : region,
        "total"     : total,
        "events"    : all_events,
    }
    logger.info(f"\nDone — {len(all_events):,} events fetched (reported total: {total:,})")
    return result
