# When do trend and carry earn?

Two separate strategies, not mixed. After costs and funding.

![](regimes.png)

## Trending or choppy months

Months are sorted by how straight the average market moved, then cut in three equal groups.

| yearly return                       | choppy                             | middle                             | trending                           |
|:------------------------------------|:-----------------------------------|:-----------------------------------|:-----------------------------------|
| trend, 2020-23                      | -20.3% (Sharpe -1.44, 31% of days) | -1.0% (Sharpe -0.06, 33% of days)  | +75.5% (Sharpe 3.49, 36% of days)  |
| trend, 2024 on                      | -13.9% (Sharpe -1.11, 38% of days) | -3.6% (Sharpe -0.22, 32% of days)  | +12.2% (Sharpe 0.62, 31% of days)  |
| 50% own trend + 50% basket, 2020-23 | -15.6% (Sharpe -1.27, 31% of days) | +2.7% (Sharpe 0.16, 33% of days)   | +57.6% (Sharpe 2.75, 36% of days)  |
| 50% own trend + 50% basket, 2024 on | -13.5% (Sharpe -0.89, 38% of days) | -11.1% (Sharpe -0.73, 32% of days) | +17.2% (Sharpe 0.93, 31% of days)  |
| trend with Bitcoin hedge, 2020-23   | -8.6% (Sharpe -1.00, 31% of days)  | +0.8% (Sharpe 0.08, 33% of days)   | +54.4% (Sharpe 3.40, 36% of days)  |
| trend with Bitcoin hedge, 2024 on   | -6.4% (Sharpe -0.74, 38% of days)  | +0.7% (Sharpe 0.06, 32% of days)   | -13.9% (Sharpe -0.90, 31% of days) |
| carry, May 2023 on                  | +2.2% (Sharpe 1.59, 37% of days)   | +3.4% (Sharpe 1.40, 33% of days)   | +13.5% (Sharpe 3.86, 30% of days)  |
| carry, 2024 on                      | +2.7% (Sharpe 1.75, 38% of days)   | +4.3% (Sharpe 1.57, 32% of days)   | +11.1% (Sharpe 2.97, 31% of days)  |

## Calm or wild days (Bitcoin volatility the day before, against its own past)

| yearly return                       | calm                               | normal                            | wild                              |
|:------------------------------------|:-----------------------------------|:----------------------------------|:----------------------------------|
| trend, 2020-23                      | -1.2% (Sharpe -0.08, 40% of days)  | +37.7% (Sharpe 2.25, 38% of days) | +30.2% (Sharpe 1.31, 21% of days) |
| trend, 2024 on                      | -8.9% (Sharpe -0.65, 74% of days)  | +6.2% (Sharpe 0.29, 23% of days)  | +95.2% (Sharpe 4.92, 3% of days)  |
| 50% own trend + 50% basket, 2020-23 | -0.5% (Sharpe -0.03, 40% of days)  | +32.0% (Sharpe 1.99, 38% of days) | +21.4% (Sharpe 0.95, 21% of days) |
| 50% own trend + 50% basket, 2024 on | -5.4% (Sharpe -0.37, 74% of days)  | -4.1% (Sharpe -0.20, 23% of days) | +59.8% (Sharpe 3.47, 3% of days)  |
| trend with Bitcoin hedge, 2020-23   | +5.1% (Sharpe 0.48, 40% of days)   | +25.4% (Sharpe 2.21, 38% of days) | +24.6% (Sharpe 1.57, 21% of days) |
| trend with Bitcoin hedge, 2024 on   | -15.6% (Sharpe -1.40, 74% of days) | +17.3% (Sharpe 1.09, 23% of days) | +44.5% (Sharpe 3.92, 3% of days)  |
| carry, May 2023 on                  | +5.0% (Sharpe 1.86, 79% of days)   | +9.7% (Sharpe 5.59, 19% of days)  | +7.9% (Sharpe 5.58, 2% of days)   |
| carry, 2024 on                      | +4.5% (Sharpe 1.49, 74% of days)   | +9.7% (Sharpe 5.56, 23% of days)  | +7.9% (Sharpe 5.58, 3% of days)   |

## What explains the fall since 2024?

| split by                  | fall in yearly return   | because such days became rarer   | because the same kind of day earned less   |
|:--------------------------|:------------------------|:---------------------------------|:-------------------------------------------|
| trending or choppy months | -23.1%                  | -3.4%                            | -19.7%                                     |
| calm or wild days         | -23.1%                  | -16.9%                           | -6.2%                                      |

## Is the result since 2024 worse than calm markets alone would explain?

| yearly return                                 | value            |
|:----------------------------------------------|:-----------------|
| return of the early years                     | +20.4%           |
| the same behaviour with the later mix of days | +8.5%            |
| really earned                                 | -2.6%            |
| gap                                           | +11.1%           |
| 90% range of the gap                          | -11.7% to +34.0% |

The range includes zero, so the later years are not provably worse than the early years were in similar markets. It does not prove that they are equally good: the range is wide.

## Futures, 1970 on

| yearly return      | choppy                             | middle                            | trending                          |
|:-------------------|:-----------------------------------|:----------------------------------|:----------------------------------|
| futures, 1970-2009 | -5.0% (Sharpe -0.37, 31% of days)  | +18.7% (Sharpe 1.26, 33% of days) | +50.8% (Sharpe 2.90, 36% of days) |
| futures, 2010-2021 | +1.0% (Sharpe 0.08, 44% of days)   | +0.3% (Sharpe 0.02, 30% of days)  | +52.6% (Sharpe 3.16, 26% of days) |
| futures, 2022 on   | -12.6% (Sharpe -1.15, 29% of days) | -2.8% (Sharpe -0.23, 44% of days) | +37.6% (Sharpe 2.54, 27% of days) |

How straight markets moved (a pure random walk scores about 0.8 or slightly less):

| period             | trendiness   |
|:-------------------|:-------------|
| perps, 2020-23     | 0.79         |
| perps, 2024 on     | 0.73         |
| futures, 1970-2009 | 0.89         |
| futures, 2010-2021 | 0.82         |
| futures, 2022 on   | 0.84         |

Months since 2024: 11 trending, 13 choppy. So few months can mislead.
