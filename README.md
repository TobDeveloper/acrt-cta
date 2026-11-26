# ACRT-CTA — data pipeline

This pipeline gets the data for Carver's Strategy 9 (multiple trend-following rules), adapted from futures to perps on crypto and tokenized assets.

It produces one clean daily price history per instrument, plus the traded perp's own prices and funding rates. The strategy code will be built on top of this.

## 1. One-time setup (Mac Terminal)

```bash
cd ~/Desktop/ACRT-CTA
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
open -e .env        # paste your CoinGecko Pro key after COINGECKO_API_KEY=, then save
python scripts/check_connection.py   # every line should say OK
```

In every new Terminal window, run `cd ~/Desktop/ACRT-CTA && source .venv/bin/activate` first.

## 2. Run it

```bash
python scripts/run_all.py
```

The first run takes roughly 20–40 minutes, depending on how many perps pass the volume filter. Re-running the same day reuses anything downloaded in the last 20 hours.

| Step | Script | What it does |
|---|---|---|
| 1 | `discover_universe.py` | Lists every perp on Hyperliquid (native and all HIP-3 dexes such as trade.xyz), **delisted ones included**. Binance USD-M can be added in settings where it isn't geo-blocked. Sorts each market into an asset class and links it to its price sources. Writes `config/universe.csv`. |
| 2 | `pull_prices.py` | Downloads daily history from every source linked to an instrument into `data/raw/<source>/`. |
| 3 | `pull_funding.py` | Downloads funding-rate history into `data/raw/funding/`. This is **not** part of `run_all` unless you add `--with-funding`. The first full run is slow (Hyperliquid funding is hourly, 500 rows per call), so start with `--only BTC ETH GOLD`. |
| 4 | `build_dataset.py` | Cleans each source, joins them into one series per instrument, and builds the 00:00 UTC perp panel (price, funding, returns, eligibility) plus the reports. No internet needed; takes seconds. |

Useful flags:
- `run_all.py --skip-discover` keeps today's universe exactly as you edited it.
- `pull_prices.py --only BTC GOLD --force` re-downloads just those instruments.

## 3. Outputs: the perp panel (`data/panel/`)

Every file has one row per **00:00 UTC timestamp** (`time_utc`) and one column per instrument. A row stamped T holds only information available at T, so nothing looks ahead.

| File | Contents |
|---|---|
| `price_series.csv` | **P(i,t)**: the daily close. This is the traded perp's own price once it is listed. Before that, it is the cleaned spot, tokenized or Yahoo history, rescaled to join the perp smoothly. Adjusted for splits but **not** for funding. This is what the EWMAC trend signals use. |
| `funding_series.csv` | **f(i,t)**: the sum of every funding rate settled in the 24 hours up to T (hourly on Hyperliquid, every 8h on Binance). Positive means longs pay. Blank where unknown. |
| `price_return.csv` | P(t) / P(t−1) − 1 |
| `total_return.csv` | **r(i,t) = P(t)/P(t−1) − 1 − f(t)**: the return from holding the perp long. Use it for volatility, position sizing and P&L. Where funding is unknown, it is taken as 0; check `funding_known` in the per-instrument files. |
| `eligible.csv` | 1 if the instrument was tradable at T, decided only with information available at T (see section 6). |
| `perp_listed.csv`, `adv30_usd.csv`, `price_filled.csv` | The inputs behind `eligible`, plus which prices were carried forward over a weekend or holiday. |
| `instruments/<X>.csv` | All of the above for one instrument, plus `price_source`, `perp_age_days`, `history_days` and `funding_known`. |

`data/reports/` holds `coverage.md` (read this after every build), `coverage.csv`, `splices.csv`, `cleaning_log.csv` (every change made to the data) and `splits_applied.csv`.

Funding comes from step 3: run `python scripts/pull_funding.py` before building, or f stays blank. The first full pull takes a few hours because Hyperliquid funding is hourly. After that it only fetches new rows.

## 4. How the price series is built

**Clean each source first** (`src/acrt/clean.py`). Every change is logged in `cleaning_log.csv`.

1. **Timestamps.** Every exchange source and CoinGecko close at 00:00 UTC; I checked this by matching daily moves across sources. Yahoo stock closes (US 21:00 UTC) are used as the latest price before the next 00:00 UTC. Yahoo FX bars are stamped one day late, so they are moved back a day.
2. **Splits.** Tokenized stocks and stock perps are not split-adjusted: Netflix's token went from 1113 to 111 on its 10-for-1 split. Splits are found by comparing each source with Yahoo's adjusted prices, and earlier prices are divided by the split factor. Add any splits the check misses to `config/corporate_actions.csv`.
3. **New listings.** A coin's first days of spot data are often junk (thin markets, launch chaos). Crypto spot history starts only once 14-day median volume reaches $1M, and never in a coin's first week.
4. **Spikes.** A one-day move that fully reverses the next day is removed, unless another source with the same 00:00 UTC timing shows it too. A move several sources agree on is real, like Moderna's +163% day. With no second source, only extreme reversals are repaired.

**Then stitch.** The traded perp comes first. Older sources fill the dates before it, rescaled to match on the days they share. Rescaling keeps every daily percentage move unchanged, and those moves are all the volatility estimate and EWMAC use. A backfill is rejected if its daily moves don't track the series (correlation below 0.75 for sources priced at the same time of day, 0.4 for Yahoo). A perp listed only days ago still inherits the older history; that's flagged `SHORT_OVERLAP`.

**Missing data.** A missing day is first filled from another source. Gaps of up to 4 days, mostly weekends in the Yahoo era, carry the last price forward: the return on those days is 0 and they're marked in `price_filled`. Longer gaps stay blank, and no return is computed across them. A series is never carried past its last real price, so a delisted perp simply ends.

**Where history comes from, by asset class**

| Asset class | After the perp lists | Before that | Typical history |
|---|---|---|---|
| Crypto | Perp | CoinGecko → Binance spot → KuCoin spot | Up to 12 years for majors |
| Stocks, ETFs | Perp | CoinGecko tokenized (from Jul 2025) → Yahoo | 10+ years |
| Commodities | Perp | CoinGecko tokenized (gold/silver from 2019) → Yahoo futures | 10+ years |
| Indices, FX | Perp | Yahoo | 10+ years where the ticker is mapped |
| Pre-IPO | Perp only | — | Months |

**Known limit.** Yahoo's continuous futures (`CL=F`, `NG=F`) jump at each contract roll, and the oil and gas perps roll differently. Those jumps add noise to the commodity history before the perp existed; `NATGAS` is flagged for it. Fixing this properly needs per-contract futures data.

## 5. Editing the universe

`config/universe.csv` has one row per instrument, and you can edit it in Excel or Numbers:

- **`include`**: set to 0 to drop an instrument.
- **`coingecko_id`, `coingecko_rwa_id`, `yahoo`, `binance_spot`, `kucoin_spot`**: fix any wrong mapping. Crypto symbols are matched to the highest market-cap coin with that symbol, which is usually right but not always. A wrong match shows up as `LOW_CORR:` in the coverage report.
- **`asset_class`**: rows marked `other` had no category from their venue and need one set by hand.

Re-running step 1 keeps all your edits. It only refreshes the venue columns (listed markets, volume) and fills in blanks.

`config/aliases.yaml` merges different names for the same underlying (for example `xyz:GOLD` and `XAUUSDT` both become `GOLD`) and holds Yahoo tickers for commodities, indices and FX. Add lines there as new markets appear.

**Manual data.** Drop a CSV with `date,close` columns into `data/manual/<INSTRUMENT>.csv` and it becomes a source for that instrument. This is how to add Parcl real-estate index history (from the Parcl Labs API, which needs its own key) or any other source.

## 5b. Trading costs, leverage and contract specs

All of this comes from Hyperliquid's API; nothing is typed in by hand:

- **Maker/taker fees**: from `userFees`. Add `HL_ADDRESS=0x...` (your *public* wallet address) to `.env` to get your own tier, staking and referral discounts. Without it, base tier-0 rates are used.
- **HIP-3 fee multiplier**: from `perpDexs` (deployer fee scale) and each market's growth mode. trade.xyz markets cost 2× the base rate, or 0.2× in growth mode.
- **Builder fee**: 0 when you trade through the API directly. Set `costs.builder_fee_bps` if you route orders through a frontend's builder code.
- **Spread and depth**: from `l2Book` snapshots. Order books have no history endpoint, so **run step 5 in a loop for 1–2 weeks**.
- **Max leverage, margin tiers, isolated-only, size decimals, open-interest caps**: from `metaAndAssetCtxs`, `marginTables` and `perpDexLimits`.

```bash
python scripts/snapshot_costs.py --loop --every 60   # leave running; Ctrl+C to stop
python scripts/build_costs.py                        # -> data/panel/costs_and_specs.csv
```

`costs_and_specs.csv` gives, per instrument:
- fees (maker, taker and builder) and spread;
- cost per trade = taker fee + half the spread + builder fee;
- cost in Sharpe-ratio units (cost ÷ annual volatility);
- Carver's maximum turnover (0.15 ÷ cost) and which EWMAC speeds pass it;
- max leverage, margin mode and OI cap.

Raw API responses are kept in `data/meta/specs_raw/<time>/` so every number can be checked.

## 6. Survivorship bias and point-in-time eligibility

Survivorship bias means testing only on things that survived. A universe of "perps that are liquid today" leaves out every coin that died or was delisted. That inflates backtest results, because you never hold the losers. The pipeline guards against it in three ways:

1. **Delisted perps are kept.** Discovery includes Hyperliquid markets marked delisted (`hl_delisted = 1`). Their history is pulled, and their series ends at the last candle.
2. **No filtering on today's volume.** `min_24h_volume_usd` is 0. Liquidity is judged as of each day instead: `adv30_usd` is the perp's own 30-day average dollar volume, measured up to that day.
3. **Point-in-time `eligible` flag.** An instrument can be traded on day T only if all of these hold on T:
   - the perp was listed;
   - it had been listed for at least 14 days;
   - its 30-day average volume was at least $1M;
   - there were at least 60 real price observations.

   Thresholds are in `settings.yaml` under `panel`.

**What remains.** Before Hyperliquid's perps existed (2023 for crypto, October 2025 for HIP-3 markets), the universe is still only things that later got a Hyperliquid perp. Coins that died in 2017–2022 never appear. So:
- The **honest backtest** is the period when `eligible = 1`.
- The longer pre-perp history is for **warming up the signals** (volatility estimate, EWMAC), not for judging performance.

Extending the universe backwards would need delisted coins from CoinGecko's inactive list and a point-in-time top-N by market cap.

## 7. Coverage flags

| Flag | Meaning | What to do |
|---|---|---|
| `UNDER_1Y` | Less than a year of price history | The slowest rule, EWMAC(64,256), isn't meaningful yet. |
| `UNDER_10Y` | Less than 10 years | Carver's long-run volatility average will use what exists instead. Fine for most crypto. |
| `LOW_CORR:<source>` / `REJECTED:<source>` | A source doesn't track the perp | Probably a wrong id or ticker. See `splices.csv` and fix `universe.csv`. |
| `NOISY_SPLICE:<source>` | The rescaling factor wobbled on the overlap | Futures roll jumps or a timing mismatch. Check that instrument's file. |
| `SHORT_OVERLAP:<source>` | History joined to a perp that is only days old | The ratio is estimated from few days. It settles as the perp ages. |
| `BIG_JUMPS` | A daily move of more than 40% survived cleaning | Usually real for small coins. For a stock, compare against Yahoo. |
| `GAPS` | A hole of more than 4 days | — |
| `STALE` | Last price more than 3 days old | The instrument may be delisted, or the source stopped updating. |
| `NO_PERP_DATA` | No perp candles found | It can't be traded; this is history only. |

## 8. Strategy (scripts 07 and 08)

```bash
python scripts/backtest.py                         # Strategy 9 + CAPM vs BTC and the long-only portfolio
python scripts/backtest.py --steps 1 2 3 4 5 6 7 8 # every build step, for comparison
python scripts/monte_carlo.py                      # bootstrap: scalar/FDM/IDM stability + buffer choice
```

All formulas use a 365-day calendar grid (√365 to annualise). Every estimate used on day t comes from data up to t−1.

| Piece | Formula |
|---|---|
| Volatility σ% | 0.7 × EW std (span 32) + 0.3 × its long-run mean (expanding after 60 days, rolling 10y), × √365. Sizing uses σ known at t−1. |
| EWMAC raw | (EWMA_N − EWMA_4N) of the unadjusted price ÷ (P × σ% / √365) |
| Forecast scalar | 10 ÷ mean\|raw\|, pooled over instruments, expanding; book value until 5,000 observations |
| Scaled forecast | raw × scalar, capped at ±20 |
| Forecast turnover | 365 × mean(\|Δf\| / 10), pooled, expanding; book value × 365/256 as prior |
| Rule filter | cost_SR × turnover + funding drag (SR) < 0.15, where cost_SR = cost per trade ÷ σ% |
| Combined forecast | equal weight over affordable rules × FDM, capped at ±20 |
| FDM | 1/√(wᵀCw), C = pooled forecast correlations (negatives → 0), monthly, past only, EW span 30, cap 2.5 |
| Weights | 1/(active classes) × 1/(active groups in class) × 1/(active instruments in group) |
| IDM | same formula on correlations of weekly sub-strategy returns (position from t−1 forecast and σ, times return at t) |
| Position | N = forecast/10 × Capital × IDM × w × τ ÷ (P × σ%) |
| Buffer | B = F × \|N at forecast 10\|; hold inside [round(N−B), round(N+B)], else trade to the nearest edge |
| Timing | target from day t is held from day t + lag (default lag 1) |
| P&L | N_{t−1}(P_t − P_{t−1}) − N_{t−1} P_{t−1} f_t − cost(\|ΔN_t\| P_t). The last known price is used to mark and close a position whose price disappears (delisting, data hole). |
| Trading cost | taker fee × HIP-3 multiplier + builder fee + impact from the order-book curve (half spread at size 0, linear between measured sizes, square-root law beyond the book), scaled by ADV then vs ADV now |
| Metrics | Sharpe SE = √((1 + SR²/2)/years); tail ratios on demeaned returns ÷ 4.43 (normal = 1); CAPM alpha (annualised), t-stats, beta, R² |

Monte Carlo: Politis–Romano stationary bootstrap (mean block 20 days) with the same dates drawn for every instrument, in-sample only. Scalars, FDM and IDM are reported as stability checks. The buffer is the smallest F that captures 80% of the achievable cost saving, judged on cost and tracking error, never on P&L.

Grouping inside a class: `residual` removes the class factor (BTC for crypto, NASDAQ100 for equities) with an OLS beta on the past 730 days, then Ward-clusters residual correlations into 8 groups, yearly. `coingecko` maps CoinGecko categories through keywords in `aliases.yaml`. The IDM always uses full correlations.

## 9. Code map

| Module | Classes |
|---|---|
| `config.py` | `Settings`: paths, `settings.yaml`, `aliases.yaml`, `.env` |
| `http.py` | `HttpClient` (throttle + retries), `HttpError` |
| `io.py` | `Frames`: raw CSV layout |
| `sources/` | `CoinGecko`, `Binance`, `KuCoin`, `Hyperliquid` + `WeightBudget`, `Yahoo` |
| `universe.py` | `UniverseBuilder` |
| `clean.py`, `stitch.py`, `panel.py` | `SourceCleaner`, `Stitcher`, `PanelBuilder` |
| `costs.py` | `FeeModel`, `OrderBook`, `CostRecorder`, `CostTable` |
| `pipeline.py` | `DataPipeline` (steps 01–06), `DatasetBuilder` (step 04) |
| `strategy/core.py` | `Volatility`, `Forecaster`, `Diversification`, `Weighting`, `Execution` |
| `strategy/engine.py` | `Inputs`, `InputLoader`, `CostModel`, `Ledger`, `Performance` |
| `strategy/steps.py` | `StrategyBuilder` (build steps 1–8) |
| `strategy/grouping.py` | `Grouper` |
| `strategy/montecarlo.py` | `StationaryBootstrap`, `MonteCarlo` |
| `strategy/run.py` | `BacktestRunner` |

## 10. Tests

```bash
python -m pytest tests -q
```

The tests run the whole pipeline against a fake API and the strategy on synthetic data, so they need no internet and no key.

## 11. Letting Claude run the pipeline

Claude's sandbox can only reach domains you allow. To let Claude run this for you, add these under claude.ai → Settings → Capabilities:

```
pro-api.coingecko.com
api.binance.com
data-api.binance.vision
fapi.binance.com
api.kucoin.com
api.hyperliquid.xyz
query1.finance.yahoo.com
query2.finance.yahoo.com
fc.yahoo.com
```
