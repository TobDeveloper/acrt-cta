# Funding rule and the book's Strategies 12, 13, 14, 17 and 18

Each rule is added alone to the version of that day (50% basket, 10% limit, full Bitcoin hedge, coin clusters, 15% risk). The main numbers inside the rules come from the book, none was tuned here.
The final strategy no longer has the hedge and the clusters, so new runs differ slightly.
Live perps, after costs and funding, fixed $100,000. **Not mixed with the carry strategy.**

![](comparison.png)

## Conclusion

| Rule | Verdict | Why |
|---|---|---|
| Strategy 13: calm or wild market | **best candidate** | a higher Sharpe in all four samples, and the book found the same; on perps since 2024 the gain is close to zero |
| Strategy 12: adjust strong trends | skip | the gain is tiny, and the book's author would not trade it either |
| Strategy 14: no carry in the signal | no clear gain | better in 2020-23, slightly worse since 2024 |
| Strategy 17: normalised trend | no | worse on perps with or without carry, no change on futures |
| Strategy 18: a third each | no | the basket is already half of our signal; adding normalised trend to it does not help |
| Funding cut | not proven | better since 2024, worse in 2020-23, no gain over all years |

Trend still has no reliable profit since 2024 with any of them.

## Live perps

| version                                               | Sharpe 2020-23   | return 2020-23   | Sharpe 2024 on   | return 2024 on   | Sharpe, all years   | average drawdown   | worst drawdown   |
|:------------------------------------------------------|:-----------------|:-----------------|:-----------------|:-----------------|:--------------------|:-------------------|:-----------------|
| final (control)                                       | 1.39             | 13.9%            | -0.28            | -2.9%            | 0.67                | -5.4%              | -14.1%           |
| Strategy 12: adjust strong trends                     | 1.41             | 14.3%            | -0.24            | -2.5%            | 0.70                | -5.5%              | -14.5%           |
| Strategy 13: calm or wild market                      | 1.48             | 14.9%            | -0.27            | -2.8%            | 0.74                | -5.3%              | -13.1%           |
| Strategy 14: price only, no carry in any signal       | 1.49             | 15.4%            | -0.31            | -3.2%            | 0.73                | -5.5%              | -16.6%           |
| carry in every signal                                 | 1.44             | 14.0%            | -0.22            | -2.3%            | 0.72                | -5.0%              | -14.1%           |
| Strategy 17: normalised trend, no carry               | 1.26             | 14.1%            | -0.46            | -5.0%            | 0.54                | -8.0%              | -20.5%           |
| Strategy 17: normalised trend, with carry             | 1.24             | 13.5%            | -0.42            | -4.5%            | 0.54                | -7.5%              | -20.1%           |
| Strategy 17: both kinds of own trend                  | 1.41             | 15.0%            | -0.37            | -3.9%            | 0.66                | -6.1%              | -18.3%           |
| Strategy 18: own, normalised and basket, a third each | 1.32             | 13.6%            | -0.34            | -3.6%            | 0.60                | -5.7%              | -17.3%           |
| funding cut                                           | 1.09             | 7.4%             | 0.08             | 0.6%             | 0.64                | -3.4%              | -11.4%           |
| Strategy 13 + funding cut                             | 1.14             | 8.2%             | 0.11             | 0.8%             | 0.70                | -3.4%              | -11.7%           |
| Strategies 13, 17, 18 + funding cut                   | 0.84             | 6.3%             | -0.13            | -1.0%            | 0.42                | -3.8%              | -12.0%           |

Sharpe gained over the control, and how often it was better in 2,000 reshuffled histories (50% = coin flip, 95% = convincing):

| version                                               | 2020-23     | 2024 on     | all years   |
|:------------------------------------------------------|:------------|:------------|:------------|
| Strategy 12: adjust strong trends                     | +0.03 (61%) | +0.04 (72%) | +0.04 (74%) |
| Strategy 13: calm or wild market                      | +0.09 (84%) | +0.01 (53%) | +0.07 (82%) |
| Strategy 14: price only, no carry in any signal       | +0.10 (92%) | -0.03 (28%) | +0.06 (89%) |
| carry in every signal                                 | +0.05 (88%) | +0.06 (98%) | +0.05 (94%) |
| Strategy 17: normalised trend, no carry               | -0.13 (20%) | -0.18 (14%) | -0.13 (11%) |
| Strategy 17: normalised trend, with carry             | -0.14 (16%) | -0.14 (17%) | -0.12 (10%) |
| Strategy 17: both kinds of own trend                  | +0.02 (56%) | -0.08 (14%) | -0.01 (43%) |
| Strategy 18: own, normalised and basket, a third each | -0.07 (26%) | -0.06 (29%) | -0.07 (20%) |
| funding cut                                           | -0.30 (14%) | +0.37 (95%) | -0.03 (45%) |
| Strategy 13 + funding cut                             | -0.25 (23%) | +0.39 (95%) | +0.03 (58%) |
| Strategies 13, 17, 18 + funding cut                   | -0.55 (5%)  | +0.16 (73%) | -0.25 (18%) |

## 169 futures markets (no funding there, so no funding cut and no Bitcoin hedge)

| version                                               | Sharpe 1970-2021   | return 1970-2021   | Sharpe 2022 on   | return 2022 on   | Sharpe, all years   | average drawdown   | worst drawdown   |
|:------------------------------------------------------|:-------------------|:-------------------|:-----------------|:-----------------|:--------------------|:-------------------|:-----------------|
| final (control)                                       | 1.49               | 23.6%              | 0.29             | 3.9%             | 1.40                | -7.5%              | -34.4%           |
| Strategy 12: adjust strong trends                     | 1.49               | 23.4%              | 0.33             | 4.4%             | 1.40                | -7.3%              | -30.5%           |
| Strategy 13: calm or wild market                      | 1.57               | 24.6%              | 0.37             | 4.8%             | 1.48                | -6.9%              | -32.7%           |
| Strategy 17: both kinds of own trend                  | 1.48               | 23.5%              | 0.34             | 4.5%             | 1.40                | -7.4%              | -32.6%           |
| Strategy 18: own, normalised and basket, a third each | 1.49               | 23.5%              | 0.31             | 4.0%             | 1.40                | -7.3%              | -30.6%           |
| Strategies 13, 17, 18                                 | 1.58               | 24.7%              | 0.38             | 4.8%             | 1.49                | -6.5%              | -31.8%           |

| version                                               | 1970-2021    | 2022 on      | all years    |
|:------------------------------------------------------|:-------------|:-------------|:-------------|
| Strategy 12: adjust strong trends                     | +0.00 (58%)  | +0.04 (87%)  | +0.01 (68%)  |
| Strategy 13: calm or wild market                      | +0.08 (100%) | +0.08 (85%)  | +0.08 (100%) |
| Strategy 17: both kinds of own trend                  | -0.00 (26%)  | +0.05 (100%) | -0.00 (48%)  |
| Strategy 18: own, normalised and basket, a third each | -0.00 (42%)  | +0.02 (64%)  | -0.00 (49%)  |
| Strategies 13, 17, 18                                 | +0.09 (100%) | +0.09 (82%)  | +0.09 (100%) |

## Funding cut

new forecast = old forecast - 30 x (yearly funding paid / volatility), never below zero.

Other strengths and averaging periods:

| version                       | Sharpe 2020-23   | return 2020-23   | Sharpe 2024 on   | return 2024 on   | Sharpe, all years   | average drawdown   | worst drawdown   |
|:------------------------------|:-----------------|:-----------------|:-----------------|:-----------------|:--------------------|:-------------------|:-----------------|
| strength 10                   | 1.38             | 11.7%            | -0.19            | -1.7%            | 0.68                | -4.5%              | -13.3%           |
| strength 15                   | 1.31             | 10.4%            | -0.04            | -0.3%            | 0.71                | -4.0%              | -12.7%           |
| strength 30                   | 1.09             | 7.4%             | 0.08             | 0.6%             | 0.64                | -3.4%              | -11.4%           |
| strength 45                   | 0.93             | 5.8%             | 0.23             | 1.7%             | 0.61                | -3.0%              | -11.2%           |
| strength 60                   | 0.86             | 5.1%             | 0.11             | 0.7%             | 0.51                | -2.8%              | -10.2%           |
| funding averaged over 5 days  | 1.16             | 8.1%             | 0.19             | 1.4%             | 0.73                | -3.3%              | -12.3%           |
| funding averaged over 60 days | 1.06             | 7.3%             | 0.02             | 0.2%             | 0.58                | -3.5%              | -11.6%           |

How well does the price follow the trend forecast, by the funding that has to be paid (yearly, per unit of volatility)? Before costs and funding:

| group              | period   | Sharpe of the price move   | market-days   |
|:-------------------|:---------|:---------------------------|:--------------|
| receives funding   | 2020-23  | 0.30                       | 21664         |
| receives funding   | 2024 on  | 0.20                       | 74496         |
| pays 0 to 0.1      | 2020-23  | 0.01                       | 11531         |
| pays 0 to 0.1      | 2024 on  | -0.36                      | 40027         |
| pays 0.1 to 0.3    | 2020-23  | 1.35                       | 12073         |
| pays 0.1 to 0.3    | 2024 on  | -0.45                      | 25121         |
| pays more than 0.3 | 2020-23  | 1.70                       | 4276          |
| pays more than 0.3 | 2024 on  | 0.34                       | 8535          |

Profit by year, % of capital:

|   year |   control: price |   control: funding |   control: cost |   with cut: price |   with cut: funding |   with cut: cost |
|-------:|-----------------:|-------------------:|----------------:|------------------:|--------------------:|-----------------:|
|   2020 |             -6.9 |               -0.9 |            -0.6 |              -3.5 |                 0.4 |             -0.4 |
|   2021 |             49.7 |               -2.2 |            -0.6 |              20.2 |                 0   |             -0.4 |
|   2022 |              2.1 |               -1.7 |            -1.2 |               0.3 |                -0.9 |             -1.1 |
|   2023 |             19.2 |               -0.6 |            -1.2 |              15.9 |                -0.2 |             -1   |
|   2024 |              1.7 |               -1.9 |            -1.6 |               5   |                -0.4 |             -1.1 |
|   2025 |              2.8 |               -1.3 |            -1.8 |               5.6 |                -0.8 |             -1.6 |
|   2026 |             -4   |               -0.8 |            -1.6 |              -4   |                 0.6 |             -1.5 |

Long and short positions, before the Bitcoin hedge:

|   year |   control: long |   control: short |   with cut: long |   with cut: short |
|-------:|----------------:|-----------------:|-----------------:|------------------:|
|   2020 |             7   |             -3.5 |              4.7 |              -2   |
|   2021 |            54.9 |             -2.6 |             24   |              -2.3 |
|   2022 |            -2.9 |             11   |             -2.3 |              12.2 |
|   2023 |            14.8 |            -11.1 |             10.4 |              -9.2 |
|   2024 |            10   |             -5.6 |              9.4 |              -3.5 |
|   2025 |            -3.8 |             -1.9 |             -0.2 |              -1.2 |
|   2026 |            -3.1 |             -1.2 |             -2.6 |              -0.8 |

## Overfitting

64 combinations of the rules. Probability of overfitting: 62%.

| measure                                | value                                   |
|:---------------------------------------|:----------------------------------------|
| best on design years                   | final, calm True, adjusted False, cut 0 |
| its Sharpe, design years               | 1.48                                    |
| its Sharpe, check years                | -0.27                                   |
| its rank in the check years            | 44 of 64                                |
| average Sharpe of all variants, design | 1.05                                    |
| average Sharpe of all variants, check  | -0.14                                   |
