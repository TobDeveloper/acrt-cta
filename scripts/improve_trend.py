import argparse
import copy

import _bootstrap
from acrt.config import Settings
from acrt.report.trend_report import TrendReport, final_params
from acrt.strategy.engine import InputLoader
from acrt.strategy.validation import TrendValidator


def validator(dataset: str) -> TrendValidator:
    settings = Settings()
    settings.cfg = copy.deepcopy(settings.cfg)
    plan = settings.cfg["trend_upgrade"] | settings.cfg["trend_upgrade"][dataset]
    settings.cfg["strategy"].update(plan["strategy"])
    settings.cfg["strategy"]["grouping"]["method"] = plan["grouping"]
    return TrendValidator(InputLoader(settings).load(), settings.cfg, plan, final_params(plan))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Test the taper, the asset-class basket, the risk limit and the Bitcoin hedge against Strategy 9.")
    p.add_argument("--part", nargs="*", default=["traded", "futures", "report"], choices=["traded", "futures", "report"])
    a = p.parse_args()
    s = Settings()
    report = TrendReport(s.root, s.backtest_dir)
    for dataset in ("traded", "futures"):
        if dataset in a.part:
            report.compute(dataset, validator(dataset), full=dataset == "traded")
    if "report" in a.part:
        print(report.write(s.cfg["trend_upgrade"]["taper_peak"]))
