from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

ZERO_ADDRESS = "0x" + "0" * 40
EWMAC_TURNOVER = {2: 98.5, 4: 50.2, 8: 25.4, 16: 13.2, 32: 7.6, 64: 5.2}


def truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "enabled", "on")
    return bool(v)


def finite(x) -> bool:
    try:
        return x is not None and math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


class FeeModel:
    @staticmethod
    def multiplier(fee_scale, growth_mode: bool) -> float:
        s = float(fee_scale)
        base = 1 + s if s < 1 else 2 * s
        return base * (0.1 if growth_mode else 1.0)

    @staticmethod
    def pairs_to_dict(pairs) -> dict:
        return {str(p[0]): p[1] for p in pairs or [] if isinstance(p, (list, tuple)) and len(p) >= 2}


class OrderBook:
    def __init__(self, bids: list, asks: list):
        self.bids, self.asks = bids, asks

    @classmethod
    def parse(cls, book: dict) -> "OrderBook":
        sides = (book.get("levels") or [[], []])[:2]
        a, b = ([(float(l["px"]), float(l["sz"])) for l in side] for side in list(sides) + [[]] * (2 - len(sides)))
        if a and b and min(p for p, _ in a) > max(p for p, _ in b):
            a, b = b, a
        return cls(sorted(a, key=lambda x: -x[0]), sorted(b, key=lambda x: x[0]))

    @staticmethod
    def walk(levels: list, mid: float, notional: float) -> float:
        remaining, spent, qty = notional, 0.0, 0.0
        for px, sz in levels:
            take = min(remaining, px * sz)
            spent += take
            qty += take / px
            remaining -= take
            if remaining <= 1e-9:
                return abs(spent / qty / mid - 1) * 1e4
        return float("nan")

    def stats(self, notionals: list) -> dict:
        if not self.bids or not self.asks:
            return {}
        bb, ba = self.bids[0][0], self.asks[0][0]
        mid = (bb + ba) / 2
        out = {"best_bid": bb, "best_ask": ba, "mid": mid, "spread_bps": (ba - bb) / mid * 1e4,
               "depth_bid_usd": sum(p * s for p, s in self.bids), "depth_ask_usd": sum(p * s for p, s in self.asks)}
        for n in notionals:
            buy, sell = self.walk(self.asks, mid, n), self.walk(self.bids, mid, n)
            out[f"impact_bps_{int(n)}"] = np.nan if math.isnan(buy) and math.isnan(sell) else float(np.nanmean([buy, sell]))
        return out


class CostRecorder:
    def __init__(self, hl, cfg: dict, meta_dir: Path):
        self.hl = hl
        self.ccfg = cfg.get("costs", {})
        self.meta_dir = Path(meta_dir)

    @staticmethod
    def _dump(path: Path, obj) -> None:
        path.write_text(json.dumps(obj, indent=1, default=str))

    def _fees(self, raw_dir: Path, stamp: str) -> dict:
        address = os.environ.get("HL_ADDRESS", "").strip() or ZERO_ADDRESS
        fees = self.hl.user_fees(address)
        self._dump(raw_dir / "userFees.json", fees)
        sched = fees.get("feeSchedule", {})
        info = {
            "as_of": stamp, "address_used": "your HL_ADDRESS" if address != ZERO_ADDRESS else "zero address (base tier 0)",
            "schedule_taker": float(sched.get("cross", "nan")), "schedule_maker": float(sched.get("add", "nan")),
            "your_taker": float(fees.get("userCrossRate", "nan")), "your_maker": float(fees.get("userAddRate", "nan")),
            "active_referral_discount": fees.get("activeReferralDiscount"),
            "active_staking_discount": (fees.get("activeStakingDiscount") or {}).get("discount"),
        }
        (self.meta_dir / "fees_latest.json").write_text(json.dumps(info, indent=2))
        return info

    def _fee_scale(self, dex: str, d: dict) -> tuple[float, str]:
        if dex == "":
            return 0.0, "native dex"
        if d.get("deployerFeeScale") is not None:
            return float(d["deployerFeeScale"]), "perpDexs.deployerFeeScale"
        return float(self.ccfg.get("hip3_default_fee_scale", 1.0)), "ASSUMED (field missing)"

    @staticmethod
    def _f(x) -> float:
        try:
            return float(x)
        except (TypeError, ValueError):
            return float("nan")

    def _row(self, asset: dict, ctx: dict, dex: str, scale: float, scale_src: str, caps: dict) -> dict:
        coin = asset["name"]
        growth = truthy(asset.get("growthMode", False))
        imp = [float(x) for x in (ctx.get("impactPxs") or []) if x is not None]
        mark = self._f(ctx.get("markPx"))
        return {
            "market": coin, "dex": dex, "delisted": truthy(asset.get("isDelisted", False)),
            "sz_decimals": asset.get("szDecimals"), "price_max_decimals": 6 - int(asset.get("szDecimals", 0)),
            "max_leverage": asset.get("maxLeverage"), "margin_table_id": asset.get("marginTableId"),
            "only_isolated": truthy(asset.get("onlyIsolated", False)), "margin_mode": asset.get("marginMode", ""),
            "growth_mode": growth, "growth_mode_raw": asset.get("growthMode", ""),
            "deployer_fee_scale": scale, "fee_scale_source": scale_src,
            "fee_multiplier": FeeModel.multiplier(scale, growth),
            "mark_px": mark, "oracle_px": self._f(ctx.get("oraclePx")), "mid_px": self._f(ctx.get("midPx")),
            "impact_bid": min(imp) if len(imp) == 2 else np.nan, "impact_ask": max(imp) if len(imp) == 2 else np.nan,
            "day_ntl_vlm_usd": float(ctx.get("dayNtlVlm") or 0),
            "open_interest_usd": float(ctx.get("openInterest") or 0) * (mark if finite(mark) else 0),
            "funding_hourly": self._f(ctx.get("funding")), "premium": self._f(ctx.get("premium")),
            "oi_cap": caps["oi"].get(coin, ""), "streaming_oi_cap": caps["stream"].get(coin, ""),
            "funding_multiplier": caps["fund"].get(coin, ""),
            "dex_total_oi_cap": caps["limits"].get("totalOiCap", ""),
            "dex_oi_sz_cap_per_perp": caps["limits"].get("oiSzCapPerPerp", ""),
        }

    def snapshot_specs(self) -> pd.DataFrame:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%MZ")
        raw_dir = self.meta_dir / "specs_raw" / stamp
        raw_dir.mkdir(parents=True, exist_ok=True)
        fee_info = self._fees(raw_dir, stamp)
        dexes = self.hl.perp_dexs_raw()
        self._dump(raw_dir / "perpDexs.json", dexes)
        by_name = {d.get("name"): d for d in dexes}
        rows, tiers = [], []
        for dex in [""] + [d.get("name") for d in dexes if d.get("name")]:
            try:
                meta, ctxs = self.hl.meta_and_ctxs_raw(dex)
            except Exception as exc:
                log.warning("metaAndAssetCtxs(%r) failed: %s", dex, exc)
                continue
            self._dump(raw_dir / f"metaAndAssetCtxs_{dex or 'native'}.json", [meta, ctxs])
            d = by_name.get(dex, {})
            scale, scale_src = self._fee_scale(dex, d)
            limits = self.hl.perp_dex_limits(dex) or {}
            caps = {"oi": FeeModel.pairs_to_dict(limits.get("coinToOiCap")),
                    "stream": FeeModel.pairs_to_dict(d.get("assetToStreamingOiCap")),
                    "fund": FeeModel.pairs_to_dict(d.get("assetToFundingMultiplier")), "limits": limits}
            for tid, table in meta.get("marginTables", []) or []:
                tiers += [{"dex": dex, "margin_table_id": tid, "description": table.get("description"),
                           "lower_bound_usd": float(t.get("lowerBound", 0)), "max_leverage": t.get("maxLeverage")}
                          for t in table.get("marginTiers", [])]
            rows += [self._row(a, c, dex, scale, scale_src, caps) for a, c in zip(meta.get("universe", []), ctxs)]
        specs = pd.DataFrame(rows)
        specs.insert(0, "as_of", stamp)
        specs.to_csv(self.meta_dir / "contract_specs_latest.csv", index=False)
        specs.to_csv(raw_dir / "contract_specs.csv", index=False)
        pd.DataFrame(tiers).to_csv(self.meta_dir / "margin_tiers_latest.csv", index=False)
        log.info("Specs: %d markets on %d dexes; fees %s", len(specs), specs["dex"].nunique() if len(specs) else 0, fee_info)
        return specs

    @staticmethod
    def append(df: pd.DataFrame, path: Path) -> None:
        if not path.exists():
            df.to_csv(path, index=False)
            return
        with open(path) as fh:
            header = fh.readline().strip().split(",")
        if set(df.columns) <= set(header):
            df.reindex(columns=header).to_csv(path, mode="a", header=False, index=False)
            return
        both = pd.concat([pd.read_csv(path), df], ignore_index=True)
        base = [c for c in both.columns if not c.startswith("impact_bps_")]
        impact = sorted((c for c in both.columns if c.startswith("impact_bps_")), key=lambda c: int(c.rsplit("_", 1)[1]))
        both[base + impact].to_csv(path, index=False)

    def snapshot_spreads(self, coins: list, notionals: list, out_dir: Path) -> pd.DataFrame:
        now = dt.datetime.now(dt.timezone.utc)
        rows = []
        for coin in coins:
            try:
                st = OrderBook.parse(self.hl.l2_book(coin)).stats(notionals)
            except Exception as exc:
                log.warning("l2Book %s failed: %s", coin, exc)
                continue
            if st:
                rows.append({"time_utc": now.strftime("%Y-%m-%d %H:%M:%S+00:00"), "market": coin, **st})
        df = pd.DataFrame(rows)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"spreads_{now:%Y-%m}.csv"
        self.append(df, path)
        log.info("Spread snapshot: %d markets -> %s", len(df), path)
        return df


class CostTable:
    def __init__(self, cfg: dict):
        c = cfg.get("costs", {})
        self.use_yours = bool(c.get("use_your_fee_rates", True))
        self.builder = float(c.get("builder_fee_bps", 0.0)) / 1e4
        self.budget = float(c.get("max_cost_sr_per_year", 0.15))
        self.days_scale = float(c.get("turnover_scale", 365 / 256))
        self.lookback = int(c.get("spread_lookback_days", 14))
        self.min_snaps = int(c.get("min_spread_snapshots", 24))
        self.notionals = [int(n) for n in c.get("impact_notionals_usd", [1000, 10000, 50000, 100000, 250000])]

    @staticmethod
    def ann_vol(ret: pd.Series | None) -> float:
        if ret is None:
            return np.nan
        r = ret.dropna()
        if len(r) < 20:
            return np.nan
        ew = r.ewm(span=32, min_periods=20).std()
        long_run = ew.rolling(min(len(ew), 3650), min_periods=1).mean()
        return float((0.7 * ew.iloc[-1] + 0.3 * long_run.iloc[-1]) * math.sqrt(365))

    def _base_rate(self, fees: dict, side: str) -> float:
        yours = fees.get(f"your_{side}")
        return float(yours) if self.use_yours and finite(yours) else float(fees[f"schedule_{side}"])

    def aggregate_spreads(self, spreads: pd.DataFrame) -> pd.DataFrame:
        big = max(self.notionals)
        curve_cols = [f"curve_{n}" for n in self.notionals]
        if spreads is None or spreads.empty:
            return pd.DataFrame(columns=["spread_bps_median", "spread_bps_p90", "snapshots", "impact_bps_big"] + curve_cols)
        sp = spreads.copy()
        sp["time_utc"] = pd.to_datetime(sp["time_utc"], utc=True)
        sp = sp[sp["time_utc"] >= sp["time_utc"].max() - pd.Timedelta(days=self.lookback)]
        for n in self.notionals:
            if f"impact_bps_{n}" not in sp:
                sp[f"impact_bps_{n}"] = np.nan
        g = sp.groupby("market")
        out = pd.DataFrame({"spread_bps_median": g["spread_bps"].median(),
                            "spread_bps_p90": g["spread_bps"].quantile(0.9),
                            "snapshots": g["spread_bps"].size(),
                            "impact_bps_big": g[f"impact_bps_{big}"].median()})
        for n in self.notionals:
            out[f"curve_{n}"] = g[f"impact_bps_{n}"].median()
        return out

    def _spread(self, s: pd.Series, a) -> tuple[float, str]:
        if a is not None:
            n = int(a["snapshots"])
            return float(a["spread_bps_median"]) / 1e4, f"l2Book median of {n} snapshots" + (
                "" if n >= self.min_snaps else " (too few, keep recording)")
        if finite(s["impact_bid"]) and finite(s["mid_px"]) and s["mid_px"] > 0:
            return (s["impact_ask"] - s["impact_bid"]) / s["mid_px"], "impactPxs from specs snapshot (conservative)"
        return np.nan, "none"

    def build(self, universe: pd.DataFrame, specs: pd.DataFrame, fees: dict, spreads: pd.DataFrame,
              returns: pd.DataFrame) -> pd.DataFrame:
        taker_base, maker_base = self._base_rate(fees, "taker"), self._base_rate(fees, "maker")
        agg = self.aggregate_spreads(spreads)
        spec = specs.set_index("market")
        rows = []
        for r in universe.itertuples(index=False):
            coin = r.hl_coin
            if not coin or coin not in spec.index:
                continue
            s = spec.loc[coin]
            mult = float(s["fee_multiplier"])
            taker, maker = taker_base * mult, maker_base * mult
            a = agg.loc[coin] if coin in agg.index else None
            spread, spread_src = self._spread(s, a)
            cost_taker = taker + spread / 2 + self.builder
            vol = self.ann_vol(returns.get(r.instrument))
            cost_sr = cost_taker / vol if finite(vol) and vol > 0 else np.nan
            max_turn = self.budget / cost_sr if finite(cost_sr) and cost_sr > 0 else np.nan
            allowed = [n for n, t in EWMAC_TURNOVER.items() if finite(max_turn) and t * self.days_scale < max_turn]
            rows.append({
                "instrument": r.instrument, "asset_class": r.asset_class, "market": coin, "dex": s["dex"] or "native",
                "delisted": bool(s["delisted"]), "max_leverage": s["max_leverage"], "margin_table_id": s["margin_table_id"],
                "only_isolated": bool(s["only_isolated"]), "margin_mode": s["margin_mode"],
                "sz_decimals": s["sz_decimals"], "growth_mode": bool(s["growth_mode"]),
                "fee_multiplier": mult, "fee_scale_source": s["fee_scale_source"],
                "taker_fee": taker, "maker_fee": maker, "builder_fee": self.builder,
                "spread_bps": spread * 1e4 if finite(spread) else np.nan, "spread_source": spread_src,
                "spread_bps_p90": float(a["spread_bps_p90"]) if a is not None else np.nan,
                "taker_fee_all_in": taker + self.builder,
                **{f"impact_bps_{n}": float(a[f"curve_{n}"]) if a is not None else np.nan for n in self.notionals},
                "cost_per_trade_taker": cost_taker, "cost_per_trade_maker": maker + self.builder,
                "ann_vol": vol, "cost_sr_per_trade": cost_sr, "max_turnover_per_year": max_turn,
                "allowed_ewmac": " ".join(f"EWMAC{n}" for n in allowed), "n_rules": len(allowed),
                "oi_cap": s["oi_cap"], "day_volume_usd": s["day_ntl_vlm_usd"], "open_interest_usd": s["open_interest_usd"],
            })
        return pd.DataFrame(rows)
