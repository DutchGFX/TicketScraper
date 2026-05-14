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

## Standalone (no database required)

These scripts work entirely with local pickle files — no Flask server or PostgreSQL needed.

A sample discovery pickle is included at `.cache/discover_api_all.pkl` so you can run the parse and scrape scripts immediately without a Ticketmaster API key.

- **`scrape_event.py`** — Scrape ticket inventory for a single Ticketmaster event URL. Saves result to `.cache/<slug>.pkl`.
- **`batch_scrape_events_from_discover.py`** — Load a discovery pickle, select N future events (first or random), and
  scrape full ticket inventory for each using a browser. Saves results to `.cache/events_batch_<timestamp>.pkl`.
- **`parse_discover_pickle.py`** — Parse and display a discovery pickle as a DataFrame.
- **`parse_event_pickle.py`** — Parse and display a scraped event pickle as a ticket inventory DataFrame.
- **`monitor_scrape_log.py`** — Live terminal dashboard that tails `logs/pool_scrape.log` and shows progress,
  rates, and ETA. Refreshes every 2 seconds (`--interval` to change).

## Requires database

These scripts read from or write to the PostgreSQL database via the Flask server.

- **`scrape_discover_api.py`** — Fetch events from the Ticketmaster Discovery API and upsert them into the database.
  Also saves a pickle cache to `.cache/discover_api_<label>.pkl`. Supports filtering by postal code, radius, end date,
  and event count. Requires `TICKETMASTER_API_KEY`. Pass `--no-db` to skip the database upsert and produce a pickle only.
- **`pool_scrape_events_from_discover.py`** — Concurrent ticket scraper using `ScrapingPool`. By default reads
  `scrape_tickets=True` events from the DB API; pass `--pickle` to load URLs from a discover pickle instead. Results
  are always POSTed back to the Flask API. Use `--slots` to control concurrency.

# Flask App

## Running the Server

```bash
flask --app server run
```

For development with auto-reload:
```bash
flask --app server run --debug
```

## Environment Variables

Add to your `.env`:
```bash
DATABASE_URL=postgresql://localhost/speclistings
SECRET_KEY=your-secret-key
FLASK_API_URL=http://127.0.0.1:5000   # URL scrapers POST results to (default: http://127.0.0.1:5000)
```

## Database Setup (PostgreSQL)

Create the database:
```bash
createdb speclistings
```

Initialize migrations (first time only):
```bash
flask --app server db init
flask --app server db migrate -m "initial"
flask --app server db upgrade
```

Apply migrations after model changes:
```bash
flask --app server db migrate -m "describe your change"
flask --app server db upgrade
```

Downgrade if needed:
```bash
flask --app server db downgrade
```