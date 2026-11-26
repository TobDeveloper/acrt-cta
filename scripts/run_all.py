import argparse

import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="discover -> prices -> (funding) -> build -> costs")
    p.add_argument("--skip-discover", action="store_true", help="keep today's universe.csv as is")
    p.add_argument("--with-funding", action="store_true", help="also pull funding history (slow the first time)")
    p.add_argument("--force", action="store_true", help="re-download prices even if pulled recently")
    a = p.parse_args()
    pipe = DataPipeline()
    pipe.setup_logging("run_all")
    if not a.skip_discover:
        pipe.discover()
    pipe.pull_prices(force=a.force)
    if a.with_funding:
        pipe.pull_funding()
    pipe.build()
    pipe.snapshot_costs()
    pipe.build_costs()
