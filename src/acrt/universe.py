from __future__ import annotations

import logging

import pandas as pd

from .config import Settings
from .sources.binance import Binance
from .sources.coingecko import CoinGecko
from .sources.hyperliquid import Hyperliquid
from .sources.kucoin import KuCoin

log = logging.getLogger(__name__)


class UniverseBuilder:
    COLUMNS = [
        "instrument", "asset_class", "include", "listed",
        "hl_coin", "hl_volume_24h", "hl_multiplier", "hl_category", "hl_delisted",
        "binance_perp", "binance_volume_24h", "binance_multiplier",
        "coingecko_id", "coingecko_rwa_id", "binance_spot", "kucoin_spot", "yahoo", "notes",
    ]
    LIVE = ["hl_coin", "hl_volume_24h", "hl_multiplier", "hl_category", "hl_delisted",
            "binance_perp", "binance_volume_24h", "binance_multiplier", "listed"]
    RWA_TYPES = {"equity": {"stock"}, "etf": {"etf"}, "commodity": {"commodity"},
                 "equity_index": {"etf", "stock"}, "other": {"stock", "etf", "commodity"}}

    def __init__(self, settings: Settings, hl: Hyperliquid | None, bn: Binance | None,
                 kc: KuCoin | None = None, cg: CoinGecko | None = None):
        self.s = settings
        self.ucfg = settings.section("universe")
        self.hl, self.bn, self.kc, self.cg = hl, bn, kc, cg
        self.keywords = settings.aliases.get("asset_class_keywords", {})
        self.canonical = {k.upper(): v for k, v in (settings.aliases.get("canonical") or {}).items()}
        self.yahoo_map = {k.upper(): v for k, v in (settings.aliases.get("yahoo") or {}).items()}
        self.rwa_alias = {k.upper(): v for k, v in (settings.aliases.get("coingecko_rwa") or {}).items()}
        self.overrides = self._load_overrides()

    def _load_overrides(self) -> dict:
        path = self.s.config_dir / "asset_class_overrides.csv"
        if not path.exists():
            return {}
        o = pd.read_csv(path, dtype=str).fillna("")
        return {r.market: (r.asset_class, r.canonical or r.market.split(":")[-1]) for r in o.itertuples()}

    def classify(self, category: str | None) -> str | None:
        text = (category or "").lower()
        if not text:
            return None
        return next((ac for ac, words in self.keywords.items() if any(w in text for w in words)), None)

    def collect_markets(self) -> pd.DataFrame:
        rows = []
        venues = self.ucfg.get("venues", ["hyperliquid"])
        if self.hl is not None and "hyperliquid" in venues:
            rows += self._hyperliquid_markets()
        if self.bn is not None and "binance" in venues:
            rows += self._binance_markets()
        return pd.DataFrame(rows)

    def _hyperliquid_markets(self) -> list[dict]:
        wanted = self.ucfg.get("hyperliquid_dexes", "all")
        dexes = self.hl.dex_names()
        if wanted != "all":
            dexes = [d for d in dexes if d in set(wanted)]
        cats = self.hl.categories()
        rows = []
        for dex in dexes:
            try:
                markets = self.hl.markets(dex)
            except Exception as exc:
                log.warning("Hyperliquid dex %r failed: %s", dex, exc)
                continue
            for m in markets:
                _, base, mult = Hyperliquid.split_coin(m["coin"])
                rows.append({"venue": "hyperliquid", "market": m["coin"], "dex": dex, "base": base, "multiplier": mult,
                             "category": cats.get(m["coin"], ""), "volume_24h_usd": m["volume_24h_usd"],
                             "open_interest_usd": m["open_interest_usd"], "max_leverage": m["max_leverage"],
                             "binance_underlying_type": "", "delisted": m.get("delisted", False)})
        log.info("Hyperliquid: %d markets on %d dexes", len(rows), len(dexes))
        return rows

    def _binance_markets(self) -> list[dict]:
        try:
            markets = self.bn.perp_markets()
        except Exception as exc:
            hint = " (HTTP 451 = Binance futures is blocked from your location)" if getattr(exc, "status", 0) == 451 else ""
            log.warning("Binance perps unavailable%s; continuing without Binance: %s", hint, str(exc)[:120])
            return []
        rows = []
        for m in markets:
            parsed = Binance.split_perp_symbol(m["symbol"])
            if parsed:
                rows.append({"venue": "binance", "market": m["symbol"], "dex": "", "base": parsed[0],
                             "multiplier": parsed[1], "category": m["underlying_subtype"],
                             "volume_24h_usd": m["volume_24h_usd"], "open_interest_usd": None, "max_leverage": None,
                             "binance_underlying_type": m["underlying_type"] or "", "delisted": False})
        log.info("Binance: %d USD-M perps", len(rows))
        return rows

    def assign_classes(self, markets: pd.DataFrame, rwa_by_symbol: dict, coin_symbols: set | None = None) -> pd.DataFrame:
        if markets.empty:
            return markets.assign(asset_class=[], instrument=[])
        classes, names = [], []
        for r in markets.itertuples(index=False):
            base = str(r.base).upper()
            crypto_venue = (r.venue == "hyperliquid" and r.dex == "") or (
                r.venue == "binance" and str(r.binance_underlying_type).upper() == "COIN")
            ac = "crypto" if crypto_venue else self.classify(r.category)
            if ac is None:
                rwa = rwa_by_symbol.get(self.canonical.get(base, base).upper()) or rwa_by_symbol.get(base)
                ac = {"stock": "equity", "etf": "etf", "commodity": "commodity"}.get((rwa or {}).get("asset_type", ""))
                if ac is None:
                    ac = "crypto" if coin_symbols and base in coin_symbols else "other"
            name = base if ac == "crypto" else self.canonical.get(base, base)
            if r.market in self.overrides:
                ac, name = self.overrides[r.market]
            classes.append(ac)
            names.append(name)
        return markets.assign(asset_class=classes, instrument=names)

    def build_candidates(self, markets: pd.DataFrame, top_coins: list[dict], rwas: list[dict],
                         binance_spot: set[str], kucoin_spot: set[str]) -> pd.DataFrame:
        min_vol = float(self.ucfg.get("min_24h_volume_usd", 0))
        excluded = {s.upper() for s in self.ucfg.get("exclude_symbols", [])}
        delisted = markets["delisted"].fillna(False).astype(bool)
        keep_delisted = bool(self.ucfg.get("include_delisted", True))
        m = markets[((markets["volume_24h_usd"] >= min_vol) | (delisted & keep_delisted))
                    & ~markets["instrument"].str.upper().isin(excluded)]
        if not keep_delisted:
            m = m[~m["delisted"].astype(bool)]
        coin_by_symbol: dict[str, str] = {}
        for c in sorted(top_coins, key=lambda c: c.get("market_cap_rank") or 10 ** 9):
            coin_by_symbol.setdefault(str(c["symbol"]).upper(), c["id"])
        rwa_by_symbol = self.rwa_index(rwas)
        out = [self._candidate(name, ac, grp, coin_by_symbol, rwa_by_symbol, binance_spot, kucoin_spot)
               for (name, ac), grp in m.groupby(["instrument", "asset_class"], sort=True)]
        cand = pd.DataFrame(out, columns=self.COLUMNS)
        dup = cand["instrument"].duplicated(keep=False)
        cand.loc[dup, "instrument"] = cand.loc[dup, "instrument"] + "_" + cand.loc[dup, "asset_class"]
        return cand

    def _candidate(self, name, ac, grp, coin_by_symbol, rwa_by_symbol, binance_spot, kucoin_spot) -> dict:
        hl = grp[grp["venue"] == "hyperliquid"].sort_values(["delisted", "volume_24h_usd"], ascending=[True, False])
        bn = grp[grp["venue"] == "binance"].sort_values("volume_24h_usd", ascending=False)
        row = {c: "" for c in self.COLUMNS}
        row.update(instrument=name, asset_class=ac, include=1, listed=1)
        if not hl.empty:
            h = hl.iloc[0]
            row.update(hl_coin=h["market"], hl_volume_24h=round(h["volume_24h_usd"]), hl_multiplier=h["multiplier"],
                       hl_category=h["category"], hl_delisted=int(bool(h["delisted"])))
        if not bn.empty:
            b = bn.iloc[0]
            row.update(binance_perp=b["market"], binance_volume_24h=round(b["volume_24h_usd"]),
                       binance_multiplier=b["multiplier"])
        key = str(name).upper()
        if ac == "crypto":
            row["coingecko_id"] = coin_by_symbol.get(key, "")
            row["binance_spot"] = f"{key}USDT" if f"{key}USDT" in binance_spot else ""
            row["kucoin_spot"] = f"{key}-USDT" if f"{key}-USDT" in kucoin_spot else ""
        else:
            rwa_id = self.rwa_alias.get(key, "")
            rwa = rwa_by_symbol.get(key)
            if not rwa_id and rwa and rwa.get("asset_type") in self.RWA_TYPES.get(ac, set()):
                rwa_id = rwa["id"]
            row["coingecko_rwa_id"] = rwa_id
            row["yahoo"] = self.yahoo_map.get(key) or (name if ac in ("equity", "etf") else "")
        notes = []
        if row["hl_delisted"] == 1:
            notes.append("delisted perp (kept for survivorship)")
        if ac in ("pre_ipo", "real_estate"):
            notes.append("perp-only history")
        if ac == "other":
            notes.append("asset class unknown - set it by hand")
        if ac == "crypto" and not row["coingecko_id"]:
            notes.append("no CoinGecko match in top coins")
        row["notes"] = "; ".join(notes)
        return row

    def merge_with_existing(self, candidates: pd.DataFrame) -> pd.DataFrame:
        path = self.s.universe_file
        if not path.exists():
            return candidates
        old = pd.read_csv(path, dtype=str).fillna("")
        for col in self.COLUMNS:
            if col not in old.columns:
                old[col] = ""
        merged = old.set_index("instrument")
        new = candidates.astype(str).replace("nan", "").set_index("instrument")
        merged["listed"] = "0"
        for inst, row in new.iterrows():
            if inst not in merged.index:
                merged.loc[inst] = row
                continue
            for col in self.LIVE:
                merged.at[inst, col] = row[col]
            for col in self.COLUMNS[1:]:
                if col not in self.LIVE and merged.at[inst, col] == "" and row[col] != "":
                    merged.at[inst, col] = row[col]
        gone = ~merged.index.isin(new.index) & (merged["include"].astype(str) != "0")
        merged.loc[gone, "include"] = "0"
        merged.loc[gone, "notes"] = (merged.loc[gone, "notes"].astype(str) + "; not found in latest discovery").str.strip("; ")
        return merged.reset_index()[self.COLUMNS]

    @staticmethod
    def rwa_index(rwas: list[dict]) -> dict[str, dict]:
        idx: dict[str, dict] = {}
        for r in rwas:
            sym = str(r.get("symbol", "")).upper()
            if sym and sym not in idx:
                idx[sym] = r
        return idx

    def run(self) -> pd.DataFrame:
        self.s.meta_dir.mkdir(parents=True, exist_ok=True)
        log.info("Listing perp markets ...")
        markets = self.collect_markets()
        log.info("Loading CoinGecko coins and RWA list ...")
        top_coins = self.cg.top_coins(int(self.ucfg.get("coingecko_top_n_coins", 1000)))
        rwas = self.cg.rwa_list()
        pd.DataFrame(top_coins).to_csv(self.s.meta_dir / "coingecko_top_coins.csv", index=False)
        pd.DataFrame(rwas).to_csv(self.s.meta_dir / "coingecko_rwas.csv", index=False)
        bn_spot = self._safe(lambda: self.bn.spot_symbols(), "Binance spot symbols")
        kc_spot = self._safe(lambda: self.kc.spot_symbols(), "KuCoin symbols")
        markets = self.assign_classes(markets, self.rwa_index(rwas), {str(c["symbol"]).upper() for c in top_coins})
        markets.to_csv(self.s.meta_dir / "perp_markets.csv", index=False)
        universe = self.merge_with_existing(self.build_candidates(markets, top_coins, rwas, bn_spot, kc_spot))
        universe.to_csv(self.s.universe_file, index=False)
        return universe

    @staticmethod
    def _safe(fn, label: str) -> set:
        try:
            return fn()
        except Exception as exc:
            log.warning("%s failed: %s", label, exc)
            return set()
