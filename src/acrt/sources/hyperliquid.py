from __future__ import annotations

import collections
import datetime as dt
import logging
import time

import pandas as pd

from ..http import HttpClient, HttpError
from ..io import Frames

log = logging.getLogger(__name__)


class WeightBudget:
    LIGHT = {"l2Book", "allMids", "clearinghouseState", "orderStatus", "spotClearinghouseState", "exchangeStatus"}
    PER_ITEM = {"fundingHistory": 20, "userFunding": 20, "recentTrades": 20, "candleSnapshot": 60}

    def __init__(self, cap: int = 1000, clock=time.monotonic, sleep=time.sleep):
        self.cap, self.clock, self.sleep = cap, clock, sleep
        self.spent: collections.deque = collections.deque()

    @classmethod
    def weight(cls, req_type: str, n_items: int = 0) -> int:
        base = 2 if req_type in cls.LIGHT else 60 if req_type == "userRole" else 20
        per = cls.PER_ITEM.get(req_type)
        return base + (n_items // per if per else 0)

    def _used(self) -> int:
        now = self.clock()
        while self.spent and now - self.spent[0][0] >= 60:
            self.spent.popleft()
        return sum(w for _, w in self.spent)

    def wait_for(self, weight: int) -> None:
        while self.spent and self._used() + weight > self.cap:
            self.sleep(max(0.05, 60 - (self.clock() - self.spent[0][0])))

    def add(self, weight: int) -> None:
        self.spent.append((self.clock(), weight))


class Hyperliquid:
    INFO = "https://api.hyperliquid.xyz/info"
    DAY_MS = 86_400_000
    PAGE = 500

    def __init__(self, client: HttpClient, budget: WeightBudget | None = None):
        self.client = client
        self.budget = budget or WeightBudget()

    def _info(self, body: dict, retries: int | None = None):
        req_type = body.get("type", "")
        self.budget.wait_for(WeightBudget.weight(req_type))
        data = self.client.post(self.INFO, json=body) if retries is None else self.client.post(self.INFO, json=body, retries=retries)
        self.budget.add(WeightBudget.weight(req_type, len(data) if isinstance(data, list) else 0))
        return data

    @staticmethod
    def split_coin(coin: str) -> tuple[str, str, float]:
        dex, _, name = coin.rpartition(":")
        if len(name) > 1 and name[0] == "k" and name[1:2].isupper():
            return dex, name[1:], 1000.0
        return dex, name, 1.0

    def dex_names(self) -> list[str]:
        names = [""]
        try:
            names += [d["name"] for d in self._info({"type": "perpDexs"}, retries=2) or [] if d and d.get("name")]
        except HttpError as exc:
            log.warning("perpDexs failed (%s); using the native dex only", exc.status)
        return names

    def categories(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for req in ({"type": "perpConciseAnnotations"}, {"type": "perpCategories"}):
            try:
                rows = self._info(req, retries=1) or []
            except Exception:
                continue
            for row in rows:
                if isinstance(row, (list, tuple)) and len(row) >= 2:
                    cat = row[1].get("category") if isinstance(row[1], dict) else row[1]
                    if cat:
                        out.setdefault(row[0], str(cat))
        return out

    def markets(self, dex: str = "") -> list[dict]:
        meta, ctxs = self._info({"type": "metaAndAssetCtxs", "dex": dex})
        out = []
        for asset, ctx in zip(meta.get("universe", []), ctxs):
            mark = float(ctx.get("markPx") or 0)
            out.append({
                "coin": asset["name"], "dex": dex, "max_leverage": asset.get("maxLeverage"),
                "sz_decimals": asset.get("szDecimals"), "mark_px": mark,
                "volume_24h_usd": float(ctx.get("dayNtlVlm") or 0),
                "open_interest_usd": float(ctx.get("openInterest") or 0) * mark,
                "funding_hourly": float(ctx.get("funding") or 0), "delisted": bool(asset.get("isDelisted", False)),
            })
        return out

    def perp_dexs_raw(self) -> list:
        return [d for d in (self._info({"type": "perpDexs"}) or []) if d]

    def meta_and_ctxs_raw(self, dex: str = "") -> list:
        return self._info({"type": "metaAndAssetCtxs", "dex": dex})

    def perp_dex_limits(self, dex: str):
        if not dex:
            return None
        try:
            return self._info({"type": "perpDexLimits", "dex": dex}, retries=2)
        except HttpError as exc:
            log.warning("perpDexLimits(%s) failed: %s", dex, exc.status)
            return None

    def user_fees(self, address: str) -> dict:
        return self._info({"type": "userFees", "user": address})

    def l2_book(self, coin: str) -> dict:
        return self._info({"type": "l2Book", "coin": coin})

    def perp_daily(self, coin: str, start: dt.date, end: dt.date) -> pd.DataFrame:
        start_ms, end_ms = self._ms(start), self._ms(end) + self.DAY_MS - 1
        rows: list = []
        while start_ms <= end_ms:
            batch = self._info({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1d",
                                                                  "startTime": start_ms, "endTime": end_ms}}) or []
            if not batch:
                break
            rows.extend(batch)
            nxt = int(batch[-1]["t"]) + self.DAY_MS
            if nxt <= start_ms:
                break
            start_ms = nxt
        return self.candles_to_frame(rows)

    def funding(self, coin: str, start_ms: int, end_ms: int | None = None) -> pd.DataFrame:
        end_ms = end_ms or int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
        rows: list = []
        while start_ms < end_ms:
            batch = self._info({"type": "fundingHistory", "coin": coin, "startTime": start_ms, "endTime": end_ms}) or []
            if not batch:
                break
            rows.extend(batch)
            last = int(batch[-1]["time"])
            if len(batch) < self.PAGE or last + 1 <= start_ms:
                break
            start_ms = last + 1
        if not rows:
            return pd.DataFrame(columns=["funding_rate"])
        df = pd.DataFrame(rows)
        df["time"] = pd.to_datetime(df["time"].astype("int64"), unit="ms")
        df["funding_rate"] = pd.to_numeric(df["fundingRate"], errors="coerce")
        return df.set_index("time")[["funding_rate"]].sort_index()

    @staticmethod
    def candles_to_frame(rows: list) -> pd.DataFrame:
        if not rows:
            return Frames.empty()
        now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
        df = pd.DataFrame(rows)
        df = df[df["T"].astype("int64") < now_ms]
        df.index = pd.to_datetime(df["t"].astype("int64"), unit="ms")
        df = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
        return Frames.normalise(df[["open", "high", "low", "close", "volume"]])

    @staticmethod
    def _ms(d: dt.date) -> int:
        return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
