import argparse

import _bootstrap
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Download Carver's back-adjusted futures (pysystemtrade) and build data/panel_futures/.")
    p.add_argument("--force", action="store_true", help="re-download even if pulled in the last 20 hours")
    a = p.parse_args()
    pipe = DataPipeline()
    pipe.setup_logging("pull_futures")
    pipe.build_futures(force=a.force)
