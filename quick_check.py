"""Rebuilds the final trend strategy from the data files and prints its results. Run from the acrt-cta folder: python quick_check.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

if not (ROOT / "data" / "panel_traded" / "price_series.csv").exists():
    raise SystemExit("The data is missing. Unzip acrt-cta-data.zip into this folder, so that data/panel_traded exists.")

from improve_trend import validator

from acrt.strategy.advanced import Score, TrendParams

EXPECTED = {("Final (basket + 10% limit)", "2020-2023"): 1.13, ("Final (basket + 10% limit)", "2024 on"): -0.16,
            ("Strategy 9", "2020-2023"): 0.56, ("Strategy 9", "2024 on"): -0.57}

v = validator("traded")
print(f"{'version':<28}{'period':<12}{'Sharpe':>8}{'expected':>10}{'return/yr':>11}{'volatility':>12}{'worst drawdown':>16}")
good = True
for name, params in (("Strategy 9", TrendParams()), ("Final (basket + 10% limit)", v.final)):
    periods = v.periods(v.returns(params))
    for period, key in (("2020-2023", "design"), ("2024 on", "check")):
        s, want = Score.of(periods[key]), EXPECTED[name, period]
        good &= abs(s["sharpe"] - want) < 0.006
        print(f"{name:<28}{period:<12}{s['sharpe']:>8.2f}{want:>10.2f}{s['return']:>11.1%}{s['vol']:>12.1%}{s['max_dd']:>16.1%}")
print("\nReplicated: every Sharpe matches the README." if good else "\nDoes NOT match the README. Check that the data and the code are from the same version.")
