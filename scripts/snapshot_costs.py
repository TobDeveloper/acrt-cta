import argparse
import time

import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Record contract specs, fee rates and an order-book snapshot.")
    p.add_argument("--loop", action="store_true", help="keep sampling until Ctrl+C")
    p.add_argument("--every", type=float, default=60, help="minutes between snapshots in --loop mode")
    a = p.parse_args()
    pipe = DataPipeline()
    pipe.setup_logging("05_costs")
    n = 0
    while True:
        pipe.snapshot_costs(spreads_only=(n % 24 != 0))
        n += 1
        if not a.loop:
            break
        time.sleep(a.every * 60)
