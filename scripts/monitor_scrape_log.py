#!/usr/bin/env python3
"""
Live scrape progress monitor — parses the most recent pool_scrape log and refreshes every few seconds.

Automatically picks the most recently modified log between pool_scrape.log and pool_scrape_v2.log.

Usage
-----
python scripts/monitor_scrape_log.py
python scripts/monitor_scrape_log.py --interval 10
"""

import argparse
import os
import re
import time
from datetime import datetime
from pathlib import Path

_LOGS_DIR = Path(__file__).parent.parent / "logs"
_CANDIDATE_LOGS = [_LOGS_DIR / "pool_scrape.log", _LOGS_DIR / "pool_scrape_v2.log"]

TS_RE        = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
RE_TOTAL     = re.compile(r"Scraping (\d+) event\(s\)")
RE_OK        = re.compile(r"DB updated: ok, (\d+) seat groups")


def latest_log() -> Path | None:
    """Return whichever candidate log file was modified most recently, or None if none exist."""
    existing = [p for p in _CANDIDATE_LOGS if p.exists()]
    return max(existing, key=lambda p: p.stat().st_mtime) if existing else None


def parse_log(path: Path) -> dict:
    """Read the scrape log and return a stats dict.

    Extracts total event count, per-status completion counts, seat group totals,
    and wall-clock start/end times from log lines. Computes elapsed time, rate
    (events/min), and ETA (seconds) from those timestamps.
    """
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()

    total = ok = no_inventory = gave_up = total_seats = 0
    start_time = last_time = None

    for line in lines:
        if m := TS_RE.match(line):
            t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            if start_time is None:
                start_time = t
            last_time = t

        if m := RE_TOTAL.search(line):
            total = int(m.group(1))
        elif m := RE_OK.search(line):
            ok += 1
            total_seats += int(m.group(1))
        elif "DB updated: no_quickpicks" in line:
            no_inventory += 1
        elif "DB updated: blocked" in line:
            gave_up += 1

    done = ok + no_inventory + gave_up
    elapsed = (last_time - start_time).total_seconds() if (start_time and last_time) else 0
    rate = (done / elapsed * 60) if elapsed >= 10 else 0
    eta_s = (max(total - done, 0) / rate * 60) if rate > 0 else None

    return dict(total=total, done=done, ok=ok, no_inventory=no_inventory, gave_up=gave_up,
                total_seats=total_seats, elapsed_s=elapsed, rate=rate, eta_s=eta_s,
                start_time=start_time, last_time=last_time)


def fmt_dur(seconds: float) -> str:
    """Format a duration in seconds as a human-readable string (e.g. '1h 4m 3s')."""
    h, rem = divmod(int(seconds), 3600)
    mins, s = divmod(rem, 60)
    if h:
        return f"{h}h {mins}m {s}s"
    return f"{mins}m {s}s" if mins else f"{s}s"


def pct_str(n: int, total: int) -> str:
    """Return '(N%)' if total > 0, else empty string."""
    return f"({n / total * 100:.0f}%)" if total else ""


def render(s: dict, log_path: Path) -> None:
    """Clear the terminal and print the current scrape dashboard."""
    os.system("cls" if os.name == "nt" else "clear")

    pct = s["done"] / s["total"] * 100 if s["total"] else 0
    bar = "█" * int(0.4 * pct) + "░" * (40 - int(0.4 * pct))

    started = s["start_time"].strftime("%H:%M:%S") if s["start_time"] else "—"
    last    = s["last_time"].strftime("%H:%M:%S")  if s["last_time"]  else "—"

    print(f"\n  Scrape Monitor [{log_path.name}]          {datetime.now().strftime('%H:%M:%S')}")
    print( "  ─────────────────────────────────────────────────")
    print(f"  [{bar}] {pct:.1f}%")
    print(f"  {s['done']:,} / {s['total']:,} events   ({s['total'] - s['done']:,} remaining)")
    print()
    print(f"  {'✓ ok':<18} {s['ok']:>5,}   {pct_str(s['ok'], s['done'])}")
    print(f"  {'✗ no inventory':<18} {s['no_inventory']:>5,}   {pct_str(s['no_inventory'], s['done'])}")
    print(f"  {'✗ blocked/gave up':<18} {s['gave_up']:>5,}   {pct_str(s['gave_up'], s['done'])}")
    print(f"  {'seat groups (ok)':<18} {s['total_seats']:>5,}")
    print()
    print(f"  Started    {started}    Last update  {last}")
    print(f"  Elapsed    {fmt_dur(s['elapsed_s']):<12}  Rate  {s['rate']:.1f} events/min" if s["rate"] else
          f"  Elapsed    {fmt_dur(s['elapsed_s']):<12}  Rate  —")
    print(f"  ETA        {fmt_dur(s['eta_s'])}" if s["eta_s"] else "  ETA        —")
    print()


def main() -> None:
    """Parse args, then poll the latest log file and re-render the dashboard on each interval."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--interval", "-i", type=float, default=2.0, help="Refresh interval in seconds (default: 2)")
    args = parser.parse_args()

    try:
        while True:
            if (log := latest_log()) is None:
                print("\rNo log file found — is the scraper running?", end="", flush=True)
            else:
                render(parse_log(log), log)
                print(f"  Watching {log.name} — refreshing every {args.interval:.0f}s  (Ctrl+C to exit)")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
