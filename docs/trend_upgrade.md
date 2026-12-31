# The final trend strategy: asset-class baskets and a risk limit

**Final version:** the signal is the trend of the whole asset class (basket), measured on price moves only. At most 10% of risk in one market, every coin the same risk, 15% risk target. No Bitcoin hedge, no taper.

All results are after fees, spread, slippage and funding, on a fixed $100,000.

## Conclusion

| Question | Answer |
|---|---|
| Does the basket help? | On perps the Sharpe rises steadily with the share of the basket, in both periods. On futures a pure basket was slightly worse before 2022 (1.39 against 1.43) and better after (0.41 against 0.11) |
| Does the limit of 10% help? | Yes, since 2024: without it a few stock and currency perps got too much risk |
| Why no Bitcoin hedge? | It lowers the drawdown, but it removes the big market moves that trend is meant to catch: Sharpe -0.52 since 2024 |
| Can the best settings be picked from a backtest? | Only roughly. The probability of overfitting is about 41% (50% = no skill) |
| Does trend make money on perps since 2024? | **No.** The final version loses 2.6% a year (Sharpe -0.16). It earns in trending months and loses in choppy ones. Calmer markets alone would have cut the return from 20.4% to about 8.5% a year; the remaining gap is within normal luck (`experiments/trend_regimes`) |

![Equity](img/trend_upgrade_equity.png)

## The ideas

### Taper (tested, not used)

```mermaid
flowchart LR
    A[Combined trend forecast, no cap] --> B[Divide by its long-run standard deviation = z] --> C["z x exp(-0.16 z²)"] --> D[Rescale so the average size is 10 again] --> E[Safety cap at 20]
```

![Taper](img/trend_taper.png)

The peak is set at z = 1.75, so alpha = 1 / (2 x 1.75²) = 0.16. It is one number for all markets, chosen by reasoning and not by results.

Strategy 9 stays at its maximum because of the **forecast cap** of 20. The FDM and IDM caps are something else: they limit how much we scale up for diversification.

### Basket

```mermaid
flowchart LR
    A[Daily price move of each market, without funding] --> B[Divide by yesterday's volatility] --> C[Average over the asset class] --> D[Add up = basket index] --> E[Same six trend speeds] --> G[Forecast of every market in the class]
```

Coins use the coin basket, stocks the stock basket, and so on. Mixes with the market's own trend were tested too (see Sensitivity); the final version uses the basket only. This is Strategy 18 of the book.

**No carry in the signal.** The basket follows price moves only, so funding does not create a trend. Leaving funding in the signal gives nearly the same result (Sharpe 1.15 and -0.10). The profit always includes the funding really paid or received. In the futures check, prices are back-adjusted and still contain carry.

**Only markets that were tradable the day before are in the basket.** A basket of today's coins would contain past winners and make the backtest look better than it was.

### Limit of 10% of risk per market

Strategy 9 gives every asset class the same risk. When Nasdaq-100 was the only liquid stock perp it received half of the portfolio's risk, and two currencies received a quarter. Most of the loss since 2024 came from there. The excess is now left unused.

This was found **by looking at the bad years**, so the later period is not a clean test for it. It is kept because it is a basic safety rule.

### Every coin the same risk

Coins used to be sorted into 8 clusters each year, and each cluster got the same risk. Changing every price by a random 0.05% was enough to reshuffle the clusters and move the Sharpe since 2024 anywhere between -0.05 and -0.39 (measured on the 50/50 version). Without clusters the same noise moves it by about 0.03. The clusters were removed for this reason, not for their return.

### Bitcoin hedge (tested, not used)

Coins mostly move with Bitcoin. The hedge measures how much each coin moves when Bitcoin moves 1% (its beta, over about 90 days, past days only) and holds the opposite amount of Bitcoin.

    Bitcoin position added = - sum of (coin position x beta)

### Risk target of 15%

It was 25%. A lower target makes every position smaller. The real volatility is about 17%.

## Results on live perps

**2020 to 2023, used to design**

<!-- table: Live perps, 2020 to 2023 -->

| version                            | return / year   | volatility   | Sharpe   | Calmar   | average drawdown   | worst drawdown   | monthly skew   | turnover / year   |
|:-----------------------------------|:----------------|:-------------|:---------|:---------|:-------------------|:-----------------|:---------------|:------------------|
| Strategy 9 (control)               | 8.2%            | 14.7%        | 0.56     | 0.33     | -9.1%              | -24.7%           | 0.10           | 40                |
| + taper                            | 10.8%           | 14.8%        | 0.73     | 0.54     | -7.3%              | -20.1%           | 0.21           | 43                |
| + 50% own, 50% basket              | 17.2%           | 17.7%        | 0.97     | 0.62     | -10.6%             | -27.8%           | 1.23           | 43                |
| + taper, 50% own, 50% basket       | 15.3%           | 15.6%        | 0.98     | 0.63     | -8.8%              | -24.2%           | 1.05           | 41                |
| + 30% own, 70% basket              | 19.5%           | 18.2%        | 1.07     | 0.71     | -10.8%             | -27.6%           | 1.55           | 43                |
| + taper, 30% own, 70% basket       | 15.7%           | 15.1%        | 1.04     | 0.65     | -8.8%              | -24.0%           | 1.29           | 39                |
| + basket only                      | 21.2%           | 18.5%        | 1.15     | 0.81     | -10.6%             | -26.4%           | 1.74           | 42                |
| + taper, basket only               | 17.3%           | 16.2%        | 1.07     | 0.68     | -9.7%              | -25.5%           | 1.48           | 41                |
| + 10% limit per market             | 8.0%            | 14.6%        | 0.55     | 0.33     | -9.0%              | -24.7%           | 0.11           | 40                |
| + taper, 10% limit                 | 10.5%           | 14.7%        | 0.72     | 0.52     | -7.2%              | -20.1%           | 0.22           | 42                |
| + taper, 50% basket, 10% limit     | 14.8%           | 15.3%        | 0.97     | 0.61     | -8.7%              | -24.2%           | 1.09           | 40                |
| + 50% basket, 10% limit            | 16.7%           | 17.4%        | 0.96     | 0.60     | -10.6%             | -27.8%           | 1.27           | 43                |
| + basket only, 10% limit           | 20.4%           | 18.1%        | 1.13     | 0.77     | -10.6%             | -26.4%           | 1.80           | 41                |
| + 50% basket, 10% limit, BTC hedge | 16.5%           | 11.1%        | 1.49     | 0.90     | -6.8%              | -18.4%           | 1.42           | 43                |

<!-- end -->

**2024 on, used to check**

<!-- table: Live perps, 2024 on -->

| version                            | return / year   | volatility   | Sharpe   | Calmar   | average drawdown   | worst drawdown   | monthly skew   | turnover / year   |
|:-----------------------------------|:----------------|:-------------|:---------|:---------|:-------------------|:-----------------|:---------------|:------------------|
| Strategy 9 (control)               | -9.7%           | 17.1%        | -0.57    | -0.19    | -22.0%             | -51.2%           | -0.17          | 40                |
| + taper                            | -10.7%          | 17.1%        | -0.62    | -0.19    | -22.7%             | -55.4%           | -0.03          | 43                |
| + 50% own, 50% basket              | -10.8%          | 18.2%        | -0.59    | -0.18    | -26.5%             | -61.0%           | 0.10           | 43                |
| + taper, 50% own, 50% basket       | -10.7%          | 17.3%        | -0.62    | -0.18    | -24.4%             | -59.2%           | 0.11           | 41                |
| + 30% own, 70% basket              | -8.5%           | 18.0%        | -0.47    | -0.15    | -25.5%             | -55.1%           | 0.13           | 43                |
| + taper, 30% own, 70% basket       | -7.9%           | 16.4%        | -0.48    | -0.16    | -21.7%             | -50.0%           | 0.07           | 39                |
| + basket only                      | -7.4%           | 18.0%        | -0.41    | -0.14    | -26.6%             | -52.7%           | 0.33           | 42                |
| + taper, basket only               | -7.6%           | 16.6%        | -0.46    | -0.15    | -23.8%             | -50.0%           | 0.32           | 41                |
| + 10% limit per market             | -4.5%           | 15.6%        | -0.29    | -0.13    | -16.7%             | -34.7%           | 0.36           | 40                |
| + taper, 10% limit                 | -4.9%           | 15.5%        | -0.32    | -0.13    | -17.0%             | -36.9%           | 0.36           | 42                |
| + taper, 50% basket, 10% limit     | -2.6%           | 15.1%        | -0.17    | -0.08    | -16.3%             | -33.1%           | 0.63           | 40                |
| + 50% basket, 10% limit            | -3.3%           | 16.2%        | -0.20    | -0.09    | -18.8%             | -36.5%           | 0.55           | 43                |
| + basket only, 10% limit           | -2.6%           | 16.1%        | -0.16    | -0.07    | -20.9%             | -36.1%           | 0.59           | 41                |
| + 50% basket, 10% limit, BTC hedge | -2.1%           | 11.6%        | -0.18    | -0.13    | -7.2%              | -15.8%           | -0.00          | 43                |

<!-- end -->

## Independent check: 169 futures markets

**1970 to 2021**

<!-- table: Futures, 1970 to 2021 -->

| version                        | return / year   | volatility   | Sharpe   | Calmar   | average drawdown   | worst drawdown   | monthly skew   | turnover / year   |
|:-------------------------------|:----------------|:-------------|:---------|:---------|:-------------------|:-----------------|:---------------|:------------------|
| Strategy 9 (control)           | 22.5%           | 15.7%        | 1.43     | 0.87     | -6.4%              | -25.7%           | 1.35           | 23                |
| + taper                        | 23.0%           | 15.9%        | 1.45     | 0.89     | -5.9%              | -25.7%           | 0.99           | 26                |
| + 50% own, 50% basket          | 25.1%           | 17.1%        | 1.47     | 0.88     | -6.8%              | -28.7%           | 1.23           | 24                |
| + taper, 50% own, 50% basket   | 25.4%           | 17.2%        | 1.47     | 0.90     | -6.5%              | -28.1%           | 1.02           | 24                |
| + 30% own, 70% basket          | 24.3%           | 16.8%        | 1.45     | 0.86     | -6.8%              | -28.2%           | 1.23           | 24                |
| + taper, 30% own, 70% basket   | 24.3%           | 16.8%        | 1.44     | 0.89     | -6.5%              | -27.3%           | 0.97           | 24                |
| + basket only                  | 22.3%           | 16.2%        | 1.37     | 0.82     | -7.0%              | -27.2%           | 1.25           | 24                |
| + taper, basket only           | 21.8%           | 15.9%        | 1.37     | 0.83     | -6.6%              | -26.3%           | 0.95           | 25                |
| + 10% limit per market         | 20.7%           | 14.3%        | 1.44     | 0.80     | -6.0%              | -25.7%           | 0.97           | 23                |
| + taper, 10% limit             | 21.3%           | 14.4%        | 1.47     | 0.83     | -5.5%              | -25.7%           | 0.81           | 26                |
| + taper, 50% basket, 10% limit | 23.9%           | 15.9%        | 1.50     | 0.85     | -6.1%              | -28.1%           | 0.90           | 24                |
| + 50% basket, 10% limit        | 23.6%           | 15.8%        | 1.49     | 0.82     | -6.4%              | -28.7%           | 1.00           | 24                |
| + basket only, 10% limit       | 21.1%           | 15.1%        | 1.39     | 0.77     | -6.6%              | -27.2%           | 1.09           | 24                |

<!-- end -->

**2022 on**

<!-- table: Futures, 2022 on -->

| version                        | return / year   | volatility   | Sharpe   | Calmar   | average drawdown   | worst drawdown   | monthly skew   | turnover / year   |
|:-------------------------------|:----------------|:-------------|:---------|:---------|:-------------------|:-----------------|:---------------|:------------------|
| Strategy 9 (control)           | 1.3%            | 11.4%        | 0.11     | 0.05     | -14.8%             | -27.8%           | 0.03           | 23                |
| + taper                        | 1.4%            | 12.1%        | 0.11     | 0.05     | -15.9%             | -30.1%           | -0.19          | 26                |
| + 50% own, 50% basket          | 3.9%            | 13.2%        | 0.29     | 0.11     | -18.5%             | -34.5%           | 0.20           | 24                |
| + taper, 50% own, 50% basket   | 3.6%            | 13.2%        | 0.27     | 0.10     | -19.3%             | -36.4%           | 0.10           | 24                |
| + 30% own, 70% basket          | 4.5%            | 13.1%        | 0.35     | 0.13     | -19.2%             | -35.4%           | 0.33           | 24                |
| + taper, 30% own, 70% basket   | 4.2%            | 12.9%        | 0.32     | 0.11     | -19.4%             | -36.5%           | 0.21           | 24                |
| + basket only                  | 5.2%            | 12.7%        | 0.41     | 0.14     | -19.7%             | -36.0%           | 0.49           | 24                |
| + taper, basket only           | 4.8%            | 12.3%        | 0.39     | 0.13     | -19.2%             | -35.7%           | 0.36           | 25                |
| + 10% limit per market         | 1.3%            | 11.4%        | 0.11     | 0.05     | -14.8%             | -27.7%           | 0.02           | 23                |
| + taper, 10% limit             | 1.4%            | 12.1%        | 0.12     | 0.05     | -15.9%             | -30.0%           | -0.19          | 26                |
| + taper, 50% basket, 10% limit | 3.6%            | 13.2%        | 0.27     | 0.10     | -19.2%             | -36.4%           | 0.10           | 24                |
| + 50% basket, 10% limit        | 3.9%            | 13.2%        | 0.29     | 0.11     | -18.5%             | -34.4%           | 0.20           | 24                |
| + basket only, 10% limit       | 5.2%            | 12.7%        | 0.41     | 0.15     | -19.7%             | -35.9%           | 0.49           | 24                |

<!-- end -->

Carver's book tested similar ideas on about 100 futures markets and found little: a Sharpe of 1.27 to 1.29 after adjusting strong forecasts, from 1.27 before, and 0.97 for asset-class trend against 1.14 for Strategy 9.

## Is the gain more than luck?

Both versions are reshuffled 2,000 times with the same blocks of days. Each cell shows the Sharpe gained over Strategy 9 and, in brackets, the share of reshuffled histories in which the new version was better. 50% is a coin flip; 95% is convincing.

**Live perps** (before and after January 2024)

<!-- table: Is it better than Strategy 9? live perps -->

| version                            | earlier years   | later years   |
|:-----------------------------------|:----------------|:--------------|
| + taper                            | +0.17 (99%)     | -0.06 (23%)   |
| + 50% own, 50% basket              | +0.41 (96%)     | -0.03 (44%)   |
| + taper, 50% own, 50% basket       | +0.42 (97%)     | -0.05 (42%)   |
| + 30% own, 70% basket              | +0.51 (94%)     | +0.10 (57%)   |
| + taper, 30% own, 70% basket       | +0.48 (94%)     | +0.09 (56%)   |
| + basket only                      | +0.59 (93%)     | +0.16 (59%)   |
| + taper, basket only               | +0.51 (91%)     | +0.11 (57%)   |
| + 10% limit per market             | -0.01 (22%)     | +0.28 (95%)   |
| + taper, 10% limit                 | +0.16 (98%)     | +0.25 (91%)   |
| + taper, 50% basket, 10% limit     | +0.41 (96%)     | +0.39 (85%)   |
| + 50% basket, 10% limit            | +0.40 (95%)     | +0.36 (82%)   |
| + basket only, 10% limit           | +0.57 (92%)     | +0.41 (74%)   |
| + 50% basket, 10% limit, BTC hedge | +0.93 (96%)     | +0.39 (79%)   |

<!-- end -->

**Futures** (before and after January 2022)

<!-- table: Is it better than Strategy 9? futures -->

| version                        | earlier years   | later years   |
|:-------------------------------|:----------------|:--------------|
| + taper                        | +0.02 (76%)     | +0.00 (53%)   |
| + 50% own, 50% basket          | +0.04 (88%)     | +0.18 (86%)   |
| + taper, 50% own, 50% basket   | +0.04 (84%)     | +0.16 (84%)   |
| + 30% own, 70% basket          | +0.02 (64%)     | +0.23 (85%)   |
| + taper, 30% own, 70% basket   | +0.02 (62%)     | +0.21 (83%)   |
| + basket only                  | -0.06 (20%)     | +0.30 (84%)   |
| + taper, basket only           | -0.06 (21%)     | +0.28 (82%)   |
| + 10% limit per market         | +0.01 (71%)     | +0.00 (65%)   |
| + taper, 10% limit             | +0.05 (87%)     | +0.00 (54%)   |
| + taper, 50% basket, 10% limit | +0.07 (90%)     | +0.16 (84%)   |
| + 50% basket, 10% limit        | +0.06 (90%)     | +0.18 (87%)   |
| + basket only, 10% limit       | -0.04 (32%)     | +0.30 (84%)   |

<!-- end -->

![Gain](img/trend_upgrade_gain.png)

## Overfitting and the winner's curse

60 variants: taper (5) x own-trend weight (4) x buffer (3).

<!-- table: Overfitting -->

| measure                                      | value                                   |
|:---------------------------------------------|:----------------------------------------|
| probability of overfitting (PBO)             | 40.6%                                   |
| chance the best variant loses on unseen data | 16.3%                                   |
| variants                                     | 60                                      |
| ways of splitting history                    | 12,870                                  |
| best on design years                         | taper 2.5, coin 0%, buffer 30%, max 10% |
| its Sharpe, design years                     | 1.19                                    |
| its Sharpe, check years                      | -0.11                                   |
| its rank in the check years                  | 6 of 60                                 |
| average Sharpe of all variants, design       | 0.93                                    |
| average Sharpe of all variants, check        | -0.19                                   |

<!-- end -->

PBO above 50% means that the variant with the best backtest is usually *below average* on unseen data. Here it is about 41%, against 76% before the coin clusters were removed and 1% for our carry strategy. The best variant of 2020 to 2023 ranked 6th of 60 afterwards, but still lost money. The buffer and the limit are the usual values, not the best scorers. Basket only was chosen after both periods had been seen.

## When does it work?

Quarters sorted by Bitcoin's move: above +20% is up, below -20% is down.

<!-- table: Up, sideways and down markets -->

| market   | version                  | quarters   | return per year   | Sharpe   |
|:---------|:-------------------------|:-----------|:------------------|:---------|
| up       | Strategy 9 (control)     | 9          | -5.6%             | -0.44    |
| sideways | Strategy 9 (control)     | 14         | 1.5%              | 0.10     |
| down     | Strategy 9 (control)     | 5          | 10.2%             | 0.46     |
| up       | + 50% basket, 10% limit  | 9          | 22.8%             | 1.30     |
| sideways | + 50% basket, 10% limit  | 14         | -2.7%             | -0.18    |
| down     | + 50% basket, 10% limit  | 5          | 12.6%             | 0.60     |
| up       | + basket only, 10% limit | 9          | 41.6%             | 2.05     |
| sideways | + basket only, 10% limit | 14         | -5.9%             | -0.42    |
| down     | + basket only, 10% limit | 5          | 0.1%              | 0.01     |

<!-- end -->

The basket mostly earns in strong bull markets. The market's own trend earns more when prices fall.

**Funding matters.** Trend is often long when many others are long, so it pays funding: without it the Sharpe since 2024 would be 0.29 and not -0.16 (see Sensitivity). A rule that cuts positions when funding is expensive was tested in `experiments/funding_and_book_rules`: better since 2024, worse before, so it is not used.

<!-- table: Profit by asset class, Strategy 9 (% of capital) -->

|   year |   commodity |   crypto |   equity |   fx |   total |
|-------:|------------:|---------:|---------:|-----:|--------:|
|   2020 |         0   |     -2.7 |      0   |  0   |    -2.7 |
|   2021 |         0   |     31.1 |      0   |  0   |    31.1 |
|   2022 |         0   |     10   |      0   |  0   |    10   |
|   2023 |         0   |     -5.9 |      0   |  0   |    -5.9 |
|   2024 |         0   |     -6.7 |      0   |  0   |    -6.7 |
|   2025 |         0   |     -2.3 |    -12.7 |  0   |   -15   |
|   2026 |        -0.4 |     -0.4 |      0.6 | -6.3 |    -6.5 |

<!-- end -->

<!-- table: Profit by asset class, final (% of capital) -->

|   year |   commodity |   crypto |   equity |   fx |   total |
|-------:|------------:|---------:|---------:|-----:|--------:|
|   2020 |         0   |      6.8 |      0   |  0   |     6.8 |
|   2021 |         0   |     70   |      0   |  0   |    70   |
|   2022 |         0   |     -9.5 |      0   |  0   |    -9.5 |
|   2023 |         0   |     13.6 |      0   |  0   |    13.6 |
|   2024 |         0   |      6.9 |      0   |  0   |     6.9 |
|   2025 |         0   |     -6.2 |     -2.4 |  0   |    -8.6 |
|   2026 |        -1.2 |     -2.6 |     -0.7 | -1.4 |    -5.9 |

<!-- end -->

<!-- table: Market exposure -->

| benchmark   | period   | alpha_ann   | alpha_t   | beta   | beta_t   | r2   |
|:------------|:---------|:------------|:----------|:-------|:---------|:-----|
| BTC         | design   | 0.17        | 1.92      | 0.08   | 11.05    | 0.08 |
| BTC         | check    | -0.04       | -0.41     | 0.07   | 6.78     | 0.04 |
| BTC         | all      | 0.08        | 1.27      | 0.07   | 13.17    | 0.06 |
| NASDAQ100   | design   | 0.20        | 2.24      | -0.00  | -0.09    | 0.00 |
| NASDAQ100   | check    | -0.03       | -0.37     | 0.05   | 2.39     | 0.01 |
| NASDAQ100   | all      | 0.10        | 1.57      | 0.02   | 1.18     | 0.00 |

<!-- end -->

## Sensitivity

![Sensitivity](img/trend_upgrade_sensitivity.png)

<!-- table: Sensitivity -->

| setting                     | value                         | return / year   | volatility   | Sharpe   | average drawdown   | worst drawdown   | sharpe design   | sharpe check   |
|:----------------------------|:------------------------------|:----------------|:-------------|:---------|:-------------------|:-----------------|:----------------|:---------------|
| base                        | chosen settings               | 10.7%           | 17.3%        | 0.62     | -14.9%             | -36.1%           | 1.13            | -0.16          |
| Bitcoin hedge               | 50%                           | 9.1%            | 13.9%        | 0.66     | -11.8%             | -29.2%           | 1.34            | -0.30          |
| Bitcoin hedge               | 100%                          | 7.1%            | 12.3%        | 0.58     | -10.2%             | -25.0%           | 1.40            | -0.52          |
| basket follows              | price minus funding           | 10.9%           | 16.8%        | 0.65     | -13.9%             | -33.4%           | 1.15            | -0.10          |
| coin clusters               | 8, renewed yearly             | 9.2%            | 15.8%        | 0.58     | -14.8%             | -43.5%           | 1.21            | -0.33          |
| random price noise of 0.05% | run 1                         | 10.5%           | 17.4%        | 0.60     | -15.1%             | -36.5%           | 1.11            | -0.17          |
| random price noise of 0.05% | run 2                         | 10.6%           | 17.4%        | 0.61     | -15.0%             | -36.4%           | 1.12            | -0.17          |
| random price noise of 0.05% | run 3                         | 10.9%           | 17.4%        | 0.63     | -14.8%             | -34.9%           | 1.13            | -0.14          |
| risk target                 | 10%                           | 7.6%            | 11.5%        | 0.66     | -11.2%             | -24.1%           | 1.12            | -0.09          |
| risk target                 | 25%                           | 14.7%           | 28.9%        | 0.51     | -29.1%             | -81.5%           | 1.10            | -0.38          |
| taper peak                  | z = 1.5                       | 7.7%            | 14.9%        | 0.52     | -12.5%             | -30.1%           | 0.96            | -0.14          |
| taper peak                  | z = 1.75                      | 8.6%            | 15.3%        | 0.56     | -13.1%             | -32.2%           | 1.05            | -0.17          |
| taper peak                  | z = 2.0                       | 9.3%            | 15.6%        | 0.60     | -13.3%             | -32.6%           | 1.11            | -0.16          |
| own trend / basket          | 100% / 0%                     | 2.7%            | 15.1%        | 0.18     | -14.6%             | -38.6%           | 0.55            | -0.29          |
| own trend / basket          | 70% / 30%                     | 6.0%            | 16.6%        | 0.36     | -13.6%             | -37.8%           | 0.83            | -0.29          |
| own trend / basket          | 50% / 50%                     | 8.2%            | 16.9%        | 0.49     | -14.3%             | -36.5%           | 0.96            | -0.20          |
| own trend / basket          | 30% / 70%                     | 9.7%            | 17.1%        | 0.57     | -14.3%             | -34.8%           | 1.05            | -0.17          |
| limit per market            | 5%                            | 10.3%           | 15.2%        | 0.68     | -12.8%             | -29.3%           | 1.18            | -0.02          |
| limit per market            | 20%                           | 10.3%           | 17.9%        | 0.57     | -16.2%             | -43.4%           | 1.15            | -0.28          |
| limit per market            | none                          | 9.1%            | 18.3%        | 0.50     | -17.4%             | -52.7%           | 1.15            | -0.41          |
| buffer                      | 0%                            | 10.4%           | 17.6%        | 0.59     | -15.5%             | -38.8%           | 1.11            | -0.20          |
| buffer                      | 20%                           | 10.9%           | 17.0%        | 0.64     | -14.2%             | -33.0%           | 1.14            | -0.12          |
| buffer                      | 30%                           | 11.0%           | 16.5%        | 0.66     | -13.6%             | -30.8%           | 1.16            | -0.10          |
| buffer                      | 50%                           | 10.5%           | 15.5%        | 0.68     | -12.7%             | -27.5%           | 1.16            | -0.09          |
| trade delay                 | 2 days                        | 10.1%           | 17.3%        | 0.58     | -15.4%             | -36.2%           | 1.06            | -0.15          |
| trade delay                 | 3 days                        | 11.8%           | 17.4%        | 0.68     | -14.5%             | -30.3%           | 1.12            | -0.00          |
| costs                       | x2                            | 8.1%            | 17.1%        | 0.48     | -17.7%             | -45.9%           | 1.05            | -0.42          |
| costs                       | x3                            | 8.0%            | 16.8%        | 0.48     | -18.6%             | -48.7%           | 1.12            | -0.52          |
| funding                     | x0                            | 16.3%           | 17.6%        | 0.92     | -13.8%             | -33.7%           | 1.29            | 0.29           |
| funding                     | x2                            | 3.5%            | 15.3%        | 0.23     | -18.1%             | -50.6%           | 0.85            | -0.55          |
| capital                     | $1M                           | 9.2%            | 17.1%        | 0.54     | -16.9%             | -45.2%           | 1.09            | -0.31          |
| capital                     | $5M                           | 8.9%            | 17.1%        | 0.52     | -17.1%             | -46.2%           | 1.07            | -0.33          |
| markets                     | crypto only                   | 10.4%           | 18.0%        | 0.58     | -15.2%             | -39.4%           | 1.13            | -0.18          |
| markets                     | at least $10M volume a day    | 8.2%            | 17.8%        | 0.46     | -18.4%             | -48.9%           | 1.04            | -0.44          |
| markets                     | without the 5 best            | 6.4%            | 16.3%        | 0.39     | -15.2%             | -38.3%           | 0.84            | -0.23          |
| period                      | without best quarter (2021Q1) | 3.1%            | 16.6%        | 0.19     | -15.5%             | -36.1%           | 0.45            | -0.16          |

<!-- end -->

## Data and trading settings

| Check | What is done |
|---|---|
| Tradable markets only | a market counts only on days with a live perp, at least 14 days old and with $1M average daily volume at that time |
| Exchange | Hyperliquid, Bybit or Binance; it stays on one until the market is no longer tradable there |
| Funding | what that exchange really charged on that day |
| Fees | 0.055% for every coin, the highest entry-level fee of the three |
| Spread and slippage | from recorded order books, scaled up in volatile periods and for bigger trades |
| Small orders | orders under $10 are skipped, lot sizes are respected |
| Look-ahead | signal on day t, trade on day t+1; a test hides the future and checks that past positions do not change |
| Price errors | moves above 25% were compared with another exchange: 1,266 of 1,306 agree within 5 points |
| Stock splits | Kioxia's 3-for-1 split in September 2026 looked like a 68% loss; corrected |
| Wrong or unsuitable markets | other assets with the same ticker are rejected; leveraged, inverse and volatility products are left out |
| Counted twice | PAXG (gold inside the coin basket), OIL (WTI) and USTECH (Nasdaq-100) removed |
| Our prices against each exchange's own perp prices | 230,447 market-days compared: correlation 0.999, 62 days differ by more than 5 points. With the same positions the Sharpe since 2024 is the same (-0.28 and -0.28, measured on the hedged version) |
| Hidden look-ahead | the price check used the average of the whole history; it now uses past days only. 27 of 261,447 market-days changed |
| Profit calculation | recomputed separately from the positions: same result |

<!-- table: Could it really be traded? -->

| measure                                             |   value |
|:----------------------------------------------------|--------:|
| markets held on an average day                      |   34    |
| total position, times capital (average)             |    0.24 |
| total position, times capital (highest)             |    2    |
| largest single position, times capital              |    0.93 |
| largest position as % of that market's daily volume |    5.16 |
| trades a day                                        |   19.6  |
| typical trade, $                                    |   59    |
| trades under $10, %                                 |    0.4  |
| positions held in a market with no live liquid perp |    0    |

<!-- end -->

**Drawdown.** All drawdowns are in % of the *starting* capital, because positions are sized on a fixed $100,000.

**Not perfect:** Bybit and Binance only list perps that still exist, so 2020 to 2023 is probably too good. Spreads were measured in late 2026. The final version was chosen after seeing all four samples, so only new data can truly confirm it.

## Run it

```
python scripts/build_traded.py      # needs data/panel and ../ACRT-Carry/data/raw/venues
python scripts/improve_trend.py     # about 20 minutes; also refreshes the tables in this file
python -m pytest -q
```
