# Bitcoin hedge, trend against Bitcoin, and more asset classes

Studied before the clean-up of 31 December 2026 (25% risk target, coin clusters, three duplicate markets). A rerun now gives slightly different numbers.

Live perps, after costs and funding, $100,000 fixed. ![](comparison.png)

## Where the worst drawdown comes from

From 2025-04-09 to 2026-10-29: -64.1% of the starting capital, or -25.8% of the account at its peak.

% of starting capital, by asset class and side:

| class     |   long |   short |   total |
|:----------|-------:|--------:|--------:|
| crypto    |   -8.9 |   -43.2 |   -52.5 |
| equity    |   -2.8 |    -5   |    -7.9 |
| commodity |   -0.5 |     1.2 |     0.7 |
| fx        |   -4.2 |    -0.1 |    -4.4 |

Share of coin positions pointing the same way:

|   year | one way   |
|-------:|:----------|
|   2020 | 85%       |
|   2021 | 87%       |
|   2022 | 90%       |
|   2023 | 81%       |
|   2024 | 79%       |
|   2025 | 76%       |
|   2026 | 86%       |

## How strongly is each group linked to Bitcoin? (average weekly correlation)

| group            |   2020 to 2023 |   2024 on |
|:-----------------|---------------:|----------:|
| other coins      |           0.52 |      0.54 |
| stock indices    |           0.3  |      0.23 |
| single US stocks |           0.24 |      0.17 |
| gold and silver  |           0.2  |      0.22 |
| oil and gas      |           0.15 |     -0.02 |
| currencies       |           0.1  |      0.06 |
| US bonds         |           0.04 |     -0.05 |
| grains           |           0.12 |      0.04 |

## Results

| version                                         |   Sharpe 2020-23 |   Sharpe 2024 on | return 2020-23   | return 2024 on   | volatility   | average drawdown   | worst drawdown   | worst drawdown at equal volatility   |   link to BTC 2024 on |
|:------------------------------------------------|-----------------:|-----------------:|:-----------------|:-----------------|:-------------|:-------------------|:-----------------|:-------------------------------------|----------------------:|
| base: 50% own + 50% basket, 10% limit           |             1.07 |            -0.15 | 27.9%            | -3.9%            | 26.1%        | -19.6%             | -64.1%           | -64.1%                               |                 -0.22 |
| 1. hedge half of the Bitcoin exposure           |             1.36 |            -0.24 | 26.6%            | -4.8%            | 19.9%        | -12.6%             | -45.0%           | -59.1%                               |                 -0.15 |
| 1. hedge all of the Bitcoin exposure            |             1.43 |            -0.29 | 23.9%            | -5.1%            | 17.1%        | -9.5%              | -27.3%           | -41.7%                               |                 -0    |
| 2. trend against Bitcoin, coin long / BTC short |            -0.24 |             0.08 | -5.9%            | 2.4%             | 27.4%        | -29.0%             | -61.6%           | -58.6%                               |                 -0.07 |
| 2. same, with a basket                          |            -0.02 |            -0.11 | -0.5%            | -3.4%            | 28.1%        | -39.2%             | -66.4%           | -61.8%                               |                 -0.04 |
| 2. same, coin / BTC price ratio                 |             0.2  |             0.07 | 5.0%             | 2.1%             | 28.2%        | -18.8%             | -47.1%           | -43.7%                               |                 -0.28 |
| 2. trend against Bitcoin, coin traded alone     |            -0.21 |            -0.18 | -4.3%            | -4.9%            | 23.3%        | -22.0%             | -59.0%           | -66.2%                               |                 -0.57 |
| 3. more asset classes since 2020 (assumed)      |             0.84 |            -0.38 | 26.6%            | -7.9%            | 27.7%        | -37.5%             | -80.8%           | -76.4%                               |                 -0.1  |
| 3. more asset classes + full Bitcoin hedge      |             0.88 |            -0.39 | 25.7%            | -7.7%            | 25.6%        | -33.6%             | -72.0%           | -73.6%                               |                  0.04 |

Sharpe gained over the base, and the share of 2,000 reshuffled histories in which it was better (50% = coin flip):

| version                                         | 2020-23     | 2024 on     |
|:------------------------------------------------|:------------|:------------|
| 1. hedge half of the Bitcoin exposure           | +0.29 (94%) | -0.09 (29%) |
| 1. hedge all of the Bitcoin exposure            | +0.36 (79%) | -0.14 (38%) |
| 2. trend against Bitcoin, coin long / BTC short | -1.31 (3%)  | +0.22 (65%) |
| 2. same, with a basket                          | -1.09 (4%)  | +0.04 (54%) |
| 2. same, coin / BTC price ratio                 | -0.88 (8%)  | +0.22 (67%) |
| 2. trend against Bitcoin, coin traded alone     | -1.28 (1%)  | -0.03 (51%) |
| 3. more asset classes since 2020 (assumed)      | -0.26 (30%) | -0.23 (34%) |
| 3. more asset classes + full Bitcoin hedge      | -0.22 (34%) | -0.25 (35%) |

## More asset classes: profit by class (% of capital)

|   year |   bonds |   commodity |   crypto |   equity |   fx |
|-------:|--------:|------------:|---------:|---------:|-----:|
|   2020 |    24.6 |        14.3 |      4.9 |      7.9 |  2.6 |
|   2021 |    -1   |         8.7 |     37.2 |     -0.5 | -6   |
|   2022 |    35.2 |         0.3 |      4.5 |     -5.8 |  2.2 |
|   2023 |     1.3 |       -12.3 |      0.7 |     -7   | -5.4 |
|   2024 |   -15.5 |        -3.5 |      7   |      0.4 | -4   |
|   2025 |   -13.1 |        -3.9 |     -2   |     13.8 | -5.4 |
|   2026 |    -0.5 |        10.1 |     -6.3 |      3.8 | -4.1 |

Total position: 4.9 times capital on average, 11.7 at most.
