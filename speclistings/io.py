import pickle
import sys
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def load_pickle(path: Path) -> dict:
    """Load and return a pickle file."""
    with open(path, "rb") as fh:
        return pickle.load(fh)


def load_newest_pkl(glob: str = "*.pkl") -> Path:
    """Return the most recently modified .pkl file matching glob in CACHE_DIR."""
    pkls = sorted(CACHE_DIR.glob(glob), key=lambda p: p.stat().st_mtime, reverse=True)
    if not pkls:
        sys.exit(f"No files matching '{glob}' found in {CACHE_DIR}")
    print(f"Loading: {pkls[0]}\n")
    return pkls[0]


def slugify(url: str) -> str:
    """Turn a URL path into a safe filename stem, stripping the domain."""
    path = url.split("//", 1)[-1]   # strip protocol
    path = path.split("/", 1)[-1]   # strip domain (e.g. www.ticketmaster.com)
    return path.replace("/", "_").replace("?", "_")[:120]
