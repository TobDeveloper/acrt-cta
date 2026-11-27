from __future__ import annotations

import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from .clean import SourceCleaner
from .config import Settings
from .http import HttpError
from .panel import PanelBuilder
from .sources.carver import CarverFutures

log = logging.getLogger(__name__)


class FuturesUniverse:
    def __init__(self, rules: dict):
        self.rules = rules

    def strip(self, code: str) -> str:
        base = code
        for suf in self.rules.get("variant_suffixes", []):
            if base.endswith(suf):
                base = base[: -len(suf)]
        return base

    def family(self, code: str) -> str:
        base = self.strip(code)
        return self.rules.get("same_market", {}).get(base, base)

    def group(self, code: str, book_class: str, region: str) -> str:
        spec = self.rules.get("groups", {}).get(book_class, {})
        fam = self.family(code)
        for name, members in spec.items():
            if name != "default" and (code in members or fam in members):
                return name
        default = spec.get("default", "region")
        return str(region).lower() if default == "region" else default

    def select(self, config: pd.DataFrame, available: list[str], first_date: dict) -> pd.DataFrame:
        cfg = config.loc[[c for c in available if c in config.index]].copy()
        cfg = cfg[~cfg["AssetClass"].isin(self.rules.get("exclude_asset_classes", []))]
        cfg = cfg[cfg["AssetClass"].isin(self.rules.get("book_class", {}))]
        cfg["family"] = [self.family(c) for c in cfg.index]
        cfg["first"] = [first_date.get(c, pd.Timestamp.max) for c in cfg.index]
        earliest = cfg.groupby("family")["first"].transform("min")
        cfg["not_main"] = [int(not (c == f and (d - e).days <= 365)) for c, f, d, e in zip(cfg.index, cfg["family"], cfg["first"], earliest)]
        cfg["code_len"] = [len(c) for c in cfg.index]
        keep = cfg.sort_values(["not_main", "first", "code_len"]).groupby("family", sort=False).head(1)
        out = pd.DataFrame(index=keep.index.rename("instrument"))
        out["book_class"] = [self.rules["book_class"][a] for a in keep["AssetClass"]]
        out["book_group"] = [self.group(c, b, r) for c, b, r in zip(keep.index, out["book_class"], keep["Region"])]
        out["description"] = keep["Description"]
        out["dropped_duplicates"] = [" ".join(sorted(set(cfg.index[cfg["family"] == f]) - {c})) for c, f in zip(keep.index, keep["family"])]
        return out.sort_index()


class FuturesExtender:
    def __init__(self, min_corr: float = 0.8, roll_sigma: float = 4.0, validate_years: float = 2.0):
        self.min_corr = min_corr
        self.roll_sigma = roll_sigma
        self.validate_days = int(validate_years * 365)
        self.report: list[dict] = []
        self.log: list[dict] = []

    @staticmethod
    def weekly_corr(a: pd.Series, b: pd.Series) -> float:
        j = pd.concat([a, b], axis=1).dropna()
        if len(j) < 60:
            return float("nan")
        w = j.resample("W").sum()
        return float(w.iloc[:, 0].corr(w.iloc[:, 1]))

    def yahoo_returns(self, close: pd.Series, ticker: str, code: str) -> pd.Series:
        r = close / close.shift(1) - 1
        if ticker.endswith("=F"):
            sig = r.rolling(60, min_periods=20).std().shift(1)
            roll = r.abs() > self.roll_sigma * sig
            for t in r.index[roll.fillna(False)]:
                self.log.append({"instrument": code, "source": f"yahoo {ticker}", "date": t.date(), "action": "roll_jump_zeroed",
                                 "before": float(r[t]), "after": 0.0, "reason": f"over {self.roll_sigma:g}x recent daily vol"})
            r = r.mask(roll, 0.0)
        return r

    def extend(self, code: str, frame: pd.DataFrame, ticker: str, yahoo: pd.Series | None,
               perp_price: pd.Series | None, perp_ret: pd.Series | None, invert: bool) -> pd.DataFrame:
        rec = {"instrument": code, "yahoo": ticker, "perp": perp_price.name if perp_price is not None else "",
               "corr_yahoo": np.nan, "corr_perp": np.nan, "days_yahoo": 0, "days_perp": 0, "status": ""}
        self.report.append(rec)
        T = frame["price"].last_valid_index()
        hist = frame["ret"].loc[T - pd.Timedelta(days=self.validate_days):T]
        ry = None
        if yahoo is not None and yahoo.notna().sum() > 60:
            ry = self.yahoo_returns(yahoo, ticker, code)
            rec["corr_yahoo"] = self.weekly_corr(hist, ry)
            if not rec["corr_yahoo"] >= self.min_corr:
                ry = None
        rp, rpp = None, None
        if perp_price is not None and perp_price.notna().sum() > 20:
            pp = 1 / perp_price if invert else perp_price
            rpp = pp / pp.shift(1) - 1
            rp = rpp + (perp_ret - (perp_price / perp_price.shift(1) - 1)) * (-1 if invert else 1)
            if yahoo is not None and yahoo.notna().sum() > 60:
                rec["corr_perp"] = self.weekly_corr(self.yahoo_returns(yahoo, ticker, code), rpp)
                if not rec["corr_perp"] >= self.min_corr:
                    rp = rpp = None
        if ry is None and rp is None:
            rec["status"] = "not extended: no validated source"
            return frame
        end = max(s.last_valid_index() for s in (ry, rp) if s is not None)
        grid = pd.date_range(T + pd.Timedelta(days=1), end, freq="D", tz="UTC")
        if len(grid) == 0:
            rec["status"] = "nothing to add"
            return frame
        use_p = rp.reindex(grid).notna() if rp is not None else pd.Series(False, index=grid)
        r = (rp.reindex(grid) if rp is not None else pd.Series(np.nan, index=grid)).where(use_p)
        rpx = (rpp.reindex(grid) if rpp is not None else pd.Series(np.nan, index=grid)).where(use_p)
        if ry is not None:
            r, rpx = r.fillna(ry.reindex(grid)), rpx.fillna(ry.reindex(grid))
        a, c = float(frame["price"][T]), float(frame["notional"][T])
        A, C = [], []
        for ri, pi in zip(r.to_numpy(), rpx.to_numpy()):
            if np.isfinite(ri):
                a += ri * c
                c *= 1 + pi
            A.append(a)
            C.append(c)
        ext = pd.DataFrame({"price": A, "notional": C, "ret": r.fillna(0.0).to_numpy()}, index=grid)
        last_real = r.last_valid_index()
        ext = ext.loc[:last_real]
        rec["days_perp"], rec["days_yahoo"] = int(use_p.loc[:last_real].sum()), int((~use_p.loc[:last_real]).sum())
        rec["status"] = f"extended to {last_real.date()}"
        return pd.concat([frame, ext])


class FuturesDataset:
    FILES = {"price": "price_series", "notional": "notional_price", "ret": "total_return"}

    def __init__(self, settings: Settings, source: CarverFutures, max_ffill: int = 4):
        self.s = settings
        self.src = source
        self.raw = settings.raw_dir / "carver"
        self.out = settings.data_dir / "panel_futures"
        self.max_ffill = max_ffill
        self.rules = yaml.safe_load((settings.config_dir / "futures.yaml").read_text())
        self.cleaner = SourceCleaner(settings.section("cleaning"))

    def _cache(self, kind: str, code: str) -> Path:
        return self.raw / kind / f"{code}.csv"

    def _fresh(self, p: Path, force: bool) -> bool:
        return not force and p.exists() and time.time() - p.stat().st_mtime < 20 * 3600

    def download(self, force: bool = False) -> list[str]:
        for kind in ("adjusted", "contract", "meta"):
            (self.raw / kind).mkdir(parents=True, exist_ok=True)
        meta = self.raw / "meta" / "config.csv"
        if not self._fresh(meta, force):
            self.src.config().to_csv(meta)
        avail_path = self.raw / "meta" / "available.txt"
        if not self._fresh(avail_path, force):
            try:
                codes = self.src.available()
            except HttpError as exc:
                log.warning("GitHub listing failed (%s); trying every instrument in the config", exc.status)
                codes = list(pd.read_csv(meta, index_col=0).index)
            avail_path.write_text("\n".join(codes))
        codes = avail_path.read_text().split()
        self.download_extension(force)
        got = []
        for i, code in enumerate(codes, 1):
            ok = True
            for kind, fetch in (("adjusted", self.src.adjusted), ("contract", self.src.contract)):
                p = self._cache(kind, code)
                if self._fresh(p, force):
                    continue
                try:
                    fetch(code).to_csv(p)
                except HttpError as exc:
                    ok = False
                    log.info("%s %s: HTTP %s", kind, code, exc.status)
            if ok:
                got.append(code)
            if i % 25 == 0:
                log.info("Carver futures: %d/%d downloaded", i, len(codes))
        return got

    def extension_map(self) -> pd.DataFrame:
        p = self.s.config_dir / "futures_extension.csv"
        return pd.read_csv(p, dtype=str).fillna("").set_index("family") if p.exists() else pd.DataFrame()

    def download_extension(self, force: bool = False) -> None:
        from .sources.yahoo import Yahoo
        import datetime as dt
        m = self.extension_map()
        if m.empty:
            return
        (self.raw / "yahoo").mkdir(parents=True, exist_ok=True)
        yh = Yahoo(float(self.s.section("http").get("min_interval_sec", {}).get("yahoo", 0.5)))
        for fam, row in m.iterrows():
            p = self.raw / "yahoo" / f"{fam}.csv"
            if row["yahoo"] and not self._fresh(p, force):
                df = yh.daily(row["yahoo"], dt.date(2021, 1, 1), dt.date.today())
                if not df.empty:
                    df[["close"]].to_csv(p)

    def _yahoo_close(self, fam: str, ticker: str) -> pd.Series | None:
        p = self.raw / "yahoo" / f"{fam}.csv"
        if not ticker or not p.exists():
            return None
        y = pd.read_csv(p, index_col=0, parse_dates=True)["close"]
        if ticker.replace("1/", "").endswith("=X"):
            y.index = y.index - pd.Timedelta(days=1)
        idx = PanelBuilder.to_utc_midnight(y.index)
        grid = pd.date_range(idx[0], idx[-1], freq="D", tz="UTC")
        return pd.Series(y.to_numpy(), index=idx).reindex(grid).ffill(limit=self.max_ffill)

    def _perps(self):
        d = self.s.panel_dir
        if not (d / "price_series.csv").exists():
            return None, None
        price = pd.read_csv(d / "price_series.csv", index_col="time_utc", parse_dates=["time_utc"])
        ret = pd.read_csv(d / "total_return.csv", index_col="time_utc", parse_dates=["time_utc"])
        return price, ret

    def extend_all(self, frames: dict, uni: pd.DataFrame) -> dict:
        m = self.extension_map()
        if m.empty:
            return frames
        ext = FuturesExtender()
        pp, pr = self._perps()
        fu = FuturesUniverse(self.rules)
        for code in uni.index:
            fam = fu.family(code)
            if fam not in m.index:
                continue
            row = m.loc[fam]
            perp = row["perp"] if pp is not None and row["perp"] in pp.columns else ""
            frames[code] = ext.extend(code, frames[code], row["yahoo"], self._yahoo_close(fam, row["yahoo"]),
                                      pp[perp].rename(perp) if perp else None, pr[perp] if perp else None,
                                      row["perp_invert"] == "1")
        self.extension_report = pd.DataFrame(ext.report)
        self.cleaner.log.extend(ext.log)
        return frames

    def _load(self, kind: str, code: str) -> pd.Series:
        p = self._cache(kind, code)
        if not p.exists():
            return pd.Series(dtype=float)
        return pd.read_csv(p, index_col=0, parse_dates=True).iloc[:, 0]

    def series(self, code: str) -> pd.DataFrame:
        adj, con = self._load("adjusted", code), self._load("contract", code)
        if adj.empty or con.empty:
            return pd.DataFrame()
        pos = con[con > 0]
        fixed = self.cleaner.repair_spikes({"carver": pos}, self.cleaner.floor_for("default"), code)["carver"]
        bad = pos.index[~pos.index.isin(fixed.index) | (pos.reindex(fixed.index) != fixed).reindex(pos.index, fill_value=True)]
        med = pos.rolling(21, center=True, min_periods=5).median()
        level = pos.index[np.abs(np.log(pos / med)) > np.log(5)]
        for t in level.difference(bad):
            self.cleaner.log.append({"instrument": code, "source": "carver", "date": t.date(), "action": "level_error_removed",
                                     "before": float(pos[t]), "after": None, "reason": "over 5x away from 21-day median"})
        bad = bad.union(level)
        adj, con = adj.drop(bad, errors="ignore"), con.drop(bad, errors="ignore")
        idx = PanelBuilder.to_utc_midnight(adj.index)
        grid = pd.date_range(idx[0], idx[-1], freq="D", tz="UTC")
        a = pd.Series(adj.to_numpy(), index=idx).reindex(grid).ffill(limit=self.max_ffill)
        c = pd.Series(con.to_numpy(), index=PanelBuilder.to_utc_midnight(con.index)).reindex(grid).ffill(limit=self.max_ffill)
        c = c.where(a.notna())
        prev = c.shift(1)
        ret = (a - a.shift(1)) / prev.where(prev > 0)
        return pd.DataFrame({"price": a, "notional": c, "ret": ret})

    def costs(self, cfg: pd.DataFrame, last_contract: pd.Series, family: dict) -> pd.DataFrame:
        src = [family.get(i, i) if family.get(i, i) in cfg.index else i for i in last_contract.index]
        c = cfg.reindex(src).set_axis(last_contract.index)
        value = last_contract * c["Pointsize"]
        spread = c["SpreadCost"].fillna(0) * c["Pointsize"] / value
        fee = c["PerBlock"].fillna(0) / value + c["Percentage"].fillna(0)
        return pd.DataFrame({"cost_per_trade_taker": spread + fee, "fee_fraction": fee, "spread_fraction": spread,
                             "spread_bps": 2e4 * spread, "sz_decimals": np.nan, "max_leverage": np.nan,
                             "price_now": last_contract, "pointsize": c["Pointsize"], "currency": c["Currency"]})

    def build(self) -> pd.DataFrame:
        cfg = pd.read_csv(self.raw / "meta" / "config.csv", index_col=0)
        codes = (self.raw / "meta" / "available.txt").read_text().split()
        frames = {c: self.series(c) for c in codes}
        frames = {c: f for c, f in frames.items() if not f.empty and f["price"].notna().sum() > 0}
        first = {c: f["price"].first_valid_index() for c, f in frames.items()}
        uni = FuturesUniverse(self.rules).select(cfg, list(frames), first)
        self.extension_report = pd.DataFrame()
        frames = self.extend_all(frames, uni)
        self.out.mkdir(parents=True, exist_ok=True)
        for key, name in self.FILES.items():
            df = pd.DataFrame({c: frames[c][key] for c in uni.index}).sort_index()
            df.index.name = "time_utc"
            df.to_csv(self.out / f"{name}.csv")
            if key == "ret":
                df.to_csv(self.out / "price_return.csv")
        price = pd.read_csv(self.out / "price_series.csv", index_col="time_utc", parse_dates=["time_utc"])
        (price * np.nan).to_csv(self.out / "funding_series.csv")
        price.notna().astype(int).to_csv(self.out / "eligible.csv")
        last = pd.Series({c: frames[c]["notional"].dropna().iloc[-1] for c in uni.index})
        fu = FuturesUniverse(self.rules)
        costs = self.costs(cfg, last, {c: fu.strip(c) for c in uni.index})
        costs.index.name = "instrument"
        costs.to_csv(self.out / "costs_and_specs.csv")
        uni["first_date"] = [first[c].date().isoformat() for c in uni.index]
        uni["cost_bps"] = (costs["cost_per_trade_taker"] * 1e4).round(2)
        uni.to_csv(self.out / "classes.csv")
        pd.DataFrame(self.cleaner.log).to_csv(self.out / "cleaning_log.csv", index=False)
        if not self.extension_report.empty:
            self.extension_report.to_csv(self.out / "extension_report.csv", index=False)
            log.info("Extended past Carver's last date: %d of %d mapped markets (see extension_report.csv)",
                     int(self.extension_report["status"].str.startswith("extended").sum()), len(self.extension_report))
        log.info("Futures panel: %d markets -> %s", len(uni), self.out)
        log.info("By book class:\n%s", uni["book_class"].value_counts().to_string())
        return uni
