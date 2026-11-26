from __future__ import annotations

import datetime as dt
import logging
import time

import pandas as pd

from ..io import Frames

log = logging.getLogger(__name__)


class Yahoo:
    def __init__(self, pause: float = 0.5):
        self.pause = pause

    def daily(self, ticker: str, start: dt.date, end: dt.date) -> pd.DataFrame:
        try:
            import yfinance as yf
        except ImportError:
            log.warning("yfinance not installed; skipping Yahoo backfill for %s", ticker)
            return Frames.empty()
        invert = ticker.startswith("1/")
        symbol = ticker[2:] if invert else ticker
        time.sleep(self.pause)
        try:
            df = yf.download(symbol, start=start.isoformat(), end=(end + dt.timedelta(days=1)).isoformat(),
                             interval="1d", auto_adjust=True, progress=False, threads=False)
        except Exception as exc:
            log.warning("Yahoo download failed for %s: %s", ticker, exc)
            return Frames.empty()
        if df is None or df.empty:
            return Frames.empty()
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
        if invert:
            df = df.assign(open=1 / df["open"], high=1 / df["low"], low=1 / df["high"], close=1 / df["close"])
        return Frames.normalise(df)
