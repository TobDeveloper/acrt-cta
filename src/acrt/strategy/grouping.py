from __future__ import annotations

import numpy as np
import pandas as pd


class Grouper:
    def __init__(self, cfg: dict | None = None):
        g = (cfg or {}).get("grouping", {})
        self.method = g.get("method", "residual")
        self.factors = g.get("classes", {"crypto": "BTC"})
        self.window = int(g.get("window_days", 730))
        self.min_obs = int(g.get("min_obs", 180))
        self.k = int(g.get("n_groups", 8))
        self.recalc = g.get("recalc", "YS")

    @staticmethod
    def ward(corr: np.ndarray, n_groups: int) -> np.ndarray:
        n = len(corr)
        if n <= n_groups:
            return np.arange(n)
        d2 = 2 * (1 - np.clip(np.nan_to_num(corr, nan=0.0), -1, 1))
        np.fill_diagonal(d2, np.inf)
        size = np.ones(n)
        alive = np.ones(n, dtype=bool)
        label = np.arange(n)
        for _ in range(n - n_groups):
            m = np.where(alive[:, None] & alive[None, :], d2, np.inf)
            i, j = np.unravel_index(np.argmin(m), m.shape)
            ni, nj = size[i], size[j]
            new = ((ni + size) * d2[i] + (nj + size) * d2[j] - size * d2[i, j]) / (ni + nj + size)
            d2[i], d2[:, i] = new, new
            d2[i, i] = np.inf
            alive[j] = False
            d2[j], d2[:, j] = np.inf, np.inf
            size[i] += nj
            label[label == j] = i
        return np.unique(label, return_inverse=True)[1]

    @staticmethod
    def residual_corr(returns: pd.DataFrame, factor: pd.Series | None, min_obs: int) -> pd.DataFrame:
        r = returns.loc[:, returns.notna().sum() >= min_obs]
        if factor is not None:
            f = factor.reindex(r.index)
            resid = {}
            for c in r.columns:
                m = f.notna() & r[c].notna()
                if m.sum() < min_obs:
                    continue
                x, y = f[m], r[c][m]
                beta = np.cov(y, x)[0, 1] / x.var()
                resid[c] = (r[c] - beta * f).where(m)
            r = pd.DataFrame(resid, index=r.index)
        return r.corr(min_periods=min_obs // 2)

    def residual(self, price: pd.DataFrame, classes: pd.Series) -> pd.DataFrame:
        ret = price / price.shift(1) - 1
        cols = list(price.columns)
        base = np.array([classes.get(c, "other") for c in cols], dtype=object)
        out = np.tile(base, (len(price), 1))
        dates = [d for d in pd.date_range(price.index[0], price.index[-1], freq=self.recalc, tz=price.index.tz)
                 if d > price.index[0]]
        bounds = dates + [price.index[-1] + pd.Timedelta(days=1)]
        pos = {c: i for i, c in enumerate(cols)}
        for a, b in zip(bounds[:-1], bounds[1:]):
            hist = ret[(ret.index < a) & (ret.index >= a - pd.Timedelta(days=self.window))]
            row = base.copy()
            for cls, fac in self.factors.items():
                members = [c for c in cols if classes.get(c) == cls]
                if not members:
                    continue
                fac_series = hist[fac] if fac in hist.columns and hist[fac].notna().sum() >= self.min_obs else None
                corr = self.residual_corr(hist[[c for c in members if c != fac]], fac_series, self.min_obs)
                for c in members:
                    row[pos[c]] = f"{cls}:new"
                if fac_series is not None and fac in members:
                    row[pos[fac]] = f"{cls}:factor_{fac}"
                if len(corr) >= 2:
                    for c, lab in zip(corr.columns, self.ward(corr.to_numpy(), min(self.k, len(corr)))):
                        row[pos[c]] = f"{cls}:cluster{lab + 1}"
            out[(price.index >= a) & (price.index < b)] = row
        return pd.DataFrame(out, index=price.index, columns=cols)

    @staticmethod
    def coingecko(instruments: pd.Index, classes: pd.Series, categories: pd.DataFrame | None, mapping: dict) -> pd.Series:
        majors = {m.upper() for m in mapping.get("majors", ["BTC", "ETH"])}
        rules = mapping.get("keywords", {})
        cats = {} if categories is None else dict(zip(categories["instrument"], categories["categories"].fillna("")))
        out = {}
        for inst in instruments:
            cls = classes.get(inst, "other")
            if cls != "crypto":
                out[inst] = cls
            elif inst.upper() in majors:
                out[inst] = "crypto:majors"
            else:
                text = str(cats.get(inst, "")).lower()
                grp = next((g for g, words in rules.items() if any(w.lower() in text for w in words)), None)
                out[inst] = f"crypto:{grp}" if grp else ("crypto:uncategorised" if text else "crypto:no_coingecko_data")
        return pd.Series(out)

    @staticmethod
    def compare(residual_latest: pd.Series, cg: pd.Series) -> pd.DataFrame:
        idx = [i for i in residual_latest.index if str(residual_latest[i]).startswith("crypto:")]
        if not idx:
            return pd.DataFrame()
        return pd.crosstab(residual_latest[idx].rename("residual_cluster"), cg.reindex(idx).rename("coingecko_group"))

    def build(self, inp):
        if self.method == "residual":
            return self.residual(inp.price, inp.classes)
        if self.method == "book":
            return inp.groups
        if self.method == "coingecko":
            return self.coingecko(inp.price.columns, inp.classes, inp.categories, inp.group_mapping or {})
        return inp.groups
