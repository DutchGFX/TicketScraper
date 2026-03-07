# Overview

# Setup

- Create a virtual environment
  ```commandline
  python -m venv .venv
  ```
- Activate the environment
  ```
  .\.venv\Scripts\Activate.ps1     # Windows
  ```
- Install the requirements and install the package as editable
  ```commandline
  pip install --upgrade setuptools
  pip install -r requirements.txt
  pip install -e .
  playwright install chromium
  ```

## Environment Variables

```bash
TICKETMASTER_API_KEY=  # Ticketmaster Discovery API key

PROXY_SERVER=          # Proxy host:port (e.g. gw.netnut.net:9000)
PROXY_USERNAME=        # Proxy username
PROXY_PASSWORD=        # Proxy password
```

# Scripts

- **`scrape_discover_api.py`** — Fetch events from the Ticketmaster Discovery API and save to a pickle. Supports
  filtering by postal code, radius, end date, and event count.
- **`batch_scrape_events_from_discover.py`** — Load a discovery pickle, select N future events (first or random), and
  scrape full ticket inventory for each using a browser.
- **`scrape_event.py`** — Scrape ticket inventory for a single Ticketmaster event URL.
- **`parse_discover_pickle.py`** — Parse and display a discovery pickle as a DataFrame.
- **`parse_event_pickle.py`** — Parse and display a scraped event pickle as a ticket inventory DataFrame.

# TODO

- Find a proxy
- Improve speed of scraping
    - I had Claude try a few things but I haven't had any success

## Future

- Once scraping is working with proxies, I will setup a Postgres database or a Mongo instance so we can
  store the inventory and link it to events (very easy in pgsql)
    - Mongo is probably a bit easier since it's unstructured, but Postgres
      easily integrates with Heroku
- I will draw up a diagram on Draw.IO how I envision this all working,
  then we'll need to implement everything
    - I think we can tag-team the implementation