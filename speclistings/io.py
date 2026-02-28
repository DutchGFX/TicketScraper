import pickle
import sys
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


def load_pickle(path: Path) -> dict:
    """Load and return a pickle file."""
    with open(path, "rb") as fh:
        return pickle.load(fh)


def pick_newest_pkl() -> Path:
    """Return the most recently modified .pkl file in CACHE_DIR."""
    pkls = sorted(CACHE_DIR.glob("*.pkl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not pkls:
        sys.exit(f"No .pkl files found in {CACHE_DIR}")
    print(f"Loading: {pkls[0]}\n")
    return pkls[0]


def slugify(url: str) -> str:
    """Turn a URL into a safe filename stem."""
    return url.split("//", 1)[-1].replace("/", "_").replace("?", "_")[:120]
