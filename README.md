# ACRT-CTA — Multiple trend speeds for perps and futures

A replication of Strategy 9 from Robert Carver's *Advanced Futures Trading Strategies* (six EWMAC trend speeds, volatility targeting, forecast and instrument diversification multipliers, buffering), adapted to trade perpetual futures on crypto and tokenized real-world assets.

The repository contains:

- a data pipeline that builds clean daily (00:00 UTC) price, funding and cost data for Hyperliquid perps, backfilled from CoinGecko, Binance, KuCoin and Yahoo;
- a 50-year futures dataset (Carver's back-adjusted futures from pysystemtrade, 1970 to March 2024, extended to today with perps and Yahoo), used to check that the code reproduces the book;
- the strategy, a Monte Carlo robustness check, CAPM-style alpha/beta regressions and the probability of backtest overfitting (PBO).

**To replicate the results, go to [How to replicate](#how-to-replicate) at the end of this page.**

**Latest version:** the strategy now follows the trend of whole asset classes ("baskets") on perps that could really be traded. See [What changed](#what-changed-since-the-last-version).

Full methodology (pipeline, formulas, costs, biases handled): [`docs/methodology.md`](docs/methodology.md). Full backtest report with all tables and charts: run `python scripts/report.py` to generate `docs/backtest_report.md` and `docs/img/`.

## What changed since the last version

The last version on GitHub (27 November 2026) was Strategy 9 as in the book, tested on 50 years of futures. That part is unchanged, and its results below still hold. New is an improved strategy, tested on live perps since 2020.

| | Before | Now | Why |
|---|---|---|---|
| Signal | each market's own trend | **the trend of its asset class** (all coins together, all stocks together) | a cleaner signal: the average of many markets has less noise |
| Carry in the signal | - | **none**: the signal uses price moves only | carry is a separate strategy. The profit still includes the funding really paid or received |
| Largest risk per market | no limit | **10%** | with few liquid stock perps, one market could get half of the risk |
| Risk target | 25% | **15%** | smaller drawdowns |
| Risk between coins | the book's groups | **every coin gets the same risk** | clusters of similar coins were tried too, but tiny price differences reshuffled them and changed the result |
| Markets tested | any market with price history | **only live, liquid perps** on Hyperliquid, Bybit or Binance, with the funding of that exchange | no trades that were impossible at the time |
| Check on unseen years | 2022 on (futures) | designed on 2020 to 2023, checked on 2024 to 2026 | |

### Results on live perps

![Trend on live perps](docs/img/trend_upgrade_equity.png)

After fees, spread, slippage and funding, $100,000 fixed, 15% risk target, up to 26 November 2026. Drawdowns are in % of the starting capital.

| | Strategy 9, 2020-23 | **Final, 2020-23** | Strategy 9, 2024 on | **Final, 2024 on** |
|---|---|---|---|---|
| Sharpe | 0.56 | **1.13** | -0.57 | **-0.16** |
| Return a year | 8.2% | **20.4%** | -9.7% | **-2.6%** |
| Volatility | 14.7% | **18.1%** | 17.1% | **16.1%** |
| Average drawdown | -9.1% | **-10.6%** | -22.0% | **-20.9%** |
| Worst drawdown | -24.7% | **-26.4%** | -51.2% | **-36.1%** |

**Trend on perps has not made money since 2024.** The new version loses less than Strategy 9, but it still loses. Calmer, choppier markets explain much of it: see [Why is 2024 onwards weak?](#why-is-2024-onwards-weak)

Alpha and beta of the final version against Bitcoin:

| Period | α (annual) | t(α) | β | R² |
|---|---|---|---|---|
| 2020 to 2023 | 16.8% | 1.92 | 0.08 | 0.08 |
| 2024 on | -3.8% | -0.41 | 0.07 | 0.04 |
| All | 8.1% | 1.27 | 0.07 | 0.06 |

A t-statistic below 2 means that luck cannot be ruled out.

### Why is 2024 onwards weak?

**Mainly because markets became calmer and choppier. The strategy still earns in trending months and loses in choppy ones, as before.**

![When trend earns](docs/img/trend_regimes.png)

| Return a year | choppy months | middle | trending months |
|---|---|---|---|
| Perps, 2020 to 2023 | -20% | -1% | **+76%** |
| Perps, 2024 on | -14% | -4% | **+12%** |
| Futures, 1970 to 2009 | -5% | +19% | **+51%** |
| Futures, 2010 to 2021 | +1% | 0% | **+53%** |
| Futures, 2022 on | -13% | -3% | **+38%** |

1. **The pattern is the same in every period.** Trending months pay, choppy months cost money. This is how trend following is meant to work, and 50 years of futures show the same.
2. **Markets became calmer.** Bitcoin's volatility was low (compared with its own past) on 74% of the days since 2024, against 40% before. Trend earns little on calm days: -1% a year in 2020-23, -9% since 2024.
3. **Choppy months became more common than trending ones:** 13 against 11 since 2024, 15 against 17 before.

**How much does this explain?**

| Return a year | |
|---|---|
| Really earned in 2020 to 2023 | +20.4% |
| Expected since 2024, if it behaved as in 2020-23 on equally calm or wild days | +8.5% |
| Really earned since 2024 | -2.6% |
| Gap | 11 points; 90% range -12 to +34 |

Calmer markets alone more than halve the expected return. The remaining gap is within normal luck, so the later years do **not** show that the strategy failed out of sample.

**They do not prove that it works either.** Trending months pay less than before (+12% instead of +76%, only 11 months), the return since 2024 is still negative, and whether a month was trending is only known afterwards. More data is needed to confirm that profits return when markets trend again.

Bars for wild days since 2024 rest on only 29 days. Carry is our separate project, shown for comparison only.

### Overfitting (PBO) and other checks

| Check | Result |
|---|---|
| **Probability of backtest overfitting** (60 variants, 12,870 splits) | **41%**. 0% is ideal, 50% means the backtest cannot pick a good variant |
| Chance that the best variant loses on unseen data | 16% |
| Best variant of 2020-23 | Sharpe 1.19, then -0.11 since 2024 (6th of 60) |
| Better than Strategy 9 in 2,000 reshuffled histories | 92% (2020-23), 74% (2024 on); 95% would be convincing |
| 169 futures markets, Sharpe against Strategy 9 | 1.39 against 1.43 (1970-2021), 0.41 against 0.11 (2022 on) |
| Random price noise of 0.05% | Sharpe since 2024 between -0.17 and -0.14 |
| Trading 2 or 3 days late | -0.15 and 0.00 since 2024 |
| Costs doubled | 1.05 (2020-23), -0.42 (2024 on) |
| Without the 5 best markets | 0.84 (2020-23), -0.23 (2024 on) |
| Without the best quarter (early 2021) | 0.45 (2020-23) |

Basket only was chosen after both periods had been seen, so 2024 to 2026 is no longer a fully clean test. Only new data can confirm it.

![Sensitivity](docs/img/trend_upgrade_sensitivity.png)

### Tested and not used

| Idea | Why not |
|---|---|
| Bell-curve taper (smaller positions in extreme trends) | no reliable gain |
| 50% own trend + 50% basket | lower Sharpe than basket only in both periods |
| Bitcoin hedge | smaller drawdown, but it removes the moves trend is meant to catch: Sharpe -0.52 since 2024 |
| Trend measured against Bitcoin | lost the gains of 2020 to 2023 |
| Volatility adjustment, normalised trend (book strategies 12, 13, 17) | small or no gain |
| Cutting positions when funding is expensive | better since 2024, worse before |

Details: [`docs/trend_upgrade.md`](docs/trend_upgrade.md) and `experiments/`.

### Errors found and fixed

- PAXG (gold inside the coin basket), OIL (a second WTI) and USTECH (a second Nasdaq-100) were counted twice and are removed.
- A price check used the average of the whole history. It now uses past days only (27 of 261,447 market-days changed).
- A stock split (Kioxia, September 2026) looked like a 68% loss.
- The Monte Carlo script read futures data up to 2025; it now stops at the end of 2021, before the test period.
- Prices agree with those of Bybit and Binance: correlation 0.999 on 230,000 market-days.

## How it works

### 1. Data

![Data funnel](docs/img/data_funnel.png)

| Source | What we take | Period | Used for |
|---|---|---|---|
| Carver's [pysystemtrade](https://github.com/robcarver17/pysystemtrade) | back-adjusted and current-contract daily prices, contract sizes, commissions, half-spreads | 1969 to Mar 2024 | the 50-year futures dataset (the book's own data) |
| Hyperliquid API | daily perp candles, hourly funding settlements, order-book snapshots, fees, margin tiers, contract specs (all dexes incl. HIP-3, delisted included) | 2023 to today | perp prices, funding, trading costs; extending futures past Mar 2024 |
| CoinGecko Pro | crypto daily prices and volumes; tokenized-RWA prices; coin categories | 2013 to today | backfilling crypto history before a perp existed |
| Binance spot (public mirror), KuCoin spot | daily candles | 2017 to today | second and third crypto backfill sources, spike checks |
| Yahoo Finance | stocks, ETFs, continuous futures, cash indices, FX | 2014 to today | backfilling RWA perps; 26 extra research markets (Treasury, grain and VIX ETFs, FX, non-US indices); extending futures past Mar 2024 |

Cleaning, in order: Yahoo FX dates shifted one day; stock splits detected against Yahoo plus a manual `corporate_actions.csv`; illiquid early days of new coins trimmed; one-day spikes removed when a second source disagrees; decimal errors removed (price over 5× from its 3-week median); everything resampled to 00:00 UTC. Sources are joined by a rolling price ratio and only if their returns correlate (0.75 for crypto sources, 0.4 for Yahoo). Futures past March 2024 continue on the perp (with funding) or on Yahoo, only if weekly returns correlate at least 0.8 with Carver's series; Yahoo contract-roll jumps (over 4× recent volatility) are set to zero.

### 2. Asset classes and groups

Instruments are weighted top-down, as in the book: equal risk to each asset class, then to each sub-group inside the class, then to each instrument inside the group. Only instruments that are tradable that day count.

| Book asset class | Futures markets | Sub-groups (futures) | First year | Perp examples |
|---|---|---|---|---|
| Bonds & rates | 31 | US, EMEA, Asia | 1978 | US Treasury ETFs (research) |
| Equity indices | 48 | US, EMEA, Asia | 1982 | S&P 500, Nasdaq-100, Nikkei, KOSPI 200 |
| FX | 32 | developed, emerging, crosses | 1972 | EUR, JPY, GBP |
| Metals & crypto | 14 | precious, industrial, crypto | 1970 | gold, silver, copper, BTC, ETH and 240+ coins |
| Energies | 11 | crude, gas, products, other | 1980 | WTI, Brent, natural gas |
| Agricultural | 30 | grains, softs, meats, dairy, index | 1969 | grain and sugar ETFs (research) |
| Volatility | 3 | US, EMEA, Asia | 2006 | VIX ETF (research) |

The futures sub-groups come from `config/futures.yaml`, the perp ones from `config/book_classes.csv`. Two data-driven alternatives are also built in (`grouping.method`): **residual-correlation clustering**, which removes the market factor (BTC for crypto, Nasdaq-100 for equities) with a rolling OLS beta over the past 730 days and Ward-clusters the remaining correlations into 8 groups each year, and **CoinGecko categories** (meme, AI, DeFi, L1, L2 and so on) as a cross-check.

### 3. Strategy

This is Strategy 9, the base. The final version replaces the price in the second box by the index of the asset class (the average of `daily price move / yesterday's volatility` over the markets tradable the day before), limits each market to 10% of the risk, and uses a 15% risk target.

```mermaid
flowchart TD
    P["Daily price at 00:00 UTC<br/>back-adjusted for futures"] --> V["Risk: blended volatility<br/>0.7 x 32-day EW + 0.3 x 10-year average<br/>annualised with sqrt 365, yesterday's value"]
    P --> E["Six trend speeds<br/>EWMAC 2/8, 4/16, 8/32, 16/64, 32/128, 64/256<br/>raw = fast EMA - slow EMA, divided by price volatility"]
    V --> E
    E --> S["Forecast scaling<br/>x scalar so average |forecast| = 10, cap at +/-20"]
    S --> C{"Cost filter per speed and market<br/>cost per trade x turnover + funding<br/>below 0.15 Sharpe?"}
    C -->|"yes"| K["Combine surviving speeds equally<br/>x FDM (cap 2), cap again at +/-20"]
    C -->|"no"| X["Speed dropped"]
    K --> W["Position = forecast / 10 x capital x IDM x weight x 25% / (price x volatility)<br/>weights: class, then sub-group, then instrument; IDM cap 2.5"]
    W --> B["Buffer: trade only if outside target +/- 10% of the average position,<br/>and only to the edge of the band"]
    B --> T["Trade at the next day's price"]
    T --> L["P&L = price change + funding - fees, spread and slippage"]
```

| Setting | Value | Why |
|---|---|---|
| Capital | $100,000, fixed (not compounded) | the book's convention |
| Risk target | 25% a year | half-Kelly for a Sharpe of 0.5 or more |
| Trend speeds | EWMAC 2, 4, 8, 16, 32, 64 (slow = 4 × fast) | the book's Strategy 9 |
| Forecast scalar | estimated from our own data: 10 ÷ average \|raw forecast\|, pooled over markets, past data only; the book's value until 5,000 observations | each daily \|raw\| capped at 5× that day's median so one broken series (LUNC's crash) can't distort it |
| Forecast cap | ±20 (twice the average position) | the book |
| Speed cost limit | 0.15 Sharpe a year | the book; funding cost included for perps |
| FDM / IDM | from past correlations, recalculated monthly; caps 2 and 2.5 | the book's Appendix B |
| Buffer | 10% of the average position | the book's default (Monte Carlo below shows the trade-off) |
| Execution lag | 1 day | no look-ahead |
| Trading costs | perps: taker fee × HIP-3 multiplier + half spread + order-book slippage; futures: Carver's half-spread + commission | scaled by volatility then vs now for past periods (book p.133) |

**Why Monte Carlo.** A backtest is one draw of history, and settings estimated from it are noisy. `monte_carlo.py` builds 50 alternative histories from random blocks of real dates (average 20 days), **the same dates for every market**, so crashes and correlations stay together. It uses only the years before the test period (futures: 1970 to 2021).

| Setting, estimated in 50 histories | Typical | 90% range |
|---|---|---|
| Forecast scalar, fastest speed (EWMAC 2) | 14.3 | 14.2 to 14.4 |
| Forecast scalar, slowest speed (EWMAC 64) | 2.41 | 2.31 to 2.52 |
| FDM, all six speeds | 1.27 | 1.27 to 1.28 |
| IDM | 2.50 | 2.49 to 2.50 (at its cap) |

The settings barely move, so they do not depend on one lucky stretch of history. For the buffer, a wider band always saves cost but follows the target less closely:

| Buffer | 0% | 10% | 20% | 30% | 50% |
|---|---|---|---|---|---|
| Trading cost a year | 6.7% | 5.2% | 4.3% | 3.7% | 2.7% |
| Distance from the target (tracking error) | 0% | 1.8% | 3.4% | 4.9% | 7.8% |

The script's own rule (the smallest buffer with 80% of the possible saving) would pick 50%. **We keep the book's 10%**, because it stays close to the signal, and the final strategy gives similar results with any buffer from 0% to 50%.

## Results of Strategy 9 (futures, 1970–2026)

169 futures markets in the book's seven asset classes, $100k fixed capital, 25% annual risk target, one-day execution lag, trading costs from Carver's spread and commission data scaled by volatility for past periods. Every estimate (volatility, forecast scalars, FDM, IDM, weights) uses past data only.

> Chart: cumulative return with Sharpe, alpha, beta and PBO. Generate it with `python scripts/report.py` (saved to `docs/img/equity_curve.png`).

| | Full 1970–2026 | 1970–2021 | 2022–now |
|---|---|---|---|
| Sharpe ratio | 1.34 ± 0.18 | 1.43 ± 0.20 | 0.11 ± 0.45 |
| Annual return | 34.4% | 37.5% | 2.1% |
| Annual volatility | 25.7% | 26.2% | 19.1% |
| Average drawdown (% of capital) | −11.9% | −10.6% | −24.6% |

For comparison, the book reports a Sharpe ratio of 1.14 and an average drawdown of −11.2% for Strategy 9 on its 102-market portfolio; ours is 1.40 with an average drawdown of −11.1% on Carver's data to March 2024.

> Chart: Sharpe by asset class and period. Generated by `python scripts/report.py` (`docs/img/class_sharpe_futures.png`).

### Skill vs luck: CAPM-style regression

Daily strategy returns regressed on each benchmark: *return = α + β × benchmark + ε*. A t-statistic on α above about 2 means the excess return is unlikely to be luck; β near 0 means the return is not hidden market exposure.

| Benchmark | Period | α (annual) | t(α) | β | t(β) | R² |
|---|---|---|---|---|---|---|
| Long-only portfolio (book's benchmark) | 1970–2026 | 34.5% | 10.09 | −0.00 | −0.49 | 0.00 |
| | 1970–2021 | 37.4% | 10.24 | 0.01 | 0.71 | 0.00 |
| | 2022–now | 2.0% | 0.24 | −0.14 | −6.06 | 0.02 |
| S&P 500 buy-and-hold | 1970–2026 | 24.8% | 7.17 | −0.17 | −17.41 | 0.02 |
| | 1970–2021 | 27.4% | 7.34 | −0.17 | −16.29 | 0.02 |
| | 2022–now | 3.6% | 0.43 | −0.16 | −6.34 | 0.02 |
| Bitcoin buy-and-hold (since 2017) | 2017–2026 | 2.8% | 0.42 | −0.01 | −2.16 | 0.00 |
| | 2022–now | 2.6% | 0.30 | −0.04 | −4.38 | 0.01 |

Over the full history the alpha is large and statistically strong (t = 7 to 10) with a beta near zero or slightly negative: the returns come from trend-following, not from being long the market. Since 2022 the alpha is still positive but too small and too short to be distinguished from zero.

### Probability of backtest overfitting

Combinatorially symmetric cross-validation (Bailey, Borwein, López de Prado and Zhu, 2015). Eighteen variants (six sets of trend speeds × three buffer widths); the return history is cut into 16 blocks and every half/half split is tested (12,870 splits). PBO is the share of splits in which the best in-sample variant ranks below the median out-of-sample.

| Statistic | Value |
|---|---|
| Probability of backtest overfitting | **2.6%** |
| Median logit of the winner's out-of-sample rank | 2.14 |
| Probability the winner loses money out-of-sample | 0.0% |
| Sharpe of the winner, in-sample → out-of-sample | 1.34 → 1.32 |
| Variants / blocks / splits | 18 / 16 / 12,870 |

The choice of trend speeds and buffer width does not drive the result: every variant scores between Sharpe 1.00 and 1.39, and the best in-sample variant keeps almost all of its Sharpe out-of-sample.

## Why returns decayed after 2010

| Decade | Sharpe | Annual return |
|---|---|---|
| 1970s | 2.43 | 75% |
| 1980s | 1.30 | 39% |
| 1990s | 1.29 | 29% |
| 2000s | 1.39 | 37% |
| 2010s | 0.67 | 14% |
| 2020s | 0.27 | 6% |

1. **It matches the book and the industry.** Carver notes that Strategy 9's average return since 2010 is roughly half of the earlier level. Professional trend followers saw the same: the SG Trend Index had its [second-largest drawdown since 2000 (−20.4%, May 2024 to May 2025)](https://publishedresearch.cambridgeassociates.com/?p=19140), with fast reversals such as the April 2025 tariff shock hurting trend signals. In our backtest the recent weakness is concentrated after April 2024 (Sharpe −0.43 from April 2024 to now, against 0.67 from January 2022 to March 2024).
2. **It is broad, not one market.** The asset-class chart shows equity and FX trends turning flat or negative after 2010, and energies and bonds weak since 2022, while agricultural and volatility stayed positive. A data or code problem would not hit classes this unevenly in a pattern that matches the industry.
3. **Weak five-year stretches have happened before and were followed by recoveries:**

   | Weakest earlier 5-year windows | Sharpe in window | Sharpe in the next 3 years |
   |---|---|---|
   | Mar 2015 – Mar 2020 | 0.16 | 0.80 |
   | Dec 2008 – Dec 2013 | 0.18 | 1.33 |
   | Aug 1990 – Aug 1995 | 0.72 | 2.16 |
   | Dec 1998 – Dec 2003 | 0.90 | 1.46 |

   The latest five-year window (Sharpe 0.04) is the weakest on record: only 2% of windows since 1975 were as weak. That is a genuine warning, not something to explain away. With five-year Sharpe standard errors of about ±0.45, it is still consistent with a lower but positive long-run edge.
4. **It is not caused by our data extension.** Carver's public data ends in March 2024; later data comes from perps and Yahoo for 56 of the 169 markets. The same strategy on only those 56 markets scores the same as the full portfolio in 2022 to March 2024 (0.68 vs 0.67) and after (−0.41 vs −0.43), and switching off the Yahoo roll-jump filter makes the recent period worse (−0.77), not better.

Commonly suggested reasons for the long-run decline (not tested here): more capital following trend signals, central-bank intervention after 2008 cutting trends short, and more abrupt policy-driven reversals. The book's remedy for weak trend periods is diversifying into strategies that earn money for other reasons, starting with carry (Strategy 10), which for perps is the funding rate this pipeline already collects.

## Repository layout

```
config/            settings.yaml, universe and asset-class maps, futures and extension mappings
scripts/           one script per pipeline step (see below)
src/acrt/          sources/ (CoinGecko, Binance, KuCoin, Hyperliquid, Yahoo, Carver), cleaning,
                   stitching, panel, costs, futures dataset, strategy/ (core, engine, steps,
                   grouping, montecarlo, pbo, run, advanced = final version, validation),
                   traded.py (live perps only), report/
experiments/       side studies; can be deleted without breaking anything
tests/             104 tests (fake-API end-to-end, no-look-ahead, formulas, PBO, extension)
docs/              methodology.md, trend_upgrade.md (final version), backtest_report.md, img/
```

## Limitations

- Live perps: Bybit and Binance only list perps that still exist, so 2020 to 2023 is probably a bit too good.
- Live perps: spreads come from a few order-book recordings in late 2026, scaled back by volatility and volume.
- Before a perp existed, perp markets are backtested on backfilled spot, index or futures prices with funding set to 0.
- Carver's futures list contains markets that trade today (some survivorship bias, as the book also notes).
- Only 56 of 169 futures markets continue past March 2024; non-US equity indices continue on cash indices.
- Carver designed Strategy 9 knowing data up to 2021, so only 2022 onward is truly unseen by the design.
- Hyperliquid's minimum order size is a $10 placeholder (unverified).

## How to replicate

There are two ways. **Option A is enough to check every result of the strategy.**

| | Option A: use our data | Option B: rebuild the data |
|---|---|---|
| Time | about 5 minutes | about one night |
| Needs | `acrt-cta-data.zip` (ask us, it is not on GitHub) and about 4 GB of free memory | a CoinGecko Pro key |
| Result | exactly the numbers in this README | nearly the same, because newer days and today's spreads are included |

Both need **Python 3.10 or newer** and **Git**. On Windows, type `python` instead of `python3`, and `.venv\Scripts\activate` instead of `source .venv/bin/activate`.

### Option A: use our data

**1. Get the code**
```bash
git clone https://github.com/TobDeveloper/acrt-cta.git ACRT-CTA
cd ACRT-CTA
```

**2. Unzip the data into this folder.** Type `unzip ` with a space, drag the zip into the terminal and press Enter:
```bash
unzip /path/to/acrt-cta-data.zip
```
`ls data` must now show `panel_futures` and `panel_traded`.

**3. Install**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**4. Check the final strategy** (under a minute)
```bash
python quick_check.py
```
It must end with **`Replicated: every Sharpe matches the README.`**

**5. Go deeper** (each one is optional)

| Command | What it does | Time | Result |
|---|---|---|---|
| `python scripts/improve_trend.py` | the full report: all versions, PBO, sensitivity, charts | about 20 min | `docs/trend_upgrade.md` |
| `python scripts/backtest.py --steps 8` | Strategy 9 on 50 years of futures | 1 min | `data/backtest/summary.md` |
| `python scripts/pbo.py` | PBO of Strategy 9 | 3 min | `data/backtest/pbo.json` |
| `python scripts/monte_carlo.py` | stability of the settings in 50 shuffled histories | 30 min | `data/backtest/monte_carlo_choice.json` |
| `python scripts/report.py` | futures report with charts | 1 min | `docs/backtest_report.md` |
| `python -m pytest tests -q` | 104 tests, no internet needed | 10 sec | |

### Option B: rebuild the data from the sources

**1. Get both projects.** Keep these exact folder names, next to each other. The second one downloads the Bybit and Binance history.
```bash
git clone https://github.com/TobDeveloper/acrt-cta.git ACRT-CTA
git clone https://github.com/TobDeveloper/acrt-pure-carry.git ACRT-Carry
cd ACRT-CTA
```

**2. Install and add the key**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```
Open `.env` in a text editor, paste the CoinGecko Pro key, save, then test the connections:
```bash
python scripts/check_connection.py
```

**3. Download.** Keep the computer awake: funding took us about 9 hours. If something stops, run the same command again, it continues where it was.
```bash
python scripts/pull_prices.py
python scripts/pull_funding.py
python scripts/build_dataset.py
python scripts/snapshot_costs.py
python scripts/build_costs.py
python scripts/pull_futures.py
(cd ../ACRT-Carry && python scripts/pull_venues.py)
```

**4. Build the live-perp data and run the report**
```bash
python scripts/build_traded.py
python scripts/improve_trend.py
```
Do not run `discover_universe.py` for a replication: it makes a new market list, and the list we used is already in `config/universe.csv`. Use a separate folder for option B, so it does not overwrite the data of option A.

### If something goes wrong

| Message | Fix |
|---|---|
| `The data is missing` | unzip `acrt-cta-data.zip` inside the `ACRT-CTA` folder |
| `No module named ...` | `source .venv/bin/activate`, then `pip install -r requirements.txt` |
| `Does NOT match the README` | the code or the data is from another version: `git pull`, and unzip the data again |
| an exchange `cannot be reached` or HTTP 451 | the exchange blocks that country or network. The script skips it |

Every step writes a log to `logs/`. `data/`, `logs/` and `.env` are never committed.
