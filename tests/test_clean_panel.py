import math

import numpy as np
import pandas as pd
import pytest

from acrt.clean import SourceCleaner
from acrt.panel import PanelBuilder

PANEL = PanelBuilder({"max_ffill_days": 4, "min_perp_age_days": 14, "min_adv30_usd": 1e6, "min_history_days": 60})


def walk(start, n, seed, vol=0.02):
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, vol, n))), index=pd.date_range(start, periods=n, freq="D"))


def frame(s, volume=None):
    d = pd.DataFrame({"close": s})
    if volume is not None:
        d["volume"] = volume
    return d


def cleaner(**kw):
    return SourceCleaner({"spike_k_checked": 4, "spike_k_single": 8, **kw})


def test_nice_factor():
    nf = SourceCleaner.nice_factor
    assert nf(8.04) == 8 and nf(9.97) == 10 and nf(0.101) == 0.1 and nf(7.0) is None


def test_split_detected_against_yahoo_and_adjusted():
    true = walk("2025-06-01", 200, 1)
    split_day = true.index[120]
    token = true.copy()
    token[token.index < split_day] *= 10
    frames = {"coingecko_rwa": frame(token), "yahoo": frame(true[true.index.dayofweek < 5])}
    c = cleaner()
    events = c.detect_splits(frames, "NFLX")
    assert len(events) == 1 and events[0]["factor"] == 10 and events[0]["date"] == split_day
    frames = c.apply_splits(frames, events, "NFLX")
    assert np.allclose(frames["coingecko_rwa"]["close"].values, true.values)
    assert c.log[0]["action"] == "split_adjust"


def test_pending_split_yahoo_pre_adjusted():
    true = walk("2026-01-01", 150, 2)
    split_day = true.index[140]
    perp = true.copy()
    perp[perp.index < split_day] *= 8
    frames = {"hyperliquid_perp": frame(perp), "yahoo": frame(true.iloc[:135])}
    c = cleaner()
    events = c.detect_splits(frames, "SNDK")
    assert len(events) == 1 and events[0]["factor"] == 8 and events[0]["date"] == split_day
    assert np.allclose(c.apply_splits(frames, events, "SNDK")["hyperliquid_perp"]["close"].values, true.values)


def test_real_big_move_is_not_a_split():
    true = walk("2026-01-01", 100, 3)
    true.iloc[60:] *= 2.63
    assert cleaner().detect_splits({"coingecko_rwa": frame(true), "yahoo": frame(true[true.index.dayofweek < 5])}, "MRNA") == []


def test_source_without_the_jump_is_left_alone():
    true = walk("2025-06-01", 200, 4)
    token = true.copy()
    token[token.index < true.index[100]] *= 10
    perp_after = true.loc[true.index[150]:]
    frames = {"coingecko_rwa": frame(token), "hyperliquid_perp": frame(perp_after),
              "yahoo": frame(true[true.index.dayofweek < 5])}
    c = cleaner()
    frames = c.apply_splits(frames, c.detect_splits(frames, "X"), "X")
    assert np.allclose(frames["hyperliquid_perp"]["close"].values, perp_after.values)


def test_yahoo_fx_shifted_one_day_earlier():
    y = frame(walk("2025-01-01", 10, 5))
    assert cleaner().apply_conventions({"yahoo": y}, "EURUSD=X", "EUR")["yahoo"].index[0] == pd.Timestamp("2024-12-31")
    assert cleaner().apply_conventions({"yahoo": y}, "TSLA", "TSLA")["yahoo"].index[0] == pd.Timestamp("2025-01-01")


def test_trim_illiquid_start():
    s = walk("2021-01-01", 120, 6)
    vol = pd.Series(1e4, index=s.index)
    vol.iloc[50:] = 5e6
    c = cleaner(min_spot_volume_usd=1e6, burn_in_days=7)
    first = c.trim_illiquid_start({"coingecko": frame(s, vol)}, "SHIB")["coingecko"].index[0]
    assert s.index[50] <= first <= s.index[60] and c.log[0]["action"] == "trim_start"


def test_trim_drops_never_liquid_source():
    s = walk("2021-01-01", 60, 7)
    out = cleaner(min_spot_volume_usd=1e6).trim_illiquid_start({"kucoin_spot": frame(s, pd.Series(1.0, index=s.index))}, "X")
    assert out["kucoin_spot"].empty


def test_spike_removed_when_peer_disagrees():
    true = walk("2024-01-01", 200, 8)
    bad = true.copy()
    bad.iloc[100] *= 3.0
    c = cleaner()
    out = c.repair_spikes({"hyperliquid_perp": bad, "coingecko": true}, 0.2, "X")
    assert true.index[100] not in out["hyperliquid_perp"].index and len(out["coingecko"]) == 200
    assert c.log[0]["action"] == "spike_removed"


def test_spike_kept_when_peer_confirms():
    true = walk("2024-01-01", 200, 9)
    true.iloc[100] *= 3.0
    assert len(cleaner().repair_spikes({"hyperliquid_perp": true, "coingecko": true * 1.01}, 0.2, "X")["hyperliquid_perp"]) == 200


def test_single_source_spike_interpolated_only_if_extreme():
    s = walk("2024-01-01", 200, 10)
    s2 = s.copy()
    s2.iloc[100] *= 4.0
    c = cleaner()
    fixed = c.repair_spikes({"coingecko": s2}, 0.2, "X")["coingecko"].iloc[100]
    assert abs(math.log(fixed / s.iloc[100])) < 0.05 and c.log[0]["action"] == "spike_interpolated"
    s3 = s.copy()
    s3.iloc[100] *= 1.10
    assert len(cleaner().repair_spikes({"coingecko": s3}, 0.2, "X")["coingecko"]) == 200


def test_funding_window_assignment():
    t = pd.to_datetime(["2026-11-25 00:00:00.076", "2026-11-25 01:00:00.050", "2026-11-25 23:00:00.010",
                        "2026-11-26 00:00:00.090"])
    w = PanelBuilder.funding_by_window(pd.DataFrame({"funding_rate": [1.0, 2.0, 3.0, 4.0]}, index=t))
    assert w.loc[pd.Timestamp("2026-11-25", tz="UTC")] == 1.0
    assert w.loc[pd.Timestamp("2026-11-26", tz="UTC")] == 2.0 + 3.0 + 4.0


def test_panel_timestamps_returns_and_eligibility():
    days = pd.date_range("2026-01-01", periods=120, freq="D")
    price = pd.DataFrame({"close": np.linspace(100, 219, 120), "source": "hyperliquid_perp"}, index=days)
    perp = pd.DataFrame({"close": price["close"], "volume": 1e5}, index=days)
    ev = pd.DataFrame({"funding_rate": 0.001}, index=pd.date_range("2026-01-02", periods=120, freq="D"))
    pan = PANEL.build(price, perp, ev)
    assert pan.index[0] == pd.Timestamp("2026-01-02", tz="UTC")
    p_prev, p = pan["price"].iloc[9], pan["price"].iloc[10]
    assert math.isclose(pan["ret_price"].iloc[10], p / p_prev - 1)
    assert math.isclose(pan["ret_total"].iloc[10], p / p_prev - 1 - 0.001)
    assert pan["funding"].iloc[10] == pytest.approx(0.001)
    assert pan.index[pan["eligible"] == 1][0] == pan.index[59]


def test_panel_backfill_era_not_tradable_and_weekend_fill():
    days = pd.date_range("2025-01-01", periods=100, freq="D")
    weekdays = days[days.dayofweek < 5]
    hist = pd.DataFrame({"close": 50.0, "source": "yahoo"}, index=weekdays[weekdays < pd.Timestamp("2025-03-01")])
    live = pd.DataFrame({"close": 60.0, "source": "hyperliquid_perp"}, index=days[days >= pd.Timestamp("2025-03-01")])
    pan = PANEL.build(pd.concat([hist, live]), pd.DataFrame({"close": 60.0, "volume": 1e6}, index=live.index), None)
    pre = pan.loc[: pd.Timestamp("2025-03-01", tz="UTC")]
    assert pre["perp_listed"].sum() == 0 and pre["eligible"].sum() == 0
    assert pre["price_filled"].sum() > 0 and (pre.loc[pre["price_filled"] == 1, "ret_price"] == 0).all()
    assert pan["funding_known"].sum() == 0 and (pan["ret_total"].dropna() == pan["ret_price"].dropna()).all()


def test_panel_no_ffill_across_long_gap_and_ends_at_last_obs():
    days = pd.date_range("2025-01-01", periods=40, freq="D")
    pan = PANEL.build(pd.DataFrame({"close": 10.0, "source": "coingecko"}, index=days.delete(range(10, 20))), None, None)
    assert pan.loc[pd.Timestamp("2025-01-16", tz="UTC"):pd.Timestamp("2025-01-21", tz="UTC"), "price"].isna().all()
    assert pan.index[-1] == PanelBuilder.to_utc_midnight(pd.DatetimeIndex([days[-1]]))[0]
