from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..config import Settings
from .core import DAYS, SQ, Volatility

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
    cost_regime: bool = True
    cost_regime_clip: tuple = (0.2, 5.0)
    cost_ref_sigma: pd.Series | None = None
    notional: pd.DataFrame | None = None

    @property
    def npx(self) -> pd.DataFrame:
        return self.price if self.notional is None else self.notional.reindex_like(self.price)


class InputLoader:
    def __init__(self, settings: Settings):
        self.s = settings
        self.scfg = settings.section("strategy")
        self.dataset = self.scfg.get("dataset", "perps")
        folders = {"futures": settings.data_dir / "panel_futures", "traded": settings.data_dir / "panel_traded"}
        self.panel_dir = folders.get(self.dataset, settings.panel_dir)

    def _panel(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.panel_dir / f"{name}.csv", index_col="time_utc", parse_dates=["time_utc"])

    def load(self) -> Inputs:
        price, funding, ret, elig = (self._panel(n) for n in ("price_series", "funding_series", "total_return", "eligible"))
        if self.dataset == "futures":
            fc = pd.read_csv(self.panel_dir / "classes.csv", dtype=str).set_index("instrument")
            fc = fc.loc[[c for c in price.columns if c in fc.index]]
            classes, groups, keep, u = fc["book_class"], fc["book_group"], list(fc.index), None
            notes = [f"dataset: Carver back-adjusted futures, book asset classes {classes.value_counts().to_dict()}"]
        elif self.dataset == "traded":
            classes = pd.read_csv(self.panel_dir / "classes.csv", dtype=str).set_index("instrument")["asset_class"]
            groups, keep, notes = None, list(classes.index), [f"dataset: live liquid perps only, {classes.value_counts().to_dict()}"]
        else:
            u = pd.read_csv(self.s.universe_file, dtype=str).fillna("")
            u = u[u["include"].isin(TRUE)].set_index("instrument")
            classes, groups, keep, notes = self._perp_classes(u, price.columns)
        price, funding, ret, elig = (x.reindex(columns=keep) for x in (price, funding, ret, elig))
        if self.scfg.get("eligibility", "perp") == "backfill" and self.dataset != "traded":
            n = int(self.scfg.get("backfill_min_history_days", 60))
            elig = price.notna() & (price.notna().cumsum() >= n)
            notes.append(f"eligibility: backfill (any market with {n}+ days of price history counts as tradable; "
                         "funding is 0 before a perp existed)")
        default = float(self.scfg.get("default_cost_per_trade", 0.0006))
        clip = self.scfg.get("cost_regime_clip", [0.2, 5.0])
        inp = Inputs(price, funding, ret, elig.fillna(0).astype(bool), classes, groups,
                     pd.Series(default, index=keep), pd.Series(np.nan, index=keep), pd.Series(np.nan, index=keep),
                     notes, default_cost=default, cost_regime=bool(self.scfg.get("cost_regime_scaling", True)),
                     cost_regime_clip=(float(clip[0]), float(clip[1])),
                     cost_ref_sigma=Volatility.blended(ret).ffill().iloc[-1])
        if (self.panel_dir / "notional_price.csv").exists():
            inp.notional = self._panel("notional_price").reindex(columns=keep)
        cpath = self.panel_dir / "costs_and_specs.csv"
        if cpath.exists():
            self._costs(inp, pd.read_csv(cpath).set_index("instrument"), keep)
        else:
            notes.append(f"no costs_and_specs.csv yet: every instrument uses default cost {default}, no size rounding")
        cat_path = self.s.meta_dir / "coingecko_categories.csv"
        if cat_path.exists():
            inp.categories = pd.read_csv(cat_path, dtype=str)
        inp.group_mapping = self.s.aliases.get("crypto_groups", {})
        return inp

    def _perp_classes(self, u: pd.DataFrame, columns) -> tuple:
        if self.scfg.get("classification", "universe") == "book":
            classes, groups = self._book_classes(u, columns)
            keep = list(classes.index)
            return classes, groups, keep, [f"book asset classes: {classes.value_counts().to_dict()}; "
                                           f"{len(columns) - len(keep)} instruments outside the book's classes left out"]
        excl = set(self.scfg.get("exclude_classes", ["other"]))
        keep = [c for c in columns if c in u.index and u.loc[c, "asset_class"] not in excl]
        groups = u.loc[keep, "group"] if "group" in u.columns and (u.loc[keep, "group"] != "").any() else None
        return u.loc[keep, "asset_class"], groups, keep, [f"excluded classes {sorted(excl)}: {len(columns) - len(keep)} instruments"]

    def _book_classes(self, u: pd.DataFrame, columns) -> tuple[pd.Series, pd.Series]:
        bk = pd.read_csv(self.s.config_dir / "book_classes.csv", dtype=str).fillna("").set_index("instrument")
        crypto_class = self.scfg.get("crypto_book_class", "metals_crypto")
        cls, grp = {}, {}
        for c in columns:
            if c in bk.index:
                cls[c], grp[c] = bk.loc[c, "book_class"], bk.loc[c, "book_group"]
            elif c in u.index and u.loc[c, "asset_class"] == "crypto":
                cls[c], grp[c] = crypto_class, "crypto"
        return pd.Series(cls, dtype=str), pd.Series(grp, dtype=str)

    def _costs(self, inp: Inputs, cs: pd.DataFrame, keep: list) -> None:
        c = cs["cost_per_trade_taker"].reindex(keep)
        inp.notes.append(f"costs from costs_and_specs.csv for {int(c.notna().sum())}/{len(keep)}; "
                         f"rest use default {inp.default_cost}")
        inp.cost = c.fillna(inp.default_cost)
        inp.step = (10.0 ** -cs["sz_decimals"].astype(float)).reindex(keep)
        inp.max_leverage = cs["max_leverage"].reindex(keep).astype(float)
        if "fee_fraction" in cs:
            inp.fee = cs["fee_fraction"].reindex(keep)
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
        self.ratio = None
        if inp.cost_regime:
            sig = Volatility.blended(inp.ret).ffill()
            ref = inp.cost_ref_sigma if inp.cost_ref_sigma is not None else sig.iloc[-1]
            self.ratio = (sig / ref.reindex(sig.columns)).clip(*inp.cost_regime_clip).fillna(1.0)

    def regime(self, like: pd.DataFrame) -> np.ndarray:
        if self.ratio is None:
            return np.ones(like.shape)
        return self.ratio.reindex(index=like.index, columns=like.columns).fillna(1.0).to_numpy()

    def split(self, columns) -> tuple[np.ndarray, np.ndarray]:
        inp = self.inp
        total = inp.cost.reindex(columns).fillna(inp.default_cost).to_numpy(dtype=float)
        fee = inp.fee.reindex(columns).to_numpy(dtype=float) if inp.fee is not None else np.full(len(total), np.nan)
        fee = np.where(np.isfinite(fee), np.minimum(fee, total), total / 2)
        return fee, total - fee

    def unit_cost(self, like: pd.DataFrame) -> pd.DataFrame:
        fee, spread = self.split(like.columns)
        return pd.DataFrame(fee + spread * self.regime(like), index=like.index, columns=like.columns)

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
        reg = self.regime(notional)
        fee_part, spread_part = self.split(notional.columns)
        flat = fee_part + spread_part * reg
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
                out[:, j] = N[:, j] * (fee + reg[:, j] * self.impact_fraction(E[:, j], sizes, curve, inp.half_spread.get(c, np.nan)))
        return pd.DataFrame(out, index=notional.index, columns=notional.columns)


class Ledger:
    def __init__(self, inp: Inputs):
        self.inp = inp
        self.costs = CostModel(inp)

    def mark(self, like: pd.DataFrame) -> pd.DataFrame:
        return self.inp.npx.reindex_like(like).ffill()

    def trade_notional(self, holdings: pd.DataFrame) -> pd.DataFrame:
        return (holdings.diff().fillna(holdings).abs() * self.mark(holdings)).fillna(0.0)

    def pnl(self, holdings: pd.DataFrame) -> pd.DataFrame:
        A = self.inp.price.reindex_like(holdings).ffill()
        f = self.inp.funding.reindex_like(holdings).fillna(0.0)
        held = holdings.shift(1).fillna(0.0)
        price_pnl = (held * (A - A.shift(1))).fillna(0.0)
        funding_pnl = (-held * self.mark(holdings).shift(1) * f).fillna(0.0)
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
