from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property

import numpy as np
import pandas as pd

from .core import BOOK_SCALAR, DAYS, RULES, SQ, Forecaster, Volatility, Weighting
from .engine import Inputs, Performance
from .steps import Result, StrategyBuilder, Targets

NORMAL_MEAN_ABS = math.sqrt(2 / math.pi)


@dataclass(frozen=True)
class TrendParams:
    """Every setting is shared by all markets. With the defaults the strategy is exactly Strategy 9.

    taper_peak    trend strength (z-score) at which the position is largest; None = Strategy 9's flat cap
    coin_weight   share of the forecast taken from the market's own trend; the rest is the trend of its asset class
    max_weight    largest share of the portfolio's risk one market may get; the excess is left unused
    basket_net    True = the basket's moves are after funding; False = price moves only, so carry is not in the signal
    btc_hedge     share of the portfolio's Bitcoin exposure that is cancelled with a Bitcoin position; 1 = all of it"""

    taper_peak: float | None = None
    coin_weight: float = 1.0
    buffer: float = 0.10
    max_weight: float = 1.0
    btc_hedge: float = 0.0
    basket_net: bool = False

    @property
    def alpha(self) -> float:
        return 1 / (2 * self.taper_peak ** 2)

    @property
    def name(self) -> str:
        taper = f"taper {self.taper_peak}" if self.taper_peak else "no taper"
        return f"{taper}, coin {self.coin_weight:.0%}, buffer {self.buffer:.0%}" + (f", max {self.max_weight:.0%}" if self.max_weight < 1 else "") + (
            f", BTC hedge {self.btc_hedge:.0%}" if self.btc_hedge else "") + (", basket after funding" if self.basket_net else "")


class Taper:
    """Croce's bell curve: f(z) = z exp(-alpha z^2). It rises with the trend, peaks at z = 1 / sqrt(2 alpha), then falls.

    z is the forecast divided by its long-run standard deviation, and the result is rescaled so that the average
    absolute forecast is 10 again. Both numbers are pooled over all markets and use past days only."""

    def __init__(self, alpha: float, cap: float, min_obs: int):
        self.alpha, self.cap, self.min_obs = alpha, cap, min_obs

    def curve(self, z):
        return z * np.exp(-self.alpha * z ** 2)

    def __call__(self, forecast: pd.DataFrame) -> pd.DataFrame:
        to_ten = Forecaster.pooled_scalar(forecast, 1.0, self.min_obs)
        z = forecast.mul(to_ten, axis=0) / (10 / NORMAL_MEAN_ABS)
        bent = self.curve(z)
        prior = 10 * (1 + 2 * self.alpha) / NORMAL_MEAN_ABS
        return bent.mul(Forecaster.pooled_scalar(bent, prior, self.min_obs), axis=0).clip(-self.cap, self.cap)


class Basket:
    """One trend per asset class, measured on the average of its members' risk-adjusted daily price moves.

    Only markets that were tradable the day before count, so later winners cannot leak in. Before the first perps
    existed the class leader (BTC for coins) stands in, or every member with a price if no leader is set."""

    SPIKE = 6.0

    def __init__(self, inp: Inputs, active: pd.DataFrame, sigma: pd.DataFrame, leaders: dict[str, str], net: bool = False):
        self.inp, self.active, self.leaders = inp, active, leaders
        moves = inp.ret if net else inp.ret + inp.funding.fillna(0.0)
        self.unit = (moves / (sigma.shift(1) / SQ)).clip(-self.SPIKE, self.SPIKE)
        self.returns = pd.DataFrame({k: self._average(k) for k in inp.classes.unique()})
        self.index = self.returns.fillna(0.0).cumsum().where(self.returns.notna().cumsum() > 0)
        self.vol = Volatility.blended(self.returns) / SQ

    def _average(self, cls: str) -> pd.Series:
        members = self.inp.classes.index[self.inp.classes == cls]
        unit = self.unit[members]
        known = self.active[members].shift(1, fill_value=False)
        leader = self.leaders.get(cls)
        early = unit[leader] if leader in unit else unit.mean(axis=1)
        return unit.where(known).mean(axis=1).fillna(early.where(~known.any(axis=1)))

    def forecast(self, n: int, cap: float | None, min_obs: int) -> pd.DataFrame:
        fast, slow = (self.index.ewm(span=s, min_periods=4 * n).mean() for s in (n, 4 * n))
        raw = (fast - slow) / self.vol
        scaled = raw.mul(Forecaster.pooled_scalar(raw, BOOK_SCALAR[n], min_obs), axis=0)
        return scaled if cap is None else scaled.clip(-cap, cap)


class BitcoinHedge:
    """One extra Bitcoin position that cancels the Bitcoin exposure of all coin positions together.

    A coin's beta is how many % it usually moves when Bitcoin moves 1%. The size uses betas and prices of the signal day,
    and it is only changed when it is wrong by more than BAND of the capital."""

    SPAN, MIN_DAYS, BAND, MOST = 90, 30, 0.05, 3.0

    def __init__(self, inp: Inputs, capital: float, lag: int):
        self.inp, self.capital, self.lag = inp, capital, lag
        self.active = inp.classes.get("BTC") == "crypto"

    @cached_property
    def beta(self) -> pd.DataFrame:
        coins = self.inp.classes.index[self.inp.classes == "crypto"]
        moves, btc = self.inp.ret[coins].clip(-0.5, 0.5), self.inp.ret["BTC"]
        mean = lambda x: x.ewm(span=self.SPAN, min_periods=self.MIN_DAYS).mean()
        cov = mean(moves.mul(btc, axis=0)) - mean(moves).mul(mean(btc), axis=0)
        beta = cov.div(btc.ewm(span=self.SPAN, min_periods=self.MIN_DAYS).var(), axis=0).clip(0, self.MOST).fillna(1.0)
        beta["BTC"] = 1.0
        return beta

    def position(self, holdings: pd.DataFrame, share: float) -> pd.Series:
        price = self.inp.price[self.beta.columns].ffill().shift(self.lag)
        exposure = (holdings[self.beta.columns] * price * self.beta.shift(self.lag)).sum(axis=1)
        target, btc = (-share * exposure).to_numpy(), price["BTC"].to_numpy()
        out, now = np.zeros(len(target)), 0.0
        for i in range(len(target)):
            if np.isfinite(btc[i]) and abs(target[i] - now * btc[i]) > self.BAND * self.capital:
                now = target[i] / btc[i]
            out[i] = now
        return pd.Series(out, holdings.index)


class AdvancedTrend(StrategyBuilder):
    MIN_BASKET_OBS = 1000
    MAX_BLEND_BOOST = 1.25

    def __init__(self, inp: Inputs, cfg: dict):
        super().__init__(inp, cfg)
        self.leaders = self.cfg.get("basket_leaders", {})
        self.hedge = BitcoinHedge(inp, self.capital, self.lag)

    def basket(self, net: bool = False) -> Basket:
        return self._memo(("basket", net), lambda: Basket(self.inp, self.base_active, self.sigma, self.leaders, net))

    @property
    def speeds(self) -> dict[int, pd.DataFrame]:
        """Which trend speeds each market can afford: the same cost filter as Strategy 9."""
        budget = float(self.cfg.get("rule_cost_budget_sr", 0.15))
        return self._memo("speeds", lambda: {n: self.rule_ok(n, budget) for n in RULES})

    @property
    def multiplier(self) -> pd.DataFrame:
        code = sum(self.speeds[n].astype(int) * (1 << i) for i, n in enumerate(RULES))
        return self._memo("fdm", lambda: self.fdm({n: self.forecast(n) for n in RULES}, code))

    def _combine(self, forecasts: dict[int, pd.DataFrame]) -> pd.DataFrame:
        total = sum(forecasts[n].where(self.speeds[n]).fillna(0.0) for n in RULES)
        count = sum(self.speeds[n].astype(int) for n in RULES)
        return total / count.replace(0, np.nan) * self.multiplier

    def own_trend(self, p: TrendParams) -> pd.DataFrame:
        if p.taper_peak is None:
            return self._memo("own", lambda: self._combine({n: self.forecast(n) for n in RULES}).clip(-self.cap, self.cap))
        uncapped = self._memo("own uncapped", lambda: self._combine({n: self.raw(n).mul(self.scalar(n), axis=0) for n in RULES}))
        return Taper(p.alpha, self.cap, self.min_pooled)(uncapped)

    def class_trend(self, p: TrendParams) -> pd.DataFrame:
        """The forecast of the market's asset class, using only the speeds that market can afford."""
        cap = self.cap if p.taper_peak is None else None

        def build():
            per_speed = {}
            for n in RULES:
                wide = self.basket(p.basket_net).forecast(n, cap, self.MIN_BASKET_OBS)[self.inp.classes]
                per_speed[n] = wide.set_axis(self.inp.price.columns, axis=1)
            return self._combine(per_speed)

        combined = self._memo(("class", cap, p.basket_net), build)
        return combined.clip(-self.cap, self.cap) if p.taper_peak is None else Taper(p.alpha, self.cap, self.min_pooled)(combined)

    def final_forecast(self, p: TrendParams) -> pd.DataFrame:
        if p.coin_weight >= 1:
            return self.own_trend(p)
        mix = p.coin_weight * self.own_trend(p) + (1 - p.coin_weight) * self.class_trend(p)
        boost = Forecaster.pooled_scalar(mix, 1.0, self.min_pooled).clip(1.0, self.MAX_BLEND_BOOST)
        return mix.mul(boost, axis=0).clip(-self.cap, self.cap)

    def capped_target(self, forecast: pd.DataFrame, active: pd.DataFrame, limit: float) -> Targets:
        """Strategy 9's sizing, but a class with only one or two markets cannot put all its risk on them."""
        if limit >= 1:
            return self.portfolio_target(forecast, active)
        weigh = lambda on: Weighting.with_groups(on, self.inp.classes, self.groups).clip(upper=limit)
        w = weigh(active)
        idm = self.idm(forecast.where(active), w)
        base = self.unit_position(w, idm)
        ok = active & self.tradeable(base)
        w = weigh(ok)
        base = self.unit_position(w, idm)
        return Targets((forecast / 10 * base).where(ok), base.where(ok), w, idm)

    def hold(self, target: pd.DataFrame, base_pos: pd.DataFrame | None, buffer: bool, F: float | None = None) -> pd.DataFrame:
        """Skips orders below the exchange minimum. Closing a position completely is always allowed."""
        wanted = super().hold(target, base_pos, buffer, F)
        if not self.cfg.get("skip_small_orders", False):
            return wanted
        want, price = wanted.to_numpy(), self.inp.npx.ffill().shift(self.lag).fillna(0.0).to_numpy()
        out, now = np.zeros_like(want), np.zeros(want.shape[1])
        for i in range(len(want)):
            small = (np.abs(want[i] - now) * price[i] < self.min_notional) & (want[i] != 0)
            now = np.where(small, now, want[i])
            out[i] = now
        return pd.DataFrame(out, wanted.index, wanted.columns)

    def run(self, p: TrendParams = TrendParams()) -> Result:
        count = sum(self.speeds[n].astype(int) for n in RULES)
        t = self.capped_target(self.final_forecast(p), self.base_active & (count > 0), p.max_weight)
        hold = self.hold(t.target, t.base, buffer=True, F=p.buffer)
        turnover_of = hold
        if p.btc_hedge and self.hedge.active:
            hold = hold.assign(BTC=hold["BTC"] + self.hedge.position(hold, p.btc_hedge))
        pnl = self.ledger.pnl(hold)
        daily = (pnl["price"] + pnl["funding"] + pnl["cost"]).sum(axis=1) / self.capital
        daily = daily[(hold.abs().sum(axis=1).shift(1) > 0).cummax()]
        gross = (hold.abs() * self.ledger.mark(hold)).fillna(0.0) / self.capital
        parts = pd.DataFrame({k: pnl[k].sum(axis=1) for k in ("price", "funding", "cost")}).reindex(daily.index) / self.capital
        turnover = self.position_turnover(turnover_of.loc[daily.index[0]:], t.base.loc[daily.index[0]:])
        return Result(p.name, hold, pnl, daily, {"turnover": turnover}, None,
                      {"parts": parts, "gross": gross.sum(axis=1), "largest": gross.max(axis=1), "weights": t.weights, "idm": t.idm})


class Score:
    """The numbers used to judge every version, after fees, spread, slippage and funding."""

    @classmethod
    def of(cls, r: pd.Series) -> dict:
        m = Performance.metrics(r)
        month = r.resample("MS").sum()
        return {"return": m["ann_return"], "vol": m["ann_vol"], "sharpe": m["sharpe"],
                "calmar": m["ann_return"] / -m["max_drawdown"], "avg_dd": m["avg_drawdown"], "max_dd": m["max_drawdown"],
                "monthly_skew": month.skew(), "years": len(r) / DAYS}
