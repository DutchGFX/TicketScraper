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