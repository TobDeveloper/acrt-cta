from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .core import (BOOK_SCALAR, BOOK_TURNOVER, DAYS, RULES, Diversification, Execution, Forecaster, Volatility,
                   Weighting)
from .engine import Inputs, Ledger, Performance
from .grouping import Grouper


@dataclass
class Result:
    name: str
    holdings: pd.DataFrame
    pnl: pd.DataFrame
    returns: pd.Series
    metrics: dict
    per_instrument: pd.DataFrame | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class Targets:
    target: pd.DataFrame
    base: pd.DataFrame
    weights: pd.DataFrame
    idm: pd.Series


class StrategyBuilder:
    def __init__(self, inp: Inputs, cfg: dict):
        s = cfg.get("strategy", {})
        self.inp, self.cfg = inp, s
        self.capital = float(s.get("capital", 100_000))
        self.tau = float(s.get("risk_target", 0.25))
        self.lag = int(s.get("execution_lag_days", 1))
        self.buffer_f = float(s.get("buffer_fraction", 0.10))
        self.cap = float(s.get("forecast_cap", 20))
        self.fdm_cap = float(s.get("fdm_cap", 2.0))
        self.idm_cap = float(s.get("idm_cap", s.get("div_multiplier_cap", 2.5)))
        self.min_notional = float(s.get("min_order_notional_usd", 10))
        self.oos_start = s.get(f"oos_start_{s.get('dataset', 'perps')}", s.get("oos_start"))
        self.allowed_rules = None
        self.min_pooled = int(s.get("min_pooled_obs", 5000))
        self.recalc = s.get("recalc_freq", "MS")
        self.ledger = Ledger(inp)
        self.sigma = Volatility.blended(inp.ret)
        self.sigma_size = self.sigma.shift(1)
        drag = inp.funding.fillna(0.0).rolling(365, min_periods=30).mean().shift(1).abs() * DAYS
        self.funding_sr = (drag / self.sigma_size).fillna(0.0)
        self.cost_sr = self.ledger.costs.unit_cost(inp.price) / self.sigma_size
        self.base_active = inp.eligible & inp.price.notna() & (self.sigma_size > 0)
        self.groups = Grouper(s).build(inp)
        self._cache: dict = {}

    def _memo(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def unit_position(self, w=None, idm=None) -> pd.DataFrame:
        pos = (self.capital * self.tau) / (self.inp.npx * self.sigma_size)
        if w is not None:
            pos = pos * w
        if idm is not None:
            pos = pos.mul(idm, axis=0)
        return pos

    def tradeable(self, base_pos: pd.DataFrame) -> pd.DataFrame:
        return (base_pos.abs() * self.inp.npx) >= 20 * self.min_notional

    def raw(self, n: int) -> pd.DataFrame:
        return self._memo(("raw", n), lambda: Forecaster.ewmac_raw(self.inp.price, n, 4 * n, self.sigma, self.inp.notional))

    def scalar(self, n: int) -> pd.Series:
        return self._memo(("scalar", n), lambda: Forecaster.pooled_scalar(self.raw(n), BOOK_SCALAR[n], self.min_pooled))

    def forecast(self, n: int) -> pd.DataFrame:
        return self._memo(("fc", n), lambda: Forecaster.scale(self.raw(n), self.scalar(n), self.cap))

    def turnover(self, n: int) -> pd.Series:
        return self._memo(("turn", n), lambda: Forecaster.pooled_turnover(
            self.forecast(n), BOOK_TURNOVER[n] * DAYS / 256, self.min_pooled))

    def rule_ok(self, n: int, budget: float = 0.15) -> pd.DataFrame:
        annual = self.cost_sr.mul(self.turnover(n), axis=0) + self.funding_sr
        ok = (annual < budget) & self.forecast(n).notna()
        return ok if self.allowed_rules is None or n in self.allowed_rules else ok & False

    def idm(self, forecast: pd.DataFrame, weights: pd.DataFrame) -> pd.Series:
        pos_frac = (forecast / 10 * self.tau / self.sigma).shift(1)
        sub = (pos_frac * self.inp.ret).where(self.base_active.shift(1, fill_value=False))
        corrs = Diversification.weekly_corr(sub, Diversification.recalc_dates(sub.index, self.recalc))
        keys = sorted(corrs)
        out = np.ones(len(weights))
        if keys:
            cols = weights.columns
            filled = [Diversification.fill_corr(corrs[d].reindex(index=cols, columns=cols), self.inp.classes).to_numpy()
                      for d in keys]
            which = np.searchsorted(pd.DatetimeIndex(keys).asi8, weights.index.asi8, side="right") - 1
            W = weights.to_numpy()
            for i in np.flatnonzero(which >= 0):
                on = W[i] > 0
                if on.any():
                    out[i] = Diversification.multiplier(filled[which[i]][np.ix_(on, on)], W[i, on] / W[i, on].sum(),
                                                        self.idm_cap)
        return pd.Series(out, index=weights.index).ewm(span=30).mean()

    def portfolio_target(self, forecast: pd.DataFrame, active: pd.DataFrame) -> Targets:
        w = Weighting.with_groups(active, self.inp.classes, self.groups)
        idm = self.idm(forecast.where(active), w)
        base = self.unit_position(w, idm)
        ok = active & self.tradeable(base)
        if not ok.equals(active):
            w = Weighting.with_groups(ok, self.inp.classes, self.groups)
            base = self.unit_position(w, idm)
        return Targets((forecast / 10 * base).where(ok), base.where(ok), w, idm)

    def hold(self, target: pd.DataFrame, base_pos: pd.DataFrame | None, buffer: bool, F: float | None = None):
        tgt = target.shift(self.lag)
        if buffer:
            width = ((self.buffer_f if F is None else F) * base_pos.abs()).shift(self.lag).fillna(0.0)
            return Execution.buffer(tgt, width, self.inp.step)
        return Execution.round_positions(tgt, self.inp.step).where(tgt.notna(), 0.0)

    def _single(self, name, hold, comp, total, base_pos, extra) -> Result:
        notional = (hold.abs() * self.ledger.mark(hold)).fillna(0.0)
        sized = base_pos is not None
        denom = self.capital if sized else notional.shift(1).replace(0, np.nan)
        r_i = (total / denom).where(hold.shift(1).abs() > 0)
        per = pd.DataFrame({c: Performance.metrics(r_i[c], target_vol=self.tau if sized else None) for c in r_i}).T.infer_objects()
        per["asset_class"] = self.inp.classes
        per["cost_drag_ann"] = comp["cost"].sum() / self.capital / (r_i.notna().sum() / DAYS) if sized else np.nan
        num = per.select_dtypes("number")
        keys = ("sharpe", "ann_return", "ann_vol", "max_drawdown", "skew", "lower_tail", "vol_vs_target")
        summary = {"instruments": int(per["sharpe"].notna().sum()) if "sharpe" in per else 0,
                   **{f"median_{k}": float(num[k].median()) for k in keys if k in num.columns}}
        return Result(name, hold, comp, r_i.mean(axis=1), summary, per, extra or {})

    def finish(self, name, target, base_pos=None, buffer=False, single=False, benchmark=None, extra=None) -> Result:
        hold = self.hold(target, base_pos, buffer)
        comp = self.ledger.pnl(hold)
        total = comp["price"] + comp["funding"] + comp["cost"]
        if single:
            return self._single(name, hold, comp, total, base_pos, extra)
        port = total.sum(axis=1) / self.capital
        port = port[(hold.abs().sum(axis=1).shift(1) > 0).cummax()]
        years = max(len(port) / DAYS, 1e-9)
        lev = ((hold.abs() * self.ledger.mark(hold)).fillna(0.0).sum(axis=1) / self.capital)[port.index]
        turn = self.position_turnover(hold, base_pos)
        parts = Performance.split(port, self.oos_start)
        m = {k: Performance.metrics(v, lev.reindex(v.index), self.tau, turn) for k, v in parts.items()}
        m["cost_drag_ann"] = float(-comp["cost"].sum().sum() / self.capital / years)
        m["funding_drag_ann"] = float(-comp["funding"].sum().sum() / self.capital / years)
        trade_usd = self.ledger.trade_notional(hold)
        m["capacity_cost_drag"] = {f"{k}x_capital": float(self.ledger.costs(trade_usd * k).sum().sum() / (k * self.capital) / years)
                                   for k in self.cfg.get("capacity_multiples", [1, 10, 100])}
        if isinstance(benchmark, dict):
            m["capm"] = {bn: {p: Performance.capm(r, br) for p, r in parts.items()} for bn, br in benchmark.items()}
        elif benchmark is not None:
            m["capm_vs_benchmark"] = Performance.capm(port, benchmark)
        return Result(name, hold, comp, port, m, None, extra or {})

    def position_turnover(self, hold: pd.DataFrame, base_pos: pd.DataFrame | None):
        if base_pos is None:
            return None
        t = (hold.diff().abs() / base_pos.abs().shift(self.lag).replace(0, np.nan)).mean() * DAYS
        return float(t.median()) if t.notna().any() else None

    def bh_cost_ok(self, budget: float = 0.10) -> pd.DataFrame:
        base = self.unit_position()
        rel = base.diff().abs() / base.abs().rolling(30, min_periods=5).mean()
        turn = (rel.expanding(min_periods=60).mean() * DAYS).shift(1).fillna(3.9)
        return self.cost_sr * turn + self.funding_sr < budget

    def bh_active(self) -> pd.DataFrame:
        return self.base_active & self.bh_cost_ok(float(self.cfg.get("bh_cost_budget_sr", 0.10)))

    def step1_buy_hold_unit(self) -> Result:
        tgt = pd.DataFrame(1.0, index=self.inp.price.index, columns=self.inp.price.columns).where(self.base_active)
        return self.finish("step1_buy_hold_1_unit", tgt, single=True)

    def step2_static_vol(self) -> Result:
        sig = Volatility.static(self.inp.ret.where(self.inp.eligible))
        base = (self.capital * self.tau) / self.inp.npx.mul(sig, axis=1)
        ok = self.base_active & self.tradeable(base)
        r = self.finish("step2_static_vol (IN-SAMPLE sigma)", base.where(ok), base_pos=base, single=True)
        r.extra["note"] = "full-sample sigma: look-ahead by design (book strategy 2), for comparison only"
        return r

    def step3_blended_vol(self) -> Result:
        base = self.unit_position()
        ok = self.bh_active() & self.tradeable(base)
        return self.finish("step3_blended_vol_cost_filter", base.where(ok), base_pos=base, single=True)

    def step4_portfolio(self) -> Result:
        active = self.bh_active()
        t = self.portfolio_target(pd.DataFrame(10.0, index=active.index, columns=active.columns), active)
        r = self.finish("step4_portfolio_buy_hold", t.target, t.base)
        r.extra.update(weights=t.weights, idm=t.idm)
        self._cache["bench"] = r.returns
        return r

    def long_only_returns(self) -> pd.Series:
        return self._cache["bench"] if "bench" in self._cache else self.step4_portfolio().returns

    def step5_binary(self, long_short: bool) -> Result:
        raw = self.raw(64)
        fc = pd.DataFrame(np.where(raw > 0, 10.0, -10.0 if long_short else 0.0), index=raw.index,
                          columns=raw.columns).where(raw.notna())
        t = self.portfolio_target(fc, self.base_active & self.rule_ok(64))
        name = "step5_binary_ewmac64_" + ("long_short" if long_short else "long_flat")
        r = self.finish(name, t.target, t.base, benchmark=self.long_only_returns())
        r.extra.update(idm=t.idm)
        return r

    def step6_continuous(self) -> Result:
        t = self.portfolio_target(self.forecast(64), self.base_active & self.rule_ok(64))
        r = self.finish("step6_continuous_ewmac64", t.target, t.base)
        r.extra.update(idm=t.idm, scalar=self.scalar(64))
        return r

    def step7_fast_buffered(self) -> Result:
        t = self.portfolio_target(self.forecast(16), self.base_active & self.rule_ok(16))
        r = self.finish("step7_ewmac16_buffered", t.target, t.base, buffer=True)
        r.extra.update(idm=t.idm, scalar=self.scalar(16))
        return r

    def fdm(self, fcs: dict, code: pd.DataFrame) -> pd.DataFrame:
        idx = code.index
        corrs = Diversification.pooled_forecast_corr(fcs, Diversification.recalc_dates(idx, self.recalc))
        keys = sorted(corrs)
        out = np.ones(code.shape)
        if keys:
            C = code.to_numpy()
            which = np.searchsorted(pd.DatetimeIndex(keys).asi8, idx.asi8, side="right") - 1
            for k, d in enumerate(keys):
                rows = which == k
                block = C[rows]
                vals = np.ones_like(block, dtype=float)
                for c in np.unique(block):
                    if c == 0:
                        continue
                    sel = [i for i in range(len(RULES)) if (int(c) >> i) & 1]
                    vals[block == c] = Diversification.multiplier(corrs[d][np.ix_(sel, sel)],
                                                                  np.full(len(sel), 1 / len(sel)), self.fdm_cap)
                out[rows] = vals
        return pd.DataFrame(out, index=idx, columns=code.columns).ewm(span=30).mean()

    def combined_forecast(self, budget: float = 0.15):
        fcs = {n: self.forecast(n) for n in RULES}
        ok = {n: self.rule_ok(n, budget) for n in RULES}
        num = sum(fcs[n].where(ok[n]).fillna(0.0) for n in RULES)
        k = sum(ok[n].astype(int) for n in RULES)
        avg = num / k.replace(0, np.nan)
        code = sum(ok[n].astype(int) * (1 << i) for i, n in enumerate(RULES))
        fdm = self.fdm(fcs, code)
        return (avg * fdm).clip(-self.cap, self.cap), k, fdm

    def strategy9_targets(self):
        comb, k, fdm = self.combined_forecast(float(self.cfg.get("rule_cost_budget_sr", 0.15)))
        return self.portfolio_target(comb, self.base_active & (k > 0)), fdm, k

    def benchmarks(self) -> dict:
        out = {}
        for code in ("BTC", "BITCOIN", "SP500"):
            if code in self.inp.ret.columns:
                out[f"{code.lower()}_buy_hold"] = self.inp.ret[code]
        out["long_only_portfolio"] = self.long_only_returns()
        return out

    def step8_strategy9(self) -> Result:
        t, fdm, k = self.strategy9_targets()
        r = self.finish("step8_strategy9_multi_speed", t.target, t.base, buffer=True, benchmark=self.benchmarks())
        if isinstance(self.groups, pd.DataFrame):
            r.extra["groups"] = self.groups
        r.extra.update(idm=t.idm, fdm=fdm, n_rules=k, weights=t.weights,
                       scalars=pd.DataFrame({n: self.scalar(n) for n in RULES}),
                       turnovers=pd.DataFrame({n: self.turnover(n) for n in RULES}))
        return r

    STEPS = {1: ("step1_buy_hold_unit",), 2: ("step2_static_vol",), 3: ("step3_blended_vol",), 4: ("step4_portfolio",),
             5: ("step5_long_flat", "step5_long_short"), 6: ("step6_continuous",), 7: ("step7_fast_buffered",),
             8: ("step8_strategy9",)}

    def step5_long_flat(self) -> Result:
        return self.step5_binary(False)

    def step5_long_short(self) -> Result:
        return self.step5_binary(True)

    def run_step(self, n: int) -> list[Result]:
        return [getattr(self, m)() for m in self.STEPS[n]]
