import datetime as dt
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from acrt.config import Settings
from acrt.http import HttpError
from acrt.io import Frames
from acrt.pipeline import DataPipeline

CONFIG = Path(__file__).resolve().parents[1] / "config"

DAY = 86_400_000
END = (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1))
DATES = pd.date_range("2013-06-01", END, freq="D")


def true_path(seed):
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(DATES)))), index=DATES)


TRUE = {"BTC": true_path(1), "ETH": true_path(2), "PEPE": true_path(3) / 1e5,
        "GOLD": true_path(4), "TSLA": true_path(5), "OPENAI": true_path(6), "LUNA": true_path(7)}


def ms(ts):
    return int(pd.Timestamp(ts).tz_localize("UTC").timestamp() * 1000)


def window(asset, start, scale=1.0, start_ms=None, end_ms=None):
    s = TRUE[asset].loc[start:] * scale
    if start_ms is not None:
        s = s[(s.index >= pd.to_datetime(start_ms, unit="ms")) & (s.index <= pd.to_datetime(end_ms, unit="ms"))]
    return s


class FakeClient:
    def __init__(self):
        self.calls = []

    def get(self, url, params=None, headers=None, retries=None):
        params = params or {}
        self.calls.append(url)
        if "coingecko" in url:
            assert headers and headers.get("x-cg-pro-api-key") == "test-key"
            if url.endswith("/ping"):
                return {"gecko_says": "ok"}
            if url.endswith("/coins/markets"):
                if params["page"] > 1:
                    return []
                return [{"id": "bitcoin", "symbol": "btc", "name": "Bitcoin", "market_cap_rank": 1},
                        {"id": "ethereum", "symbol": "eth", "name": "Ethereum", "market_cap_rank": 2},
                        {"id": "pepe", "symbol": "pepe", "name": "Pepe", "market_cap_rank": 30},
                        {"id": "fake-btc", "symbol": "btc", "name": "Fake", "market_cap_rank": 900}]
            if url.endswith("/rwas/list"):
                return [{"id": "gold", "symbol": "XAU", "name": "Gold", "asset_type": "commodity"},
                        {"id": "tesla", "symbol": "TSLA", "name": "Tesla", "asset_type": "stock"}]
            if "/coins/" in url and url.endswith("/market_chart"):
                coin = url.split("/coins/")[1].split("/")[0]
                asset, start = {"bitcoin": ("BTC", "2015-01-01"), "ethereum": ("ETH", "2016-01-01"),
                                "pepe": ("PEPE", "2023-05-01")}[coin]
                s = window(asset, start)
                pts = [[ms(d + pd.Timedelta(days=1)), v] for d, v in s.items()]
                pts.append([pts[-1][0] + 3_600_000 * 5, 1.0])
                return {"prices": pts, "market_caps": pts, "total_volumes": pts}
            if "/rwas/" in url and url.endswith("/market_chart"):
                rid = url.split("/rwas/")[1].split("/")[0]
                asset, start = {"gold": ("GOLD", "2019-09-15"), "tesla": ("TSLA", "2025-07-01")}[rid]
                pts = [[ms(d + pd.Timedelta(days=1)), v] for d, v in window(asset, start).items()]
                return {"tokenized_prices": pts, "tokenized_market_caps": pts, "tokenized_total_volumes": pts}
        if "fapi.binance.com" in url:
            if url.endswith("/exchangeInfo"):
                return {"symbols": [
                    {"symbol": "BTCUSDT", "status": "TRADING", "contractType": "PERPETUAL", "baseAsset": "BTC",
                     "quoteAsset": "USDT", "underlyingType": "COIN", "underlyingSubType": ["PoW"]},
                    {"symbol": "1000PEPEUSDT", "status": "TRADING", "contractType": "PERPETUAL", "baseAsset": "1000PEPE",
                     "quoteAsset": "USDT", "underlyingType": "COIN", "underlyingSubType": ["Meme"]},
                    {"symbol": "XAUUSDT", "status": "TRADING", "contractType": "TRADIFI_PERPETUAL", "baseAsset": "XAU",
                     "quoteAsset": "USDT", "underlyingType": "TRADFI", "underlyingSubType": ["Commodity"]},
                    {"symbol": "TSLAUSDT", "status": "TRADING", "contractType": "TRADIFI_PERPETUAL", "baseAsset": "TSLA",
                     "quoteAsset": "USDT", "underlyingType": "TRADFI", "underlyingSubType": ["Stock"]},
                    {"symbol": "THINUSDT", "status": "TRADING", "contractType": "PERPETUAL", "baseAsset": "THIN",
                     "quoteAsset": "USDT", "underlyingType": "COIN", "underlyingSubType": []},
                ]}
            if url.endswith("/ticker/24hr"):
                return [{"symbol": s, "quoteVolume": v} for s, v in
                        [("BTCUSDT", 5e9), ("1000PEPEUSDT", 3e8), ("XAUUSDT", 2e8), ("TSLAUSDT", 5e7), ("THINUSDT", 10)]]
            if url.endswith("/klines"):
                sym = params["symbol"]
                asset, start, scale = {"BTCUSDT": ("BTC", "2019-09-08", 1.0), "1000PEPEUSDT": ("PEPE", "2023-05-05", 1000.0),
                                       "XAUUSDT": ("GOLD", "2026-01-08", 1.0), "TSLAUSDT": ("TSLA", "2026-01-28", 1.0)}[sym]
                return self._klines(window(asset, start, scale, params["startTime"], params["endTime"]), params["limit"])
            if url.endswith("/fundingRate"):
                st = max(params["startTime"], ms("2026-11-01"))
                return [{"symbol": params["symbol"], "fundingTime": st + i * 8 * 3_600_000, "fundingRate": "0.0001"}
                        for i in range(9)]
        if "binance" in url:
            if url.endswith("/exchangeInfo"):
                return {"symbols": [{"symbol": "BTCUSDT", "status": "TRADING"}, {"symbol": "ETHUSDT", "status": "TRADING"}]}
            if url.endswith("/klines"):
                asset, start = {"BTCUSDT": ("BTC", "2017-08-17"), "ETHUSDT": ("ETH", "2017-08-17")}[params["symbol"]]
                return self._klines(window(asset, start, 1.0, params["startTime"], params["endTime"]), params["limit"])
        if "kucoin" in url:
            if url.endswith("/symbols"):
                return {"data": [{"symbol": "BTC-USDT", "enableTrading": True}, {"symbol": "ETH-USDT", "enableTrading": True}]}
            if url.endswith("/candles"):
                asset = params["symbol"].split("-")[0]
                s = window(asset, "2017-10-01", 1.0, params["startAt"] * 1000, params["endAt"] * 1000)
                rows = [[str(ms(d) // 1000), str(v), str(v), str(v), str(v), "1", "1"] for d, v in s.items()]
                return {"code": "200000", "data": rows[::-1][:1500]}
        raise AssertionError(f"unexpected GET {url} {params}")

    def _klines(self, s, limit):
        s = s.iloc[:limit]
        return [[ms(d), str(v), str(v), str(v), str(v), "1", ms(d) + DAY - 1] for d, v in s.items()]

    def post(self, url, json, retries=None):
        self.calls.append(json.get("type"))
        t = json["type"]
        if t == "perpDexs":
            return [None, {"name": "xyz", "fullName": "trade.xyz"}]
        if t == "perpConciseAnnotations":
            return [["xyz:TSLA", {"category": "stocks"}], ["xyz:GOLD", {"category": "commodities"}],
                    ["xyz:OPENAI", {"category": "preipo"}]]
        if t == "perpCategories":
            raise HttpError(422, url, "unknown type")
        if t == "metaAndAssetCtxs":
            if json["dex"] == "":
                names = ["BTC", "ETH", "kPEPE", "LUNA"]
                vols = [3e9, 1e9, 5e7, 0]
            else:
                names = ["xyz:TSLA", "xyz:GOLD", "xyz:OPENAI", "xyz:DEAD"]
                vols = [4e8, 6e8, 2e7, 0]
            uni = [{"name": n, "szDecimals": 2, "maxLeverage": 10, **({"isDelisted": True} if n == "LUNA" else {})}
                   for n in names]
            ctx = [{"dayNtlVlm": str(v), "markPx": "100", "openInterest": "10", "funding": "0.00001"} for v in vols]
            return [{"universe": uni}, ctx]
        if t == "candleSnapshot":
            coin, st, en = json["req"]["coin"], json["req"]["startTime"], json["req"]["endTime"]
            asset, start, scale = {"BTC": ("BTC", "2023-05-12", 1.0), "ETH": ("ETH", "2023-05-12", 1.0),
                                   "kPEPE": ("PEPE", "2023-05-12", 1000.0), "xyz:TSLA": ("TSLA", "2025-10-13", 1.0),
                                   "xyz:GOLD": ("GOLD", "2025-10-20", 1.0), "xyz:OPENAI": ("OPENAI", "2026-05-01", 1.0),
                                   "LUNA": ("LUNA", "2023-05-12", 1.0)}[coin]
            s = window(asset, start, scale, st, en)
            if coin == "LUNA":
                s = s.loc[:"2024-01-31"]
            s = s.iloc[:500]
            return [{"t": ms(d), "T": ms(d) + DAY - 1, "o": str(v), "h": str(v), "l": str(v), "c": str(v), "v": "1000000", "n": 1}
                    for d, v in s.items()]
        if t == "fundingHistory":
            st = max(json["startTime"], ms("2026-10-01"))
            st = -(-st // 3_600_000) * 3_600_000
            end = json["endTime"]
            rows = [{"coin": json["coin"], "fundingRate": "0.00001", "premium": "0", "time": st + i * 3_600_000}
                    for i in range(500) if st + i * 3_600_000 <= end]
            return rows
        raise AssertionError(f"unexpected POST {json}")

def fake_yahoo(self, ticker, start, end):
    asset = {"GC=F": "GOLD", "TSLA": "TSLA"}.get(ticker)
    if asset is None:
        return Frames.empty()
    s = TRUE[asset].loc["2014-01-01":] * 1.7
    return Frames.normalise(pd.DataFrame({"close": s[s.index.dayofweek < 5]}))


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    for name in ("settings.yaml", "aliases.yaml", "asset_class_overrides.csv", "corporate_actions.csv"):
        if (CONFIG / name).exists():
            shutil.copy(CONFIG / name, tmp_path / "config" / name)
    monkeypatch.setenv("COINGECKO_API_KEY", "test-key")
    monkeypatch.setattr("acrt.pipeline.Yahoo.daily", fake_yahoo)
    s = Settings(root=tmp_path)
    s.cfg["universe"]["venues"] = ["hyperliquid", "binance"]
    s.cfg["universe"]["min_24h_volume_usd"] = 1000
    s.ensure_dirs()
    fake = FakeClient()
    return s, DataPipeline(s, client=fake), fake


def read(path):
    return pd.read_csv(path, index_col="time_utc", parse_dates=["time_utc"])


def test_full_pipeline(sandbox):
    s, pipe, fake = sandbox
    pipe.setup_logging("test")
    u = pipe.discover().set_index("instrument")
    assert set(u.index) == {"BTC", "ETH", "PEPE", "GOLD", "TSLA", "OPENAI", "LUNA"}
    assert u.loc["LUNA", "hl_delisted"] == 1 and "delisted" in u.loc["LUNA", "notes"]
    assert u.loc["BTC", "coingecko_id"] == "bitcoin"
    assert u.loc["BTC", "binance_spot"] == "BTCUSDT" and u.loc["BTC", "kucoin_spot"] == "BTC-USDT"
    assert u.loc["PEPE", "hl_coin"] == "kPEPE" and float(u.loc["PEPE", "hl_multiplier"]) == 1000
    assert u.loc["PEPE", "binance_perp"] == "1000PEPEUSDT"
    assert u.loc["GOLD", "asset_class"] == "commodity"
    assert u.loc["GOLD", "hl_coin"] == "xyz:GOLD" and u.loc["GOLD", "binance_perp"] == "XAUUSDT"
    assert u.loc["GOLD", "coingecko_rwa_id"] == "gold" and u.loc["GOLD", "yahoo"] == "GC=F"
    assert u.loc["TSLA", "asset_class"] == "equity" and u.loc["TSLA", "coingecko_rwa_id"] == "tesla"
    assert u.loc["TSLA", "yahoo"] == "TSLA"
    assert u.loc["OPENAI", "asset_class"] == "pre_ipo" and "perp-only" in u.loc["OPENAI", "notes"]

    df = pd.read_csv(s.universe_file, dtype=str).fillna("")
    df.loc[df["instrument"] == "ETH", "include"] = "0"
    df.loc[df["instrument"] == "TSLA", "notes"] = "my note"
    df.to_csv(s.universe_file, index=False)
    u2 = pipe.discover().set_index("instrument")
    assert u2.loc["ETH", "include"] == "0" and u2.loc["TSLA", "notes"] == "my note"

    pipe.pull_prices()
    assert not (s.raw_dir / "coingecko" / "ETH.csv").exists()
    for src in ("coingecko", "binance_spot", "kucoin_spot", "binance_perp", "hyperliquid_perp"):
        assert (s.raw_dir / src / "BTC.csv").exists(), src
    hl_btc = Frames.load(s.raw_dir / "hyperliquid_perp" / "BTC.csv")
    assert hl_btc.index[0] == pd.Timestamp("2023-05-12") and hl_btc.index[-1] == pd.Timestamp(END)
    assert Frames.load(s.raw_dir / "kucoin_spot" / "BTC.csv").index[0] == pd.Timestamp("2017-10-01")
    n_calls = len(fake.calls)
    pipe.pull_prices()
    assert len(fake.calls) == n_calls

    pipe.pull_funding(only=["BTC", "GOLD"])
    assert len(pd.read_csv(s.raw_dir / "funding" / "hyperliquid" / "BTC.csv")) > 500
    pipe.pull_funding(only=["BTC"])
    assert pd.read_csv(s.raw_dir / "funding" / "hyperliquid" / "BTC.csv")["time"].is_unique

    pipe.build()
    px = read(s.panel_dir / "price_series.csv")
    assert str(px.index.tz) == "UTC"
    as_date = px.index.tz_localize(None) - pd.Timedelta(days=1)
    btc = px["BTC"].dropna()
    assert np.allclose(btc.values, TRUE["BTC"].loc[as_date[px["BTC"].notna()]].values)
    pepe = px["PEPE"].dropna()
    assert np.allclose(pepe.values / TRUE["PEPE"].loc[as_date[px["PEPE"].notna()]].values, 1000)

    gold = read(s.panel_dir / "instruments" / "GOLD.csv")
    assert gold.index[0] == pd.Timestamp("2014-01-02", tz="UTC")
    real = gold[gold["price_filled"] == 0]
    assert np.allclose(real["price"].values, TRUE["GOLD"].loc[real.index.tz_localize(None) - pd.Timedelta(days=1)].values)
    assert gold.loc[:"2019-09-01", "price_filled"].sum() > 0 and gold.loc[:"2019-09-01", "eligible"].sum() == 0

    rt, rp, fs = (read(s.panel_dir / f"{n}.csv") for n in ("total_return", "price_return", "funding_series"))
    both = fs["BTC"].notna()
    assert both.sum() > 20
    assert np.allclose(rt.loc[both, "BTC"], rp.loc[both, "BTC"] - fs.loc[both, "BTC"])
    assert np.allclose(fs.loc[both, "BTC"].iloc[1:-1], 24 * 0.00001)

    luna = read(s.panel_dir / "instruments" / "LUNA.csv")
    assert luna.index[-1] == pd.Timestamp("2024-02-01", tz="UTC") and luna["eligible"].sum() > 0

    rep = pd.read_csv(s.reports_dir / "coverage.csv").set_index("instrument")
    assert "UNDER_1Y" in rep.loc["OPENAI", "flags"]
    assert rep.loc["GOLD", "primary_source"] == "hyperliquid_perp" and bool(rep.loc["LUNA", "delisted"])
    for f in ("coverage.md", "cleaning_log.csv", "splits_applied.csv", "splices.csv"):
        assert (s.reports_dir / f).exists()
