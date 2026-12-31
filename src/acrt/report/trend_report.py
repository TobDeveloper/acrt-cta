from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ..strategy.advanced import Score, TrendParams
from ..strategy.validation import BASE, TrendValidator


class TrendReport:
    """Runs one dataset at a time, keeps the numbers in data/backtest/trend_upgrade, then writes the report from them."""

    BLUE, ORANGE, RED, GREY = "#2a78d6", "#eb6834", "#d64545", "#8a8f98"
    PERCENT = {"return", "vol", "avg_dd", "max_dd", "return per year"}
    NAMES = {"return": "return / year", "vol": "volatility", "sharpe": "Sharpe", "calmar": "Calmar",
             "avg_dd": "average drawdown", "max_dd": "worst drawdown", "monthly_skew": "monthly skew", "turnover": "turnover / year"}

    def __init__(self, root: Path, out: Path):
        self.root, self.out, self.images = root, out / "trend_upgrade", root / "docs" / "img"
        for d in (self.out, self.images):
            d.mkdir(parents=True, exist_ok=True)
        plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.alpha": 0.25,
                             "axes.axisbelow": True, "legend.frameon": False, "font.size": 10})

    def _keep(self, name: str, table: pd.DataFrame) -> None:
        table.to_csv(self.out / f"{name}.csv")

    def _load(self, name: str, index: int | list[int] = 0) -> pd.DataFrame:
        return pd.read_csv(self.out / f"{name}.csv", index_col=index)

    def compute(self, dataset: str, v: TrendValidator, full: bool) -> None:
        self._keep(f"{dataset}_versions", v.comparison())
        self._keep(f"{dataset}_paired", v.paired())
        self._keep(f"{dataset}_returns", pd.DataFrame({n: v.returns(p) for n, p in v.versions().items()} | {"final": v.returns(v.final)}))
        if not full:
            return
        grid = v.grid()
        self._keep(f"{dataset}_grid", grid)
        self._keep(f"{dataset}_sensitivity", v.sensitivity())
        self._keep(f"{dataset}_regimes", v.regimes("BTC", ["Strategy 9 (control)", "+ 50% basket, 10% limit", "+ basket only, 10% limit"]))
        self._keep(f"{dataset}_classes_before", v.by_class(BASE))
        self._keep(f"{dataset}_classes_after", v.by_class(v.final))
        self._keep(f"{dataset}_benchmarks", v.benchmarks(v.final, ["BTC", "NASDAQ100"]))
        parts = v.run(v.final).extra["parts"].loc[v.start:]
        self._keep(f"{dataset}_parts", parts)
        facts = {"pbo": v.overfitting(grid), "curse": v.chosen_by_design(grid), "practical": v.practical(v.final),
                 "split": str(v.split.date()), "final": v.final.name}
        (self.out / f"{dataset}_facts.json").write_text(json.dumps(facts, indent=2, default=float))

    @classmethod
    def pretty(cls, t: pd.DataFrame, columns: list[str] | None = None) -> str:
        t = t[columns] if columns else t
        out = t.astype(object).copy()
        for c in t:
            if c in cls.PERCENT:
                out[c] = [f"{x:.1%}" for x in t[c].astype(float)]
            elif pd.api.types.is_numeric_dtype(t[c]):
                out[c] = [f"{x:.0f}" if c in ("turnover", "quarters", "days") else f"{x:.2f}" for x in t[c].astype(float)]
        return out.rename(columns=cls.NAMES).reset_index().to_markdown(index=False, disable_numparse=True)

    def _save(self, fig, name: str) -> None:
        fig.savefig(self.images / f"{name}.png", dpi=140, bbox_inches="tight")
        plt.close(fig)

    def plot_taper(self, peak: float) -> None:
        z = np.linspace(-4, 4, 400)
        a = 1 / (2 * peak ** 2)
        k = 10 * (1 + 2 * a) / np.sqrt(2 / np.pi)
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.plot(z, np.clip(z * 12.533, -20, 20), color=self.GREY, lw=1.8, label="Strategy 9: rises, then stays at the maximum")
        ax.plot(z, k * z * np.exp(-a * z ** 2), color=self.BLUE, lw=2, label=f"taper: largest at z = {peak}, then smaller")
        ax.set(xlabel="strength of the trend (standard deviations)", ylabel="forecast (10 = normal position)", title="How the taper changes position size")
        ax.legend(loc="upper left")
        self._save(fig, "trend_taper")

    def plot_equity(self, split: str) -> None:
        r = self._load("traded_returns").set_axis(pd.to_datetime(self._load("traded_returns").index), axis=0)
        fig, ax = plt.subplots(figsize=(10, 5))
        for name, color in (("Strategy 9 (control)", self.GREY), ("+ 50% basket, 10% limit", self.ORANGE), ("final", self.BLUE)):
            label = "final: basket only, 10% limit" if name == "final" else name
            ax.plot(r[name].cumsum() * 100, color=color, lw=2 if name == "final" else 1.3, label=label)
        edge = pd.Timestamp(split, tz="UTC")
        ax.axvline(edge, color=self.RED, lw=1.2, ls="--")
        for text, side in (("design years  ", "right"), ("  later years, used to check", "left")):
            ax.text(edge, 1.01, text, transform=ax.get_xaxis_transform(), ha=side, fontsize=9)
        line = lambda x: (f"return {x['return']:.1%} a year, volatility {x['vol']:.1%}\nSharpe {x['sharpe']:.2f}, "
                          f"average drawdown {x['avg_dd']:.1%}, worst {x['max_dd']:.1%}")
        f = r["final"].dropna()
        ax.text(0.985, 0.04, "final version\n2020 to 2023: " + line(Score.of(f[f.index < edge])) + "\n2024 on: " + line(Score.of(f[f.index >= edge])),
                transform=ax.transAxes, ha="right", va="bottom", fontsize=8.5, bbox={"boxstyle": "round", "facecolor": "white", "edgecolor": self.GREY})
        ax.set_title("Trend on live perps, after costs and funding", pad=22)
        ax.set_ylabel("% of capital")
        ax.set_ylim(bottom=-45)
        ax.legend(loc="upper left", fontsize=8.5)
        self._save(fig, "trend_upgrade_equity")

    def plot_gain(self) -> None:
        fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), sharey=True)
        for ax, (data, title) in zip(axes, (("traded", "Live perps"), ("futures", "169 futures markets"))):
            t = self._load(f"{data}_paired")[::-1]
            y = np.arange(len(t))
            for period, color, shift in (("design", self.GREY, 0.18), ("check", self.BLUE, -0.18)):
                mid = t[f"gain {period}"]
                ax.errorbar(mid, y + shift, xerr=[mid - t[f"low {period}"], t[f"high {period}"] - mid], fmt="o", color=color, ms=4, lw=1.3,
                            label={"design": "earlier years", "check": "later years"}[period])
            ax.axvline(0, color=self.RED, lw=1)
            ax.set_yticks(y, t.index)
            ax.set(title=title, xlabel="Sharpe gained over Strategy 9, with 90% range")
        axes[0].legend(loc="lower right", fontsize=8)
        self._save(fig, "trend_upgrade_gain")

    def plot_sensitivity(self) -> None:
        t = self._load("traded_sensitivity", [0, 1])[::-1]
        fig, ax = plt.subplots(figsize=(11, 9))
        y = np.arange(len(t))
        ax.barh(y + 0.19, t["sharpe design"], height=0.36, color=self.GREY, label="2020 to 2023")
        ax.barh(y - 0.19, t["sharpe check"], height=0.36, color=self.BLUE, label="2024 on")
        ax.set_yticks(y, [f"{a}: {b}" for a, b in t.index])
        ax.axvline(0, color="black", lw=0.8)
        ax.set(title="Changing one setting at a time", xlabel="Sharpe ratio")
        for x, (key, name, form) in enumerate((("return", "return", "{:.1%}"), ("vol", "volatility", "{:.1%}"), ("sharpe", "Sharpe", "{:.2f}"), ("avg_dd", "average\ndrawdown", "{:.1%}"))):
            at = 1.05 + 0.1 * x
            ax.text(at, 1.0, name, transform=ax.transAxes, ha="center", va="bottom", fontweight="bold", fontsize=9)
            for i, value in enumerate(t[key]):
                ax.text(at, i, form.format(value), transform=ax.get_yaxis_transform(), ha="center", va="center", fontsize=8.5)
        ax.set_ylim(-0.7, len(t) - 0.3)
        ax.legend(loc="lower right")
        self._save(fig, "trend_upgrade_sensitivity")

    def tables(self) -> dict[str, str]:
        facts = json.loads((self.out / "traded_facts.json").read_text())
        keys = ["return", "vol", "sharpe", "calmar", "avg_dd", "max_dd", "monthly_skew", "turnover"]
        names = {"design": "2020 to 2023", "check": "2024 on"}
        out = {}
        for p, label in names.items():
            out[f"Live perps, {label}"] = self.pretty(self._load("traded_versions", [0, 1]).loc[p], keys)
        for p, label in {"design": "1970 to 2021", "check": "2022 on"}.items():
            out[f"Futures, {label}"] = self.pretty(self._load("futures_versions", [0, 1]).loc[p], keys)
        for data, title in (("traded", "live perps"), ("futures", "futures")):
            t = self._load(f"{data}_paired")
            shown = pd.DataFrame({k: [f"{g:+.2f} ({c:.0%})" for g, c in zip(t[f"gain {p}"], t[f"chance better {p}"])]
                                  for p, k in (("design", "earlier years"), ("check", "later years"))}, t.index)
            out[f"Is it better than Strategy 9? {title}"] = shown.reset_index().to_markdown(index=False, disable_numparse=True)
        out["Up, sideways and down markets"] = self.pretty(self._load("traded_regimes", [0, 1]))
        before, after = self._load("traded_classes_before"), self._load("traded_classes_after")
        out["Profit by asset class, Strategy 9 (% of capital)"] = before.reset_index().to_markdown(index=False)
        out["Profit by asset class, final (% of capital)"] = after.reset_index().to_markdown(index=False)
        pbo = facts["pbo"]
        out["Overfitting"] = pd.DataFrame({"value": {
            "probability of overfitting (PBO)": f"{pbo['pbo']:.1%}", "chance the best variant loses on unseen data": f"{pbo['prob_oos_loss']:.1%}",
            "variants": pbo["variants"], "ways of splitting history": f"{pbo['splits']:,}", **facts["curse"]}}).rename_axis("measure").to_markdown(disable_numparse=True)
        out["Sensitivity"] = self.pretty(self._load("traded_sensitivity", [0, 1]))
        out["Market exposure"] = self.pretty(self._load("traded_benchmarks", [0, 1]), ["alpha_ann", "alpha_t", "beta", "beta_t", "r2"])
        out["Could it really be traded?"] = pd.DataFrame({"value": facts["practical"]}).rename_axis("measure").to_markdown()
        return out

    def write(self, peak: float) -> Path:
        split = json.loads((self.out / "traded_facts.json").read_text())["split"]
        self.plot_taper(peak)
        self.plot_equity(split)
        self.plot_gain()
        self.plot_sensitivity()
        path = self.root / "docs" / "trend_upgrade.md"
        text = path.read_text()
        for name, table in self.tables().items():
            start, end = f"<!-- table: {name} -->", "<!-- end -->"
            if start in text:
                head, rest = text.split(start, 1)
                text = f"{head}{start}\n\n{table}\n\n{end}{rest.split(end, 1)[1]}"
        path.write_text(text)
        return path


def final_params(plan: dict) -> TrendParams:
    return TrendParams(**plan["final"])
