import datetime as dt

import numpy as np
import pandas as pd
import pytest

from acrt.config import Settings
from acrt.http import HttpClient, HttpError
from acrt.sources.binance import Binance
from acrt.sources.coingecko import CoinGecko
from acrt.sources.hyperliquid import Hyperliquid
from acrt.sources.kucoin import KuCoin
from acrt.stitch import Stitcher
from acrt.universe import UniverseBuilder

DAY = 86_400_000
ST = Stitcher()


def ms(y, m, d, h=0):
    return int(dt.datetime(y, m, d, h, tzinfo=dt.timezone.utc).timestamp() * 1000)


def walk(start, n, seed):
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, n))), index=pd.date_range(start, periods=n, freq="D"))


def test_coingecko_midnight_is_previous_day_close_and_live_point_dropped():
    prices = [[ms(2024, 1, 1), 100.0], [ms(2024, 1, 2), 101.0], [ms(2024, 1, 2, 15), 999.0]]
    vols = [[ms(2024, 1, 1), 5.0], [ms(2024, 1, 2), 6.0]]
    df = CoinGecko.chart_to_frame(prices, None, vols)
    assert list(df.index.strftime("%Y-%m-%d")) == ["2023-12-31", "2024-01-01"]
    assert df["close"].tolist() == [100.0, 101.0]
    assert df["volume"].tolist() == [5.0, 6.0]


def test_coingecko_empty():
    assert CoinGecko.chart_to_frame([]).empty


@pytest.mark.parametrize("sym,expected", [
    ("BTCUSDT", ("BTC", 1.0)), ("1000PEPEUSDT", ("PEPE", 1000.0)), ("1MBABYDOGEUSDT", ("BABYDOGE", 1e6)),
    ("1000000MOGUSDT", ("MOG", 1e6)), ("1INCHUSDT", ("1INCH", 1.0)), ("XAUUSDT", ("XAU", 1.0)), ("BTCUSD_PERP", None),
])
def test_split_perp_symbol(sym, expected):
    assert Binance.split_perp_symbol(sym) == expected


def test_binance_klines_drop_open_candle():
    t0 = ms(2024, 1, 1)
    future = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000) + DAY
    rows = [[t0, "1", "2", "0.5", "1.5", "10", t0 + DAY - 1],
            [t0 + DAY, "1.5", "2", "1", "1.8", "11", t0 + 2 * DAY - 1],
            [future - DAY, "1", "1", "1", "1", "1", future]]
    df = Binance.klines_to_frame(rows)
    assert list(df.index.strftime("%Y-%m-%d")) == ["2024-01-01", "2024-01-02"]
    assert df["close"].tolist() == [1.5, 1.8]


def test_kucoin_column_order():
    rows = [[str(ms(2024, 1, 1) // 1000), "10", "12", "13", "9", "100", "1000"]]
    assert KuCoin.candles_to_frame(rows).iloc[0][["open", "close", "high", "low"]].tolist() == [10, 12, 13, 9]


def test_hl_split_coin():
    assert Hyperliquid.split_coin("BTC") == ("", "BTC", 1.0)
    assert Hyperliquid.split_coin("kPEPE") == ("", "PEPE", 1000.0)
    assert Hyperliquid.split_coin("xyz:TSLA") == ("xyz", "TSLA", 1.0)
    assert Hyperliquid.split_coin("kaito") == ("", "kaito", 1.0)


def test_hl_candles():
    t = ms(2025, 10, 13)
    rows = [{"t": t, "T": t + DAY - 1, "o": "10", "h": "11", "l": "9", "c": "10.5", "v": "3", "n": 5, "s": "xyz:TSLA", "i": "1d"}]
    df = Hyperliquid.candles_to_frame(rows)
    assert df.index[0] == pd.Timestamp("2025-10-13") and df["close"].iloc[0] == 10.5


def test_stitch_backfills_with_ratio_and_keeps_returns():
    true = walk("2020-01-01", 400, 1)
    res = ST.stitch({"coingecko": true.loc["2020-07-01":], "yahoo": true.loc[:"2020-08-15"] * 0.5}, ["coingecko", "yahoo"])
    assert len(res.frame) == len(true)
    assert np.allclose(res.frame["close"].values, true.values, rtol=1e-9)
    assert (res.frame.loc[:"2020-06-30", "source"] == "yahoo").all()
    used = [st for st in res.splices if st.source == "yahoo"][0]
    assert used.status == "used" and abs(used.ratio - 2.0) < 1e-9


def test_stitch_fills_internal_gap():
    true = walk("2021-01-01", 100, 2)
    res = ST.stitch({"coingecko": true.drop(true.index[40:45]), "binance_spot": true * 3}, ["coingecko", "binance_spot"])
    assert len(res.frame) == 100 and np.allclose(res.frame["close"].values, true.values)
    assert (res.frame["source"].iloc[40:45] == "binance_spot").all()


def test_stitch_rejects_inverted_backfill():
    true = walk("2021-01-01", 200, 3)
    res = ST.stitch({"hyperliquid_perp": true.iloc[100:], "yahoo": 1 / true}, ["hyperliquid_perp", "yahoo"])
    assert len(res.frame) == 100 and res.splices[1].status.startswith("rejected: return correlation")


def test_stitch_rejects_tiny_overlap():
    true = walk("2021-01-01", 50, 4)
    res = Stitcher(min_overlap=5).stitch({"a": true.iloc[30:], "b": true.iloc[:32]}, ["a", "b"])
    assert res.splices[1].status.startswith("rejected: only 2")


def test_stitch_weekday_backfill_against_daily_primary():
    true = walk("2019-01-01", 900, 5)
    weekday = true[true.index.dayofweek < 5]
    res = ST.stitch({"coingecko_rwa": true.loc["2021-01-01":], "yahoo": weekday * 7}, ["coingecko_rwa", "yahoo"])
    pre = res.frame.loc[:"2020-12-31"]
    assert (pre.index.dayofweek < 5).all()
    assert np.allclose(pre["close"].values, weekday.loc[:"2020-12-31"].values)


def test_stitch_priority_order_respected():
    a = walk("2022-01-01", 30, 6)
    assert (ST.stitch({"low": a * 2, "high": a}, ["high", "low"]).frame["source"] == "high").all()


def test_quality_flags():
    q = Stitcher.quality(pd.DataFrame({"close": walk("2024-01-01", 30, 7), "source": "x"}), "2024-02-05")
    assert q["days"] == 30 and q["stale_days"] == 6 and q["max_gap_days"] == 1


def test_stitch_measures_corr_even_when_nothing_to_fill():
    res = ST.stitch({"coingecko": walk("2022-01-01", 60, 8), "hyperliquid_perp": walk("2022-01-01", 60, 9)},
                    ["coingecko", "hyperliquid_perp"])
    assert res.splices[1].status == "nothing to fill" and res.splices[1].return_corr < 0.5


def test_stitch_rejects_flat_backfill():
    true = walk("2021-01-01", 200, 14)
    flat = pd.Series(113.16, index=true.index)
    flat.iloc[:50] = flat.iloc[:50] * np.repeat([1, 10], 25)
    res = ST.stitch({"hyperliquid_perp": true.iloc[150:], "yahoo": flat}, ["hyperliquid_perp", "yahoo"])
    assert len(res.frame) == 50 and res.splices[1].status == "rejected: no price movement on the overlap"


def test_brand_new_primary_still_gets_history():
    true = walk("2014-01-01", 1000, 11)
    res = Stitcher(min_overlap=5).stitch({"hyperliquid_perp": true.iloc[-2:], "yahoo": true * 1.3}, ["hyperliquid_perp", "yahoo"])
    assert len(res.frame) == 1000 and np.allclose(res.frame["close"].values, true.values)
    assert res.splices[1].status.startswith("used (short overlap")


def test_same_clock_sources_need_higher_correlation():
    true, other = walk("2024-01-01", 300, 12), walk("2024-01-01", 300, 13)
    mixed = np.exp(0.5 * np.log(true) + 0.5 * np.log(other))
    res = ST.stitch({"hyperliquid_perp": true.iloc[100:], "kucoin_spot": mixed}, ["hyperliquid_perp", "kucoin_spot"])
    assert res.splices[1].status.startswith("rejected: return correlation")
    res2 = ST.stitch({"hyperliquid_perp": true.iloc[100:], "yahoo": mixed}, ["hyperliquid_perp", "yahoo"])
    assert res2.splices[1].status == "used"


class Resp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._payload, self.headers, self.text = status, payload, headers or {}, str(payload)

    def json(self):
        return self._payload


def test_client_retries_then_succeeds(monkeypatch):
    seq = [Resp(429, headers={"Retry-After": "0"}), Resp(502), Resp(200, {"ok": 1})]
    c = HttpClient()
    monkeypatch.setattr(c.session, "request", lambda *a, **k: seq.pop(0))
    monkeypatch.setattr("acrt.http.time.sleep", lambda s: None)
    assert c.get("https://x.test/a") == {"ok": 1}


def test_client_raises_on_client_error(monkeypatch):
    c = HttpClient()
    monkeypatch.setattr(c.session, "request", lambda *a, **k: Resp(400, {"msg": "Invalid symbol"}))
    with pytest.raises(HttpError) as e:
        c.get("https://x.test/a")
    assert e.value.status == 400


def test_client_retry_override(monkeypatch):
    calls = []
    c = HttpClient(max_retries=6)
    monkeypatch.setattr(c.session, "request", lambda *a, **k: calls.append(1) or Resp(500))
    monkeypatch.setattr("acrt.http.time.sleep", lambda s: None)
    with pytest.raises(HttpError):
        c.post("https://x.test/info", json={}, retries=1)
    assert len(calls) == 1


def test_blocked_binance_does_not_stop_discovery(tmp_path):
    class HL:
        def dex_names(self): return [""]
        def categories(self): return {}
        def markets(self, dex): return [{"coin": "BTC", "volume_24h_usd": 1e9, "open_interest_usd": 1e8, "max_leverage": 40}]

    class BlockedBinance:
        def perp_markets(self): raise HttpError(451, "https://fapi.binance.com/fapi/v1/exchangeInfo", "restricted")

    s = Settings(root=tmp_path)
    s.cfg = {"universe": {"venues": ["hyperliquid", "binance"], "hyperliquid_dexes": "all"}}
    assert list(UniverseBuilder(s, HL(), BlockedBinance()).collect_markets()["market"]) == ["BTC"]
