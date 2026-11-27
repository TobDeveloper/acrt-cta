from __future__ import annotations

import datetime as dt
import json
import logging
import sys
import time
from pathlib import Path

import pandas as pd

from .clean import SourceCleaner
from .config import Settings
from .costs import CostRecorder, CostTable
from .http import HttpClient, HttpError
from .io import Frames
from .panel import PanelBuilder
from .sources.binance import Binance
from .sources.coingecko import CoinGecko
from .sources.hyperliquid import Hyperliquid
from .sources.kucoin import KuCoin
from .sources.yahoo import Yahoo
from .stitch import Stitcher
from .universe import UniverseBuilder

log = logging.getLogger("acrt")

PRICE_SOURCES = ["coingecko", "coingecko_rwa", "binance_spot", "kucoin_spot", "binance_perp", "hyperliquid_perp", "yahoo"]
PANEL_FILES = {"price": "price_series", "funding": "funding_series", "ret_total": "total_return", "ret_price": "price_return"}
LOG_COLUMNS = ["instrument", "source", "date", "action", "before", "after", "reason"]
TRUE = ("1", "1.0", "true", "True", "yes")


class DataPipeline:
    def __init__(self, settings: Settings | None = None, client: HttpClient | None = None):
        self.s = settings or Settings()
        self.cfg = self.s.cfg
        self._client = client

    @property
    def client(self) -> HttpClient:
        if self._client is None:
            self._client = HttpClient.from_settings(self.cfg)
        return self._client

    def coingecko(self) -> CoinGecko:
        return CoinGecko(self.client, self.s.coingecko_key())

    def setup_logging(self, step: str) -> None:
        self.s.ensure_dirs()
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        handlers = [logging.StreamHandler(sys.stdout), logging.FileHandler(self.s.logs_dir / f"{step}_{stamp}.log")]
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                            datefmt="%H:%M:%S", handlers=handlers, force=True)

    def universe(self, only_included: bool = True, only: list | None = None) -> pd.DataFrame:
        if not self.s.universe_file.exists():
            raise SystemExit("config/universe.csv not found. Run scripts/discover_universe.py first.")
        u = pd.read_csv(self.s.universe_file, dtype=str).fillna("")
        research = self.s.config_dir / "research_instruments.csv"
        if research.exists():
            r = pd.read_csv(research, dtype=str).fillna("")
            r = r[~r["instrument"].isin(u["instrument"])].assign(include="1", notes=lambda x: "research: " + x["note"])
            u = pd.concat([u, r.drop(columns=["note"])], ignore_index=True).fillna("")
        if only_included:
            u = u[u["include"].str.strip().isin(TRUE)]
        if only:
            u = u[u["instrument"].isin(only)]
        return u.reset_index(drop=True)

    def _failures(self, failures: list, name: str) -> None:
        out = self.s.reports_dir / name
        out.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(failures, columns=["instrument", "source", "symbol", "error"]).to_csv(out, index=False)
        if failures:
            log.warning("%d source pulls failed; see %s", len(failures), out)

    @staticmethod
    def _fresh(path: Path, hours: float = 20) -> bool:
        return path.exists() and (time.time() - path.stat().st_mtime) < hours * 3600

    def discover(self) -> pd.DataFrame:
        cg = self.coingecko()
        cg.ping()
        universe = UniverseBuilder(self.s, Hyperliquid(self.client), Binance(self.client), KuCoin(self.client), cg).run()
        summary = universe[universe["listed"].astype(str) == "1"].groupby("asset_class").size()
        log.info("Universe written to %s", self.s.universe_file)
        log.info("Listed instruments by asset class:\n%s", summary.to_string())
        return universe

    def pull_categories(self) -> pd.DataFrame:
        cg = self.coingecko()
        u = self.universe()
        u = u[(u["asset_class"] == "crypto") & (u["coingecko_id"] != "")]
        rows = []
        for i, r in enumerate(u.itertuples(index=False), 1):
            try:
                cats = cg.coin_categories(r.coingecko_id)
            except Exception as exc:
                log.warning("categories %s failed: %s", r.coingecko_id, exc)
                cats = []
            rows.append({"instrument": r.instrument, "coingecko_id": r.coingecko_id, "categories": " | ".join(cats)})
            if i % 25 == 0:
                log.info("categories %d/%d", i, len(u))
        out = self.s.meta_dir / "coingecko_categories.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        df = pd.DataFrame(rows, columns=["instrument", "coingecko_id", "categories"])
        df.to_csv(out, index=False)
        log.info("CoinGecko categories for %d coins -> %s", len(rows), out)
        return df

    def _fetchers(self, start: dt.date, end: dt.date) -> dict:
        cg = self.coingecko()
        bn, kc, hl = Binance(self.client), KuCoin(self.client), Hyperliquid(self.client)
        yh = Yahoo(float(self.s.section("http").get("min_interval_sec", {}).get("yahoo", 0.5)))
        return {
            "coingecko": ("coingecko_id", cg.coin_daily),
            "coingecko_rwa": ("coingecko_rwa_id", cg.rwa_daily),
            "binance_spot": ("binance_spot", lambda v: bn.spot_daily(v, start, end)),
            "kucoin_spot": ("kucoin_spot", lambda v: kc.spot_daily(v, start, end)),
            "binance_perp": ("binance_perp", lambda v: bn.perp_daily(v, start, end)),
            "hyperliquid_perp": ("hl_coin", lambda v: hl.perp_daily(v, start, end)),
            "yahoo": ("yahoo", lambda v: yh.daily(v, start, end)),
        }

    def pull_prices(self, force: bool = False, only: list | None = None) -> None:
        start, end = self.s.date_window()
        u = self.universe(only=only)
        fetchers = self._fetchers(start, end)
        log.info("Pulling daily prices for %d instruments, %s to %s", len(u), start, end)
        failures, t0 = [], time.time()
        for i, row in enumerate(u.itertuples(index=False), 1):
            got = []
            for source, (col, fetch) in fetchers.items():
                key = str(getattr(row, col, "")).strip()
                if not key:
                    continue
                path = Frames.raw_path(self.s.raw_dir, source, row.instrument)
                if not force and self._fresh(path):
                    got.append(f"{source}=cached")
                    continue
                try:
                    df = fetch(key)
                    df = df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end))]
                    Frames.save(df, path)
                    got.append(f"{source}={len(df)}d")
                except HttpError as exc:
                    failures.append((row.instrument, source, key, f"HTTP {exc.status}"))
                    got.append(f"{source}=HTTP{exc.status}")
                except Exception as exc:
                    failures.append((row.instrument, source, key, repr(exc)[:200]))
                    got.append(f"{source}=ERR")
            log.info("[%d/%d] %-14s %s", i, len(u), row.instrument, "  ".join(got))
        log.info("Price pull done in %.1f min", (time.time() - t0) / 60)
        self._failures(failures, "pull_prices_failures.csv")

    def funding_path(self, venue: str, inst: str) -> Path:
        return self.s.raw_dir / "funding" / venue / f"{Frames.safe_name(inst)}.csv"

    def pull_funding(self, only: list | None = None) -> None:
        fcfg = self.s.section("funding")
        venues = fcfg.get("enabled_venues", ["hyperliquid", "binance"])
        start = dt.date.fromisoformat(str(fcfg.get("start_date", "2019-09-01")))
        start_ms = int(dt.datetime(start.year, start.month, start.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
        hl, bn = Hyperliquid(self.client), Binance(self.client)
        u = self.universe(only=only)
        jobs = []
        if "hyperliquid" in venues:
            jobs += [("hyperliquid", r.instrument, r.hl_coin, hl.funding) for r in u.itertuples() if r.hl_coin]
        if "binance" in venues:
            jobs += [("binance", r.instrument, r.binance_perp, bn.funding) for r in u.itertuples() if r.binance_perp]
        log.info("Pulling funding history: %d market(s)", len(jobs))
        failures = []
        for i, (venue, inst, symbol, fetch) in enumerate(jobs, 1):
            path = self.funding_path(venue, inst)
            old = pd.read_csv(path, index_col="time", parse_dates=["time"]) if path.exists() else None
            since = start_ms if old is None or old.empty else int(old.index.max().value // 1_000_000) + 1
            try:
                new = fetch(symbol, since)
            except Exception as exc:
                failures.append((inst, venue, symbol, repr(exc)[:200]))
                log.warning("[%d/%d] %s %s funding failed: %s", i, len(jobs), venue, inst, exc)
                continue
            if new.empty:
                log.info("[%d/%d] %-11s %-14s up to date", i, len(jobs), venue, inst)
                continue
            df = new if old is None else pd.concat([old, new])
            df = df[~df.index.duplicated(keep="last")].sort_index()
            df.index.name = "time"
            path.parent.mkdir(parents=True, exist_ok=True)
            df.to_csv(path)
            log.info("[%d/%d] %-11s %-14s +%d rows (total %d)", i, len(jobs), venue, inst, len(new), len(df))
        self._failures(failures, "pull_funding_failures.csv")

    def load_funding(self, venue: str | None, inst: str) -> pd.DataFrame | None:
        if not venue:
            return None
        path = self.funding_path(venue, inst)
        if not path.exists():
            return None
        f = pd.read_csv(path, index_col="time", parse_dates=["time"])
        return f if not f.empty else None

    def build(self) -> None:
        DatasetBuilder(self).run()

    def build_futures(self, force: bool = False) -> pd.DataFrame:
        from .futures import FuturesDataset
        from .sources.carver import CarverFutures
        ds = FuturesDataset(self.s, CarverFutures(self.client), int(self.s.section("panel").get("max_ffill_days", 4)))
        got = ds.download(force=force)
        log.info("Carver futures downloaded or cached: %d", len(got))
        return ds.build()

    def snapshot_costs(self, spreads_only: bool = False) -> None:
        self.s.load_env()
        hl = Hyperliquid(self.client)
        rec = CostRecorder(hl, self.cfg, self.s.meta_dir)
        specs_path = self.s.meta_dir / "contract_specs_latest.csv"
        if not spreads_only or not specs_path.exists():
            rec.snapshot_specs()
        specs = pd.read_csv(specs_path)
        live = set(specs.loc[~specs["delisted"].astype(bool), "market"])
        coins = sorted({c for c in self.universe()["hl_coin"] if c and c in live})
        rec.snapshot_spreads(coins, self.s.section("costs").get("impact_notionals_usd", [10000, 100000]),
                             self.s.raw_dir / "spreads")

    def build_costs(self) -> pd.DataFrame:
        specs_path = self.s.meta_dir / "contract_specs_latest.csv"
        if not specs_path.exists():
            raise SystemExit("No contract specs yet: run scripts/snapshot_costs.py first.")
        specs = pd.read_csv(specs_path, dtype={"market": str}).fillna({"margin_mode": "", "oi_cap": ""})
        fees = json.loads((self.s.meta_dir / "fees_latest.json").read_text())
        files = sorted((self.s.raw_dir / "spreads").glob("spreads_*.csv"))
        spreads = pd.concat([pd.read_csv(f) for f in files]) if files else pd.DataFrame()
        ret_path = self.s.panel_dir / "total_return.csv"
        returns = pd.read_csv(ret_path, index_col="time_utc", parse_dates=["time_utc"]) if ret_path.exists() else pd.DataFrame()
        ct = CostTable(self.cfg)
        table = ct.build(self.universe(), specs, fees, spreads, returns)
        out = self.s.panel_dir / "costs_and_specs.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(out, index=False)
        log.info("Fees used: taker %.4f%% / maker %.4f%% before multipliers (%s)",
                 100 * ct._base_rate(fees, "taker"), 100 * ct._base_rate(fees, "maker"), fees["address_used"])
        if not table.empty:
            log.info("Rules allowed by Carver's speed limit:\n%s", table["n_rules"].value_counts().sort_index().to_string())
        log.info("Cost table: %s", out)
        return table


class DatasetBuilder:
    def __init__(self, pipe: DataPipeline):
        self.pipe = pipe
        self.s = pipe.s
        self.scfg = pipe.s.section("stitch")
        self.cleaner = SourceCleaner(pipe.s.section("cleaning"))
        self.stitcher = Stitcher.from_settings(self.scfg)
        self.panel = PanelBuilder(pipe.s.section("panel"))
        self.manual_ca = SourceCleaner.load_manual_actions(self.s.config_dir / "corporate_actions.csv")
        self.end = self.s.date_window()[1]

    def load_frames(self, inst: str) -> dict:
        frames = {s: Frames.load(Frames.raw_path(self.s.raw_dir, s, inst)) for s in PRICE_SOURCES}
        frames = {s: f for s, f in frames.items() if not f.empty}
        manual = self.s.manual_dir / f"{Frames.safe_name(inst)}.csv"
        if manual.exists():
            frames["manual"] = Frames.load(manual)
        return frames

    def split_events(self, frames: dict, row) -> list[dict]:
        inst = row.instrument
        auto = self.cleaner.detect_splits(frames, inst) if row.asset_class in ("equity", "etf") else []
        manual = [{"instrument": inst, "date": r.date, "factor": float(r.factor), "method": f"manual: {r.note}"}
                  for r in self.manual_ca[self.manual_ca["instrument"] == inst].itertuples()]
        return [e for e in auto if not any(abs((e["date"] - m["date"]).days) <= 3 for m in manual)] + manual

    def clean(self, frames: dict, row) -> tuple[dict, dict, list]:
        inst, c = row.instrument, self.cleaner
        frames = c.apply_conventions(frames, str(row.yahoo), inst)
        events = self.split_events(frames, row)
        frames = c.apply_splits(frames, events, inst)
        if row.asset_class == "crypto":
            frames = c.trim_illiquid_start(frames, inst)
        closes = {s: f["close"] for s, f in frames.items() if not f.empty}
        return frames, c.repair_spikes(closes, c.floor_for(row.asset_class), inst), events

    def priority(self, asset_class: str) -> list:
        p = self.scfg.get("priority", {})
        return p.get(asset_class) or p.get("other") or PRICE_SOURCES

    def run(self) -> None:
        u = self.pipe.universe()
        inst_dir = self.s.panel_dir / "instruments"
        inst_dir.mkdir(parents=True, exist_ok=True)
        self.s.reports_dir.mkdir(parents=True, exist_ok=True)
        wide = {k: {} for k in PanelBuilder.FIELDS}
        split_rows, report, splices = [], [], []
        for row in u.itertuples(index=False):
            inst = row.instrument
            frames = self.load_frames(inst)
            frames, closes, events = self.clean(frames, row)
            split_rows += [{**e, "date": pd.Timestamp(e["date"]).date()} for e in events]
            res = self.stitcher.stitch(closes, self.priority(row.asset_class))
            perp_src = next((s for s in ("hyperliquid_perp", "binance_perp") if s in frames), None)
            venue = {"hyperliquid_perp": "hyperliquid", "binance_perp": "binance"}.get(perp_src)
            pan = self.panel.build(res.frame, frames.get(perp_src), self.pipe.load_funding(venue, inst))
            if not pan.empty:
                pan.to_csv(inst_dir / f"{Frames.safe_name(inst)}.csv")
                for k in PanelBuilder.FIELDS:
                    wide[k][inst] = pan[k]
            report.append(self.report_row(row, res, pan))
            splices += [{"instrument": inst, **st.__dict__} for st in res.splices]
        self.write(wide, report, splices, split_rows)

    def report_row(self, row, res, pan) -> dict:
        q = Stitcher.quality(res.frame, self.end)
        return {
            "instrument": row.instrument, "asset_class": row.asset_class, **q,
            "perp_first": self._first(pan, "perp_listed"), "first_eligible": self._first(pan, "eligible"),
            "eligible_share_since_listing": self._elig_share(pan),
            "funding_days": int(pan["funding_known"].sum()) if not pan.empty else 0,
            "delisted": str(getattr(row, "hl_delisted", "")) in TRUE,
            "primary_source": res.splices[0].source if res.splices else "",
            "source_shares": "; ".join(f"{k}:{v}" for k, v in res.frame["source"].value_counts(normalize=True).round(3).items())
            if not res.frame.empty else "",
            "flags": " ".join(self.flags(res, q, pan)), "notes": getattr(row, "notes", ""),
        }

    def write(self, wide: dict, report: list, splices: list, split_rows: list) -> None:
        for k, cols in wide.items():
            if cols:
                df = pd.DataFrame(cols).sort_index()
                df.index.name = "time_utc"
                df.to_csv(self.s.panel_dir / f"{PANEL_FILES.get(k, k)}.csv")
        rep = pd.DataFrame(report).sort_values(["asset_class", "instrument"])
        clean_log = pd.DataFrame(self.cleaner.log, columns=LOG_COLUMNS)
        rd = self.s.reports_dir
        rep.to_csv(rd / "coverage.csv", index=False)
        pd.DataFrame(splices).to_csv(rd / "splices.csv", index=False)
        clean_log.to_csv(rd / "cleaning_log.csv", index=False)
        pd.DataFrame(split_rows, columns=["instrument", "date", "factor", "method"]).to_csv(rd / "splits_applied.csv", index=False)
        (rd / "coverage.md").write_text(self.markdown(rep, clean_log))
        log.info("Panel written to %s", self.s.panel_dir)
        log.info("Coverage report: %s", rd / "coverage.md")

    @staticmethod
    def _first(pan: pd.DataFrame, col: str) -> str:
        if pan.empty or not pan[col].any():
            return ""
        return pan.index[pan[col].astype(bool)][0].date().isoformat()

    @staticmethod
    def _elig_share(pan: pd.DataFrame):
        if pan.empty or not pan["perp_listed"].any():
            return None
        return round(float(pan.loc[pan["perp_listed"] == 1, "eligible"].mean()), 3)

    def flags(self, res, q: dict, pan: pd.DataFrame) -> list:
        if res.frame.empty:
            return ["NO_DATA"]
        flags = []
        if q["years"] < 1:
            flags.append("UNDER_1Y")
        elif q["years"] < 10:
            flags.append("UNDER_10Y")
        if q["stale_days"] is not None and q["stale_days"] > 3:
            flags.append("STALE")
        if q["max_gap_days"] and q["max_gap_days"] > 4:
            flags.append("GAPS")
        if q["jumps_over_40pct"]:
            flags.append("BIG_JUMPS")
        if not pan.empty and not pan["perp_listed"].any():
            flags.append("NO_PERP_DATA")
        max_disp = float(self.scfg.get("max_ratio_dispersion", 0.05))
        for st in res.splices:
            if st.status.startswith("used") and st.ratio_dispersion > max_disp:
                flags.append(f"NOISY_SPLICE:{st.source}")
            if st.status.startswith("used (short overlap"):
                flags.append(f"SHORT_OVERLAP:{st.source}")
            if st.status.startswith("rejected"):
                flags.append(f"REJECTED:{st.source}")
            elif st.overlap_days >= 20 and st.return_corr == st.return_corr and st.return_corr < 0.5:
                flags.append(f"LOW_CORR:{st.source}")
        return flags

    @staticmethod
    def _table(df: pd.DataFrame, **kw) -> str:
        try:
            return df.to_markdown(**kw)
        except ImportError:
            return df.to_string(**kw)

    def markdown(self, rep: pd.DataFrame, clean_log: pd.DataFrame) -> str:
        by_class = rep.groupby("asset_class").agg(
            instruments=("instrument", "count"), delisted=("delisted", "sum"), median_years=("years", "median"),
            with_10y=("years", lambda s: int((s >= 10).sum())), under_1y=("years", lambda s: int((s < 1).sum())),
            with_funding=("funding_days", lambda s: int((s > 0).sum())))
        lines = ["# Data coverage", "", f"Built {dt.datetime.now():%Y-%m-%d %H:%M}.", "",
                 "## By asset class", "", self._table(by_class), ""]
        if not clean_log.empty:
            acts = clean_log.groupby("action").size().rename("count").to_frame()
            lines += ["## Cleaning actions", "", self._table(acts), "", "Every change is listed in cleaning_log.csv.", ""]
        flagged = rep[rep["flags"].str.len() > 0][["instrument", "asset_class", "years", "flags"]]
        lines += ["## Flagged instruments", "", self._table(flagged, index=False) if not flagged.empty else "None.", "",
                  "Detail: coverage.csv, splices.csv, cleaning_log.csv, splits_applied.csv.", ""]
        return "\n".join(lines)
