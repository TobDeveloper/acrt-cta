"""Is the weak result since 2024 explained by fewer trends? Trend and carry are looked at separately, never mixed.
Changes nothing in the strategy; the folder can be deleted.

Usage: python experiments/trend_regimes/run.py [carry returns.csv]
Without the ACRT-Carry project next to this one, the carry rows are left out."""
import sys
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from improve_trend import validator

from acrt.strategy.validation import TrendValidator

SQ = np.sqrt(365)
CARRY = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "../ACRT-Carry/data/backtest/carry/returns.csv"
KINDS, LEVELS = ["choppy", "middle", "trending"], ["calm", "normal", "wild"]


def month(index) -> pd.PeriodIndex:
    return index.tz_localize(None).to_period("M")


def trendiness(v) -> pd.Series:
    """Per month, the average over tradable markets of |total move| / (volatility x root of days). Straight moves score high,
    back-and-forth moves low. It is only known after the month, so it explains results but cannot be traded."""
    m = v.model
    z = ((v.inp.ret + v.inp.funding.fillna(0.0)) / (m.sigma.shift(1) / SQ)).clip(-6, 6).where(m.base_active.shift(1, fill_value=False)).loc[v.start:]
    n = z.notna().groupby(month(z.index)).sum()
    return (z.groupby(month(z.index)).sum().abs() / np.sqrt(n)).where(n.ge(0.8 * n.max(axis=1), axis=0)).mean(axis=1)


def volatility_level(v) -> pd.Series:
    """Bitcoin's volatility the day before, ranked against its own past."""
    rank = v.model.sigma["BTC"].shift(1).expanding(365).rank(pct=True)
    return pd.cut(rank, [0, 1 / 3, 2 / 3, 1], labels=LEVELS)


def table(series: dict[str, pd.Series], group: pd.Series, order: list[str]) -> pd.DataFrame:
    rows = {}
    for name, r in series.items():
        g = group.reindex(r.index).to_numpy()
        rows[name] = {k: f"{r[g == k].mean() * 365:+.1%} (Sharpe {r[g == k].mean() / r[g == k].std() * SQ:.2f}, {np.mean(g == k):.0%} of days)" if (g == k).sum() > 20 else "-" for k in order}
    return pd.DataFrame(rows).T.rename_axis("yearly return")


def split_of_the_fall(r: pd.Series, group: pd.Series, split, order) -> tuple[float, float, float]:
    """Fall in yearly return = fewer good days + less profit on the same kind of day."""
    a, b = r[r.index < split], r[r.index >= split]
    share = lambda x: group.reindex(x.index).value_counts(normalize=True).reindex(order).fillna(0)
    mean = lambda x: x.groupby(group.reindex(x.index).to_numpy(), observed=True).mean().reindex(order).fillna(0) * 365
    return (b.mean() - a.mean()) * 365, ((share(b) - share(a)) * (mean(a) + mean(b)) / 2).sum(), ((mean(b) - mean(a)) * (share(a) + share(b)) / 2).sum()


def expected_since_split(r: pd.Series, level: pd.Series, split, samples: int = 4000, block: int = 30) -> dict[str, str]:
    """What the early years would have earned with the later mix of calm and wild days, and is the gap to reality more than luck?"""
    a, b = r[r.index < split], r[r.index >= split]
    share = level.reindex(b.index).value_counts(normalize=True).to_dict()
    kinds, rng = level.reindex(a.index).to_numpy(), np.random.default_rng(7)
    mixed = lambda x, g: sum(w * x[g == k].mean() for k, w in share.items() if (g == k).any()) * 365
    gaps = []
    for _ in range(samples):
        i, j = (TrendValidator._blocks(len(x), block, rng) for x in (a, b))
        gaps.append(mixed(a.to_numpy()[i], kinds[i]) - b.to_numpy()[j].mean() * 365)
    low, high = np.percentile(gaps, [5, 95])
    expected, real = mixed(a.to_numpy(), kinds), b.mean() * 365
    return {"return of the early years": f"{a.mean() * 365:+.1%}", "the same behaviour with the later mix of days": f"{expected:+.1%}", "really earned": f"{real:+.1%}",
            "gap": f"{expected - real:+.1%}", "90% range of the gap": f"{low:+.1%} to {high:+.1%}"}


def main() -> str:
    v = validator("traded")
    trend, mixed, hedged = (v.returns(p) for p in (v.final, replace(v.final, coin_weight=0.5), replace(v.final, btc_hedge=1.0)))
    carry = pd.read_csv(CARRY, index_col=0, parse_dates=True)["return"] if CARRY.exists() else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    t = trendiness(v)
    kind = pd.qcut(t.rank(method="first"), 3, labels=KINDS)
    days = pd.Series(month(trend.index).map(kind).astype(object), trend.index)
    level = volatility_level(v).astype(object)
    cut = lambda r, name: {f"{name}, 2020-23": r[r.index < v.split], f"{name}, 2024 on": r[r.index >= v.split]}
    shown = {**cut(trend, "trend"), **cut(mixed, "50% own trend + 50% basket"), **cut(hedged, "trend with Bitcoin hedge")}
    both = {"carry, May 2023 on": carry, "carry, 2024 on": carry[carry.index >= v.split]} if len(carry) else {}
    falls = pd.DataFrame({name: dict(zip(["fall in yearly return", "because such days became rarer", "because the same kind of day earned less"],
                                         (f"{x:+.1%}" for x in split_of_the_fall(trend, g, v.split, o))))
                          for name, g, o in (("trending or choppy months", days, KINDS), ("calm or wild days", level, LEVELS))}).T.rename_axis("split by")

    f = validator("futures")
    fr, ft = f.returns(f.final), trendiness(f)
    fk = pd.Series(month(fr.index).map(pd.qcut(ft.rank(method="first"), 3, labels=KINDS)).astype(object), fr.index)
    old = {"futures, 1970-2009": fr.loc[:"2009"], "futures, 2010-2021": fr.loc["2010":"2021"], "futures, 2022 on": fr.loc["2022":]}
    ratio = pd.DataFrame({"trendiness": {"perps, 2020-23": t[t.index < "2024"].mean(), "perps, 2024 on": t[t.index >= "2024"].mean(),
                                         "futures, 1970-2009": ft[ft.index < "2010"].mean(), "futures, 2010-2021": ft[(ft.index >= "2010") & (ft.index < "2022")].mean(),
                                         "futures, 2022 on": ft[ft.index >= "2022"].mean()}}).round(2).rename_axis("period")

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), sharey=True)
    for ax, group, order, title in ((axes[0], days, KINDS, "By kind of month (known only afterwards)"), (axes[1], level, LEVELS, "By Bitcoin's volatility (known the day before)")):
        lines = [(trend[trend.index < v.split], "#8a8f98", "trend, 2020 to 2023"), (trend[trend.index >= v.split], "#2a78d6", "trend, 2024 on")]
        lines += [(both["carry, 2024 on"], "#1baf7a", "carry, 2024 on")] if both else []
        for i, (r, color, label) in enumerate(lines):
            g = group.reindex(r.index).to_numpy()
            bars = ax.bar(np.arange(3) + (i - 1) * 0.27, [r[g == k].mean() * 36500 for k in order], width=0.25, color=color, label=label)
            ax.bar_label(bars, fmt="%.0f%%", fontsize=8.5, padding=2)
        ax.set_xticks(range(3), order)
        ax.axhline(0, color="black", lw=0.8)
        ax.set_title(title)
        ax.grid(axis="y", alpha=0.25)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("return a year")
    axes[0].legend(frameon=False, loc="upper left")
    fig.tight_layout()
    fig.savefig(HERE / "regimes.png", dpi=140, bbox_inches="tight")

    md = lambda x: x.reset_index().to_markdown(index=False, disable_numparse=True)
    text = "\n".join(["# When do trend and carry earn?", "", "Two separate strategies, not mixed. After costs and funding.", "", "![](regimes.png)", "",
                      "## Trending or choppy months", "", "Months are sorted by how straight the average market moved, then cut in three equal groups.", "",
                      md(table({**shown, **both}, days, KINDS)), "", "## Calm or wild days (Bitcoin volatility the day before, against its own past)", "",
                      md(table({**shown, **both}, level, LEVELS)), "", "## What explains the fall since 2024?", "", md(falls), "",
                      "## Is the result since 2024 worse than calm markets alone would explain?", "",
                      md(pd.Series(expected_since_split(trend, level, v.split), name="value").rename_axis("yearly return").to_frame()), "",
                      "The range includes zero, so the later years are not provably worse than the early years were in similar markets. It does not prove that they are equally good: the range is wide.", "",
                      "## Futures, 1970 on", "", md(table(old, fk, KINDS)), "", "How straight markets moved (a pure random walk scores about 0.8 or slightly less):", "", md(ratio), "",
                      f"Months since 2024: {int((kind[kind.index >= '2024'] == 'trending').sum())} trending, {int((kind[kind.index >= '2024'] == 'choppy').sum())} choppy. "
                      "So few months can mislead.", ""])
    (HERE / "RESULTS.md").write_text(text)
    return text


if __name__ == "__main__":
    print(main())
