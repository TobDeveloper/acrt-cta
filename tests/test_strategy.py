import copy
import dataclasses
import math

import numpy as np
import pandas as pd
import pytest

from acrt.strategy.core import Diversification, Execution, Forecaster, Volatility, Weighting
from acrt.strategy.engine import CostModel, Inputs, Ledger, Performance
from acrt.strategy.grouping import Grouper
from acrt.strategy.montecarlo import MonteCarlo, StationaryBootstrap
from acrt.strategy.steps import StrategyBuilder

CFG = {"strategy": {"capital": 100000, "risk_target": 0.25, "execution_lag_days": 1, "min_pooled_obs": 500,
                    "oos_start": "2025-06-01", "grouping": {"method": "none"},
                    "monte_carlo": {"samples": 2, "mean_block_days": 10, "buffer_grid": [0.0, 0.1, 0.3]}}}


def panel(n_days=1100, seed=0, trend=True):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2022-06-01", periods=n_days, freq="D", tz="UTC")
    names = ["BTC", "ETH", "SOL", "GOLD", "TSLA", "NVDA"]
    cls = pd.Series(["crypto", "crypto", "crypto", "commodity", "equity", "equity"], index=names)
    vols = np.array([0.6, 0.75, 1.0, 0.15, 0.5, 0.45]) / math.sqrt(365)
    load = np.array([0.8, 0.8, 0.8, 0.1, 0.4, 0.4])
    z = load * rng.normal(0, 1, n_days)[:, None] + np.sqrt(1 - load ** 2) * rng.normal(0, 1, (n_days, 6))
    drift = 0.0015 * np.sin(np.arange(n_days) / 120)[:, None] if trend else 0
    price = pd.DataFrame(100 * np.exp(np.cumsum(z * vols + drift * vols * 10, axis=0)), index=idx, columns=names)
    price.iloc[:300, 2] = np.nan
    funding = pd.DataFrame(0.0001, index=idx, columns=names)
    elig = price.notna()
    elig.iloc[:80] = False
    return Inputs(price, funding, price / price.shift(1) - 1 - funding, elig, cls, None, pd.Series(0.0005, index=names),
                  pd.Series(0.001, index=names), pd.Series(20.0, index=names), [])


def test_weights_equal_by_class_then_instrument():
    inp = panel()
    w = Weighting.handcrafted(inp.eligible, inp.classes)
    last, early = w.iloc[-1], w.iloc[200]
    assert last.sum() == pytest.approx(1) and last["GOLD"] == pytest.approx(1 / 3) and last["BTC"] == pytest.approx(1 / 9)
    assert early["SOL"] == 0 and early["BTC"] == pytest.approx(1 / 6)


def test_div_multiplier_floor_and_cap():
    assert Diversification.multiplier(np.array([[1, -0.5], [-0.5, 1]]), np.array([0.5, 0.5])) == pytest.approx(math.sqrt(2))
    assert Diversification.multiplier(np.eye(100), np.full(100, 0.01), cap=2.5) == 2.5


def test_buffer_trades_to_edge_only():
    idx = pd.date_range("2025-01-01", periods=4, tz="UTC")
    width = pd.DataFrame({"A": [1.0] * 4}, index=idx)
    step = pd.Series({"A": 1.0})
    tgt = pd.DataFrame({"A": [10.0, 10.5, 12.0, np.nan]}, index=idx)
    assert Execution.buffer(tgt, width, step)["A"].tolist() == [9.0, 10.0, 11.0, 0.0]
    tgt2 = pd.DataFrame({"A": [10.0, 10.4, 9.6, 10.0]}, index=idx)
    assert Execution.buffer(tgt2, width, step)["A"].tolist() == [9.0, 9.0, 9.0, 9.0]


def test_scalar_and_turnover_use_only_past():
    raw = pd.DataFrame({"a": [1.0, 1.0, 100.0, 100.0]})
    s = Forecaster.pooled_scalar(raw, prior=5.0, min_obs=1)
    assert math.isnan(s.iloc[0]) or s.iloc[0] == 5.0
    assert s.iloc[2] == pytest.approx(10.0)
    f = pd.DataFrame({"a": [0.0, 10.0, 10.0, 30.0]})
    t = Forecaster.pooled_turnover(f, prior=1.0, min_obs=1)
    assert t.iloc[3] == pytest.approx(365 * 0.5)


def test_scalar_robust_to_one_crashed_instrument():
    idx = pd.date_range("2024-01-01", periods=400, tz="UTC")
    rng = np.random.default_rng(3)
    raw = pd.DataFrame(rng.normal(0, 5, (400, 20)), index=idx)
    clean = Forecaster.pooled_scalar(raw, prior=2.0, min_obs=100).iloc[-1]
    raw.iloc[200:, 0] = 1e6
    assert Forecaster.pooled_scalar(raw, prior=2.0, min_obs=100).iloc[-1] == pytest.approx(clean, rel=0.15)


def test_single_instrument_summary_has_medians():
    m = StrategyBuilder(panel(seed=8), CFG).step1_buy_hold_unit().metrics
    assert np.isfinite(m["median_sharpe"]) and np.isfinite(m["median_ann_vol"])


def test_ewmac_scalar_close_to_book_on_random_walk():
    rng = np.random.default_rng(11)
    idx = pd.date_range("2000-01-01", periods=6000, freq="D", tz="UTC")
    price = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.02, (6000, 4)), axis=0)), index=idx)
    from acrt.strategy.core import Volatility
    sig = Volatility.blended(price / price.shift(1) - 1)
    raw = Forecaster.ewmac_raw(price, 16, 64, sig)
    assert 10 / Forecaster.cross_mean(raw).mean() == pytest.approx(4.10, rel=0.15)


def test_no_lookahead_in_strategy9():
    full = panel(seed=1)
    full.cost_ref_sigma = Volatility.blended(full.ret).ffill().iloc[-1]
    cut_at = full.price.index[800]
    tgt_full = StrategyBuilder(full, CFG).strategy9_targets()[0].target
    trunc = dataclasses.replace(full, **{k: getattr(full, k)[getattr(full, k).index <= cut_at]
                                         for k in ("price", "funding", "ret", "eligible")})
    tgt_cut = StrategyBuilder(trunc, CFG).strategy9_targets()[0].target
    assert np.allclose(tgt_full.loc[:cut_at].fillna(0).to_numpy(), tgt_cut.loc[:cut_at].fillna(0).to_numpy(), atol=1e-9)


def test_vol_targeting_single_instrument():
    r = StrategyBuilder(panel(seed=2, trend=False), CFG).step3_blended_vol()
    v = r.per_instrument.loc[["BTC", "TSLA"], "ann_vol"].astype(float)
    assert ((v > 0.2) & (v < 0.3)).all()
    assert r.holdings["GOLD"].abs().sum() == 0


def test_all_steps_run_and_report():
    b = StrategyBuilder(panel(seed=3), CFG)
    for n in range(1, 9):
        assert all(res.metrics for res in b.run_step(n))
    res = b.step8_strategy9()
    m = res.metrics
    assert {"full", "in_sample", "out_of_sample"} <= set(m)
    assert 0.3 < m["full"]["vol_vs_target"] < 2.0 and m["cost_drag_ann"] > 0
    assert {"btc_buy_hold", "long_only_portfolio"} <= set(m["capm"]) and "alpha_t" in m["capm"]["btc_buy_hold"]["full"]
    assert (res.holdings < 0).any().any() and (res.holdings > 0).any().any()


def test_metrics_and_capm():
    rng = np.random.default_rng(4)
    idx = pd.date_range("2023-01-01", periods=1000, tz="UTC")
    bench = pd.Series(rng.normal(0, 0.01, 1000), index=idx)
    strat = 0.5 * bench + pd.Series(rng.normal(0.0005, 0.005, 1000), index=idx)
    c = Performance.capm(strat, bench)
    assert abs(c["beta"] - 0.5) < 0.05 and c["alpha_ann"] > 0 and 0 < c["r2"] < 1
    m = Performance.metrics(strat)
    assert m["sharpe_se"] > 0 and m["max_drawdown"] <= 0


def test_tail_ratios_are_demeaned():
    rng = np.random.default_rng(5)
    idx = pd.date_range("2020-01-01", periods=200_000, tz="UTC", freq="h")
    x = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    a, b = Performance.metrics(x), Performance.metrics(x + 0.004)
    assert a["lower_tail"] == pytest.approx(1, abs=0.03) and a["upper_tail"] == pytest.approx(1, abs=0.03)
    assert b["lower_tail"] == pytest.approx(a["lower_tail"]) and b["upper_tail"] == pytest.approx(a["upper_tail"])


def test_exit_after_last_price_is_charged():
    idx = pd.date_range("2025-01-01", periods=4, tz="UTC")
    inp = panel(n_days=4)
    inp = dataclasses.replace(inp, price=pd.DataFrame({"A": [100.0, 110.0, np.nan, np.nan]}, index=idx),
                              funding=pd.DataFrame({"A": [0.0] * 4}, index=idx), cost=pd.Series({"A": 0.001}))
    hold = pd.DataFrame({"A": [1.0, 1.0, 0.0, 0.0]}, index=idx)
    comp = Ledger(inp).pnl(hold)
    assert comp["price"]["A"].sum() == pytest.approx(10.0)
    assert comp["cost"]["A"].tolist() == pytest.approx([-0.1, 0.0, -0.11, 0.0])


def test_costs_scale_with_volatility_regime():
    idx = pd.date_range("2024-01-01", periods=600, tz="UTC")
    rng = np.random.default_rng(9)
    r = np.r_[rng.normal(0, 0.04, 300), rng.normal(0, 0.02, 300)]
    price = pd.DataFrame({"A": 100 * np.exp(np.cumsum(r))}, index=idx)
    zero = pd.DataFrame({"A": 0.0}, index=idx)
    inp = Inputs(price, zero, price.pct_change(), price.notna(), pd.Series({"A": "crypto"}), None,
                 pd.Series({"A": 0.001}), pd.Series({"A": np.nan}), pd.Series({"A": 10.0}), [], fee=pd.Series({"A": 0.0004}))
    u = CostModel(inp).unit_cost(price)["A"]
    assert u.iloc[-1] == pytest.approx(0.001)
    assert 0.0004 + 0.0006 * 1.6 < u.iloc[250] < 0.0004 + 0.0006 * 2.6
    flat = CostModel(dataclasses.replace(inp, cost_regime=False)).unit_cost(price)["A"]
    assert (flat == 0.001).all()


def test_book_classes_cap_fdm_at_2_and_idm_at_2_5():
    b = StrategyBuilder(panel(seed=9), CFG)
    assert b.fdm_cap == 2.0 and b.idm_cap == 2.5


def test_idm_uses_single_shift():
    b = StrategyBuilder(panel(seed=7), CFG)
    fc = pd.DataFrame(10.0, index=b.inp.price.index, columns=b.inp.price.columns)
    w = Weighting.handcrafted(b.base_active, b.inp.classes)
    idm = b.idm(fc.where(b.base_active), w)
    assert 1.0 <= idm.iloc[-1] <= 2.5


def test_stationary_bootstrap_and_mc_run():
    idx = StationaryBootstrap(20, 0).indices(1000)
    assert 0.9 < (np.diff(idx) == 1).mean() < 0.99
    df, choice = MonteCarlo(panel(seed=5), CFG).run()
    assert len(df) == 2 and choice["buffer"]["chosen"] in [0.0, 0.1, 0.3]
    assert df["cost_0.3"].median() <= df["cost_0.0"].median()


def test_impact_curve_interpolation_and_sqrt_extrapolation():
    out = CostModel.impact_fraction(np.array([0, 500, 1000, 55000, 100000, 400000.0]),
                                    np.array([1000, 10000, 100000]), np.array([2.0, 5.0, 20.0]), half_spread=1e-4)
    assert out[0] == pytest.approx(1e-4) and 1e-4 < out[1] < 2e-4
    assert out[3] == pytest.approx((5 + 0.5 * 15) / 1e4) and out[5] == pytest.approx(20e-4 * 2)
    assert np.all(np.diff(out) >= 0)


def test_impact_raises_costs_and_capacity_report():
    inp = panel(seed=6)
    flat = StrategyBuilder(inp, CFG).step8_strategy9().metrics
    names = inp.price.columns
    inp.fee = pd.Series(0.00045, index=names)
    inp.half_spread = pd.Series(0.0001, index=names)
    inp.impact_curve = pd.DataFrame([[2.0, 10.0, 60.0]] * len(names), index=names, columns=[1000, 10000, 100000])
    inp.adv30 = pd.DataFrame(1e7, index=inp.price.index, columns=names)
    inp.adv30.iloc[:500] = 1e6
    inp.ref_adv = pd.Series(1e7, index=names)
    cap = StrategyBuilder(inp, CFG).step8_strategy9().metrics["capacity_cost_drag"]
    assert cap["1x_capital"] < cap["10x_capital"] < cap["100x_capital"]
    assert flat["capacity_cost_drag"]["1x_capital"] == pytest.approx(flat["capacity_cost_drag"]["100x_capital"])


def clustered_panel(seed=0, n_days=1200):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2022-01-01", periods=n_days, freq="D", tz="UTC")
    btc = rng.normal(0, 0.03, n_days)
    cols, data = ["BTC"], [btc]
    for t in ("meme", "l1", "ai"):
        f = rng.normal(0, 0.02, n_days)
        for i in range(5):
            cols.append(f"{t.upper()}{i}")
            data.append(0.9 * btc + f + rng.normal(0, 0.01, n_days))
    price = pd.DataFrame(100 * np.exp(np.cumsum(np.column_stack(data), axis=0)), index=idx, columns=cols)
    return price, pd.Series("crypto", index=cols)


GROUP_CFG = {"grouping": {"classes": {"crypto": "BTC"}, "n_groups": 3, "window_days": 730, "min_obs": 180}}


def test_residual_clustering_finds_themes_after_removing_btc():
    price, cls = clustered_panel()
    g = Grouper(GROUP_CFG).residual(price, cls).iloc[-1]
    assert g["BTC"] == "crypto:factor_BTC"
    assert all(len({g[f"{t}{i}"] for i in range(5)}) == 1 for t in ("MEME", "L1", "AI"))
    assert len({g["MEME0"], g["L10"], g["AI0"]}) == 3


def test_groups_use_only_past_data():
    price, cls = clustered_panel(seed=1)
    gr = Grouper(GROUP_CFG)
    cut = price.index[900]
    assert (gr.residual(price, cls).loc[:cut] == gr.residual(price[price.index <= cut], cls).loc[:cut]).all().all()


def test_weights_split_by_group():
    idx = pd.date_range("2025-01-01", periods=3, tz="UTC")
    active = pd.DataFrame(True, index=idx, columns=["BTC", "M1", "M2", "M3", "L1", "GOLD"])
    cls = pd.Series(["crypto"] * 5 + ["commodity"], index=active.columns)
    groups = pd.DataFrame([["f", "meme", "meme", "meme", "l1", "commodity"]] * 3, index=idx, columns=active.columns)
    w = Weighting.with_groups(active, cls, groups).iloc[-1]
    assert w.sum() == pytest.approx(1) and w["GOLD"] == pytest.approx(0.5)
    assert w["BTC"] == pytest.approx(0.5 / 3) and w["L1"] == pytest.approx(0.5 / 3) and w["M1"] == pytest.approx(0.5 / 9)


def test_coingecko_mapping():
    cats = pd.DataFrame({"instrument": ["BTC", "DOGE", "SOL", "AAVE", "XX"],
                         "categories": ["Layer 1 (L1) | Proof of Work", "Meme | Layer 1 (L1)",
                                        "Smart Contract Platform | Layer 1 (L1)", "Decentralized Finance (DeFi) | Lending", ""]})
    mapping = {"majors": ["BTC", "ETH"], "keywords": {"meme": ["meme"], "defi": ["decentralized finance"], "l1": ["layer 1"]}}
    cls = pd.Series({"BTC": "crypto", "DOGE": "crypto", "SOL": "crypto", "AAVE": "crypto", "XX": "crypto", "TSLA": "equity"})
    g = Grouper.coingecko(pd.Index(cls.index), cls, cats, mapping)
    assert g["BTC"] == "crypto:majors" and g["DOGE"] == "crypto:meme" and g["SOL"] == "crypto:l1"
    assert g["AAVE"] == "crypto:defi" and g["TSLA"] == "equity" and g["XX"] == "crypto:no_coingecko_data"


def test_backfill_eligibility_and_research_instruments(tmp_path):
    import shutil
    from pathlib import Path
    from acrt.config import Settings
    from acrt.pipeline import DataPipeline
    from acrt.strategy.engine import InputLoader
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    shutil.copy(Path(__file__).resolve().parents[1] / "config" / "settings.yaml", cfg_dir)
    shutil.copy(Path(__file__).resolve().parents[1] / "config" / "aliases.yaml", cfg_dir)
    pd.DataFrame({"instrument": ["BTC"], "asset_class": ["crypto"], "include": ["1"], "hl_coin": ["BTC"], "notes": [""]}) \
        .to_csv(cfg_dir / "universe.csv", index=False)
    pd.DataFrame({"instrument": ["EQ_DAX"], "asset_class": ["research"], "yahoo": ["^GDAXI"], "note": ["DAX"]}) \
        .to_csv(cfg_dir / "research_instruments.csv", index=False)
    pd.DataFrame({"instrument": ["EQ_DAX"], "book_class": ["equity"], "book_group": ["european"], "note": [""]}) \
        .to_csv(cfg_dir / "book_classes.csv", index=False)
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    u = DataPipeline(s).universe()
    assert set(u["instrument"]) == {"BTC", "EQ_DAX"} and u.set_index("instrument").loc["EQ_DAX", "yahoo"] == "^GDAXI"
    idx = pd.date_range("2020-01-01", periods=100, tz="UTC", name="time_utc")
    px = pd.DataFrame({"BTC": np.linspace(100, 200, 100), "EQ_DAX": np.r_[[np.nan] * 10, np.linspace(10, 20, 90)]}, index=idx)
    s.panel_dir.mkdir(parents=True, exist_ok=True)
    px.to_csv(s.panel_dir / "price_series.csv")
    (px * 0).to_csv(s.panel_dir / "funding_series.csv")
    px.pct_change().to_csv(s.panel_dir / "total_return.csv")
    (px * 0).fillna(0).to_csv(s.panel_dir / "eligible.csv")
    s.cfg["strategy"].update(dataset="perps", eligibility="backfill", backfill_min_history_days=60, classification="book")
    inp = InputLoader(s).load()
    assert inp.classes.to_dict() == {"BTC": "metals_crypto", "EQ_DAX": "equity"}
    assert inp.eligible["BTC"].idxmax() == idx[59] and inp.eligible["EQ_DAX"].idxmax() == idx[69]
    s.cfg["strategy"]["eligibility"] = "perp"
    assert not InputLoader(s).load().eligible.any().any()


def test_scalar_targets_average_absolute_forecast_of_10():
    rng = np.random.default_rng(12)
    idx = pd.date_range("2020-01-01", periods=3000, tz="UTC")
    raw = pd.DataFrame(rng.standard_t(6, (3000, 30)), index=idx)
    sc = Forecaster.pooled_scalar(raw, prior=1.0, min_obs=1000)
    assert (raw.abs().mul(sc, axis=0)).stack().mean() == pytest.approx(10, rel=0.03)


def test_cscv_pbo_noise_vs_real_edge():
    from acrt.strategy.pbo import CSCV
    rng = np.random.default_rng(13)
    idx = pd.date_range("2000-01-01", periods=4000, tz="UTC")
    noise = pd.DataFrame(rng.normal(0, 0.01, (4000, 12)), index=idx)
    assert 0.3 < CSCV(10).run(noise)["pbo"] < 0.7
    edge = noise.copy()
    edge[0] += 0.0015
    res = CSCV(10).run(edge)
    assert res["pbo"] < 0.05 and res["prob_oos_loss"] < 0.05


def test_monte_carlo_never_sees_the_test_years_of_its_own_dataset():
    from acrt.strategy.montecarlo import MonteCarlo
    cfg = copy.deepcopy(CFG)
    inp = panel()
    cut = inp.price.index[600]
    cfg["strategy"].update(dataset="futures", oos_start_futures=str(cut.date()), oos_start=str(inp.price.index[-1].date()))
    assert MonteCarlo(inp, cfg).inp.price.index[-1] < cut
