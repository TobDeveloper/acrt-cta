from __future__ import annotations

import datetime as dt
import re

import pandas as pd

from ..http import HttpClient, HttpError
from ..io import Frames


class Binance:
    SPOT_BASES = ["https://api.binance.com", "https://data-api.binance.vision"]
    FAPI = "https://fapi.binance.com"
    DAY_MS = 86_400_000
    _PREFIX = re.compile(r"^(1000000|1M|10000|1000|100)?(.+?)(USDT|USDC)$")
    _MULT = {"1000000": 1e6, "1M": 1e6, "10000": 1e4, "1000": 1e3, "100": 1e2}

    def __init__(self, client: HttpClient):
        self.client = client
        self.spot_base = self.SPOT_BASES[0]

    @classmethod
    def split_perp_symbol(cls, symbol: str) -> tuple[str, float] | None:
        m = cls._PREFIX.match(symbol)
        if not m:
            return None
        prefix, base, _ = m.groups()
        return base, cls._MULT.get(prefix or "", 1.0)

    def _spot_get(self, path: str, params: dict | None = None):
        last_exc = None
        for base in [self.spot_base] + [b for b in self.SPOT_BASES if b != self.spot_base]:
            try:
                data = self.client.get(f"{base}{path}", params=params)
                self.spot_base = base
                return data
            except HttpError as exc:
                if exc.status not in (403, 451):
                    raise
                last_exc = exc
        raise last_exc

    def spot_symbols(self) -> set[str]:
        info = self._spot_get("/api/v3/exchangeInfo", {"permissions": "SPOT"})
        return {s["symbol"] for s in info.get("symbols", []) if s.get("status") == "TRADING"}

    def perp_markets(self) -> list[dict]:
        info = self.client.get(f"{self.FAPI}/fapi/v1/exchangeInfo")
        vol = {t["symbol"]: float(t.get("quoteVolume") or 0) for t in self.client.get(f"{self.FAPI}/fapi/v1/ticker/24hr")}
        return [{
            "symbol": s["symbol"], "base_asset": s.get("baseAsset"), "quote_asset": s.get("quoteAsset"),
            "contract_type": s.get("contractType"), "underlying_type": s.get("underlyingType"),
            "underlying_subtype": ",".join(s.get("underlyingSubType") or []), "onboard_date": s.get("onboardDate"),
            "volume_24h_usd": vol.get(s["symbol"], 0.0),
        } for s in info.get("symbols", [])
            if s.get("status") == "TRADING" and "PERPETUAL" in str(s.get("contractType", ""))]

    def spot_daily(self, symbol: str, start: dt.date, end: dt.date) -> pd.DataFrame:
        return self._klines(lambda p: self._spot_get("/api/v3/klines", p), symbol, start, end, 1000)

    def perp_daily(self, symbol: str, start: dt.date, end: dt.date) -> pd.DataFrame:
        return self._klines(lambda p: self.client.get(f"{self.FAPI}/fapi/v1/klines", p), symbol, start, end, 1500)

    def _klines(self, fetch, symbol: str, start: dt.date, end: dt.date, limit: int) -> pd.DataFrame:
        start_ms, end_ms = self._ms(start), self._ms(end) + self.DAY_MS - 1
        rows: list = []
        while start_ms <= end_ms:
            batch = fetch({"symbol": symbol, "interval": "1d", "startTime": start_ms, "endTime": end_ms, "limit": limit})
            if not batch:
                break
            rows.extend(batch)
            nxt = int(batch[-1][0]) + self.DAY_MS
            if nxt <= start_ms or len(batch) < limit:
                break
            start_ms = nxt
        return self.klines_to_frame(rows)

    def funding(self, symbol: str, start_ms: int) -> pd.DataFrame:
        rows: list = []
        while True:
            batch = self.client.get(f"{self.FAPI}/fapi/v1/fundingRate", {"symbol": symbol, "startTime": start_ms, "limit": 1000})
            if not batch:
                break
            rows.extend(batch)
            last = int(batch[-1]["fundingTime"])
            if len(batch) < 1000 or last + 1 <= start_ms:
                break
            start_ms = last + 1
        if not rows:
            return pd.DataFrame(columns=["funding_rate"])
        df = pd.DataFrame(rows)
        df["time"] = pd.to_datetime(df["fundingTime"].astype("int64"), unit="ms")
        df["funding_rate"] = pd.to_numeric(df["fundingRate"], errors="coerce")
        return df.set_index("time")[["funding_rate"]].sort_index()

    @staticmethod
    def klines_to_frame(rows: list) -> pd.DataFrame:
        if not rows:
            return Frames.empty()
        now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
        df = pd.DataFrame([r[:7] for r in rows], columns=["open_time", "open", "high", "low", "close", "volume", "close_time"])
        df = df[df["close_time"].astype("int64") < now_ms]
        df.index = pd.to_datetime(df["open_time"].astype("int64"), unit="ms")
        return Frames.normalise(df[["open", "high", "low", "close", "volume"]])

    @staticmethod
    def _ms(d: dt.date) -> int:
        return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
