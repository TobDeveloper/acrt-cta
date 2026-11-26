from __future__ import annotations

import datetime as dt

import pandas as pd

from ..http import HttpClient
from ..io import Frames


class KuCoin:
    BASE = "https://api.kucoin.com"
    DAY_S = 86_400
    MAX_CANDLES = 1500

    def __init__(self, client: HttpClient):
        self.client = client

    def spot_symbols(self) -> set[str]:
        data = self.client.get(f"{self.BASE}/api/v2/symbols").get("data") or []
        return {s["symbol"] for s in data if s.get("enableTrading")}

    def spot_daily(self, symbol: str, start: dt.date, end: dt.date) -> pd.DataFrame:
        start_s = self._s(start)
        window_end = self._s(end) + self.DAY_S
        rows: list = []
        while window_end > start_s:
            window_start = max(start_s, window_end - self.MAX_CANDLES * self.DAY_S)
            batch = self.client.get(f"{self.BASE}/api/v1/market/candles",
                                    {"symbol": symbol, "type": "1day", "startAt": window_start, "endAt": window_end}).get("data") or []
            if not batch:
                break
            rows.extend(batch)
            window_end = window_start
        return self.candles_to_frame(rows)

    @classmethod
    def candles_to_frame(cls, rows: list) -> pd.DataFrame:
        if not rows:
            return Frames.empty()
        df = pd.DataFrame([r[:6] for r in rows], columns=["time", "open", "close", "high", "low", "volume"])
        now_s = int(dt.datetime.now(dt.timezone.utc).timestamp())
        df = df[df["time"].astype("int64") + cls.DAY_S <= now_s]
        df.index = pd.to_datetime(df["time"].astype("int64"), unit="s")
        return Frames.normalise(df[["open", "high", "low", "close", "volume"]])

    @staticmethod
    def _s(d: dt.date) -> int:
        return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp())
