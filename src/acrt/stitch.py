from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .clean import SAME_CLOCK


@dataclass
class SpliceStat:
    source: str
    used_days: int = 0
    overlap_days: int = 0
    ratio: float = float("nan")
    ratio_dispersion: float = float("nan")
    return_corr: float = float("nan")
    status: str = ""


@dataclass
class StitchResult:
    frame: pd.DataFrame
    splices: list = field(default_factory=list)


class Stitcher:
    def __init__(self, min_overlap: int = 5, ratio_window: int = 10, min_corr: float = 0.4,
                 min_corr_same_clock: float = 0.75):
        self.min_overlap = min_overlap
        self.ratio_window = ratio_window
        self.min_corr = min_corr
        self.min_corr_same_clock = min_corr_same_clock

    @classmethod
    def from_settings(cls, cfg: dict) -> "Stitcher":
        return cls(int(cfg.get("min_overlap_days", 5)), int(cfg.get("ratio_window", 10)),
                   float(cfg.get("min_return_corr", 0.4)), float(cfg.get("min_return_corr_same_clock", 0.75)))

    def stitch(self, series: dict, priority: list) -> StitchResult:
        ordered = [s for s in priority if s in series and series[s] is not None and len(series[s].dropna()) > 0]
        if not ordered:
            return StitchResult(pd.DataFrame(columns=["close", "source"]))
        close = series[ordered[0]].dropna().astype("float64").sort_index()
        source = pd.Series(ordered[0], index=close.index, dtype=object)
        stats = [SpliceStat(ordered[0], used_days=len(close), status="primary")]
        for name in ordered[1:]:
            back = series[name].dropna().astype("float64").sort_index()
            st = SpliceStat(name)
            stats.append(st)
            filled = self._splice(close, source, back, name, st)
            if filled is not None:
                close = pd.concat([close, filled]).sort_index()
                source = pd.concat([source, pd.Series(name, index=filled.index, dtype=object)]).sort_index()
        frame = pd.DataFrame({"close": close, "source": source})
        frame.index.name = "date"
        return StitchResult(frame, stats)

    def _splice(self, close: pd.Series, source: pd.Series, back: pd.Series, name: str, st: SpliceStat):
        missing = back.index.difference(close.index)
        overlap = close.index.intersection(back.index)
        st.overlap_days = len(overlap)
        log_ratio = np.log(close.loc[overlap] / back.loc[overlap])
        if len(overlap) >= 2:
            r_main = np.log(close.loc[overlap]).diff().dropna()
            r_back = np.log(back.loc[overlap]).diff().dropna()
            st.return_corr = float(r_main.corr(r_back)) if len(r_main) > 2 else float("nan")
            st.ratio = float(np.exp(log_ratio.median()))
            st.ratio_dispersion = float(log_ratio.std())
        elif len(overlap) == 1:
            st.ratio, st.ratio_dispersion = float(np.exp(log_ratio.iloc[0])), 0.0
        if len(missing) == 0:
            st.status = "nothing to fill"
            return None
        if len(overlap) < max(1, min(self.min_overlap, len(close))):
            st.status = f"rejected: only {len(overlap)} shared days"
            return None
        if np.isnan(st.return_corr) and len(overlap) >= self.min_overlap:
            st.status = "rejected: no price movement on the overlap"
            return None
        floor = self.min_corr_same_clock if name in SAME_CLOCK and set(source.unique()) <= set(SAME_CLOCK) else self.min_corr
        if not np.isnan(st.return_corr) and st.return_corr < floor:
            st.status = f"rejected: return correlation {st.return_corr:.2f} < {floor}"
            return None
        smooth = log_ratio.rolling(self.ratio_window, center=True, min_periods=1).median()
        scale = np.exp(smooth.to_numpy()[self._nearest(overlap, missing)])
        st.used_days = len(missing)
        st.status = "used" if len(overlap) >= self.min_overlap else f"used (short overlap: {len(overlap)} days)"
        return pd.Series(back.loc[missing].to_numpy() * scale, index=missing)

    @staticmethod
    def _nearest(anchor: pd.DatetimeIndex, targets: pd.DatetimeIndex) -> np.ndarray:
        a, t = anchor.asi8, targets.asi8
        pos = np.searchsorted(a, t)
        left, right = np.clip(pos - 1, 0, len(a) - 1), np.clip(pos, 0, len(a) - 1)
        return np.where(np.abs(t - a[left]) <= np.abs(a[right] - t), left, right)

    @staticmethod
    def quality(frame: pd.DataFrame, end_date) -> dict:
        if frame.empty:
            return {"first_date": "", "last_date": "", "days": 0, "years": 0.0, "max_gap_days": None,
                    "weekend_share": None, "max_abs_daily_move": None, "jumps_over_40pct": 0, "stale_days": None}
        idx = frame.index
        gaps = pd.Series(idx[1:] - idx[:-1]).dt.days if len(idx) > 1 else pd.Series([0])
        r = np.log(frame["close"]).diff().dropna()
        return {
            "first_date": idx[0].date().isoformat(), "last_date": idx[-1].date().isoformat(), "days": int(len(idx)),
            "years": round((idx[-1] - idx[0]).days / 365.25, 2), "max_gap_days": int(gaps.max()) if len(gaps) else 0,
            "weekend_share": round(float((idx.dayofweek >= 5).mean()), 3),
            "max_abs_daily_move": round(float(np.expm1(r.abs().max())), 4) if len(r) else None,
            "jumps_over_40pct": int((np.abs(np.expm1(r)) > 0.40).sum()),
            "stale_days": int((pd.Timestamp(end_date) - idx[-1]).days),
        }
