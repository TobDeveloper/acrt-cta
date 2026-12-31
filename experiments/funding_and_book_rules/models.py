from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from acrt.strategy.advanced import AdvancedTrend, Basket, TrendParams
from acrt.strategy.core import BOOK_SCALAR, DAYS, RULES, SQ, Forecaster, Volatility
from acrt.strategy.engine import Inputs


@dataclass(frozen=True)
class BookParams(TrendParams):
    """Our final trend strategy plus switches for the book's ideas. All numbers inside the rules are the book's own.

    adjusted      Strategy 12: shrink the fastest trend when it is extreme, cap speeds 4 and 64 earlier
    calm          Strategy 13: bigger positions when a market is calmer than usual, smaller when it is wilder
    normalised    Strategy 17: share of the forecast taken from the trend of the risk-adjusted price
    carry_in      what counts as a price move: "mixed" = our final version (own trend: price only, basket: price minus
                  funding), "without" = price only everywhere (Strategy 14), "with" = price minus funding everywhere
    funding_cut   forecast points removed per 1.0 of Sharpe paid in funding; the book's carry scaling is 30; 0 = off.
                  It only makes trend positions smaller. It never opens one, and it does not blend in the carry strategy"""

    adjusted: bool = False
    calm: bool = False
    normalised: float = 0.0
    carry_in: str = "mixed"
    funding_cut: float = 0.0
    funding_span: int = 20


class BookTrend(AdvancedTrend):
    TEN_YEARS, MIN_HISTORY, SMOOTH = 3650, 180, 10

    @property
    def calmness(self) -> pd.DataFrame:
        """M = 10-day average of 2 - 1.5 Q. Q ranks today's volatility against the market's own past: 0 lowest, 1 highest."""
        def build():
            relative = self.sigma / self.sigma.rolling(self.TEN_YEARS, min_periods=60).mean()
            rank = relative.expanding(min_periods=self.MIN_HISTORY).rank(pct=True)
            return (2 - 1.5 * rank).ewm(span=self.SMOOTH).mean().where(rank.notna(), 1.0)
        return self._memo("calmness", build)

    @staticmethod
    def adjust(n: int, f: pd.DataFrame) -> pd.DataFrame:
        if n == 2:
            return np.sign(f) * (2 * f.abs()).where(f.abs() < 10, (40 - 2 * f.abs()).clip(lower=0)).where(f.notna())
        return (1.25 * f).clip(-18.75, 18.75) if n in (4, 64) else f.clip(-20, 20)

    def _finish(self, per_speed: dict[int, pd.DataFrame], p: BookParams) -> pd.DataFrame:
        """From uncapped forecasts per speed to one capped forecast."""
        out = {}
        for n, f in per_speed.items():
            f = f * self.calmness if p.calm else f
            out[n] = self.adjust(n, f) if p.adjusted else f.clip(-self.cap, self.cap)
        return self._combine(out).clip(-self.cap, self.cap)

    def _net_price(self) -> pd.DataFrame:
        """The price after the funding a long position would have paid."""
        inp = self.inp
        paid = (inp.funding.fillna(0.0) * inp.price.shift(1)).fillna(0.0).cumsum()
        return inp.price - paid

    def _own(self, p: BookParams) -> dict[int, pd.DataFrame]:
        if p.carry_in != "with":
            return {n: self.raw(n).mul(self.scalar(n), axis=0) for n in RULES}

        def build():
            net, out = self._net_price(), {}
            for n in RULES:
                raw = Forecaster.ewmac_raw(net, n, 4 * n, self.sigma, self.inp.npx)
                out[n] = raw.mul(Forecaster.pooled_scalar(raw, BOOK_SCALAR[n], self.min_pooled), axis=0)
            return out
        return self._memo("own with carry", build)

    def _normal(self, p: BookParams) -> dict[int, pd.DataFrame]:
        with_carry = p.carry_in == "with"

        def build():
            change = self.inp.ret if with_carry else self.inp.price.diff() / (self.inp.npx if self.inp.notional is not None else self.inp.price.shift(1))
            step = 100 * change / (self.sigma / SQ)
            index = step.fillna(0.0).cumsum().where(step.notna().cumsum() > 0).where(self.inp.price.notna())
            vol, out = Volatility.blended(step) / SQ, {}
            for n in RULES:
                fast, slow = (index.ewm(span=s, min_periods=4 * n).mean() for s in (n, 4 * n))
                raw = (fast - slow) / vol
                out[n] = raw.mul(Forecaster.pooled_scalar(raw, BOOK_SCALAR[n], self.min_pooled), axis=0)
            return out
        return self._memo(("normal", with_carry), build)

    def _class(self, p: BookParams) -> dict[int, pd.DataFrame]:
        without = p.carry_in == "without"

        def build():
            basket = self.basket(net=True)
            if without:
                inp = Inputs(**{**self.inp.__dict__, "ret": self.inp.ret + self.inp.funding.fillna(0.0)})
                basket = Basket(inp, self.base_active, self.sigma, self.leaders)
            return {n: basket.forecast(n, None, self.MIN_BASKET_OBS)[self.inp.classes].set_axis(self.inp.price.columns, axis=1) for n in RULES}
        return self._memo(("class", without), build)

    def funding_rate(self, span: int) -> pd.DataFrame:
        """Smoothed yearly funding in units of the market's volatility. Positive = longs pay."""
        return self.inp.funding.ewm(span=span, min_periods=3).mean() * DAYS / self.sigma

    def final_forecast(self, p: BookParams) -> pd.DataFrame:
        own_share = p.coin_weight - (p.normalised if p.normalised <= p.coin_weight else p.coin_weight)
        parts = {("own", own_share): self._own, ("normal", p.normalised): self._normal, ("class", 1 - own_share - p.normalised): self._class}
        mix = sum(w * self._memo((k, p.adjusted, p.calm, p.carry_in), lambda b=build: self._finish(b(p), p)) for (k, w), build in parts.items() if w > 1e-9)
        boost = Forecaster.pooled_scalar(mix, 1.0, self.min_pooled).clip(1.0, self.MAX_BLEND_BOOST)
        out = mix.mul(boost, axis=0).clip(-self.cap, self.cap)
        if p.funding_cut:
            paid = (np.sign(out) * self.funding_rate(p.funding_span)).clip(lower=0.0).fillna(0.0)
            out = np.sign(out) * (out.abs() - p.funding_cut * paid).clip(lower=0.0)
        return out
