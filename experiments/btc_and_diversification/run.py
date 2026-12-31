"""Quick research: where the drawdown comes from, hedging Bitcoin, trend against Bitcoin, and more asset classes.
Changes nothing in the strategy; the folder can be deleted. Usage: python experiments/btc_and_diversification/run.py"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "src"), str(ROOT / "scripts")]

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from improve_trend import validator
from models import HedgedTrend, SignalOnly, against_btc, wider_universe

from acrt.config import Settings
from acrt.strategy.advanced import AdvancedTrend, Score, TrendParams

PARAMS = TrendParams(taper_peak=None, coin_weight=0.5, buffer=0.10, max_weight=0.10)
START, SPLIT = "2020-01-01", "2024-01-01"


def drawdown_table(model, result) -> tuple[pd.DataFrame, dict]:
    r = result.returns.loc[START:]
    curve = r.cumsum()
    low = (curve - curve.cummax()).idxmin()
    top = curve.loc[:low].idxmax()
    inside = slice(top + pd.Timedelta(days=1), low)
    pnl = (result.pnl["price"] + result.pnl["funding"] + result.pnl["cost"]).loc[inside] / model.capital * 100
    held = result.holdings.shift(1).loc[inside]
    rows = {}
    for c in model.inp.classes.unique():
        names = model.inp.classes.index[model.inp.classes == c]
        rows[c] = {"long": pnl[names].where(held[names] > 0).sum().sum(), "short": pnl[names].where(held[names] < 0).sum().sum()}
    table = pd.DataFrame(rows).T
    table["total"] = pnl.T.groupby(model.inp.classes).sum().sum(axis=1)
    facts = {"top": top.date(), "low": low.date(), "points": curve[low] - curve[top], "account": (1 + curve[low]) / (1 + curve[top]) - 1}
    return table.round(1), facts


def one_way(model, result) -> pd.Series:
    """Net position / total position in coins. 100% means every coin is on the same side."""
    coins = model.inp.classes.index[model.inp.classes == "crypto"]
    usd = (result.holdings * model.ledger.mark(result.holdings))[coins].loc[START:]
    return (usd.sum(axis=1).abs() / usd.abs().sum(axis=1).replace(0, np.nan)).groupby(usd.index.year).mean()


def links(inp) -> pd.DataFrame:
    full = pd.read_csv(ROOT / "data/panel/price_series.csv", index_col=0, parse_dates=True)
    week = np.log(full).diff().resample("W").sum(min_count=3).loc[START:]
    coins = [c for c in inp.classes.index[inp.classes == "crypto"] if c != "BTC" and inp.eligible[c].sum() > 300]
    groups = {"other coins": coins, "stock indices": ["SP500", "NASDAQ100", "JP225"], "single US stocks": ["NVDA", "TSLA", "AAPL", "AMZN", "META"],
              "gold and silver": ["GOLD_commodity", "SILVER_commodity"], "oil and gas": ["BRENT", "WTI", "NATGAS"],
              "currencies": ["EUR_fx", "GBP", "JPY"], "US bonds": ["BOND_TLT", "BOND_IEF"], "grains": ["AG_CORN", "AG_WHEAT", "AG_SOY"]}
    corr = lambda x, names: x[[c for c in names if c in x]].corrwith(x["BTC"]).mean()
    return pd.DataFrame({k: {"2020 to 2023": corr(week.loc[:"2023"], g), "2024 on": corr(week.loc["2024":], g)} for k, g in groups.items()}).T.round(2)


def gain(base: pd.Series, new: pd.Series, samples: int = 2000, block: int = 30) -> tuple[float, float]:
    x = pd.concat([base, new], axis=1).dropna().to_numpy()
    rng, sr = np.random.default_rng(7), lambda z: z.mean(0) / z.std(0) * np.sqrt(365)
    wins = 0
    for _ in range(samples):
        jump = rng.random(len(x)) < 1 / block
        jump[0] = True
        starts = rng.integers(len(x), size=len(x))
        last = np.maximum.accumulate(np.where(jump, np.arange(len(x)), 0))
        s = sr(x[(starts[last] + np.arange(len(x)) - last) % len(x)])
        wins += s[1] > s[0]
    s = sr(x)
    return s[1] - s[0], wins / samples


def main() -> str:
    needed = [ROOT / "data/panel/price_series.csv", ROOT / "../ACRT-Carry/data/raw/rates/interest.csv"]
    if missing := [str(p) for p in needed if not p.exists()]:
        raise SystemExit("This side study needs the full data rebuild (README, option B). Missing: " + ", ".join(missing))
    v = validator("traded")
    v.cfg["strategy"]["grouping"]["method"] = "residual"    # coin clusters, as used when this was studied
    v.cfg["strategy"]["risk_target"] = 0.25    # the target used when this was studied; the final strategy now uses 15%
    model, inp = AdvancedTrend(v.inp, v.cfg), v.inp
    base = model.run(PARAMS)
    wide = AdvancedTrend(wider_universe(Settings(), inp), v.cfg)
    pair = AdvancedTrend(against_btc(inp), v.cfg)
    own = TrendParams(coin_weight=1.0, max_weight=0.10)
    runs = {
        "base: 50% own + 50% basket, 10% limit": base.returns,
        "1. hedge half of the Bitcoin exposure": HedgedTrend(model, 0.5).run(PARAMS).returns,
        "1. hedge all of the Bitcoin exposure": HedgedTrend(model, 1.0).run(PARAMS).returns,
        "2. trend against Bitcoin, coin long / BTC short": pair.run(own).returns,
        "2. same, with a basket": pair.run(PARAMS).returns,
        "2. same, coin / BTC price ratio": AdvancedTrend(against_btc(inp, True), v.cfg).run(own).returns,
        "2. trend against Bitcoin, coin traded alone": SignalOnly(inp, v.cfg).run(own).returns,
        "3. more asset classes since 2020 (assumed)": wide.run(PARAMS).returns,
        "3. more asset classes + full Bitcoin hedge": HedgedTrend(wide, 1.0).run(PARAMS).returns,
    }
    runs = {k: r.loc[START:] for k, r in runs.items()}
    vol = lambda r: r.std() * np.sqrt(365)
    rows = {}
    for name, r in runs.items():
        early, late = Score.of(r.loc[:SPLIT]), Score.of(r.loc[SPLIT:])
        same = Score.of(r * vol(runs[next(iter(runs))]) / vol(r))
        rows[name] = {"Sharpe 2020-23": f"{early['sharpe']:.2f}", "Sharpe 2024 on": f"{late['sharpe']:.2f}", "return 2020-23": f"{early['return']:.1%}",
                      "return 2024 on": f"{late['return']:.1%}", "volatility": f"{vol(r):.1%}", "average drawdown": f"{Score.of(r)['avg_dd']:.1%}",
                      "worst drawdown": f"{Score.of(r)['max_dd']:.1%}", "worst drawdown at equal volatility": f"{same['max_dd']:.1%}",
                      "link to BTC 2024 on": f"{r.loc[SPLIT:].corr(inp.ret['BTC']):.2f}"}
    table = pd.DataFrame(rows).T.rename_axis("version")
    first = runs[next(iter(runs))]
    luck = {}
    for name, r in list(runs.items())[1:]:
        a, b = gain(first.loc[:SPLIT], r.loc[:SPLIT]), gain(first.loc[SPLIT:], r.loc[SPLIT:])
        luck[name] = {"2020-23": f"{a[0]:+.2f} ({a[1]:.0%})", "2024 on": f"{b[0]:+.2f} ({b[1]:.0%})"}
    falls, facts = drawdown_table(model, base)
    w = wide.run(PARAMS)
    by_class = ((w.pnl["price"] + w.pnl["funding"] + w.pnl["cost"]).loc[START:] / model.capital * 100).T.groupby(wide.inp.classes).sum().T
    lev = (w.holdings.abs() * wide.ledger.mark(w.holdings) / model.capital).loc[START:].sum(axis=1)

    fig, ax = plt.subplots(figsize=(10, 5))
    for name, color in (("base: 50% own + 50% basket, 10% limit", "#8a8f98"), ("1. hedge all of the Bitcoin exposure", "#2a78d6"),
                        ("2. trend against Bitcoin, coin long / BTC short", "#eb6834"), ("3. more asset classes since 2020 (assumed)", "#1baf7a")):
        ax.plot(runs[name].cumsum() * 100, color=color, lw=1.6, label=name)
    ax.axvline(pd.Timestamp(SPLIT, tz="UTC"), color="#d64545", ls="--", lw=1)
    ax.set(title="Trend: Bitcoin hedge, trend against Bitcoin, more asset classes", ylabel="% of starting capital")
    ax.grid(alpha=0.25)
    ax.legend(frameon=False, fontsize=8.5)
    fig.savefig(HERE / "comparison.png", dpi=140, bbox_inches="tight")

    md = lambda t: t.reset_index().to_markdown(index=False)
    text = ["# Bitcoin hedge, trend against Bitcoin, and more asset classes", "", "Live perps, after costs and funding, $100,000 fixed. ![](comparison.png)", "",
            "## Where the worst drawdown comes from", "",
            f"From {facts['top']} to {facts['low']}: {facts['points']:.1%} of the starting capital, or {facts['account']:.1%} of the account at its peak.", "",
            "% of starting capital, by asset class and side:", "", md(falls.rename_axis("class")), "",
            "Share of coin positions pointing the same way:", "", md(one_way(model, base).map("{:.0%}".format).rename("one way").to_frame().rename_axis("year")), "",
            "## How strongly is each group linked to Bitcoin? (average weekly correlation)", "", md(links(inp).rename_axis("group")), "",
            "## Results", "", md(table), "", "Sharpe gained over the base, and the share of 2,000 reshuffled histories in which it was better (50% = coin flip):", "",
            md(pd.DataFrame(luck).T.rename_axis("version")), "", "## More asset classes: profit by class (% of capital)", "",
            md(by_class.groupby(by_class.index.year).sum().round(1).rename_axis("year")), "", f"Total position: {lev.mean():.1f} times capital on average, {lev.max():.1f} at most.", ""]
    (HERE / "RESULTS.md").write_text("\n".join(text))
    pd.DataFrame(runs).to_csv(HERE / "daily_returns.csv")
    return "\n".join(text)


if __name__ == "__main__":
    print(main())
