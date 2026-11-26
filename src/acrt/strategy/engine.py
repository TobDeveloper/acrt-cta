from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..config import Settings
from .core import DAYS, SQ

TRUE = ("1", "1.0", "true", "True")


@dataclass
class Inputs:
    price: pd.DataFrame
    funding: pd.DataFrame
    ret: pd.DataFrame
    eligible: pd.DataFrame
    classes: pd.Series
    groups: pd.Series | None
    cost: pd.Series
    step: pd.Series
    max_leverage: pd.Series
    notes: list = field(default_factory=list)
    fee: pd.Series | None = None
    half_spread: pd.Series | None = None
    impact_curve: pd.DataFrame | None = None
    adv30: pd.DataFrame | None = None
    ref_adv: pd.Series | None = None
    adv_scaling: bool = True
    categories: pd.DataFrame | None = None
    group_mapping: dict | None = None
    default_cost: float = 0.0006


class InputLoader:
    def __init__(self, settings: Settings):
        self.s = settings
        self.scfg = settings.section("strategy")

    def _panel(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.s.panel_dir / f"{name}.csv", index_col="time_utc", parse_dates=["time_utc"])

    def load(self) -> Inputs:
        price, funding, ret, elig = (self._panel(n) for n in ("price_series", "funding_series", "total_return", "eligible"))
        u = pd.read_csv(self.s.universe_file, dtype=str).fillna("")
        u = u[u["include"].isin(TRUE)].set_index("instrument")
        excl = set(self.scfg.get("exclude_classes", ["other"]))
        keep = [c for c in price.columns if c in u.index and u.loc[c, "asset_class"] not in excl]
        notes = [f"excluded classes {sorted(excl)}: {len(price.columns) - len(keep)} instruments"]
        price, funding, ret, elig = (x.reindex(columns=keep) for x in (price, funding, ret, elig))
        classes = u.loc[keep, "asset_class"]
        groups = u.loc[keep, "group"] if "group" in u.columns and (u.loc[keep, "group"] != "").any() else None
        default = float(self.scfg.get("default_cost_per_trade", 0.0006))
        inp = Inputs(price, funding, ret, elig.fillna(0).astype(bool), classes, groups,
                     pd.Series(default, index=keep), pd.Series(np.nan, index=keep), pd.Series(np.nan, index=keep),
                     notes, default_cost=default)
        cpath = self.s.panel_dir / "costs_and_specs.csv"
        if cpath.exists():
            self._costs(inp, pd.read_csv(cpath).set_index("instrument"), keep)
        else:
            notes.append(f"no costs_and_specs.csv yet: every instrument uses default cost {default}, no size rounding")
        cat_path = self.s.meta_dir / "coingecko_categories.csv"
        if cat_path.exists():
            inp.categories = pd.read_csv(cat_path, dtype=str)
        inp.group_mapping = self.s.aliases.get("crypto_groups", {})
        return inp

    def _costs(self, inp: Inputs, cs: pd.DataFrame, keep: list) -> None:
        c = cs["cost_per_trade_taker"].reindex(keep)
        inp.notes.append(f"costs from costs_and_specs.csv for {int(c.notna().sum())}/{len(keep)}; "
                         f"rest use default {inp.default_cost}")
        inp.cost = c.fillna(inp.default_cost)
        inp.step = (10.0 ** -cs["sz_decimals"].astype(float)).reindex(keep)
        inp.max_leverage = cs["max_leverage"].reindex(keep).astype(float)
        if not self.scfg.get("impact_model", True):
            return
        curve_cols = sorted((c for c in cs.columns if c.startswith("impact_bps_")), key=lambda c: int(c.split("_")[-1]))
        if not curve_cols or not cs[curve_cols].notna().any().any():
            return
        curve = cs[curve_cols].reindex(keep)
        curve.columns = [int(c.split("_")[-1]) for c in curve_cols]
        inp.fee = cs["taker_fee_all_in"].reindex(keep).fillna(inp.default_cost / 2) if "taker_fee_all_in" in cs else None
        inp.half_spread = (cs["spread_bps"].reindex(keep) / 2e4).fillna(inp.default_cost / 2)
        inp.impact_curve = curve
        adv = self._panel("adv30_usd").reindex(columns=keep)
        inp.adv30, inp.ref_adv = adv, adv.ffill().iloc[-1]
        inp.adv_scaling = bool(self.scfg.get("impact_adv_scaling", True))
        inp.notes.append(f"size-dependent impact from order-book curves for {int(curve.notna().any(axis=1).sum())} instruments")


class CostModel:
    def __init__(self, inp: Inputs):
        self.inp = inp

    @staticmethod
    def impact_fraction(notional: np.ndarray, sizes: np.ndarray, bps: np.ndarray, half_spread: float) -> np.ndarray:
        ok = np.isfinite(bps)
        hs = half_spread if np.isfinite(half_spread) else 0.0
        if not ok.any():
            return np.full(notional.shape, hs)
        s = np.concatenate([[0.0], sizes[ok].astype(float)])
        b = np.maximum.accumulate(np.concatenate([[hs], bps[ok] / 1e4]))
        out = np.interp(np.clip(notional, 0, s[-1]), s, b)
        big = notional > s[-1]
        out[big] = b[-1] * np.sqrt(notional[big] / s[-1])
        return out

    def __call__(self, notional: pd.DataFrame) -> pd.DataFrame:
        inp = self.inp
        flat = inp.cost.reindex(notional.columns).fillna(inp.default_cost).to_numpy()
        if inp.impact_curve is None or inp.fee is None:
            return notional * flat
        eff = notional
        if inp.adv_scaling and inp.adv30 is not None:
            ratio = (inp.ref_adv.reindex(notional.columns) / inp.adv30.reindex_like(notional)).clip(0.1, 10).fillna(1.0)
            eff = notional * ratio
        sizes = np.array(inp.impact_curve.columns, dtype=float)
        N, E = notional.to_numpy(), eff.to_numpy()
        out = N * flat
        for j, c in enumerate(notional.columns):
            fee = inp.fee.get(c, np.nan)
            curve = inp.impact_curve.loc[c].to_numpy(dtype=float) if c in inp.impact_curve.index else np.array([np.nan])
            if np.isfinite(fee) and np.isfinite(curve).any():
                out[:, j] = N[:, j] * (fee + self.impact_fraction(E[:, j], sizes, curve, inp.half_spread.get(c, np.nan)))
        return pd.DataFrame(out, index=notional.index, columns=notional.columns)


class Ledger:
    def __init__(self, inp: Inputs):
        self.inp = inp
        self.costs = CostModel(inp)

    def mark(self, like: pd.DataFrame) -> pd.DataFrame:
        return self.inp.price.reindex_like(like).ffill()

    def trade_notional(self, holdings: pd.DataFrame) -> pd.DataFrame:
        return (holdings.diff().fillna(holdings).abs() * self.mark(holdings)).fillna(0.0)

    def pnl(self, holdings: pd.DataFrame) -> pd.DataFrame:
        P = self.mark(holdings)
        f = self.inp.funding.reindex_like(holdings).fillna(0.0)
        held = holdings.shift(1).fillna(0.0)
        prev = P.shift(1)
        price_pnl = (held * (P - prev)).fillna(0.0)
        funding_pnl = (-held * prev * f).fillna(0.0)
        cost_pnl = -self.costs(self.trade_notional(holdings))
        return pd.concat({"price": price_pnl, "funding": funding_pnl, "cost": cost_pnl}, axis=1)


class Performance:
    NORMAL_TAIL = 4.43

    @classmethod
    def metrics(cls, daily_ret: pd.Series, gross_lev: pd.Series | None = None, target_vol: float | None = None,
                turnover: float | None = None) -> dict:
        r = daily_ret.dropna()
        if len(r) < 30 or r.std() == 0:
            return {"days": len(r)}
        mean, sd = r.mean() * DAYS, r.std() * SQ
        curve = r.cumsum()
        dd = curve - curve.cummax()
        x = r - r.mean()
        q = x.quantile([0.01, 0.3, 0.7, 0.99])
        sr = mean / sd
        out = {"start": r.index[0].date().isoformat(), "end": r.index[-1].date().isoformat(), "days": len(r),
               "ann_return": mean, "ann_vol": sd, "sharpe": sr,
               "sharpe_se": math.sqrt((1 + 0.5 * sr ** 2) / (len(r) / DAYS)),
               "max_drawdown": dd.min(), "avg_drawdown": dd.mean(), "skew": r.skew(),
               "lower_tail": (q[0.01] / q[0.3]) / cls.NORMAL_TAIL if q[0.3] != 0 else np.nan,
               "upper_tail": (q[0.99] / q[0.7]) / cls.NORMAL_TAIL if q[0.7] != 0 else np.nan}
        if target_vol:
            out["vol_vs_target"] = sd / target_vol
        if gross_lev is not None and len(gross_lev.dropna()):
            out["avg_gross_leverage"], out["max_gross_leverage"] = gross_lev.mean(), gross_lev.max()
        if turnover is not None:
            out["turnover"] = turnover
        return out

    @staticmethod
    def capm(strategy: pd.Series, benchmark: pd.Series) -> dict:
        df = pd.concat([strategy, benchmark], axis=1, sort=True).dropna()
        if len(df) < 60:
            return {}
        y, x = df.iloc[:, 0].to_numpy(), df.iloc[:, 1].to_numpy()
        X = np.column_stack([np.ones_like(x), x])
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        se = np.sqrt(np.diag(resid @ resid / (len(y) - 2) * np.linalg.inv(X.T @ X)))
        return {"alpha_ann": beta[0] * DAYS, "alpha_t": beta[0] / se[0], "beta": beta[1], "beta_t": beta[1] / se[1],
                "r2": 1 - resid @ resid / ((y - y.mean()) @ (y - y.mean())), "days": len(y)}

    @staticmethod
    def split(r: pd.Series, oos_start: str | None) -> dict:
        out = {"full": r}
        if oos_start:
            t = pd.Timestamp(oos_start, tz="UTC")
            out["in_sample"], out["out_of_sample"] = r[r.index < t], r[r.index >= t]
        return out
