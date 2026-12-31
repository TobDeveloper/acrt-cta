from __future__ import annotations

import dataclasses
import logging
import math

import numpy as np
import pandas as pd

from .core import DAYS, RULES, Diversification, Forecaster
from .engine import Inputs
from .steps import StrategyBuilder

log = logging.getLogger(__name__)


class StationaryBootstrap:
    def __init__(self, mean_block: float = 20, seed: int = 7):
        self.mean_block = float(mean_block)
        self.rng = np.random.default_rng(seed)

    def indices(self, n: int) -> np.ndarray:
        jump = self.rng.random(n) < 1.0 / self.mean_block
        starts = self.rng.integers(n, size=n)
        idx = np.empty(n, dtype=int)
        idx[0] = starts[0]
        for t in range(1, n):
            idx[t] = starts[t] if jump[t] else (idx[t - 1] + 1) % n
        return idx

    @staticmethod
    def resample(inp: Inputs, idx: np.ndarray) -> Inputs:
        P = inp.price
        r = ((P - P.shift(1)) / inp.npx.shift(1)).to_numpy()[idx]
        have = P.notna().to_numpy()[idx]
        logp = np.cumsum(np.nan_to_num(np.log1p(np.clip(r, -0.99, None))), axis=0)

        def frame(a: np.ndarray) -> pd.DataFrame:
            return pd.DataFrame(a, index=P.index, columns=P.columns)

        price = frame(np.where(have, 100 * np.exp(logp), np.nan))
        funding = frame(inp.funding.to_numpy()[idx])
        adv = None if inp.adv30 is None else frame(inp.adv30.reindex_like(P).to_numpy()[idx])
        return dataclasses.replace(inp, price=price, funding=funding, ret=price / price.shift(1) - 1 - funding.fillna(0.0),
                                   eligible=frame(inp.eligible.to_numpy()[idx]), adv30=adv, notes=[], notional=None)

    def sharpe_interval(self, r: pd.Series, n: int = 2000) -> dict:
        x = r.dropna().to_numpy()
        if len(x) < 60:
            return {}
        srs = np.array([s.mean() / s.std() * math.sqrt(DAYS) if s.std() > 0 else np.nan
                        for s in (x[self.indices(len(x))] for _ in range(n))])
        p = np.nanpercentile(srs, [5, 50, 95])
        return {"sharpe_p05": p[0], "sharpe_p50": p[1], "sharpe_p95": p[2], "prob_sharpe_gt_0": float(np.nanmean(srs > 0))}


class MonteCarlo:
    def __init__(self, inp: Inputs, cfg: dict):
        s = cfg.get("strategy", {})
        mc = s.get("monte_carlo", {})
        self.cfg = cfg
        self.samples = int(mc.get("samples", 50))
        self.grid = sorted({0.0, *map(float, mc.get("buffer_grid", [0.0, 0.1, 0.2]))})
        self.boot = StationaryBootstrap(float(mc.get("mean_block_days", 20)), int(mc.get("seed", 7)))
        self.inp = self.in_sample(inp, s.get(f"oos_start_{s.get('dataset', 'perps')}", s.get("oos_start")))

    @staticmethod
    def in_sample(inp: Inputs, oos_start) -> Inputs:
        if not oos_start:
            return inp
        t = pd.Timestamp(oos_start, tz="UTC")

        def cut(x):
            return None if x is None else x[x.index < t]

        return dataclasses.replace(inp, price=cut(inp.price), funding=cut(inp.funding), ret=cut(inp.ret),
                                   eligible=cut(inp.eligible), adv30=cut(inp.adv30), notional=cut(inp.notional))

    def calibrate(self, inp: Inputs) -> dict:
        b = StrategyBuilder(inp, self.cfg)
        out = {}
        for n in RULES:
            med = Forecaster.cross_mean(b.raw(n))
            out[f"scalar_{n}"] = 10 / med.mean() if med.notna().any() else np.nan
        stacked = np.stack([b.forecast(n).to_numpy().ravel() for n in RULES], axis=1)
        stacked = stacked[~np.isnan(stacked).any(axis=1)]
        if len(stacked) > 100:
            out["fdm_all_6"] = Diversification.multiplier(np.corrcoef(stacked.T), np.full(len(RULES), 1 / len(RULES)), b.fdm_cap)
        t, _, _ = b.strategy9_targets()
        live = t.weights.sum(axis=1) > 0
        out["idm_median"] = float(t.idm[live].median()) if live.any() else np.nan
        years = max(live.sum() / DAYS, 1e-9)
        ref = None
        for F in self.grid:
            comp = b.ledger.pnl(b.hold(t.target, t.base, buffer=True, F=F))
            tot = (comp["price"] + comp["funding"] + comp["cost"]).sum(axis=1) / b.capital
            out[f"cost_{F}"] = float(-comp["cost"].sum().sum() / b.capital / years)
            ref = tot if ref is None else ref
            out[f"te_{F}"] = float((tot - ref)[live].std() * math.sqrt(DAYS))
        return out

    def run(self) -> tuple[pd.DataFrame, dict]:
        rows = []
        for i in range(self.samples):
            idx = self.boot.indices(len(self.inp.price))
            rows.append(self.calibrate(self.boot.resample(self.inp, idx)))
            log.info("bootstrap sample %d/%d done", i + 1, self.samples)
        df = pd.DataFrame(rows)
        return df, self.choose(df)

    def choose(self, df: pd.DataFrame) -> dict:
        q = df.quantile([0.05, 0.5, 0.95])
        out = {"scalars": {n: q[f"scalar_{n}"].to_dict() for n in RULES if f"scalar_{n}" in q},
               "fdm_all_6": q["fdm_all_6"].to_dict() if "fdm_all_6" in q else None,
               "idm_median": q["idm_median"].to_dict() if "idm_median" in q else None}
        cost = np.array([df[f"cost_{F}"].median() for F in self.grid])
        te = np.array([df[f"te_{F}"].median() for F in self.grid])
        saving = cost[0] - cost
        pick = next((F for F, s in zip(self.grid, saving) if s >= 0.8 * saving.max()), self.grid[-1])
        out["buffer"] = {"grid": self.grid, "median_cost_ann": cost.tolist(), "median_tracking_error_ann": te.tolist(),
                         "chosen": pick, "rule": "smallest buffer capturing 80% of the achievable cost saving"}
        return out
