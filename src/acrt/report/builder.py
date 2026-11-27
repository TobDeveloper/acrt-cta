from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ..config import Settings
from ..strategy.core import DAYS
from ..strategy.engine import InputLoader
from ..strategy.pbo import CSCV, VariantGrid
from ..strategy.steps import StrategyBuilder

WINDOW = 5 * DAYS
CLASSES = ["equity", "bonds_rates", "fx", "metals_crypto", "energies", "agricultural", "volatility"]


def sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * np.sqrt(DAYS)) if len(r) > 60 and r.std() > 0 else np.nan


def md(df: pd.DataFrame, fmt: str = "{:.2f}") -> str:
    d = df.copy()
    for c in d.columns:
        if pd.api.types.is_float_dtype(d[c]):
            d[c] = d[c].map(lambda v: "" if pd.isna(v) else fmt.format(v))
    head = "| " + " | ".join([d.index.name or ""] + [str(c) for c in d.columns]) + " |"
    sep = "|" + "---|" * (len(d.columns) + 1)
    rows = ["| " + " | ".join([str(i)] + [str(v) for v in r]) + " |" for i, r in zip(d.index, d.to_numpy())]
    return "\n".join([head, sep] + rows)


class ReportBuilder:
    def __init__(self, settings: Settings | None = None, out: Path | None = None):
        self.s = settings or Settings()
        self.out = out or self.s.root / "docs"
        self.img = self.out / "img"
        self.img.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def subset(inp, cols: list):
        out = {}
        for fld in dataclasses.fields(inp):
            v = getattr(inp, fld.name)
            if isinstance(v, pd.DataFrame) and set(cols) <= set(v.columns):
                out[fld.name] = v[cols]
            elif isinstance(v, pd.Series) and set(cols) <= set(v.index):
                out[fld.name] = v.reindex(cols)
        return dataclasses.replace(inp, **out)

    def run_dataset(self, dataset: str, only: list | None = None):
        cfg = copy.deepcopy(self.s.cfg)
        cfg["strategy"]["dataset"] = dataset
        s2 = copy.copy(self.s)
        s2.cfg = cfg
        inp = InputLoader(s2).load()
        if only:
            inp = self.subset(inp, [c for c in only if c in inp.price.columns])
        b = StrategyBuilder(inp, cfg)
        bench = b.step4_portfolio().returns
        r = b.step8_strategy9()
        cls = r.pnl["price"].add(r.pnl["cost"], fill_value=0).add(r.pnl["funding"], fill_value=0)
        by_class = cls.T.groupby(inp.classes).sum().T.reindex(r.returns.index) / b.capital
        if only is None:
            self.metrics, self.builder = r.metrics, b
        return r.returns, bench.reindex(r.returns.index), by_class, b.oos_start

    def rolling(self, p: pd.Series) -> pd.Series:
        m, s = p.rolling(WINDOW, min_periods=WINDOW).mean(), p.rolling(WINDOW, min_periods=WINDOW).std()
        return (m / s * np.sqrt(DAYS)).dropna()

    def weak_windows(self, roll: pd.Series, p: pd.Series, before: pd.Timestamp, k: int = 4) -> pd.DataFrame:
        cand, rows = roll[roll.index < before].sort_values(), []
        for end, v in cand.items():
            start = end - pd.Timedelta(days=WINDOW)
            if any(not (end <= r0 or start >= r1) for r0, r1, *_ in rows):
                continue
            nxt = p[(p.index > end) & (p.index <= end + pd.Timedelta(days=3 * DAYS))]
            rows.append((start, end, v, sharpe(nxt), nxt.sum() / 3))
            if len(rows) == k:
                break
        df = pd.DataFrame([{"window": f"{a.date()} to {b.date()}", "Sharpe in window": v, "Sharpe next 3y": n,
                            "return/yr next 3y": rr} for a, b, v, n, rr in rows]).set_index("window")
        return df

    def class_table(self, by_class: pd.DataFrame, periods: dict) -> pd.DataFrame:
        t = pd.DataFrame({name: {c: sharpe(by_class[c].loc[a:b]) if c in by_class else np.nan for c in CLASSES}
                          for name, (a, b) in periods.items()})
        t.index.name = "asset class"
        return t

    def capm_table(self) -> pd.DataFrame:
        rows = {}
        for bn, parts in (self.metrics.get("capm") or {}).items():
            for per, c in parts.items():
                if c:
                    label = {"full": "full period", "in_sample": "1970-2021", "out_of_sample": "2022-now"}.get(per, per)
                    rows[f"{bn} / {label}"] = {k: c[k] for k in ("alpha_ann", "alpha_t", "beta", "beta_t", "r2")}
        t = pd.DataFrame(rows).T
        t.index.name = "benchmark / period"
        return t

    def pbo_table(self) -> pd.DataFrame:
        path = self.s.backtest_dir / "pbo.json"
        if path.exists():
            res = json.loads(path.read_text())
        else:
            res = CSCV(16).run(VariantGrid(self.builder).returns())
            self.s.backtest_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(res, indent=2))
        t = pd.DataFrame({"value": {k: float(v) for k, v in res.items()}})
        t.index.name = "statistic"
        return t

    def stats_box(self, p: pd.Series, pbo: pd.DataFrame) -> str:
        c = self.metrics.get("capm") or {}
        lo, sp = c.get("long_only_portfolio", {}).get("full", {}), c.get("sp500_buy_hold", {}).get("full", {})
        se = np.sqrt((1 + sharpe(p) ** 2 / 2) / (len(p) / DAYS))
        lines = [f"Sharpe {sharpe(p):.2f} ± {se:.2f}   (1970-2021 {sharpe(p[:'2021']):.2f}, 2022-now {sharpe(p['2022':]):.2f})"]
        if lo:
            lines.append(f"vs long-only: alpha {lo['alpha_ann']:.1%}/yr (t {lo['alpha_t']:.1f}), beta {lo['beta']:.2f}")
        if sp:
            lines.append(f"vs S&P 500:  alpha {sp['alpha_ann']:.1%}/yr (t {sp['alpha_t']:.1f}), beta {sp['beta']:.2f}")
        if "pbo" in pbo.index:
            lines.append(f"PBO {pbo.loc['pbo', 'value']:.1%} ({int(pbo.loc['variants', 'value'])} variants, {int(pbo.loc['splits', 'value'])} splits)")
        return "\n".join(lines)

    def extension_check(self, p_all: pd.Series):
        rep = self.s.data_dir / "panel_futures" / "extension_report.csv"
        if not rep.exists():
            return None, None
        r = pd.read_csv(rep)
        codes = list(r.loc[r["status"].astype(str).str.startswith("extended"), "instrument"])
        if not codes:
            return None, None
        p_ext, _, _, _ = self.run_dataset("futures", only=codes)
        periods = {"1970-2021": ("1970", "2021"), "2022-01 to 2024-03 (Carver data)": ("2022", "2024-03-29"),
                   "2024-04 to now (extended data)": ("2024-03-30", None), "full": (None, None)}
        t = pd.DataFrame({f"all {self.n_all} markets": {k: sharpe(p_all.loc[a:b]) for k, (a, b) in periods.items()},
                          f"{len(codes)} extended markets only": {k: sharpe(p_ext.loc[a:b]) for k, (a, b) in periods.items()}})
        t.index.name = "period (Sharpe)"
        return t, p_ext

    def plots(self, p, bench, roll, oos, by_class, box="", roll_ext=None, n_ext=0):
        fig, ax = plt.subplots(figsize=(11, 4.5))
        ax.plot(p.cumsum(), label="Strategy 9", lw=1.2)
        ax.plot(bench.cumsum(), label="Long-only (strategy 4)", lw=1, alpha=0.7)
        ax.set_title("Cumulative return, % of capital (not compounded), 25% risk target")
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.legend(loc="upper left"); ax.grid(alpha=0.3)
        if box:
            ax.text(0.99, 0.03, box, transform=ax.transAxes, ha="right", va="bottom", multialignment="left", fontsize=9, family="monospace",
                    bbox=dict(boxstyle="round", facecolor="white", alpha=0.85, edgecolor="grey"))
        fig.tight_layout(); fig.savefig(self.img / "equity_curve.png", dpi=130); plt.close(fig)
        fig, ax = plt.subplots(figsize=(11, 4))
        ax.plot(roll, lw=1.2, color="tab:blue", label=f"all {self.n_all} markets")
        if roll_ext is not None:
            ax.plot(roll_ext, lw=1, color="tab:purple", alpha=0.8, label=f"{n_ext} markets with data after March 2024")
            ax.axvline(pd.Timestamp("2024-03-29", tz="UTC"), color="grey", ls=":", lw=1, label="Carver data ends")
        ax.axhline(roll.mean(), color="grey", ls="--", lw=1, label=f"average 5y Sharpe {roll.mean():.2f}")
        ax.axhline(0, color="black", lw=0.8)
        ax.set_title("Rolling 5-year Sharpe ratio (each point = the 5 years ending that day)")
        ax.legend(loc="upper right"); ax.grid(alpha=0.3)
        fig.tight_layout(); fig.savefig(self.img / "rolling_sharpe.png", dpi=130); plt.close(fig)
        fig, ax = plt.subplots(figsize=(11, 3.5))
        c = p.cumsum()
        ax.fill_between(c.index, c - c.cummax(), 0, color="tab:red", alpha=0.5)
        ax.set_title("Drawdown, % of capital"); ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.grid(alpha=0.3); fig.tight_layout(); fig.savefig(self.img / "drawdown.png", dpi=130); plt.close(fig)
        yr = p.groupby(p.index.year).sum()
        fig, ax = plt.subplots(figsize=(11, 3.8))
        ax.bar(yr.index, yr.values, color=["tab:green" if v > 0 else "tab:red" for v in yr.values])
        ax.set_title("Return by calendar year, % of capital")
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0)); ax.grid(alpha=0.3, axis="y")
        fig.tight_layout(); fig.savefig(self.img / "annual_returns.png", dpi=130); plt.close(fig)

    def heatmap(self, t: pd.DataFrame, name: str, title: str):
        fig, ax = plt.subplots(figsize=(1.6 * len(t.columns) + 2, 0.45 * len(t) + 1.5))
        im = ax.imshow(t.to_numpy(dtype=float), cmap="RdYlGn", vmin=-1.5, vmax=1.5, aspect="auto")
        ax.set_xticks(range(len(t.columns)), t.columns, rotation=20, ha="right"); ax.set_yticks(range(len(t)), t.index)
        for (i, j), v in np.ndenumerate(t.to_numpy(dtype=float)):
            if np.isfinite(v):
                ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=9)
        fig.colorbar(im, ax=ax, label="Sharpe"); ax.set_title(title)
        fig.tight_layout(); fig.savefig(self.img / name, dpi=130); plt.close(fig)

    def build(self) -> str:
        p, bench, by_class, oos = self.run_dataset("futures")
        self.n_all = len(self.builder.inp.price.columns)
        capm, pbo = self.capm_table(), self.pbo_table()
        oos = pd.Timestamp(oos, tz="UTC")
        roll = self.rolling(p)
        ext_table, p_ext = self.extension_check(p)
        roll_ext = self.rolling(p_ext) if p_ext is not None else None
        self.plots(p, bench, roll, oos, by_class, self.stats_box(p, pbo), roll_ext,
                   0 if ext_table is None else int(ext_table.columns[1].split()[0]))
        latest = float(roll.iloc[-1])
        pct = float((roll <= latest).mean())
        dec = pd.DataFrame({f"{d}s": {"Sharpe": sharpe(p[(p.index.year >= d) & (p.index.year < d + 10)]),
                                     "return/yr": p[(p.index.year >= d) & (p.index.year < d + 10)].mean() * DAYS}
                            for d in range(1970, 2030, 10)}).T
        dec.index.name = "decade"
        weak = self.weak_windows(roll, p, oos)
        periods = {"1970-2021": ("1970", "2021"), "2010-2021": ("2010", "2021"), "2022-now": ("2022", None)}
        for w in weak.index[:2]:
            a, b = w.split(" to ")
            periods[f"weak {a[:4]}-{b[:4]}"] = (a, b)
        ct = self.class_table(by_class, periods)
        self.heatmap(ct, "class_sharpe_futures.png", "Strategy 9 Sharpe by asset class and period (futures)")
        perp_txt = ""
        if (self.s.panel_dir / "total_return.csv").exists():
            pp, _, pcls, _ = self.run_dataset("perps")
            per = {"2015-2021": ("2015", "2021"), "2022-now": ("2022", None)}
            ft = self.class_table(by_class, per).add_prefix("futures ")
            pt = self.class_table(pcls, per).add_prefix("perps+backfill ")
            both = pd.concat([ft, pt], axis=1)
            self.heatmap(both, "class_sharpe_perps_vs_futures.png", "Same strategy, futures data vs perp data")
            yrs = pd.DataFrame({"futures": {y: sharpe(p[str(y)]) for y in range(2018, 2027)},
                                "perps+backfill": {y: sharpe(pp[str(y)]) for y in range(2018, 2027)}})
            yrs.index.name = "year"
            perp_txt = ("\n## Is it crypto and perps, or every market?\n\n![perps vs futures](img/class_sharpe_perps_vs_futures.png)\n\n"
                        "Sharpe of the same Strategy 9 on two independent datasets, by year:\n\n" + md(yrs) + "\n")
        full = {"Sharpe": sharpe(p), "Sharpe 1970-2021": sharpe(p[:"2021"]), "Sharpe 2022-now": sharpe(p["2022":]),
                "return/yr": p.mean() * DAYS, "vol": p.std() * np.sqrt(DAYS), "max drawdown": (p.cumsum() - p.cumsum().cummax()).min(),
                "average rolling 5y Sharpe": roll.mean(), "latest 5y Sharpe": latest,
                "share of past 5y windows at or below latest": pct}
        text = "\n".join([
            "# Backtest report: Strategy 9 on 1970-2026 futures", "",
            "Carver's back-adjusted futures (1970 to March 2024), extended to today with perps and Yahoo. Fixed $100k capital, 25% risk target, 1-day execution lag, costs scaled by volatility. Every estimate uses past data only, so every period below is effectively out-of-sample for the model's own estimates.", "",
            md(pd.DataFrame({"value": full}).rename_axis("metric")), "",
            "![equity curve](img/equity_curve.png)", "", "![annual returns](img/annual_returns.png)", "",
            "![drawdown](img/drawdown.png)", "",
            "## Skill vs luck: CAPM-style regression", "",
            "Daily strategy returns regressed on each benchmark: return = alpha + beta x benchmark + noise. "
            "alpha_t above about 2 means the alpha is unlikely to be luck; beta near 0 means the returns are not hidden market exposure.", "",
            md(capm), "",
            "## Probability of backtest overfitting (CSCV)", "",
            "Bailey, Borwein, Lopez de Prado and Zhu (2015). 18 variants (6 sets of trend speeds x 3 buffer sizes); returns cut into 16 blocks; "
            "every half/half split is tried. PBO = share of splits where the best in-sample variant ranks below the median out-of-sample.", "",
            md(pbo), "",
            "## Sharpe by decade", "", md(dec), "",
            *(["## Data check: is the recent drop caused by the extended data?", "",
               "Carver's public data ends 29 March 2024; after that only the markets mapped to perps or Yahoo continue. "
               "Same strategy, all markets vs only the markets that continue:", "", md(ext_table), ""] if ext_table is not None else []),
            "## Is 2022-now just a weak period?", "",
            "![rolling sharpe](img/rolling_sharpe.png)", "",
            f"The latest 5-year Sharpe is {latest:.2f}. {pct:.0%} of all 5-year windows since 1975 were as weak or weaker. "
            "Weakest earlier 5-year windows (non-overlapping) and what followed:", "",
            md(weak), "",
            "## Which markets are weak?", "", "![class sharpe](img/class_sharpe_futures.png)", "",
            md(ct), "", perp_txt])
        (self.out / "backtest_report.md").write_text(text)
        return text
