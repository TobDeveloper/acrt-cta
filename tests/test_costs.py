import numpy as np
import pandas as pd
import pytest

from acrt.costs import EWMAC_TURNOVER, CostTable, FeeModel, OrderBook
from acrt.sources.hyperliquid import WeightBudget


@pytest.mark.parametrize("scale,growth,total", [
    ("0", False, 1), ("0.5", False, 1.5), ("1", False, 2), ("3", False, 6),
    ("0", True, 0.1), ("0.5", True, 0.15), ("1", True, 0.2), ("3.01", True, 0.602)])
def test_fee_multiplier_matches_docs(scale, growth, total):
    assert FeeModel.multiplier(scale, growth) == pytest.approx(total)


def test_trade_xyz_documented_rates():
    assert 0.00045 * FeeModel.multiplier(1, False) == pytest.approx(0.0009)
    assert 0.00015 * FeeModel.multiplier(1, True) == pytest.approx(0.00003)


def test_parse_book_either_side_order():
    book = {"levels": [[{"px": "101", "sz": "1", "n": 1}, {"px": "102", "sz": "2", "n": 1}],
                       [{"px": "100", "sz": "1", "n": 1}, {"px": "99", "sz": "3", "n": 1}]]}
    ob = OrderBook.parse(book)
    assert ob.bids[0][0] == 100 and ob.asks[0][0] == 101
    assert ob.stats([50])["spread_bps"] == pytest.approx(1 / 100.5 * 1e4)


def test_impact_walk_and_thin_book():
    asks = [(101.0, 1.0), (102.0, 1.0)]
    assert OrderBook.walk(asks, 100.0, 101.0) == pytest.approx(100)
    assert OrderBook.walk(asks, 100.0, 203.0) == pytest.approx((203 / 2 / 100 - 1) * 1e4)
    assert np.isnan(OrderBook.walk(asks, 100.0, 1e6))


def test_weights_and_budget():
    w = WeightBudget.weight
    assert w("l2Book") == 2 and w("meta") == 20 and w("fundingHistory", 500) == 45 and w("candleSnapshot", 1300) == 41
    t, slept = [0.0], []
    b = WeightBudget(cap=100, clock=lambda: t[0], sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)))
    for _ in range(5):
        b.wait_for(20)
        b.add(20)
    b.wait_for(20)
    assert slept and t[0] >= 60


def test_cost_table_and_speed_limit():
    u = pd.DataFrame({"instrument": ["BTC", "TSLA"], "asset_class": ["crypto", "equity"], "hl_coin": ["BTC", "xyz:TSLA"]})
    specs = pd.DataFrame({"market": ["BTC", "xyz:TSLA"], "dex": ["", "xyz"], "delisted": [False, False],
                          "max_leverage": [40, 10], "margin_table_id": [40, 10], "only_isolated": [False, True],
                          "margin_mode": ["", "noCross"], "sz_decimals": [5, 3], "growth_mode": [False, False],
                          "fee_multiplier": [1.0, 2.0], "fee_scale_source": ["native dex", "perpDexs.deployerFeeScale"],
                          "impact_bid": [np.nan, 99.0], "impact_ask": [np.nan, 101.0], "mid_px": [60000, 100.0],
                          "oi_cap": ["", "1000000"], "day_ntl_vlm_usd": [1e9, 1e8], "open_interest_usd": [1e9, 1e7]})
    fees = {"schedule_taker": 0.00045, "schedule_maker": 0.00015, "your_taker": 0.00045, "your_maker": 0.00015}
    spreads = pd.DataFrame({"time_utc": "2026-11-27 00:00:00+00:00", "market": ["BTC"] * 30, "spread_bps": 1.0,
                            "impact_bps_100000": 2.0})
    rng = np.random.default_rng(0)
    idx = pd.date_range("2025-01-01", periods=400, freq="D", tz="UTC")
    rets = pd.DataFrame({"BTC": rng.normal(0, 0.03, 400), "TSLA": rng.normal(0, 0.03, 400)}, index=idx)
    t = CostTable({"costs": {}}).build(u, specs, fees, spreads, rets).set_index("instrument")
    assert t.loc["BTC", "cost_per_trade_taker"] == pytest.approx(0.00045 + 0.5e-4)
    assert t.loc["BTC", "impact_bps_100000"] == pytest.approx(2.0)
    assert t.loc["TSLA", "taker_fee"] == pytest.approx(0.0009) and t.loc["TSLA", "spread_bps"] == pytest.approx(200)
    assert "conservative" in t.loc["TSLA", "spread_source"]
    vol = t.loc["BTC", "ann_vol"]
    assert 0.4 < vol < 0.75
    mt = 0.15 / (t.loc["BTC", "cost_per_trade_taker"] / vol)
    assert t.loc["BTC", "allowed_ewmac"] == " ".join(f"EWMAC{n}" for n, x in EWMAC_TURNOVER.items() if x * 365 / 256 < mt)
    assert t.loc["TSLA", "n_rules"] < t.loc["BTC", "n_rules"]


def test_spread_file_stays_readable_when_order_sizes_change(tmp_path):
    from acrt.costs import CostRecorder

    class HL:
        def l2_book(self, coin):
            return {"levels": [[{"px": "100", "sz": "5000"}], [{"px": "101", "sz": "5000"}]]}

    rec = CostRecorder(HL(), {"costs": {}}, tmp_path)
    rec.snapshot_spreads(["A", "B"], [10000, 100000], tmp_path)
    rec.snapshot_spreads(["A", "B"], [1000, 10000, 50000, 100000, 250000], tmp_path)
    rec.snapshot_spreads(["A"], [10000, 100000], tmp_path)
    df = pd.read_csv(next(tmp_path.glob("spreads_*.csv")))
    assert len(df) == 5
    assert [c for c in df.columns if c.startswith("impact")] == [f"impact_bps_{n}" for n in (1000, 10000, 50000, 100000, 250000)]
    assert df["impact_bps_1000"].notna().sum() == 2 and df["impact_bps_10000"].notna().all()
