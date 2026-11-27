import numpy as np
import pandas as pd

from acrt.futures import FuturesExtender, FuturesUniverse


def carver_frame(true: pd.Series, end: str) -> pd.DataFrame:
    c = true.loc[:end]
    a = c - 500.0
    return pd.DataFrame({"price": a, "notional": c, "ret": (a - a.shift(1)) / c.shift(1)})


def path(seed=0, n=1500):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2021-01-01", periods=n, freq="D", tz="UTC")
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))), index=idx)


def test_extension_continues_returns_and_zeroes_roll_jump():
    true = path()
    frame = carver_frame(true, "2023-12-31")
    yahoo = true.copy()
    yahoo.loc["2024-06-01":] *= 1.08
    ext = FuturesExtender()
    out = ext.extend("X", frame, "XX=F", yahoo, None, None, False)
    new = out.loc["2024-01-01":]
    r_true = (true / true.shift(1) - 1).loc[new.index]
    roll_day = pd.Timestamp("2024-06-01", tz="UTC")
    assert np.allclose(new["ret"].drop(roll_day), r_true.drop(roll_day), atol=1e-12)
    assert new.loc[roll_day, "ret"] == 0.0
    assert np.allclose((new["price"].diff() / new["notional"].shift(1)).iloc[1:], new["ret"].iloc[1:])
    assert ext.report[0]["status"].startswith("extended") and ext.log[0]["action"] == "roll_jump_zeroed"


def test_perp_preferred_and_inverted_source_rejected():
    true = path(1)
    frame = carver_frame(true, "2023-12-31")
    perp = (true * 2).loc["2024-09-01":].rename("PERP")
    perp_ret = perp / perp.shift(1) - 1 - 0.0001
    ext = FuturesExtender()
    out = ext.extend("X", frame, "XX=F", true, perp, perp_ret, False)
    rec = ext.report[0]
    assert rec["days_perp"] > 0 and rec["days_yahoo"] > 0
    t = pd.Timestamp("2024-10-01", tz="UTC")
    assert np.isclose(out.loc[t, "ret"], true[t] / true[t - pd.Timedelta(days=1)] - 1 - 0.0001)
    bad = FuturesExtender()
    out2 = bad.extend("Y", frame, "YY=X", 1 / true, None, None, False)
    assert len(out2) == len(frame) and bad.report[0]["corr_yahoo"] < -0.9


def test_family_maps_variants():
    fu = FuturesUniverse({"variant_suffixes": ["_mini"], "same_market": {"COTTON2": "COTTON"}})
    assert fu.family("CORN_mini") == "CORN" and fu.family("COTTON2") == "COTTON"
