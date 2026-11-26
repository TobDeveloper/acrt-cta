from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

SAME_CLOCK = ("coingecko", "coingecko_rwa", "binance_spot", "kucoin_spot", "binance_perp", "hyperliquid_perp")
CRYPTO_SPOT = ("coingecko", "binance_spot", "kucoin_spot")


class SourceCleaner:
    NICE = [2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100]

    def __init__(self, cfg: dict | None = None):
        c = cfg or {}
        self.min_spot_usd = float(c.get("min_spot_volume_usd", 1_000_000))
        self.burn_in = int(c.get("burn_in_days", 7))
        self.k_checked = float(c.get("spike_k_checked", 4))
        self.k_single = float(c.get("spike_k_single", 8))
        self.floors = c.get("spike_floor", {"crypto": 0.20, "default": 0.08})
        self.log: list[dict] = []

    def floor_for(self, asset_class: str) -> float:
        return float(self.floors.get(asset_class, self.floors.get("default", 0.08)))

    def _entry(self, inst, src, date, action, before, after, reason) -> None:
        self.log.append({"instrument": inst, "source": src, "date": None if date is None else pd.Timestamp(date).date(),
                         "action": action, "before": before, "after": after, "reason": reason})

    @classmethod
    def nice_factor(cls, x: float, tol: float = 0.06) -> float | None:
        if not x or x <= 0 or not np.isfinite(x):
            return None
        for k in cls.NICE:
            for cand in (k, 1 / k):
                if abs(math.log(x / cand)) < tol:
                    return cand
        return None

    def apply_conventions(self, frames: dict, yahoo_ticker: str, inst: str) -> dict:
        y = frames.get("yahoo")
        if y is not None and not y.empty and yahoo_ticker.replace("1/", "").endswith("=X"):
            y = y.copy()
            y.index = y.index - pd.Timedelta(days=1)
            frames["yahoo"] = y
            self._entry(inst, "yahoo", None, "fx_date_shift", None, None, "Yahoo FX bar moved 1 day earlier")
        return frames

    @staticmethod
    def load_manual_actions(path: Path) -> pd.DataFrame:
        if not path.exists():
            return pd.DataFrame(columns=["instrument", "date", "factor", "note"])
        ca = pd.read_csv(path, dtype={"instrument": str})
        ca["date"] = pd.to_datetime(ca["date"])
        return ca

    def detect_splits(self, frames: dict, inst: str) -> list[dict]:
        y = frames.get("yahoo")
        if y is None or y.empty:
            return []
        yc = y["close"]
        events = []
        for src in SAME_CLOCK:
            f = frames.get(src)
            if f is None or len(f) < 2:
                continue
            s = f["close"]
            common = s.index.intersection(yc.index)
            if len(common) < 10:
                continue
            level = np.log(s.loc[common] / yc.loc[common])
            r = np.log(s).diff()
            jumps = level.diff()
            for t, v in jumps[jumps.abs() > math.log(1.5)].items():
                pos = common.get_loc(t)
                shift = level.iloc[max(0, pos - 5):pos].median() - level.iloc[pos:pos + 5].median()
                if abs(shift + v) > 0.15:
                    continue
                window = r[(r.index > common[pos - 1]) & (r.index <= t)]
                if not window.empty:
                    k = self.nice_factor(math.exp(shift)) or round(math.exp(shift), 4)
                    events.append({"instrument": inst, "date": window.abs().idxmax(), "factor": k,
                                   "method": f"level shift vs Yahoo in {src}"})
            tail = level.tail(10).median()
            k = self.nice_factor(math.exp(tail)) if abs(tail) > math.log(1.5) else None
            if k:
                after = r[r.index > common[-1]]
                hit = after[(after + math.log(k)).abs() < math.log(1.25)]
                if not hit.empty:
                    events.append({"instrument": inst, "date": hit.index[0], "factor": k,
                                   "method": f"pending split (Yahoo pre-adjusted) in {src}"})
        return self._dedupe(events)

    @staticmethod
    def _dedupe(events: list[dict]) -> list[dict]:
        out: list[dict] = []
        for ev in sorted(events, key=lambda e: e["date"]):
            if not any(abs((ev["date"] - o["date"]).days) <= 3 and abs(math.log(ev["factor"] / o["factor"])) < 0.1 for o in out):
                out.append(ev)
        return out

    def apply_splits(self, frames: dict, events: list[dict], inst: str) -> dict:
        for ev in events:
            k = float(ev["factor"])
            for src in SAME_CLOCK:
                f = frames.get(src)
                if f is None or len(f) < 2:
                    continue
                r = np.log(f["close"]).diff()
                near = r[(r.index >= ev["date"] - pd.Timedelta(days=3)) & (r.index <= ev["date"] + pd.Timedelta(days=3))]
                hit = near[(near + math.log(k)).abs() < math.log(1.3)]
                if hit.empty:
                    continue
                t = (hit + math.log(k)).abs().idxmin()
                f = f.copy()
                cols = [c for c in ("open", "high", "low", "close") if c in f.columns]
                f.loc[f.index < t, cols] = f.loc[f.index < t, cols] / k
                if "volume" in f.columns and src != "coingecko_rwa":
                    f.loc[f.index < t, "volume"] = f.loc[f.index < t, "volume"] * k
                frames[src] = f
                self._entry(inst, src, t, "split_adjust", k, None, ev.get("method", "manual"))
        return frames

    def trim_illiquid_start(self, frames: dict, inst: str) -> dict:
        for src in CRYPTO_SPOT:
            f = frames.get(src)
            if f is None or f.empty or "volume" not in f.columns:
                continue
            usd = f["volume"] if src == "coingecko" else f["volume"] * f["close"]
            ok = usd.rolling(14, min_periods=7).median() >= self.min_spot_usd
            if not ok.any():
                frames[src] = f.iloc[0:0]
                self._entry(inst, src, None, "drop_source", None, None,
                            f"never reached ${self.min_spot_usd:,.0f} median daily volume")
                continue
            start = max(ok.idxmax(), f.index[0] + pd.Timedelta(days=self.burn_in))
            if start > f.index[0]:
                frames[src] = f[f.index >= start]
                self._entry(inst, src, start, "trim_start", None, None,
                            f"dropped {int((f.index < start).sum())} early illiquid/launch days")
        return frames

    def repair_spikes(self, closes: dict, floor: float, inst: str) -> dict:
        out = {}
        for src, s in closes.items():
            s = s.dropna().sort_index()
            out[src] = s if len(s) < 5 else self._repair_one(src, s, closes, floor, inst)
        return out

    def _repair_one(self, src: str, s: pd.Series, closes: dict, floor: float, inst: str) -> pd.Series:
        x = np.log(s)
        r = x.diff()
        r_next = r.shift(-1)
        sigma = 1.4826 * r.abs().rolling(63, center=True, min_periods=15).median()
        gaps = pd.Series(s.index, index=s.index).diff().dt.days
        gap_ok = (gaps.fillna(1) <= 4) & (gaps.shift(-1).fillna(99) <= 4)
        thr = np.maximum(floor, self.k_checked * sigma)
        cand = (r.abs() > thr) & (r_next.abs() > thr) & (np.sign(r) != np.sign(r_next)) \
            & ((r + r_next).abs() < 0.5 * np.minimum(r.abs(), r_next.abs())) & gap_ok
        s = s.copy()
        for t in s.index[cand.fillna(False).to_numpy()]:
            i = s.index.get_loc(t)
            prev_t, move = s.index[i - 1], r.loc[t]
            peers = [o for o, so in closes.items()
                     if o != src and o in SAME_CLOCK and src in SAME_CLOCK and t in so.index and prev_t in so.index]
            if peers:
                moves = [math.log(closes[o].loc[t] / closes[o].loc[prev_t]) for o in peers]
                if any(np.sign(m) == np.sign(move) and abs(m) > 0.5 * abs(move) for m in moves):
                    continue
                old, s.loc[t] = s.loc[t], np.nan
                self._entry(inst, src, t, "spike_removed", old, None,
                            f"{math.expm1(move):+.1%} reversed next day; not seen in {', '.join(peers)}")
                continue
            single = max(floor, self.k_single * float(sigma.loc[t])) if np.isfinite(sigma.loc[t]) else floor * 2
            if abs(move) <= single or abs(r_next.loc[t]) <= single:
                continue
            old = s.loc[t]
            s.loc[t] = math.exp((x.iloc[i - 1] + x.iloc[i + 1]) / 2)
            self._entry(inst, src, t, "spike_interpolated", old, s.loc[t],
                        f"{math.expm1(move):+.1%} reversed next day; no second source")
        return s.dropna()
