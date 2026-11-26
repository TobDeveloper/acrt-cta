import argparse

import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Download perp funding history (incremental) into data/raw/funding/.")
    p.add_argument("--only", nargs="*", help="instrument names (default: all included)")
    a = p.parse_args()
    pipe = DataPipeline()
    pipe.setup_logging("03_funding")
    pipe.pull_funding(only=a.only)
