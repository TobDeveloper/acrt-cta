import argparse

import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Download daily history from every mapped source into data/raw/<source>/.")
    p.add_argument("--force", action="store_true", help="re-download even if pulled in the last 20 hours")
    p.add_argument("--only", nargs="*", help="instrument names to pull (default: all included)")
    a = p.parse_args()
    pipe = DataPipeline()
    pipe.setup_logging("02_prices")
    pipe.pull_prices(force=a.force, only=a.only)
