from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

CONTROL = "final (control)"
COLORS = {CONTROL: "#8a8f98", "Strategy 13: calm or wild market": "#1baf7a", "Strategy 17: normalised trend, no carry": "#eb6834", "funding cut": "#2a78d6"}

CONCLUSION = [
    "## Conclusion", "",
    "| Rule | Verdict | Why |", "|---|---|---|",
    "| Strategy 13: calm or wild market | **best candidate** | a higher Sharpe in all four samples, and the book found the same; on perps since 2024 the gain is close to zero |",
    "| Strategy 12: adjust strong trends | skip | the gain is tiny, and the book's author would not trade it either |",
    "| Strategy 14: no carry in the signal | no clear gain | better in 2020-23, slightly worse since 2024 |",
    "| Strategy 17: normalised trend | no | worse on perps with or without carry, no change on futures |",
    "| Strategy 18: a third each | no | the basket is already half of our signal; adding normalised trend to it does not help |",
    "| Funding cut | not proven | better since 2024, worse in 2020-23, no gain over all years |", "",
    "Trend still has no reliable profit since 2024 with any of them."]


def results(t: pd.DataFrame, first: str, second: str) -> str:
    out = pd.DataFrame(index=t.index)
    for label, period in ((first, "design"), (second, "check")):
        out[f"Sharpe {label}"] = t[f"sharpe {period}"].map("{:.2f}".format)
        out[f"return {label}"] = t[f"return {period}"].map("{:.1%}".format)
    out["Sharpe, all years"] = t["sharpe all"].map("{:.2f}".format)
    out["average drawdown"] = t["avg_dd all"].map("{:.1%}".format)
    out["worst drawdown"] = t["max_dd all"].map("{:.1%}".format)
    return out.reset_index().to_markdown(index=False, disable_numparse=True)


def luck(t: pd.DataFrame, first: str, second: str) -> str:
    cell = lambda p: [f"{g:+.2f} ({b:.0%})" for g, b in zip(t[f"gain {p}"], t[f"better {p}"])]
    return pd.DataFrame({first: cell("design"), second: cell("check"), "all years": cell("all")}, t.index).reset_index().to_markdown(index=False, disable_numparse=True)


def plot(here: Path) -> None:
    r = pd.read_csv(here / "traded_returns.csv", index_col=0, parse_dates=True)
    fig, ax = plt.subplots(figsize=(10, 5))
    for name, color in COLORS.items():
        ax.plot(r[name].cumsum() * 100, color=color, lw=1.8, label="final version: 50% basket, 10% limit, Bitcoin hedge" if name == CONTROL else f"+ {name}")
    ax.axvline(pd.Timestamp("2024-01-01", tz="UTC"), color="#d64545", ls="--", lw=1)
    ax.set_title("Trend at a 15% risk target: the book's rules and the funding cut")
    ax.set_ylabel("% of starting capital")
    ax.grid(alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.savefig(here / "comparison.png", dpi=140, bbox_inches="tight")


def write(here: Path) -> str:
    load = lambda name, **k: pd.read_csv(here / f"{name}.csv", index_col=0, **k)
    plot(here)
    facts = json.loads((here / "grid.json").read_text())
    years, sides = load("traded_years", header=[0, 1]).round(1), load("traded_sides", header=[0, 1]).round(1)
    for t in (years, sides):
        t.columns = [f"{'control' if a == CONTROL else 'with cut'}: {b}" for a, b in t.columns]
    predict = pd.read_csv(here / "traded_predict.csv")
    predict["Sharpe of the price move"] = predict["Sharpe of the price move"].map("{:.2f}".format)
    live, old = ("2020-23", "2024 on"), ("1970-2021", "2022 on")
    parts = ["# Funding rule and the book's Strategies 12, 13, 14, 17 and 18", "",
             "Each rule is added alone to the version of that day (50% basket, 10% limit, full Bitcoin hedge, coin clusters, 15% risk). The main numbers inside the rules come from the book, none was tuned here.",
             "The final strategy no longer has the hedge and the clusters, so new runs differ slightly.",
             "Live perps, after costs and funding, fixed $100,000. **Not mixed with the carry strategy.**", "", "![](comparison.png)", "", *CONCLUSION, "",
             "## Live perps", "", results(load("traded"), *live), "",
             "Sharpe gained over the control, and how often it was better in 2,000 reshuffled histories (50% = coin flip, 95% = convincing):", "",
             luck(load("traded_luck"), *live), "", "## 169 futures markets (no funding there, so no funding cut and no Bitcoin hedge)", "", results(load("futures"), *old), "",
             luck(load("futures_luck"), *old), "", "## Funding cut", "", "new forecast = old forecast - 30 x (yearly funding paid / volatility), never below zero.", "",
             "Other strengths and averaging periods:", "", results(load("traded_cut"), *live), "",
             "How well does the price follow the trend forecast, by the funding that has to be paid (yearly, per unit of volatility)? Before costs and funding:", "",
             predict.to_markdown(index=False, disable_numparse=True), "",
             "Profit by year, % of capital:", "", years.rename_axis("year").reset_index().to_markdown(index=False), "",
             "Long and short positions, before the Bitcoin hedge:", "", sides.rename_axis("year").reset_index().to_markdown(index=False), "",
             "## Overfitting", "", f"{facts['pbo']['variants']} combinations of the rules. Probability of overfitting: {facts['pbo']['pbo']:.0%}.", "",
             pd.Series(facts["curse"], name="value").rename_axis("measure").to_frame().to_markdown(disable_numparse=True), ""]
    text = "\n".join(parts)
    (here / "RESULTS.md").write_text(text)
    return text
