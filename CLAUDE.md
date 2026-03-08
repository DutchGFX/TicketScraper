# SpecListings — Claude Notes

## Project Structure
```
speclistings/       # scraping package
  scraping.py       # Playwright scraper, proxy config, XHR interception
  pool.py           # ScrapingPool — concurrent browser contexts
  misc.py
server/             # Flask web app
  __init__.py       # app factory (create_app)
  models.py         # SQLAlchemy models
  routes/
    main.py         # index/dashboard
    events.py       # event list + edit (scrape_tickets toggle)
    api.py          # JSON API
  templates/        # Jinja2, Bootstrap 5 dark theme
  static/styles.css # Bootstrap overrides, blue gradient theme
scripts/            # one-off CLI scripts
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
```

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

## Flask / Frontend
- Bootstrap 5.3 dark theme (`data-bs-theme="dark"`) — same pattern as `C:\Users\Tyler\Documents\Da Pool\FootballPool`
- DataTables on events list for filtering/sorting
- No WTForms yet (single checkbox form doesn't warrant it)
- Database: PostgreSQL via `DATABASE_URL` env var
