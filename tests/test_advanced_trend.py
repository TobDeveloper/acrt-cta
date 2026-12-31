import copy
import dataclasses

import numpy as np
import pandas as pd
import pytest
from test_strategy import CFG, panel

from acrt.strategy.advanced import AdvancedTrend, Basket, Taper, TrendParams
from acrt.traded import TradedPanel

FINAL = TrendParams(taper_peak=1.75, coin_weight=0.5, max_weight=0.10)


def model(inp=None, **settings) -> AdvancedTrend:
    cfg = copy.deepcopy(CFG)
    cfg["strategy"].update(basket_leaders={"crypto": "BTC"}, **settings)
    return AdvancedTrend(inp or panel(), cfg)


def first_days(inp, n):
    cut = lambda x: x.iloc[:n] if isinstance(x, pd.DataFrame) and len(x) == len(inp.price) else x
    return dataclasses.replace(inp, **{f.name: cut(getattr(inp, f.name)) for f in dataclasses.fields(inp)})


def test_with_everything_switched_off_it_is_exactly_strategy_9():
    m = model()
    s9 = m.step8_strategy9()
    pd.testing.assert_frame_equal(m.run().holdings, s9.holdings)
    pd.testing.assert_series_equal(m.run().returns, s9.returns, check_names=False)


def test_taper_is_largest_at_its_peak_and_falls_by_half_when_the_trend_is_extreme():
    t = Taper(TrendParams(taper_peak=1.75).alpha, 20, 500)
    z = np.linspace(0, 5, 5001)
    assert z[t.curve(z).argmax()] == pytest.approx(1.75, abs=0.01)
    assert t.curve(3.5) / t.curve(1.75) < 0.5
    assert t.curve(-1.0) == -t.curve(1.0)


def test_tapered_forecasts_average_ten_and_never_pass_the_cap():
    wild = pd.DataFrame(np.random.default_rng(1).normal(0, 12.5, (3000, 30)))
    out = Taper(TrendParams(taper_peak=1.75).alpha, 20, 500)(wild)
    assert out.iloc[500:].abs().stack().mean() == pytest.approx(10, rel=0.03)
    assert out.abs().max().max() <= 20


def test_no_future_data_is_used():
    inp, cut = panel(), 800
    inp.cost_ref_sigma = pd.Series(0.5, inp.price.columns)
    full, part = model(inp).run(FINAL).holdings.iloc[:cut], model(first_days(inp, cut)).run(FINAL).holdings
    pd.testing.assert_frame_equal(full, part)


def test_basket_ignores_markets_that_were_not_tradable_the_day_before():
    inp = panel()
    m = model(inp)
    active = m.base_active.copy()
    active["SOL"] = False
    before = Basket(inp, active, m.sigma, {}).returns["crypto"]
    inp.ret["SOL"] = 5.0
    assert before.equals(Basket(inp, active, m.sigma, {}).returns["crypto"])


def test_the_leader_stands_in_until_the_class_has_a_tradable_market():
    inp = panel()
    m = model(inp)
    b = Basket(inp, m.base_active, m.sigma, {"crypto": "BTC"})
    early = b.returns["crypto"].iloc[:70].dropna()
    pd.testing.assert_series_equal(early, b.unit["BTC"].loc[early.index], check_names=False)


def test_every_coin_points_the_same_way_when_only_the_basket_counts():
    m = model()
    f = m.final_forecast(TrendParams(coin_weight=0.0))[["BTC", "ETH"]].dropna()
    same = pd.concat([m.speeds[n]["BTC"] == m.speeds[n]["ETH"] for n in m.speeds], axis=1).all(axis=1).reindex(f.index)
    assert same.sum() > 100
    assert (np.sign(f["BTC"]) == np.sign(f["ETH"]))[same].all()


def test_no_market_gets_more_risk_than_the_limit():
    assert model().run(FINAL).extra["weights"].max().max() <= 0.10 + 1e-12


def test_small_orders_are_skipped_but_positions_can_always_be_closed():
    inp = panel()
    inp.eligible.iloc[900:, 0] = False
    m = model(inp, skip_small_orders=True, min_order_notional_usd=200)
    h = m.run(FINAL).holdings
    traded = h.diff().abs() * inp.price.ffill().shift(1)
    assert not ((traded > 0) & (traded < 200 * (1 - 1e-9)) & (h != 0)).any().any()
    assert (h["BTC"].iloc[905:] == 0).all()


def test_exchange_choice_sticks_until_the_market_stops_being_tradable():
    a, b = np.array([[0], [1], [1], [0], [1]], bool), np.array([[1], [1], [1], [1], [1]], bool)
    assert TradedPanel._stick({"first": a, "second": b})[:, 0].tolist() == ["second"] * 5
    assert TradedPanel._stick({"first": ~a, "second": b})[:, 0].tolist() == ["first", "second", "second", "second", "second"]


def test_funding_is_booked_on_the_day_it_is_paid():
    day = pd.Timestamp("2024-01-02", tz="UTC")
    times = [day - pd.Timedelta(hours=8), day + pd.Timedelta(milliseconds=20), day + pd.Timedelta(hours=1)]
    out = TradedPanel.by_day(pd.DataFrame({"time_ms": [int(t.timestamp() * 1000) for t in times], "rate": [1.0, 2.0, 4.0]}))
    assert out.tolist() == [3.0, 4.0]


HEDGED = TrendParams(coin_weight=0.5, max_weight=0.10, btc_hedge=1.0)


def test_the_hedge_cancels_the_bitcoin_exposure_of_all_coins():
    m = model()
    plain = m.run(dataclasses.replace(HEDGED, btc_hedge=0.0)).holdings
    hedged = m.run(HEDGED).holdings
    price, beta = m.inp.price[m.hedge.beta.columns].ffill().shift(1), m.hedge.beta.shift(1)
    left = lambda h: (h[beta.columns] * price * beta).sum(axis=1) / m.capital
    assert left(plain).abs().max() > 0.10
    assert left(hedged).abs().max() <= m.hedge.BAND + 1e-9
    pd.testing.assert_frame_equal(plain.drop(columns="BTC"), hedged.drop(columns="BTC"))


def test_the_hedge_uses_no_future_data():
    inp, cut = panel(), 800
    inp.cost_ref_sigma = pd.Series(0.5, inp.price.columns)
    pd.testing.assert_frame_equal(model(inp).run(HEDGED).holdings.iloc[:cut], model(first_days(inp, cut)).run(HEDGED).holdings)


def test_beta_is_two_for_a_coin_that_moves_twice_as_much_as_bitcoin():
    inp = panel()
    inp.ret["ETH"] = 2 * inp.ret["BTC"]
    assert model(inp).hedge.beta["ETH"].iloc[-1] == pytest.approx(2.0, abs=0.05)


def test_the_basket_signal_contains_no_funding():
    inp, paid = panel(), panel()
    inp.funding.loc[:, :] = 0.0
    paid.funding.loc[:, :] = 0.002
    for x in (inp, paid):
        x.ret = x.price.pct_change(fill_method=None) - x.funding
    signal = lambda x, net: Basket(x, model(x).base_active, model(x).sigma, {"crypto": "BTC"}, net).index["crypto"]
    pd.testing.assert_series_equal(signal(inp, False), signal(paid, False))
    assert signal(paid, True).iloc[-1] < signal(inp, True).iloc[-1] - 1


def test_funding_is_still_part_of_the_profit():
    m = model()
    final = TrendParams(coin_weight=0.0, max_weight=0.10)
    res = m.run(final)
    held, f = res.holdings.shift(1).fillna(0), m.inp.funding.fillna(0)
    by_hand = -(held * m.inp.price.ffill().shift(1) * f).fillna(0).sum().sum()
    assert res.pnl["funding"].sum().sum() == pytest.approx(by_hand)
    assert by_hand != 0
