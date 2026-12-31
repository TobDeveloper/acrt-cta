"""Funding rule and the book's Strategies 12, 13, 14, 17 and 18, each added to our final trend strategy.
Changes nothing in the strategy; the folder can be deleted. Nothing here is mixed with the carry strategy.

Usage: python experiments/funding_and_book_rules/run.py traded grid futures report"""
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "src"), str(ROOT / "scripts")]

import matplotlib

matplotlib.use("Agg")
import numpy as np
import pandas as pd
from improve_trend import validator
from models import BookParams, BookTrend

from acrt.strategy.advanced import Score
from acrt.strategy.validation import TrendValidator

THIRDS = {"coin_weight": 2 / 3, "normalised": 1 / 3}
VERSIONS = {
    "final (control)": {},
    "Strategy 12: adjust strong trends": {"adjusted": True},
    "Strategy 13: calm or wild market": {"calm": True},
    "Strategy 14: price only, no carry in any signal": {"carry_in": "without"},
    "carry in every signal": {"carry_in": "with"},
    "Strategy 17: normalised trend, no carry": {"normalised": 0.5, "carry_in": "without"},
    "Strategy 17: normalised trend, with carry": {"normalised": 0.5, "carry_in": "with"},
    "Strategy 17: both kinds of own trend": {"normalised": 0.25},
    "Strategy 18: own, normalised and basket, a third each": THIRDS,
    "funding cut": {"funding_cut": 30.0},
    "Strategy 13 + funding cut": {"calm": True, "funding_cut": 30.0},
    "Strategies 13, 17, 18 + funding cut": {"calm": True, "funding_cut": 30.0, **THIRDS},
}


class Study:
    def __init__(self, dataset: str):
        self.v = validator(dataset)
        if dataset == "traded":    # the version this study was made on: Bitcoin hedge and coin clusters
            self.v.cfg["strategy"]["grouping"]["method"] = "residual"
        self.model = BookTrend(self.v.inp, self.v.cfg)
        self.base = BookParams(**asdict(self.v.final) | {"coin_weight": 0.5, "btc_hedge": 1.0 if dataset == "traded" else 0.0})

    def returns(self, **switches) -> pd.Series:
        return self.model.run(replace(self.base, **switches)).returns.loc[self.v.start:]

    def table(self, runs: dict[str, pd.Series]) -> pd.DataFrame:
        rows = {}
        for name, r in runs.items():
            p = {k: Score.of(x) for k, x in self.v.periods(r).items()}
            rows[name] = {f"{k} {period}": p[period][k] for k in ("sharpe", "return", "vol", "max_dd") for period in ("design", "check")} | {
                "sharpe all": p["all"]["sharpe"], "avg_dd all": p["all"]["avg_dd"], "max_dd all": p["all"]["max_dd"]}
        return pd.DataFrame(rows).T.rename_axis("version")

    def luck(self, runs: dict[str, pd.Series], samples: int = 2000, block: int = 30) -> pd.DataFrame:
        control, rows = next(iter(runs.values())), {}
        sharpe = lambda x: x.mean(0) / x.std(0) * np.sqrt(365)
        for name, r in list(runs.items())[1:]:
            both = self.v.periods(pd.concat([control, r], axis=1).dropna())
            for period in ("design", "check", "all"):
                x, rng = both[period].to_numpy(), np.random.default_rng(7)
                gains = [np.diff(sharpe(x[TrendValidator._blocks(len(x), block, rng)]))[0] for _ in range(samples)]
                rows.setdefault(name, {}).update({f"gain {period}": np.diff(sharpe(x))[0], f"better {period}": np.mean(np.array(gains) > 0)})
        return pd.DataFrame(rows).T.rename_axis("version")


def traded() -> None:
    s = Study("traded")
    runs = {k: s.returns(**x) for k, x in VERSIONS.items()}
    pd.DataFrame(runs).to_csv(HERE / "traded_returns.csv")
    s.table(runs).to_csv(HERE / "traded.csv")
    s.luck(runs).to_csv(HERE / "traded_luck.csv")
    cut = {f"strength {k}": {"funding_cut": float(k)} for k in (10, 15, 30, 45, 60)} | {f"funding averaged over {d} days": {"funding_cut": 30.0, "funding_span": d} for d in (5, 60)}
    s.table({k: s.returns(**x) for k, x in cut.items()}).to_csv(HERE / "traded_cut.csv")
    parts, side = {}, {}
    for name in ("final (control)", "funding cut"):
        res = s.model.run(replace(s.base, **VERSIONS[name]))
        p = res.extra["parts"].loc[s.v.start:] * 100
        parts[name] = p.groupby(p.index.year).sum()
        plain = s.model.run(replace(s.base, btc_hedge=0.0, **VERSIONS[name]))
        total = (plain.pnl["price"] + plain.pnl["funding"] + plain.pnl["cost"]).loc[s.v.start:] / s.model.capital * 100
        held = plain.holdings.shift(1).loc[s.v.start:]
        side[name] = pd.DataFrame({k: total.where(m).sum(axis=1) for k, m in (("long", held > 0), ("short", held < 0))}).groupby(lambda d: d.year).sum()
    pd.concat(parts, axis=1).to_csv(HERE / "traded_years.csv")
    pd.concat(side, axis=1).to_csv(HERE / "traded_sides.csv")
    predict(s).to_csv(HERE / "traded_predict.csv")


def predict(s: Study) -> pd.DataFrame:
    """Does the trend forecast work worse on days when it has to pay a lot of funding? Measured on the next traded day, before costs."""
    m = s.model
    f = m.final_forecast(s.base)
    paid = np.sign(f) * m.funding_rate(20)
    unit = (np.sign(f) * (s.v.inp.ret + s.v.inp.funding.fillna(0.0)).shift(-2) / (m.sigma / np.sqrt(365))).clip(-6, 6)
    ok = m.base_active & f.notna() & paid.notna() & unit.notna()
    ok.loc[ok.index < s.v.start] = False
    x = pd.DataFrame({"paid": paid.where(ok).stack(), "unit": unit.where(ok).stack()}).dropna()
    x["group"] = pd.cut(x["paid"], [-np.inf, 0, 0.1, 0.3, np.inf], labels=["receives funding", "pays 0 to 0.1", "pays 0.1 to 0.3", "pays more than 0.3"])
    x["period"] = np.where(x.index.get_level_values(0) < s.v.split, "2020-23", "2024 on")
    g = x.groupby(["group", "period"], observed=True)["unit"]
    out = pd.DataFrame({"Sharpe of the price move": g.mean() * np.sqrt(365), "market-days": g.size()})
    return out


def grid() -> None:
    s = Study("traded")
    blends = {"final": {}, "normalised": {"normalised": 0.5}, "both": {"normalised": 0.25}, "thirds": THIRDS}
    out = {}
    for calm in (False, True):
        for name, blend in blends.items():
            for adjusted in (False, True):
                for cut in (0.0, 15.0, 30.0, 60.0):
                    out[f"{name}, calm {calm}, adjusted {adjusted}, cut {cut:.0f}"] = s.returns(calm=calm, adjusted=adjusted, funding_cut=cut, **blend)
    table = pd.DataFrame(out).fillna(0.0)
    (HERE / "grid.json").write_text(json.dumps({"pbo": s.v.overfitting(table), "curse": s.v.chosen_by_design(table)}, indent=2, default=float))


def futures() -> None:
    s = Study("futures")
    names = ["final (control)", "Strategy 12: adjust strong trends", "Strategy 13: calm or wild market", "Strategy 17: both kinds of own trend",
             "Strategy 18: own, normalised and basket, a third each"]
    runs = {k: s.returns(**VERSIONS[k]) for k in names}
    runs["Strategies 13, 17, 18"] = s.returns(calm=True, **THIRDS)
    s.table(runs).to_csv(HERE / "futures.csv")
    s.luck(runs).to_csv(HERE / "futures_luck.csv")


if __name__ == "__main__":
    for part in sys.argv[1:] or ["traded", "grid", "futures", "report"]:
        if part == "report":
            from report import write
            print(write(HERE))
        else:
            {"traded": traded, "grid": grid, "futures": futures}[part]()
            print("done", part, flush=True)
