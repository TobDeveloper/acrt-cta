from __future__ import annotations

import json
import logging

import numpy as np
import pandas as pd

from ..config import Settings
from .engine import InputLoader
from .grouping import Grouper
from .montecarlo import MonteCarlo, StationaryBootstrap
from .steps import StrategyBuilder

log = logging.getLogger("acrt")


def to_json(o):
    if isinstance(o, dict):
        return {str(k): to_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [to_json(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return float(o) if np.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def md_table(df: pd.DataFrame, **kw) -> str:
    try:
        return df.to_markdown(index=False, floatfmt=".3f", **kw)
    except ImportError:
        return df.to_string(index=False)


class BacktestRunner:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or Settings()
        self.cfg = self.s.cfg
        self.out = self.s.backtest_dir

    def inputs(self):
        inp = InputLoader(self.s).load()
        for n in inp.notes:
            log.info(n)
        return inp

    def backtest(self, steps: list[int]) -> dict:
        b = StrategyBuilder(self.inputs(), self.cfg)
        self.out.mkdir(parents=True, exist_ok=True)
        returns, summary = {}, {}
        for s in steps:
            for res in b.run_step(s):
                log.info("%s done", res.name)
                d = self.out / res.name.split(" ")[0]
                d.mkdir(exist_ok=True)
                res.holdings.to_csv(d / "holdings.csv")
                if res.per_instrument is not None:
                    res.per_instrument.to_csv(d / "per_instrument.csv")
                else:
                    returns[res.name] = res.returns
                    res.metrics["sharpe_bootstrap"] = {"full": StationaryBootstrap().sharpe_interval(res.returns)}
                for k, v in res.extra.items():
                    if isinstance(v, (pd.Series, pd.DataFrame)):
                        v.to_csv(d / f"{k}.csv")
                summary[res.name] = to_json(res.metrics)
                (d / "metrics.json").write_text(json.dumps(summary[res.name], indent=2, default=str))
        if returns:
            pd.DataFrame(returns).to_csv(self.out / "portfolio_returns.csv")
        self.grouping_report(b)
        (self.out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
        (self.out / "summary.md").write_text(self.markdown(summary))
        log.info("Results: %s", self.out / "summary.md")
        return summary

    def grouping_report(self, b: StrategyBuilder) -> None:
        g = b.groups
        latest = g.iloc[-1] if isinstance(g, pd.DataFrame) else g
        if latest is None:
            return
        cg = Grouper.coingecko(b.inp.price.columns, b.inp.classes, b.inp.categories, b.inp.group_mapping or {})
        pd.DataFrame({"asset_class": b.inp.classes, "group_now": latest, "coingecko_group": cg}) \
            .sort_values(["asset_class", "group_now"]).to_csv(self.out / "groups_latest.csv")
        if isinstance(g, pd.DataFrame):
            Grouper.compare(latest, cg).to_csv(self.out / "groups_residual_vs_coingecko.csv")

    def markdown(self, summary: dict) -> str:
        s = self.s.section("strategy")
        unseen = s.get(f"oos_start_{s.get('dataset', 'perps')}", s.get("oos_start"))
        lines = ["# Backtest summary", "",
                 f"Capital {s.get('capital')} USD fixed, risk target {s.get('risk_target')}, execution lag "
                 f"{s.get('execution_lag_days')} day(s), out-of-sample from {unseen}.", "",
                 "Steps 1-3 trade each instrument alone (medians across instruments). Steps 4-8 are portfolios.", ""]
        rows, capm_rows = [], []
        for name, m in summary.items():
            if "full" not in m:
                rows.append({"step": name, "period": "median per instrument", "sharpe": m.get("median_sharpe"),
                             "ann_vol": m.get("median_ann_vol"), "vol/target": m.get("median_vol_vs_target"),
                             "max_dd": m.get("median_max_drawdown"), "skew": m.get("median_skew"),
                             "days": m.get("instruments")})
                continue
            for part in ("full", "in_sample", "out_of_sample"):
                x = m.get(part) or {}
                rows.append({"step": name, "period": part, "start": x.get("start"), "days": x.get("days"),
                             "sharpe": x.get("sharpe"), "sharpe_se": x.get("sharpe_se"), "ann_return": x.get("ann_return"),
                             "ann_vol": x.get("ann_vol"), "vol/target": x.get("vol_vs_target"),
                             "max_dd": x.get("max_drawdown"), "skew": x.get("skew"),
                             "avg_lev": x.get("avg_gross_leverage"), "turnover": x.get("turnover")})
            extra = {k: m.get(k) for k in ("cost_drag_ann", "funding_drag_ann", "capacity_cost_drag",
                                           "capm_vs_benchmark", "sharpe_bootstrap")}
            rows.append({"step": name, "period": "notes", "start": json.dumps(extra, default=str)[:300]})
            capm_rows += [{"step": name, "benchmark": bn, "period": part, **{k: c.get(k) for k in
                           ("alpha_ann", "alpha_t", "beta", "beta_t", "r2")}}
                          for bn, parts in (m.get("capm") or {}).items() for part, c in parts.items() if c]
        lines.append(md_table(pd.DataFrame(rows)))
        if capm_rows:
            lines += ["", "## CAPM: alpha vs luck, and hidden market exposure", "",
                      "alpha_t above ~2 (in absolute value): alpha unlikely to be luck. beta: exposure to the benchmark.", "",
                      md_table(pd.DataFrame(capm_rows))]
        lines += ["", "Sharpe standard error = sqrt((1 + SR^2/2) / years). With ~3 years of perp history it is about +/-0.6:",
                  "differences between steps smaller than that are noise.", ""]
        return "\n".join(lines)

    def monte_carlo(self) -> dict:
        df, chosen = MonteCarlo(self.inputs(), self.cfg).run()
        self.out.mkdir(parents=True, exist_ok=True)
        df.to_csv(self.out / "monte_carlo_samples.csv", index=False)
        (self.out / "monte_carlo_choice.json").write_text(json.dumps(to_json(chosen), indent=2))
        log.info("Monte Carlo choice: %s", json.dumps(to_json(chosen), indent=1)[:2000])
        return chosen
