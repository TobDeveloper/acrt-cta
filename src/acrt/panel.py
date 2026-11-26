from __future__ import annotations

import numpy as np
import pandas as pd


class PanelBuilder:
    DAY = pd.Timedelta(days=1)
    FIELDS = ["price", "funding", "ret_price", "ret_total", "eligible", "perp_listed", "adv30_usd", "price_filled"]

    def __init__(self, cfg: dict | None = None):
        c = cfg or {}
        self.max_ffill = int(c.get("max_ffill_days", 4))
        self.min_age = float(c.get("min_perp_age_days", 14))
        self.min_adv = float(c.get("min_adv30_usd", 1_000_000))
        self.min_hist = float(c.get("min_history_days", 60))

    @classmethod
    def to_utc_midnight(cls, index: pd.DatetimeIndex) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(index + cls.DAY).tz_localize("UTC")

    @staticmethod
    def funding_by_window(events: pd.DataFrame | None) -> pd.Series:
        if events is None or events.empty:
            return pd.Series(dtype="float64")
        t = pd.DatetimeIndex(events.index)
        t = (t.tz_localize("UTC") if t.tz is None else t.tz_convert("UTC")).round("1min")
        return events["funding_rate"].groupby(t.ceil("1D")).sum(min_count=1).astype("float64")

    def build(self, price_frame: pd.DataFrame, perp: pd.DataFrame | None, funding_events: pd.DataFrame | None) -> pd.DataFrame:
        if price_frame.empty:
            return pd.DataFrame()
        px = price_frame.copy()
        px.index = self.to_utc_midnight(px.index)
        grid = pd.date_range(px.index[0], px.index[-1], freq="D", tz="UTC")
        raw = px["close"].reindex(grid)
        price = raw.ffill(limit=self.max_ffill)
        out = pd.DataFrame(index=grid)
        out.index.name = "time_utc"
        out["price"] = price
        out["price_source"] = px["source"].reindex(grid).ffill(limit=self.max_ffill).where(price.notna())
        out["price_filled"] = (raw.isna() & price.notna()).astype(int)
        listed, age, adv30 = self._perp_state(grid, perp)
        out["perp_listed"] = listed.astype(int)
        out["perp_age_days"] = age
        out["adv30_usd"] = adv30
        fund = self.funding_by_window(funding_events).reindex(grid)
        out["funding"] = fund
        out["funding_known"] = fund.notna().astype(int)
        out["ret_price"] = price / price.shift(1) - 1
        out["ret_total"] = out["ret_price"] - fund.fillna(0.0)
        out["history_days"] = raw.notna().cumsum().where(price.notna())
        out["eligible"] = (listed & (out["perp_age_days"] >= self.min_age) & (out["adv30_usd"] >= self.min_adv)
                           & (out["history_days"] >= self.min_hist) & out["price"].notna()).astype(int)
        first = out["price"].first_valid_index()
        return out.loc[first:] if first is not None else out.iloc[0:0]

    def _perp_state(self, grid: pd.DatetimeIndex, perp: pd.DataFrame | None):
        if perp is None or not len(perp):
            nan = pd.Series(np.nan, index=grid)
            return pd.Series(False, index=grid), nan, nan
        p = perp.copy()
        p.index = self.to_utc_midnight(p.index)
        listed = pd.Series((grid >= p.index[0]) & (grid <= p.index[-1]), index=grid)
        if "volume" in p.columns:
            dollar = (p["volume"] * p["close"]).reindex(grid)
        else:
            dollar = pd.Series(np.nan, index=grid)
        dollar = dollar.where(~listed | dollar.notna(), 0.0)
        adv30 = dollar.rolling(30, min_periods=1).mean().where(listed)
        age = pd.Series((grid - p.index[0]).days, index=grid).where(listed)
        return listed, age, adv30
