from __future__ import annotations

from pathlib import Path

import pandas as pd


class Frames:
    COLUMNS = ["open", "high", "low", "close", "volume", "market_cap"]

    @staticmethod
    def empty() -> pd.DataFrame:
        idx = pd.DatetimeIndex([], name="date")
        return pd.DataFrame({"close": pd.Series([], index=idx, dtype="float64")})

    @classmethod
    def normalise(cls, df: pd.DataFrame | None) -> pd.DataFrame:
        if df is None or df.empty:
            return cls.empty()
        df = df.copy()
        df.index = pd.DatetimeIndex(pd.to_datetime(df.index)).tz_localize(None).normalize()
        df.index.name = "date"
        df = df[[c for c in cls.COLUMNS if c in df.columns]].apply(pd.to_numeric, errors="coerce")
        df = df[~df.index.duplicated(keep="last")].sort_index()
        return df[df["close"] > 0]

    @staticmethod
    def safe_name(name: str) -> str:
        return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)

    @classmethod
    def raw_path(cls, raw_dir: Path, source: str, instrument: str) -> Path:
        return raw_dir / source / f"{cls.safe_name(instrument)}.csv"

    @staticmethod
    def save(df: pd.DataFrame, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        out = df.copy()
        out.index = out.index.strftime("%Y-%m-%d")
        out.index.name = "date"
        out.to_csv(path)

    @classmethod
    def load(cls, path: Path) -> pd.DataFrame:
        if not path.exists():
            return cls.empty()
        return cls.normalise(pd.read_csv(path, index_col="date", parse_dates=["date"]))
