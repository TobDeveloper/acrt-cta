from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Settings

log = logging.getLogger("acrt")


class TradedPanel:
    """Daily panel of what could really be traded: a market counts only on days when a liquid perp existed.

    Hyperliquid comes first. Before it existed, or when it does not list a market, Bybit or Binance is used with
    the funding that exchange really charged. Prices stay the cleaned series of data/panel, on one 00:00 UTC clock."""

    def __init__(self, settings: Settings):
        self.s, self.cfg = settings, settings.section("traded_panel")
        self.src, self.out = settings.panel_dir, settings.data_dir / "panel_traded"
        self.venues = (settings.root / self.cfg["venue_data"]).resolve()

    def _panel(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.src / f"{name}.csv", index_col="time_utc", parse_dates=["time_utc"])

    def universe(self) -> pd.Series:
        """Asset class of every market kept. Inverse, leveraged and volatility products would distort a trend basket."""
        u = pd.read_csv(self.s.universe_file, dtype=str).set_index("instrument")
        u = u[u["include"].isin(["1", "1.0", "True", "true"])]
        cls = u["asset_class"].replace(self.cfg["class_map"])
        return cls[cls.isin(self.cfg["classes"]) & ~cls.index.isin(self.cfg["exclude"])]

    @staticmethod
    def by_day(events: pd.DataFrame) -> pd.Series:
        times = pd.to_datetime(events["time_ms"], unit="ms", utc=True).dt.round("1min").dt.ceil("1D")
        return events["rate"].astype(float).groupby(times.to_numpy()).sum(min_count=1)

    def _same_asset(self, close: pd.Series, ours: pd.Series) -> pd.Series | None:
        """Rejects another asset hiding behind the same ticker; returns the days on which both prices agree."""
        both = pd.concat([close, ours], axis=1).dropna()
        if len(both) < self.cfg["min_match_days"]:
            return None
        ratio = both.iloc[:, 0] / both.iloc[:, 1]
        scaled = close / 10.0 ** round(np.log10(ratio.median()))
        level = (scaled / ours - 1).abs()
        moves = both.pct_change().corr().iloc[0, 1]
        return level < 2 * self.cfg["max_price_gap"] if level.median() < self.cfg["max_price_gap"] and moves > self.cfg["min_match_corr"] else None

    def _split(self, price: pd.DataFrame) -> pd.DataFrame:
        """Rescales prices from before a stock split, unless the cleaning step has already done it."""
        for code, (day, factor) in self.cfg["splits"].items():
            day = pd.Timestamp(day, tz="UTC")
            jump = price[code].pct_change(fill_method=None).get(day, np.nan) + 1
            if abs(jump * factor - 1) < 0.2:
                price.loc[price.index < day, code] /= factor
        return price

    @staticmethod
    def _stick(ok: dict[str, np.ndarray]) -> np.ndarray:
        """Stays on an exchange while the market is tradable there, so positions do not hop between exchanges."""
        names, cube = list(ok), np.stack(list(ok.values()))
        out, now, every = np.full(cube.shape[1:], "", dtype=object), np.full(cube.shape[2], -1), np.arange(cube.shape[2])
        for t in range(cube.shape[1]):
            first = np.where(cube[:, t].any(0), cube[:, t].argmax(0), -1)
            now = np.where((now >= 0) & cube[np.maximum(now, 0), t, every], now, first)
            out[t] = np.array(names + [""], dtype=object)[now]
        return out

    def _venue(self, venue: str, price: pd.DataFrame, live: pd.DataFrame) -> dict[str, pd.DataFrame]:
        funding, volume, ok = {}, {}, {}
        folder = self.venues / venue
        for code in price.columns:
            paths = [folder / kind / f"{code}.csv" for kind in ("funding", "daily")]
            if not all(p.exists() for p in paths):
                continue
            events, daily = map(pd.read_csv, paths)
            daily.index = pd.to_datetime(daily["time_ms"], unit="ms", utc=True) + pd.Timedelta(days=1)
            daily = daily[~daily.index.duplicated() & (daily["volume_usd"] > 0)].reindex(price.index)
            overlap = price[code].where(live[code]) if live[code].sum() >= self.cfg["min_match_days"] else price[code]
            agrees = self._same_asset(daily["close"], overlap)
            if agrees is None:
                continue
            agrees = (daily["close"] / price[code]).pipe(lambda r: (r / r.rolling(30, min_periods=1).median() - 1).abs()) < 2 * self.cfg["max_price_gap"]
            funding[code] = self.by_day(events).reindex(price.index)
            volume[code] = daily["volume_usd"].rolling(30, min_periods=1).mean()
            age = daily["close"].notna().cumsum()
            ok[code] = (agrees & funding[code].notna() & (age >= self.cfg["min_age_days"]) & (volume[code] >= self.cfg["min_volume_usd"])
                        & (price[code].notna().cumsum() >= self.cfg["min_history_days"]))
        wide = lambda x, fill: pd.DataFrame(x, index=price.index).reindex(columns=price.columns).fillna(fill)
        return {"funding": wide(funding, np.nan), "volume": wide(volume, np.nan), "ok": pd.DataFrame(ok, index=price.index).reindex(columns=price.columns, fill_value=False)}

    @staticmethod
    def last_complete_day(eligible: pd.DataFrame) -> pd.Timestamp:
        """The newest day is often half-filled because some markets are downloaded later than others."""
        count = eligible.sum(axis=1)
        return count.index[count >= 0.9 * count.rolling(7, min_periods=1).max()][-1]

    def build(self) -> Path:
        classes = self.universe()
        price = self._panel("price_series")
        classes = classes[classes.index.isin(price.columns)]
        cols = list(classes.index)
        price = self._split(price[cols].copy())
        funding, volume = self._panel("funding_series")[cols], self._panel("adv30_usd").reindex(index=price.index, columns=cols)
        ok = self._panel("eligible")[cols].fillna(0).astype(bool) & funding.notna()
        live = funding.notna()
        found = {v: self._venue(v, price, live) for v in self.cfg["venue_order"]}
        used = pd.DataFrame(self._stick({"hyperliquid": ok.to_numpy(), **{v: f["ok"].to_numpy() for v, f in found.items()}}), price.index, cols)
        out_f, out_v = funding.where(used == "hyperliquid"), volume.where(used == "hyperliquid")
        for venue, f in found.items():
            here = used == venue
            out_f, out_v = out_f.where(~here, f["funding"]), out_v.where(~here, f["volume"])
        eligible = used != ""
        out_f = out_f.where(eligible)
        ret = price / price.shift(1) - 1 - out_f.fillna(0.0)
        self.out.mkdir(parents=True, exist_ok=True)
        costs = pd.read_csv(self.src / "costs_and_specs.csv").set_index("instrument").reindex(cols)
        coins = classes == "crypto"
        floor = float(self.cfg["min_crypto_fee"])
        extra = (floor - costs["taker_fee_all_in"]).clip(lower=0).where(coins, 0.0).fillna(0.0)
        for c in ("taker_fee_all_in", "cost_per_trade_taker"):
            costs[c] = costs[c] + extra
        costs["cost_per_trade_taker"] = costs["cost_per_trade_taker"].fillna(
            costs["cost_per_trade_taker"].groupby(classes).transform("quantile", 0.75))
        frames = {"price_series": price, "funding_series": out_f, "total_return": ret, "eligible": eligible.astype(int),
                  "adv30_usd": out_v, "venue": used}
        end = self.last_complete_day(eligible)
        for name, frame in frames.items():
            frame.loc[:end].rename_axis("time_utc").to_csv(self.out / f"{name}.csv")
        costs.rename_axis("instrument").to_csv(self.out / "costs_and_specs.csv")
        classes.rename("asset_class").rename_axis("instrument").to_csv(self.out / "classes.csv")
        log.info("traded panel: %d markets, %s", len(cols), eligible.T.groupby(classes).sum().T.resample("YS").mean().round(0).tail(7).to_dict("index"))
        return self.out
