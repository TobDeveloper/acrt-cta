import argparse

import _bootstrap  # noqa: F401
from acrt.pipeline import DataPipeline
from acrt.strategy.run import BacktestRunner

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Run the strategy build steps and write data/backtest/summary.md.")
    p.add_argument("--steps", nargs="*", type=int, default=[8], help="build steps 1-8 (default: 8 = Strategy 9)")
    a = p.parse_args()
    DataPipeline().setup_logging("07_backtest")
    BacktestRunner().backtest(a.steps)
