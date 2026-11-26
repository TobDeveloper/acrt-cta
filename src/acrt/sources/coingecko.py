from __future__ import annotations

import logging

import pandas as pd

from ..http import HttpClient, HttpError
from ..io import Frames

log = logging.getLogger(__name__)


class CoinGecko:
    BASE = "https://pro-api.coingecko.com/api/v3"
    DAY_MS = 86_400_000
    MIDNIGHT_TOLERANCE_MS = 3_600_000

    def __init__(self, client: HttpClient, api_key: str, base: str = BASE):
        self.client = client
        self.base = base.rstrip("/")
        self.headers = {"x-cg-pro-api-key": api_key, "accept": "application/json"}

    def _get(self, path: str, params: dict | None = None):
        return self.client.get(f"{self.base}{path}", params=params, headers=self.headers)

    def ping(self) -> dict:
        return self._get("/ping")

    def top_coins(self, n: int = 1000) -> list[dict]:
        out: list[dict] = []
        page = 1
        while len(out) < n:
            rows = self._get("/coins/markets", {"vs_currency": "usd", "order": "market_cap_desc",
                                                "per_page": 250, "page": page})
            if not rows:
                break
            out.extend({k: r.get(k) for k in ("id", "symbol", "name", "market_cap_rank", "market_cap")} for r in rows)
            page += 1
        return out[:n]

    def rwa_list(self) -> list[dict]:
        try:
            return self._get("/rwas/list")
        except HttpError as exc:
            log.warning("CoinGecko /rwas/list unavailable (%s); RWA mapping skipped", exc.status)
            return []

    def coin_categories(self, coin_id: str) -> list[str]:
        data = self._get(f"/coins/{coin_id}", {"localization": "false", "tickers": "false", "market_data": "false",
                                               "community_data": "false", "developer_data": "false"})
        return [c for c in (data.get("categories") or []) if c]

    def coin_daily(self, coin_id: str) -> pd.DataFrame:
        data = self._get(f"/coins/{coin_id}/market_chart",
                         {"vs_currency": "usd", "days": "max", "interval": "daily", "precision": "full"})
        return self.chart_to_frame(data.get("prices"), data.get("market_caps"), data.get("total_volumes"))

    def rwa_daily(self, rwa_id: str) -> pd.DataFrame:
        data = self._get(f"/rwas/{rwa_id}/market_chart", {"days": "max", "interval": "daily", "precision": "full"})
        return self.chart_to_frame(data.get("tokenized_prices"), data.get("tokenized_market_caps"),
                                   data.get("tokenized_total_volumes"))

    @classmethod
    def chart_to_frame(cls, prices, market_caps=None, volumes=None) -> pd.DataFrame:
        if not prices:
            return Frames.empty()
        frame = pd.concat([cls._series(prices, "close"), cls._series(market_caps, "market_cap"),
                           cls._series(volumes, "volume")], axis=1)
        return Frames.normalise(frame)

    @classmethod
    def _series(cls, pairs, name: str) -> pd.Series:
        if not pairs:
            return pd.Series(dtype="float64", name=name)
        s = pd.DataFrame(pairs, columns=["ts", name]).dropna()
        s["ts"] = s["ts"].astype("int64")
        s = s[(s["ts"] % cls.DAY_MS) < cls.MIDNIGHT_TOLERANCE_MS]
        dates = pd.to_datetime(s["ts"] // cls.DAY_MS * cls.DAY_MS, unit="ms") - pd.Timedelta(days=1)
        return pd.Series(s[name].astype("float64").values, index=dates, name=name)
