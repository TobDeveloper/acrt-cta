from __future__ import annotations

import copy
import itertools
from dataclasses import replace

import numpy as np
import pandas as pd

from .advanced import AdvancedTrend, Score, TrendParams
from .core import DAYS, SQ
from .engine import Inputs, Performance
from .pbo import CSCV

BASE = TrendParams()


class TrendValidator:
    """Compares versions of the trend strategy on a design period and on a later period kept for checking."""

    def __init__(self, inp: Inputs, cfg: dict, plan: dict, final: TrendParams):
        self.inp, self.cfg, self.plan, self.final = inp, cfg, plan, final
        self.model = AdvancedTrend(inp, cfg)
        self.start, self.split = (pd.Timestamp(plan[k], tz="UTC") for k in ("start", "split"))
        self._runs: dict[TrendParams, object] = {}

    def run(self, p: TrendParams):
        if p not in self._runs:
            self._runs[p] = self.model.run(p)
        return self._runs[p]

    def returns(self, p: TrendParams) -> pd.Series:
        return self.run(p).returns.loc[self.start:]

    def periods(self, r: pd.Series) -> dict[str, pd.Series]:
        return {"design": r[r.index < self.split], "check": r[r.index >= self.split], "all": r}

    def versions(self) -> dict[str, TrendParams]:
        """One change at a time, then together."""
        peak = self.plan["taper_peak"]
        out = {"Strategy 9 (control)": BASE, "+ taper": TrendParams(taper_peak=peak)}
        for w in self.plan["coin_weights"]:
            label = "basket only" if w == 0 else f"{w:.0%} own, {1 - w:.0%} basket"
            out[f"+ {label}"] = TrendParams(coin_weight=w)
            out[f"+ taper, {label}"] = TrendParams(taper_peak=peak, coin_weight=w)
        out["+ 10% limit per market"] = TrendParams(max_weight=0.10)
        out["+ taper, 10% limit"] = TrendParams(taper_peak=peak, max_weight=0.10)
        out["+ taper, 50% basket, 10% limit"] = TrendParams(taper_peak=peak, coin_weight=0.5, max_weight=0.10)
        out["+ 50% basket, 10% limit"] = TrendParams(coin_weight=0.5, max_weight=0.10)
        out["+ basket only, 10% limit"] = TrendParams(coin_weight=0.0, max_weight=0.10)
        if self.model.hedge.active:
            out["+ 50% basket, 10% limit, BTC hedge"] = TrendParams(coin_weight=0.5, max_weight=0.10, btc_hedge=1.0)
        return out

    def comparison(self) -> pd.DataFrame:
        rows = {}
        for name, p in self.versions().items():
            for period, r in self.periods(self.returns(p)).items():
                rows[(period, name)] = Score.of(r) | {"turnover": self.run(p).metrics["turnover"]}
        return pd.DataFrame(rows).T.rename_axis(["period", "version"])

    @staticmethod
    def _blocks(n: int, mean_block: int, rng: np.random.Generator) -> np.ndarray:
        """Row numbers of one reshuffled history made of whole stretches of days."""
        jump = rng.random(n) < 1 / mean_block
        jump[0] = True
        starts = rng.integers(n, size=n)
        last = np.maximum.accumulate(np.where(jump, np.arange(n), 0))
        return (starts[last] + np.arange(n) - last) % n

    def paired(self, samples: int = 2000, block: int = 30, seed: int = 7) -> pd.DataFrame:
        """Is a version really better than Strategy 9? Both are reshuffled with the same blocks of days."""
        rows = {}
        for name, p in list(self.versions().items())[1:]:
            both = self.periods(pd.concat([self.returns(BASE), self.returns(p)], axis=1).dropna())
            for period in ("design", "check"):
                x = both[period].to_numpy()
                rng = np.random.default_rng(seed)
                gains = []
                for _ in range(samples):
                    i = self._blocks(len(x), block, rng)
                    s = x[i].mean(0) / x[i].std(0) * SQ
                    gains.append(s[1] - s[0])
                rows.setdefault(name, {}).update({f"gain {period}": x[:, 1].mean() / x[:, 1].std() * SQ - x[:, 0].mean() / x[:, 0].std() * SQ,
                                                  f"low {period}": np.percentile(gains, 5), f"high {period}": np.percentile(gains, 95),
                                                  f"chance better {period}": np.mean(np.array(gains) > 0)})
        return pd.DataFrame(rows).T.rename_axis("version")

    def grid(self) -> pd.DataFrame:
        g = self.plan["grid"]
        combos = [TrendParams(t, w, b, self.final.max_weight, self.final.btc_hedge) for t, w, b in itertools.product(g["taper_peak"], g["coin_weight"], g["buffer"])]
        return pd.DataFrame({p.name: self.model.run(p).returns.loc[self.start:] for p in combos}).fillna(0.0)

    @staticmethod
    def overfitting(grid: pd.DataFrame, blocks: int = 16) -> dict:
        return CSCV(blocks).run(grid)

    def chosen_by_design(self, grid: pd.DataFrame) -> dict:
        """The winner's curse in numbers: pick the best variant on the design years, then look at the check years."""
        first, later = grid[grid.index < self.split], grid[grid.index >= self.split]
        sharpe = lambda x: x.mean() / x.std() * SQ
        best = sharpe(first).idxmax()
        return {"best on design years": best, "its Sharpe, design years": round(sharpe(first)[best], 2),
                "its Sharpe, check years": round(sharpe(later)[best], 2),
                "its rank in the check years": f"{int(sharpe(later).rank(ascending=False)[best])} of {grid.shape[1]}",
                "average Sharpe of all variants, design": round(sharpe(first).mean(), 2),
                "average Sharpe of all variants, check": round(sharpe(later).mean(), 2)}

    def _changed(self, funding: float = 1.0, cost: float = 1.0, keep=None, **settings) -> pd.Series:
        inp = self.inp
        f = inp.funding * funding
        scale = lambda x: None if x is None else x * cost
        new = replace(inp, funding=f, ret=inp.ret + inp.funding.fillna(0) - f.fillna(0), cost=scale(inp.cost), fee=scale(inp.fee),
                      half_spread=scale(inp.half_spread), impact_curve=scale(inp.impact_curve), default_cost=inp.default_cost * cost)
        if keep is not None:
            new = replace(new, eligible=new.eligible & keep)
        cfg = copy.deepcopy(self.cfg)
        cfg["strategy"].update(settings)
        return AdvancedTrend(new, cfg).run(self.final).returns.loc[self.start:]

    def _noise(self, seed: int, size: float = 0.0005) -> pd.Series:
        """Tiny errors in every price. A sound strategy should hardly notice them."""
        noise = np.exp(np.random.default_rng(seed).normal(0, size, self.inp.price.shape))
        price = self.inp.price * noise
        inp = replace(self.inp, price=price, ret=price.pct_change(fill_method=None) - self.inp.funding.fillna(0))
        return AdvancedTrend(inp, self.cfg).run(self.final).returns.loc[self.start:]

    def sensitivity(self) -> pd.DataFrame:
        f, cols, cls = self.final, self.inp.eligible.columns, self.inp.classes
        run = lambda **k: self.model.run(replace(f, **k)).returns.loc[self.start:]
        only = lambda mask: pd.Series(np.asarray(mask), cols)
        r = self.returns(f)
        pnl = self.run(f).pnl
        by_market = (pnl["price"] + pnl["funding"] + pnl["cost"]).loc[self.start:].sum().sort_values(ascending=False)
        rows = {
            ("base", "chosen settings"): r,
            **{("Bitcoin hedge", "none" if h == 0 else f"{h:.0%}"): run(btc_hedge=h) for h in (0.5, 1.0)},
            ("basket follows", "price minus funding"): run(basket_net=True),
            ("coin clusters", "8, renewed yearly"): self._changed(grouping=self.cfg["strategy"]["grouping"] | {"method": "residual"}),
            **{("random price noise of 0.05%", f"run {k}"): self._noise(k) for k in (1, 2, 3)},
            **{("risk target", f"{t:.0%}"): self._changed(risk_target=t) for t in (0.10, 0.25)},
            **{("taper peak", f"z = {t}"): run(taper_peak=t) for t in (1.5, 1.75, 2.0)},
            **{("own trend / basket", f"{w:.0%} / {1 - w:.0%}"): run(coin_weight=w) for w in (1.0, 0.7, 0.5, 0.3)},
            **{("limit per market", "none" if m == 1 else f"{m:.0%}"): run(max_weight=m) for m in (0.05, 0.20, 1.0)},
            **{("buffer", f"{b:.0%}"): run(buffer=b) for b in (0.0, 0.20, 0.30, 0.50)},
            **{("trade delay", f"{d} days"): self._changed(execution_lag_days=d) for d in (2, 3)},
            **{("costs", f"x{k}"): self._changed(cost=k) for k in (2, 3)},
            **{("funding", f"x{k}"): self._changed(funding=k) for k in (0, 2)},
            **{("capital", f"${c / 1e6:.0f}M"): self._changed(capital=c) for c in (1e6, 5e6)},
            ("markets", "crypto only"): self._changed(keep=only(cls == "crypto")),
            ("markets", "at least $10M volume a day"): self._changed(keep=self.inp.adv30 >= 1e7),
            ("markets", "without the 5 best"): self._changed(keep=only(~cols.isin(by_market.index[:5]))),
        }
        quarter = r.groupby(r.index.tz_localize(None).to_period("Q")).sum().idxmax()
        rows[("period", f"without best quarter ({quarter})")] = r[r.index.tz_localize(None).to_period("Q") != quarter]
        table = {}
        for k, x in rows.items():
            s = Score.of(x)
            early, late = (Score.of(p)["sharpe"] for p in (x[x.index < self.split], x[x.index >= self.split]))
            table[k] = {**{c: s[c] for c in ("return", "vol", "sharpe", "avg_dd", "max_dd")}, "sharpe design": early, "sharpe check": late}
        return pd.DataFrame(table).T.rename_axis(["setting", "value"])

    def regimes(self, market: str, names: list[str]) -> pd.DataFrame:
        """Quarters sorted by what the leading market did: above +20% up, below -20% down, otherwise sideways."""
        move = self.inp.price[market].loc[self.start:].ffill()
        q = move.index.tz_localize(None).to_period("Q")
        change = move.groupby(q).last() / move.groupby(q).first() - 1
        kind = pd.cut(change, [-np.inf, -0.2, 0.2, np.inf], labels=["down", "sideways", "up"])
        out = {}
        for n in names:
            r = self.returns(self.versions()[n])
            k = pd.Series(r.index.tz_localize(None).to_period("Q").map(kind), r.index)
            for label in ("up", "sideways", "down"):
                x = r[(k == label).to_numpy()]
                out[(label, n)] = {"quarters": int((kind == label).sum()), "return per year": x.mean() * DAYS, "Sharpe": x.mean() / x.std() * SQ}
        return pd.DataFrame(out).T.rename_axis(["market", "version"])

    def by_class(self, p: TrendParams) -> pd.DataFrame:
        pnl = self.run(p).pnl
        total = (pnl["price"] + pnl["funding"] + pnl["cost"]).loc[self.start:] / self.model.capital * 100
        table = total.T.groupby(self.inp.classes).sum().T
        table["total"] = table.sum(axis=1)
        return table.groupby(table.index.year).sum().round(1).rename_axis("year")

    def benchmarks(self, p: TrendParams, names: list[str]) -> pd.DataFrame:
        rows = {}
        for n in names:
            for period, r in self.periods(self.returns(p)).items():
                rows[(n, period)] = Performance.capm(r, self.inp.ret[n])
        return pd.DataFrame(rows).T.rename_axis(["benchmark", "period"])

    def practical(self, p: TrendParams) -> dict:
        """Could these positions really be held?"""
        res, inp = self.run(p), self.inp
        mark = self.model.ledger.mark(res.holdings)
        size = (res.holdings.abs() * mark).loc[self.start:]
        trades = self.model.ledger.trade_notional(res.holdings).loc[self.start:]
        moved = trades[trades > 0].stack().dropna()
        share = (size / inp.adv30.ffill().loc[self.start:]).stack().dropna()
        lev = size / self.model.capital
        return {"markets held on an average day": round(float((size > 0).sum(axis=1).mean()), 0),
                "total position, times capital (average)": round(float(lev.sum(axis=1).mean()), 2),
                "total position, times capital (highest)": round(float(lev.sum(axis=1).max()), 2),
                "largest single position, times capital": round(float(lev.max().max()), 2),
                "largest position as % of that market's daily volume": round(100 * float(share.max()), 2),
                "trades a day": round(len(moved) / len(size), 1), "typical trade, $": round(float(moved.median()), 0),
                "trades under $10, %": round(100 * float((moved < 10).mean()), 1),
                "positions held in a market with no live liquid perp": int(((res.holdings.shift(-1) != 0) & ~inp.eligible & (res.holdings != 0)).loc[self.start:].iloc[2:-1].sum().sum())}
