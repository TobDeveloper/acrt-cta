from __future__ import annotations

import math

import numpy as np
import pandas as pd

DAYS = 365
SQ = math.sqrt(DAYS)
RULES = [2, 4, 8, 16, 32, 64]
BOOK_SCALAR = {2: 12.1, 4: 8.53, 8: 5.95, 16: 4.10, 32: 2.79, 64: 1.91}
BOOK_TURNOVER = {2: 98.5, 4: 50.2, 8: 25.4, 16: 13.2, 32: 7.6, 64: 5.2}


class Volatility:
    @staticmethod
    def blended(ret: pd.DataFrame, span: int = 32, w_short: float = 0.7, lr_window: int = 3650,
                lr_min: int = 60) -> pd.DataFrame:
        sd = ret.ewm(span=span, min_periods=20).std() * SQ
        lr = sd.rolling(lr_window, min_periods=lr_min).mean()
        return w_short * sd + (1 - w_short) * lr

    @staticmethod
    def static(ret: pd.DataFrame) -> pd.Series:
        return ret.std() * SQ


class Forecaster:
    @staticmethod
    def ewmac_raw(price: pd.DataFrame, fast: int, slow: int, sigma_ann: pd.DataFrame,
                  notional: pd.DataFrame | None = None) -> pd.DataFrame:
        sigma_p = (price if notional is None else notional) * sigma_ann / SQ
        ma_f = price.ewm(span=fast, min_periods=slow).mean()
        ma_s = price.ewm(span=slow, min_periods=slow).mean()
        return (ma_f - ma_s) / sigma_p.replace(0, np.nan)

    @staticmethod
    def _pooled_running(x: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        s = x.sum(axis=1, min_count=1).fillna(0).cumsum().shift(1)
        n = x.notna().sum(axis=1).cumsum().shift(1)
        return s, n

    @staticmethod
    def cross_mean(raw: pd.DataFrame, clip: float = 5.0) -> pd.Series:
        a = raw.abs()
        return a.clip(upper=a.median(axis=1) * clip, axis=0).mean(axis=1)

    @classmethod
    def pooled_scalar(cls, raw: pd.DataFrame, prior: float, min_obs: int = 5000) -> pd.Series:
        med = cls.cross_mean(raw)
        s = med.fillna(0).cumsum().shift(1)
        days = med.notna().cumsum().shift(1)
        n = raw.notna().sum(axis=1).cumsum().shift(1)
        return (10 * days / s).where(n >= min_obs, prior)

    @classmethod
    def pooled_turnover(cls, forecast: pd.DataFrame, prior: float, min_obs: int = 5000) -> pd.Series:
        s, n = cls._pooled_running(forecast.diff().abs() / 10)
        return (DAYS * s / n).where(n >= min_obs, prior)

    @staticmethod
    def scale(raw: pd.DataFrame, scalar: pd.Series, cap: float = 20) -> pd.DataFrame:
        return raw.mul(scalar, axis=0).clip(-cap, cap)


class Diversification:
    @staticmethod
    def multiplier(corr: np.ndarray, w: np.ndarray, cap: float = 2.5) -> float:
        c = np.clip(np.nan_to_num(corr, nan=0.0), 0, None)
        np.fill_diagonal(c, 1.0)
        v = float(w @ c @ w)
        return min(1 / math.sqrt(v), cap) if v > 0 else 1.0

    @staticmethod
    def recalc_dates(index: pd.DatetimeIndex, freq: str = "MS") -> pd.DatetimeIndex:
        d = pd.date_range(index[0], index[-1], freq=freq, tz=index.tz)
        return d[d > index[0]]

    @staticmethod
    def pooled_forecast_corr(forecasts: dict, dates: pd.DatetimeIndex, min_obs: int = 500) -> dict:
        rules = list(forecasts)
        stacked = np.stack([forecasts[r].to_numpy() for r in rules], axis=-1)
        ok = ~np.isnan(stacked).any(axis=-1)
        x = np.where(ok[..., None], stacked, 0.0)
        cnt = ok.sum(axis=1).cumsum()
        s1 = x.sum(axis=1).cumsum(axis=0)
        s2 = np.einsum("tni,tnj->tij", x, x).cumsum(axis=0)
        idx = forecasts[rules[0]].index
        out = {}
        for d in dates:
            k = idx.searchsorted(d) - 1
            if k < 0 or cnt[k] < min_obs:
                continue
            mean = s1[k] / cnt[k]
            cov = s2[k] / cnt[k] - np.outer(mean, mean)
            sd = np.sqrt(np.diag(cov))
            out[d] = cov / np.outer(sd, sd)
        return out

    @staticmethod
    def weekly_corr(sub_returns: pd.DataFrame, dates: pd.DatetimeIndex, min_weeks: int = 26) -> dict:
        wk = sub_returns.resample("W").sum(min_count=1)
        out = {}
        for d in dates:
            hist = wk[wk.index < d]
            if len(hist) >= min_weeks:
                out[d] = hist.corr(min_periods=min_weeks)
        return out

    @staticmethod
    def fill_corr(c: pd.DataFrame, classes: pd.Series) -> pd.DataFrame:
        arr = c.to_numpy(dtype=float).copy()
        known = np.isfinite(arr) & ~np.eye(len(arr), dtype=bool)
        overall = float(arr[known].mean()) if known.any() else 0.5
        codes, uniq = pd.factorize(classes.reindex(c.index).fillna("other"))
        M = np.full((len(uniq), len(uniq)), overall)
        for a in range(len(uniq)):
            for b in range(len(uniq)):
                sel = known & (codes[:, None] == a) & (codes[None, :] == b)
                if sel.any():
                    M[a, b] = arr[sel].mean()
        arr = np.where(np.isfinite(arr), arr, M[codes][:, codes])
        np.fill_diagonal(arr, 1.0)
        return pd.DataFrame(arr, index=c.index, columns=c.columns)


class Weighting:
    @staticmethod
    def handcrafted(active: pd.DataFrame, classes: pd.Series, groups: pd.Series | None = None) -> pd.DataFrame:
        cls = classes.reindex(active.columns).fillna("other").astype(str)
        sub = groups.reindex(active.columns).fillna("").astype(str) if groups is not None else ""
        grp = (cls + "|" + sub).astype(str)
        a = active.astype(bool).astype(float)
        per_group = a.T.groupby(grp.values).sum().T
        g_class = pd.Series([g.split("|")[0] for g in per_group.columns], index=per_group.columns)
        per_class = (per_group > 0).astype(float).T.groupby(g_class.values).sum().T
        n_classes = (per_class > 0).sum(axis=1).to_numpy().astype(float)
        n_in_group = per_group[grp.values].to_numpy()
        n_groups = per_class[cls.values].to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            w = a.to_numpy() / n_in_group / n_groups / n_classes[:, None]
        return pd.DataFrame(np.nan_to_num(w, nan=0.0, posinf=0.0), index=active.index, columns=active.columns)

    @classmethod
    def with_groups(cls, active: pd.DataFrame, classes: pd.Series, groups) -> pd.DataFrame:
        if groups is None or isinstance(groups, pd.Series):
            return cls.handcrafted(active, classes, groups)
        g = groups.reindex(index=active.index, columns=active.columns).fillna("")
        starts = np.flatnonzero((g != g.shift(1)).any(axis=1).to_numpy())
        ends = list(starts[1:]) + [len(g)]
        return pd.concat([cls.handcrafted(active.iloc[a:b], classes, g.iloc[a]) for a, b in zip(starts, ends)])


class Execution:
    @staticmethod
    def _steps(step: pd.Series, columns) -> np.ndarray:
        st = step.reindex(columns).fillna(0).to_numpy(dtype=float)
        return np.where(st > 0, st, np.nan)

    @staticmethod
    def round_to(x: np.ndarray, st: np.ndarray) -> np.ndarray:
        unit = np.where(np.isnan(st), 1.0, st)
        return np.where(np.isnan(st), x, np.round(x / unit) * unit)

    @classmethod
    def buffer(cls, target: pd.DataFrame, width: pd.DataFrame, step: pd.Series) -> pd.DataFrame:
        t, b = target.to_numpy(dtype=float), width.to_numpy(dtype=float)
        st = cls._steps(step, target.columns)
        lo, hi = cls.round_to(t - b, st), cls.round_to(t + b, st)
        out = np.zeros_like(t)
        cur = np.zeros(t.shape[1])
        for i in range(len(t)):
            cur = np.where(cur < lo[i], lo[i], np.where(cur > hi[i], hi[i], cur))
            cur = np.where(np.isnan(t[i]), 0.0, cur)
            out[i] = cur
        return pd.DataFrame(out, index=target.index, columns=target.columns)

    @classmethod
    def round_positions(cls, target: pd.DataFrame, step: pd.Series) -> pd.DataFrame:
        st = cls._steps(step, target.columns)
        return pd.DataFrame(cls.round_to(target.to_numpy(dtype=float), st), index=target.index,
                            columns=target.columns).fillna(0.0)
