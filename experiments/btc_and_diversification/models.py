from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from acrt.strategy.advanced import AdvancedTrend, TrendParams
from acrt.strategy.engine import Inputs
from acrt.strategy.steps import Result


def beta_to_btc(inp: Inputs, span: int = 90, low: float = 0.0, high: float = 3.0) -> pd.DataFrame:
    """How many % a coin usually moves when Bitcoin moves 1%. Past days only; new coins start at 1."""
    btc = inp.ret["BTC"]
    moves = inp.ret.clip(-0.5, 0.5)
    cov = moves.mul(btc, axis=0).ewm(span=span, min_periods=30).mean() - moves.ewm(span=span, min_periods=30).mean().mul(
        btc.ewm(span=span, min_periods=30).mean(), axis=0)
    beta = cov.div(btc.ewm(span=span, min_periods=30).var(), axis=0)
    beta = beta.clip(low, high).fillna(1.0)
    beta.loc[:, (inp.classes != "crypto").to_numpy()] = 0.0
    return beta


class HedgedTrend:
    """Idea 1: the same trend positions, plus one Bitcoin position that cancels the portfolio's Bitcoin exposure."""

    def __init__(self, model: AdvancedTrend, share: float = 1.0, band: float = 0.05):
        self.model, self.share, self.band = model, share, band
        self.beta = beta_to_btc(model.inp)

    def run(self, p: TrendParams) -> Result:
        m, inp = self.model, self.model.inp
        plain = m.run(p)
        dollars = plain.holdings * m.ledger.mark(plain.holdings)
        exposure = (dollars * self.beta.shift(1)).drop(columns="BTC").sum(axis=1) + dollars["BTC"]
        target = (-self.share * exposure).to_numpy()
        price, hedge, now = inp.price["BTC"].ffill().to_numpy(), np.zeros(len(target)), 0.0
        for i, wanted in enumerate(target):
            if np.isfinite(price[i]) and abs(wanted - now * price[i]) > self.band * m.capital:
                now = wanted / price[i]
            hedge[i] = now
        holdings = plain.holdings.copy()
        holdings["BTC"] = holdings["BTC"] + hedge
        pnl = m.ledger.pnl(holdings)
        daily = (pnl["price"] + pnl["funding"] + pnl["cost"]).sum(axis=1).reindex(plain.returns.index) / m.capital
        return Result(p.name, holdings, pnl, daily, {}, None, {"hedge": pd.Series(hedge, holdings.index) * inp.price["BTC"] / m.capital})


def against_btc(inp: Inputs, ratio: bool = False) -> Inputs:
    """Idea 2: every coin becomes a pair, long the coin and short Bitcoin. Its price rises only if it beats Bitcoin.

    ratio=False uses beta x Bitcoin, ratio=True uses equal dollars (the coin / BTC price ratio).
    The pair pays both fundings, and its cost includes trading the Bitcoin side. Other classes are unchanged."""
    beta = beta_to_btc(inp)
    if ratio:
        beta = beta.where(beta == 0, 1.0)
    beta["BTC"] = 0.0
    size = beta.shift(1).fillna(0.0)
    move = inp.price.pct_change(fill_method=None)
    funding = inp.funding.sub(size.mul(inp.funding["BTC"].fillna(0.0), axis=0).where(size != 0, 0.0))
    pair_move = move.sub(size.mul(move["BTC"], axis=0))
    start = inp.price.bfill().iloc[0]
    pair_price = (pair_move * inp.price.shift(1)).fillna(0.0).cumsum().add(start, axis=1).where(inp.price.notna())
    extra = beta.where(inp.eligible).mean().fillna(0.0) * inp.cost["BTC"]
    return replace(inp, price=pair_price, notional=inp.price, funding=funding, ret=pair_move - funding.fillna(0.0), cost=inp.cost + extra,
                   fee=inp.fee + extra, cost_ref_sigma=inp.cost_ref_sigma)


class SignalOnly(AdvancedTrend):
    """Idea 2b: the trend is judged against Bitcoin, but the coin is traded alone, without a Bitcoin leg."""

    def __init__(self, inp: Inputs, cfg: dict):
        super().__init__(inp, cfg)
        self.judge = AdvancedTrend(against_btc(inp), cfg)

    def final_forecast(self, p: TrendParams) -> pd.DataFrame:
        return self.judge.final_forecast(p)


TYPICAL_COST = {"equity": 0.0003, "commodity": 0.0004, "fx": 0.0002, "bonds": 0.0003}    # close to today's perps on such markets


def wider_universe(settings, inp: Inputs) -> Inputs:
    """What if stock indices, commodities, currencies and bonds had been tradable since 2020, as perps?

    Prices are net of financing, as in a future: stock indices pay the US overnight rate minus 1.5% dividends,
    bond funds pay the overnight rate, the rest are futures or currency prices already. Broad markets only. Single stocks are left out: those with perps today are the winners of the past."""
    extra = {"SP500": "equity", "NASDAQ100": "equity", "JP225": "equity", "EQ_DAX": "equity", "EQ_FTSE": "equity", "EQ_HSI": "equity",
             "EQ_TWII": "equity", "GOLD_commodity": "commodity", "SILVER_commodity": "commodity", "COPPER": "commodity", "PLATINUM": "commodity",
             "BRENT": "commodity", "WTI": "commodity", "NATGAS": "commodity", "AG_CORN": "commodity", "AG_WHEAT": "commodity",
             "AG_SOY": "commodity", "AG_SUGAR": "commodity", "EUR_fx": "fx", "GBP": "fx", "JPY": "fx", "FX_AUD": "fx", "FX_CAD": "fx",
             "FX_CHF": "fx", "FX_NZD": "fx", "FX_MXN": "fx", "BOND_IEI": "bonds", "BOND_IEF": "bonds", "BOND_TLT": "bonds"}
    full = pd.read_csv(settings.panel_dir / "price_series.csv", index_col="time_utc", parse_dates=["time_utc"])
    names = [c for c in extra if c in full]
    coins = list(inp.classes.index[inp.classes == "crypto"])
    price = full[names].reindex(inp.price.index)
    rate = pd.read_csv(settings.root / "../ACRT-Carry/data/raw/rates/interest.csv", index_col="date", parse_dates=["date"])["fed_funds"].dropna()
    rate.index = rate.index.tz_localize("UTC") + pd.Timedelta(days=2)
    rate = rate.reindex(rate.index.union(price.index)).ffill().reindex(price.index).fillna(0.0)
    paid = pd.DataFrame({c: {"equity": rate - 0.015, "bonds": rate}.get(extra[c], rate * 0) / 365 for c in names})
    net = price.pct_change(fill_method=None) - paid
    net_price = (net * price.shift(1)).fillna(0.0).cumsum().add(price.bfill().iloc[0], axis=1).where(price.notna())
    real = price.diff().ne(0) & price.notna()
    eligible = price.notna() & (real.cumsum() >= 60)
    typical = pd.Series({c: TYPICAL_COST[extra[c]] for c in names})
    zero = price * 0.0
    join = lambda a, b: pd.concat([a[coins], b], axis=1)
    series = lambda a, b: pd.concat([a.reindex(coins), b])
    out = replace(inp, price=join(inp.price, net_price), notional=join(inp.price, price), funding=join(inp.funding, zero),
                  ret=join(inp.ret, net), eligible=join(inp.eligible, eligible).astype(bool),
                  classes=series(inp.classes, pd.Series({c: extra[c] for c in names})), cost=series(inp.cost, typical),
                  step=series(inp.step, pd.Series(np.nan, names)), max_leverage=series(inp.max_leverage, pd.Series(20.0, names)),
                  fee=series(inp.fee, typical * 0.7), half_spread=series(inp.half_spread, typical * 0.3),
                  impact_curve=inp.impact_curve.reindex(coins).reindex(coins + names), adv30=inp.adv30.reindex(columns=coins + names),
                  ref_adv=inp.ref_adv.reindex(coins + names), cost_ref_sigma=None, categories=None)
    return out
