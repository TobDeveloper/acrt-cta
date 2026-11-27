import argparse
import json

import _bootstrap
from acrt.config import Settings
from acrt.pipeline import DataPipeline
from acrt.strategy.engine import InputLoader
from acrt.strategy.pbo import CSCV, VariantGrid
from acrt.strategy.steps import StrategyBuilder

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Probability of backtest overfitting (CSCV) over Strategy 9 variants.")
    p.add_argument("--blocks", type=int, default=16)
    a = p.parse_args()
    DataPipeline().setup_logging("pbo")
    s = Settings()
    R = VariantGrid(StrategyBuilder(InputLoader(s).load(), s.cfg)).returns()
    s.backtest_dir.mkdir(parents=True, exist_ok=True)
    R.to_csv(s.backtest_dir / "pbo_variant_returns.csv")
    res = CSCV(a.blocks).run(R)
    (s.backtest_dir / "pbo.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))
