import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from patchright.async_api import Browser, BrowserContext, Page, Response, async_playwright

logging.getLogger("httpx").setLevel(logging.WARNING)  # disable logging for HTTPX

logger = logging.getLogger(__name__.split(".")[-1])

# create the cache directory for local testing
CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

QUICKPICKS_PAGE_SIZE = 40

# Resource types the browser should never load — we only need XHR/fetch/script/document.
BLOCKED_RESOURCE_TYPES = {"image", "media", "font", "stylesheet", "other"}

TARGET_ENDPOINTS = [
    # ("totalpricerange", lambda u: "totalpricerange" in u and "by=offers" in u),  # disabled
    ("quickpicks", lambda u: "/quickpicks" in u.split("?")[0]),
]
TARGET_KEYS = {key for key, _ in TARGET_ENDPOINTS}

DISCOVERY_API_URL = "https://app.ticketmaster.com/discovery/v2/events"
DISCOVERY_PAGE_SIZE = 200
# API constraint: size * page < 1000 — with size=200 this means pages 0–4
DISCOVERY_MAX_PAGE = (1000 - 1) // DISCOVERY_PAGE_SIZE
DISCOVERY_RATE_LIMIT_DELAY = 0.25  # seconds between requests (5 req/s limit)


class ForbiddenError(Exception):
    """Raised when Ticketmaster returns 403, indicating bot detection."""


async def _fetch_events_page(client: httpx.AsyncClient, page: int, params: dict) -> dict:
    """
    Fetch a single page from the Ticketmaster Discovery API.

    Parameters
    ----------
    client : httpx.AsyncClient
    page : int
        Zero-indexed page number. Must satisfy size * page < 1000.
    params : dict
        Base query parameters (without 'page').

    Returns
    -------
    dict
        Raw API response.
    """
    resp = await client.get(DISCOVERY_API_URL, params={**params, "page": page})
    resp.raise_for_status()
    return resp.json()


def _build_params(api_key: str, postal_code, radius, start_datetime, end_datetime, size) -> dict:
    params = {
        "apikey"     : api_key,
        "countryCode": "US",
        "sort"       : "date,asc",
        "size"       : size,
        "source"     : "ticketmaster",
    }
    if postal_code:
        params["postalCode"] = postal_code
    if radius:
        params["radius"] = radius
    params["startDateTime"] = start_datetime or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if end_datetime:
        params["endDateTime"] = end_datetime
    return params


async def discover_all_events(
        postal_code: str | None = None,
        radius: int | None = None,
        end_datetime: str | None = None,
        max_events: int | None = None,
) -> dict:
    """
    Fetch US events by cursoring forward on startDateTime.

    Repeatedly calls the Discovery API with sort=date,asc, advancing
    startDateTime to the last returned event's date after each batch.
    Deduplicates by event ID to handle overlap at boundaries.

    Requires TICKETMASTER_API_KEY environment variable.

    Parameters
    ----------
    postal_code : str, optional
        Postal code to search near.
    radius : int, optional
        Search radius in miles around postal_code.
    end_datetime : str, optional
        Upper bound for event start time (ISO 8601).
    max_events : int, optional
        Stop once this many unique events have been collected. None fetches all.
    Returns
    -------
    dict
        {"scraped_at": str, "total_fetched": int, "events": list}
    """
    api_key = os.environ.get("TICKETMASTER_API_KEY")
    if not api_key:
        raise ValueError("TICKETMASTER_API_KEY environment variable not set")

    seen: dict[str, dict] = {}
    start_datetime = None
    batch = 0
    total_elements = 0

    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            batch += 1
            params = _build_params(api_key, postal_code, radius, start_datetime, end_datetime, size=DISCOVERY_PAGE_SIZE)
            current_page = 0
            batch_events = []

            while True:
                data = await _fetch_events_page(client, current_page, params)
                events = data.get("_embedded", {}).get("events", [])
                batch_events.extend(events)

                page_info = data.get("page", {})
                total_elements = page_info.get("totalElements", 0)
                total_pages = page_info.get("totalPages", 1)

                current_page += 1
                if current_page >= total_pages or current_page > DISCOVERY_MAX_PAGE:
                    break

                await asyncio.sleep(DISCOVERY_RATE_LIMIT_DELAY)

            onsale = [e for e in batch_events if e.get("dates", {}).get("status", {}).get("code") == "onsale"]
            new = sum(1 for e in onsale if e["id"] not in seen)
            for event in onsale:
                seen[event["id"]] = event

            logger.info(f"  Batch {batch}: {len(batch_events)} fetched, {len(onsale)} on sale, {new} new "
                        f"(unique: {len(seen)}/{total_elements})")

            if max_events is not None and len(seen) >= max_events:
                break

            # If we didn't hit the cap, there are no more events
            if len(batch_events) < DISCOVERY_MAX_PAGE * DISCOVERY_PAGE_SIZE:
                break

            # Advance cursor to the last event's date (some events lack dateTime, fall back to localDate)
            for event in reversed(batch_events):
                if start_datetime := event["dates"]["start"].get("dateTime"):
                    break
            await asyncio.sleep(DISCOVERY_RATE_LIMIT_DELAY)

    return {
        "scraped_at"   : datetime.now(timezone.utc).isoformat(),
        "total_fetched": len(seen),
        "events"       : list(seen.values())[:max_events],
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


async def _block_resources(page: Page):
    """Abort requests for resource types we don't need, reducing bandwidth."""

    async def handle_route(route):
        if route.request.resource_type in BLOCKED_RESOURCE_TYPES:
            await route.abort()
        else:
            await route.continue_()

    await page.route("**/*", handle_route)


def _proxy_config() -> dict | None:
    """Build a Playwright proxy dict from env vars, or None if not configured."""
    server = os.environ.get("PROXY_SERVER")
    if not server:
        return None
    scheme = os.environ.get("PROXY_SCHEME", "http")
    return {
        "server"  : f"{scheme}://{server}",
        "username": os.environ.get("PROXY_USERNAME", ""),
        "password": os.environ.get("PROXY_PASSWORD", ""),
    }


async def _launch_browser(pw, headless: bool = True) -> Browser:
    """Launches a Chromium browser"""
    t0 = time.perf_counter()
    args = ["--disable-blink-features=AutomationControlled"]
    if not os.environ.get("PROXY_CA_CERT"):
        # Fall back to ignoring cert errors when no trusted CA cert is configured
        args.append("--ignore-certificate-errors")
    browser = await pw.chromium.launch(headless=headless, channel="chrome", args=args)
    logger.info(f"Browser launched in {time.perf_counter() - t0:.2f}s")
    return browser


async def make_context(browser: Browser) -> BrowserContext:
    """
    Create an isolated browser context with realistic headers and optional proxy.

    Proxy is configured automatically via PROXY_SERVER, PROXY_USERNAME, and
    PROXY_PASSWORD environment variables if set.

    Parameters
    ----------
    browser : Browser
        The Playwright browser instance to create a context in.

    Returns
    -------
    BrowserContext
    """
    context = await browser.new_context(
        viewport={"width": 1280, "height": 900},  # type: ignore[arg-type]
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        locale="en-US",
        timezone_id="America/New_York",
        proxy=_proxy_config(),
        ignore_https_errors=True,
        extra_http_headers={
            "sec-ch-ua": '"Google Chrome";v="122", "Not(A:Brand";v="24", "Chromium";v="122"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"macOS"',
        },
    )
    await context.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined });")
    return context


async def make_browser(pw, headless: bool = True) -> tuple[Browser, BrowserContext]:
    """
    Launch Chromium and create one context. Convenience wrapper around
    _launch_browser + make_context.

    Parameters
    ----------
    pw : Playwright
        The Playwright instance from async_playwright().__aenter__().
    headless : bool, default=True
        if True, will launch a headless browser

    Returns
    -------
    tuple[Browser, BrowserContext]
    """
    browser = await _launch_browser(pw, headless)
    context = await make_context(browser)
    return browser, context


async def wait_for_intercepts(page: Page, intercepted: dict, timeout: float = 30.0):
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

        if (key := classify_url(response.url)) is None:
            return

        if response.status == 403:
            logger.warning(f"[403] {key}: {response.url[:70]}")
            intercepted["__blocked__"] = response.url
            return

        try:
            body = await asyncio.wait_for(response.json(), timeout=10.0)
            req_headers = await response.request.all_headers()
            intercepted[key] = {"url"            : response.url, "status": response.status, "body": body,
                                "request_headers": req_headers}
            logger.debug(f"[✓] {key:<20} {response.status}  {response.url[:70]}")
            check()
        except asyncio.TimeoutError:
            logger.warning(f"[!] body read timed out (proxy SSL interception?): {response.url[:60]}")
        except Exception as exc:
            logger.warning(f"[!] {response.url[:60]}: {exc}")

    page.on("response", handle_response)

    try:
        await asyncio.wait_for(all_received.wait(), timeout=timeout)
        logger.debug("All intercepts received.")
    except asyncio.TimeoutError:
        missing = TARGET_KEYS - intercepted.keys()
        logger.warning(f"Timeout — missing: {missing}")
        await page.wait_for_timeout(3_000)


def _extract_event_id(url: str) -> str | None:
    """Extract the hex event ID from a Ticketmaster event page URL."""
    m = re.search(r"/event/([A-Z0-9]+)", url, re.IGNORECASE)
    return m.group(1) if m else None


async def _try_quickpicks_direct(context: BrowserContext, page_url: str, cached_qp: dict) -> dict | None:
    """
    Attempt to fetch quickpicks for a new event without navigating the browser.

    Swaps the event ID from page_url into the cached quickpicks URL and replays
    the cached session headers. Returns a qp intercept dict on success, or None
    if the request fails (caller should fall back to a full browser load).
    """
    event_id = _extract_event_id(page_url)
    if not event_id:
        logger.debug(f"Direct attempt skipped — could not extract event ID from {page_url}")
        return None

    qp_url = re.sub(r"/event/[A-Z0-9]+", f"/event/{event_id}", cached_qp["url"], flags=re.IGNORECASE)
    headers = {k: v for k, v in cached_qp["request_headers"].items() if not k.startswith(":")}

    try:
        t0 = time.perf_counter()
        response = await context.request.get(qp_url, headers=headers, timeout=120_000)
        elapsed = time.perf_counter() - t0
    except Exception as exc:
        logger.debug(f"Direct quickpicks connection error after {time.perf_counter() - t0:.1f}s: {exc!s}  [{page_url}]")
        raise

    if response.status != 200:
        logger.debug(f"Direct quickpicks HTTP {response.status} in {elapsed:.1f}s  [{page_url}]")
        return None

    logger.debug(f"Direct quickpicks HTTP {response.status} in {elapsed:.1f}s  [{page_url}]")

    try:
        body = await response.json()
    except Exception:
        return None

    if "picks" not in body and "total" not in body:
        logger.debug(f"Direct quickpicks body missing expected keys for {page_url}")
        return None

    return {"url": qp_url, "status": response.status, "body": body, "request_headers": cached_qp["request_headers"]}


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
    try:
        t0 = time.perf_counter()
        response = await context.request.get(url, headers=headers, timeout=12_000)
        logger.debug(f"pagination offset={offset} HTTP {response.status} in {time.perf_counter() - t0:.1f}s")
    except Exception as exc:
        logger.warning(f"quickpicks page offset={offset} connection error after {time.perf_counter() - t0:.1f}s: {str(exc).splitlines()[0]}")
        return {}
    try:
        body = await response.json()
    except Exception as exc:
        text = await response.text()
        logger.warning(f"quickpicks page offset={offset} bad JSON (status={response.status}): {exc!r}; body={text[:200]!r}")
        return {}
    return body


async def fetch_all_quickpicks(context: BrowserContext, base_url: str, first_body: dict, request_headers: dict):
    """
    Paginate through all quickpicks concurrently using Playwright's API request context.

    Fires all remaining pages in parallel (each slot has its own session, so concurrent
    requests within a slot do not conflict with other slots).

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
        Flat list of all pick dicts across all pages, in offset order.
    """
    total = first_body.get("total", 0)
    first_picks = list(first_body.get("picks", []))
    pages_needed = (total - len(first_picks) + QUICKPICKS_PAGE_SIZE - 1) // QUICKPICKS_PAGE_SIZE
    if pages_needed == 0:
        return first_picks

    logger.debug(f"  Quickpicks: {len(first_picks)}/{total} seat groups — fetching {pages_needed} more page(s) in parallel")
    offsets = [(i + 1) * QUICKPICKS_PAGE_SIZE for i in range(pages_needed)]
    results = await asyncio.gather(
        *[fetch_quickpicks_page(context, base_url, offset, request_headers) for offset in offsets]
    )
    all_picks = first_picks[:]
    for offset, body in zip(offsets, results):
        picks = body.get("picks", [])
        all_picks.extend(picks)
        logger.debug(f"[+] offset={offset}  got {len(picks)}  total so far={len(all_picks)}")

    return all_picks


def _result(url: str, intercepted: dict) -> dict:
    return {"url": url, "scraped_at": datetime.now(timezone.utc).isoformat(), "intercepted": intercepted}


def _refresh_session_cache(cached_qp: dict, qp: dict, intercepted: dict) -> None:
    """Update cached_qp in-place after a successful browser scrape."""
    cached_qp.update({"url": qp["url"], "request_headers": qp["request_headers"]})
    if "totalpricerange" in intercepted:
        cached_qp["totalpricerange"] = intercepted["totalpricerange"]
    intercepted["_session_refreshed"] = True


async def _direct_scrape(context: BrowserContext, url: str, cached_qp: dict) -> dict | None:
    """
    Attempt to scrape via the direct API path using cached session headers.
    Returns a result dict on success, or None to signal fallback to browser.
    On 403, clears cached_qp so the next call forces a fresh browser session.
    """
    t0 = time.perf_counter()
    qp = await _try_quickpicks_direct(context, url, cached_qp)
    if qp is None:
        logger.debug(f"Direct attempt failed in {time.perf_counter() - t0:.1f}s — falling back to browser for {url}")
        cached_qp.clear()  # session is dead; force browser reload on next event to re-establish
        return None
    all_picks = await fetch_all_quickpicks(context, qp["url"], qp["body"], qp["request_headers"])
    qp["body"]["picks"] = all_picks
    intercepted = {"quickpicks": qp}
    if "totalpricerange" in cached_qp:
        intercepted["totalpricerange"] = cached_qp["totalpricerange"]
    logger.info(f"Quickpicks complete (direct): {len(all_picks)} seat groups  [{url}]  ({time.perf_counter() - t0:.1f}s)")
    return _result(url, intercepted)


async def _browser_scrape(context: BrowserContext, url: str, cached_qp: dict | None) -> dict:
    """Full browser page load with XHR interception and quickpicks pagination."""
    page = await context.new_page()
    intercepted: dict = {}
    try:
        await _block_resources(page)
        t0 = time.perf_counter()
        nav_response = await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        logger.debug(f"page.goto completed in {time.perf_counter() - t0:.1f}s  status={nav_response.status if nav_response else 'none'}  [{url}]")
        if nav_response and nav_response.status == 403:
            raise ForbiddenError(f"403 on page navigation: {url}")
        t1 = time.perf_counter()
        await wait_for_intercepts(page, intercepted)
        logger.debug(f"wait_for_intercepts completed in {time.perf_counter() - t1:.1f}s  got={list(intercepted.keys())}  [{url}]")
        if "__blocked__" in intercepted:
            raise ForbiddenError(f"403 on intercepted API call: {intercepted['__blocked__']}")
    finally:
        await page.close()

    if "quickpicks" in intercepted:
        qp = intercepted["quickpicks"]
        all_picks = await fetch_all_quickpicks(context, qp["url"], qp["body"], qp["request_headers"])
        qp["body"]["picks"] = all_picks
        logger.info(f"Quickpicks complete: {len(all_picks)} seat groups  [{url}]")
        if cached_qp is not None:
            _refresh_session_cache(cached_qp, qp, intercepted)
    else:
        logger.warning(f"No quickpicks intercepted (missing: {TARGET_KEYS - intercepted.keys()})  [{url}]")

    return _result(url, intercepted)


async def scrape_event(url: str, context: BrowserContext | None = None, cached_qp: dict | None = None) -> dict:
    """
    Navigate to a Ticketmaster event page and collect all ticket inventory.

    If cached_qp is provided, a direct API request is attempted first to skip
    the full browser page load. On failure falls back to a full browser load.
    If context is None, a browser is created and closed automatically.

    Parameters
    ----------
    url : str
        The Ticketmaster event page URL to scrape.
    context : BrowserContext, optional
        Existing browser context to reuse across calls.
    cached_qp : dict, optional
        Mutable dict carrying the most recent quickpicks session state.
        Updated in-place after each successful browser intercept.

    Returns
    -------
    dict
        Keys: url, scraped_at, intercepted.
    """
    _pw = None
    _browser = None
    if context is None:
        _pw = await async_playwright().start()
        _browser, context = await make_browser(_pw)
    try:
        if cached_qp and (result := await _direct_scrape(context, url, cached_qp)) is not None:
            return result
        return await _browser_scrape(context, url, cached_qp)
    finally:
        if _browser:
            await _browser.close()
        if _pw:
            await _pw.stop()


async def scrape_multiple_events(urls: list[str], max_retries: int = 3, headless: bool = True):
    """
    Scrape a list of Ticketmaster event pages, reusing a single browser session.

    Processes URLs sequentially. On a 403 (bot detection) the current browser is
    closed and a fresh one is spawned before retrying the blocked URL. On any
    other error the URL is retried with the existing browser. A URL is abandoned
    and mapped to None once it has failed max_retries times.

    Parameters
    ----------
    urls : list[str]
        Ticketmaster event page URLs to scrape.
    max_retries : int
        Maximum number of failures allowed per URL before giving up. Defaults to 3.
    headless : bool
        Whether to launch the browser in headless mode. Defaults to True.

    Returns
    -------
    dict[str, dict | None]
        Maps each URL to its scraped result dict, or None if all retries failed.
    """
    total = len(urls)
    results: dict[str, dict | None] = {}
    failures: dict[str, int] = {url: 0 for url in urls}

    logger.info(f"Starting batch scrape: {total} URL(s)  max_retries={max_retries}")

    async with async_playwright() as pw:
        browser, context = await make_browser(pw, headless=headless)
        logger.info("Browser launched.")

        idx = 0
        while idx < total:
            url = urls[idx]
            retry_str = f"  (retry {failures[url]}/{max_retries})" if failures[url] > 0 else ""
            logger.info(f"[{idx + 1}/{total}] {url}{retry_str}")

            try:
                result = await scrape_event(url, context=context)
                results[url] = result
                idx += 1
            except ForbiddenError:
                failures[url] += 1
                logger.warning(f"[{idx + 1}/{total}] 403 detected — respawning browser "
                               f"(failure {failures[url]}/{max_retries})")
                await browser.close()
                browser, context = await make_browser(pw, headless=headless)

                if failures[url] >= max_retries:
                    logger.error(f"[{idx + 1}/{total}] Giving up after {failures[url]} blocked attempt(s): {url}")
                    results[url] = None
                    idx += 1
            except Exception as exc:
                failures[url] += 1
                logger.warning(f"[{idx + 1}/{total}] Error (failure {failures[url]}/{max_retries}): {exc!r}")

                if failures[url] >= max_retries:
                    logger.error(f"[{idx + 1}/{total}] Giving up after {failures[url]} failed attempt(s): {url}")
                    results[url] = None
                    idx += 1

        await browser.close()

    succeeded = sum(1 for v in results.values() if v is not None)
    logger.info(f"Batch complete: {succeeded}/{total} succeeded, {total - succeeded} failed.")
    return results
