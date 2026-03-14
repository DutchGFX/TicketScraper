# SpecListings — Claude Notes

## Project Structure
```
speclistings/       # scraping package
  scraping.py       # Playwright scraper, proxy config, XHR interception
  pool.py           # ScrapingPool — concurrent browser contexts
  parsers.py        # parse quickpicks/totalpricerange/discover API responses (pandas)
  results.py        # ResultHandler implementations (FileResultHandler, DBResultHandler, CompositeResultHandler)
  misc.py
server/             # Flask web app
  __init__.py       # app factory (create_app)
  models.py         # SQLAlchemy models (Event, TMOffer, ScraperCache)
  routes/
    main.py         # index/dashboard
    events.py       # event list + edit (scrape_tickets toggle)
    api.py          # JSON API
  templates/        # Jinja2, Bootstrap 5 dark theme
  static/styles.css # Bootstrap overrides, blue gradient theme
scripts/            # CLI scripts
  scrape_discover_api.py          # fetch events from TM Discovery API → DB
  pool_scrape_events_from_discover.py  # concurrent ticket scraper (uses ScrapingPool)
tests/
  test_proxy.py     # proxy connectivity tests (httpx + Playwright)
wsgi.py             # Gunicorn entry point (not needed for dev)
```

## Running Things
```bash
flask --app server run --debug          # dev server
flask --app server db migrate -m "msg"  # generate migration
flask --app server db upgrade           # apply migration
pytest tests/ -v -s                     # run tests
python scripts/scrape_discover_api.py --num-events 1000
python scripts/pool_scrape_events_from_discover.py --slots 10 --browsers 2
```

## Code Style
- **Line limit: 120 characters** — avoid wrapping when possible
- **All imports at module level** — no inline/local imports
- Use walrus operator (`:=`) where it reduces repetition
- Prefer pandas for tabular data transforms over manual loops
- `df.where(df.notna(), other=None)` pattern to coerce NaN/inf → None before `.to_dict(orient="records")`

## Proxy Config (env vars)
| Var | Notes |
|-----|-------|
| `PROXY_SERVER` | host:port |
| `PROXY_USERNAME` | |
| `PROXY_PASSWORD` | |
| `PROXY_SCHEME` | `http` (default) or `https` (BrightData port 33335) |
| `PROXY_CA_CERT` | path to CA cert — omit `--ignore-certificate-errors` when set |

Current working provider: **NetNut**. BrightData requires `PROXY_SCHEME=https`. Webshare blocks ticketmaster.com at the tunnel level.

## Key Scraping Details
- XHR targets: `quickpicks` (`/quickpicks` in URL path only, not query string) and `totalpricerange`
- `sec-ch-ua` headers overridden in `make_context` to mask `HeadlessChrome`
- Pagination and intercept logs are DEBUG level; only summary lines are INFO
- Pool error warnings truncated to first line of exception (cookies etc. stripped)
- `_block_resources` blocks image/media/font/stylesheet/other to reduce bandwidth
- Direct path replays cached session headers with swapped event ID (fast path, falls back to browser)
- `totalpricerange` cached in `cached_qp` during browser warmup; injected into direct-path results
- `ScraperCache` DB model persists quickpicks session between runs (needed on Heroku — ephemeral filesystem)
- `FLASK_API_URL` env var sets the API base URL for scripts (default: `http://127.0.0.1:5000`)

## Models
- `Event` — TM event metadata + scrape state (`scrape_tickets`, `last_scrape_status`, `last_seat_count`, `scraped_at`, `segment`, `genre`, `subgenre`)
- `TMOffer` — ticket inventory snapshot per scrape; unique on `(event_id, section, row, offer_id)`; fully replaced on each scrape
- `ScraperCache` — key/value store for persisting scraper session data (e.g. `quickpicks_session`)

## Flask / Frontend
- Bootstrap 5.3 dark theme (`data-bs-theme="dark"`) — same pattern as `C:\Users\Tyler\Documents\Da Pool\FootballPool`
- DataTables on events list for filtering/sorting; column filter dropdowns via `initComplete`
- `e.stopPropagation()` on dropdown click to prevent sort trigger
- Use `card-body` + `card-title` for all dashboard tiles; `h-100` to fill column height
- Database: PostgreSQL via `DATABASE_URL` env var

## API Endpoints (server/routes/api.py)
- `GET  /api/events/scrape-urls` — returns future events with `scrape_tickets=True`
- `POST /api/events/scrape-result` — update event status + upsert TMOffer rows (URL-based lookup)
- `POST /api/events/bulk-enable-scrape` — bulk set `scrape_tickets` for a list of IDs
- `GET  /api/cache/<key>` / `POST /api/cache/<key>` — ScraperCache read/write
