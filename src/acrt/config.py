from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import yaml


class Settings:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else Path(__file__).resolve().parents[2]
        self.config_dir = self.root / "config"
        self.data_dir = self.root / "data"
        self.raw_dir = self.data_dir / "raw"
        self.meta_dir = self.data_dir / "meta"
        self.manual_dir = self.data_dir / "manual"
        self.reports_dir = self.data_dir / "reports"
        self.panel_dir = self.data_dir / "panel"
        self.backtest_dir = self.data_dir / "backtest"
        self.logs_dir = self.root / "logs"
        self.universe_file = self.config_dir / "universe.csv"
        self.cfg = self._yaml("settings.yaml")
        self.aliases = self._yaml("aliases.yaml")

    def _yaml(self, name: str) -> dict:
        path = self.config_dir / name
        if not path.exists():
            return {}
        with open(path) as f:
            return yaml.safe_load(f) or {}

    def section(self, name: str) -> dict:
        return self.cfg.get(name, {}) or {}

    def load_env(self) -> None:
        path = self.root / ".env"
        if not path.exists():
            return
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

    def coingecko_key(self) -> str:
        self.load_env()
        key = os.environ.get("COINGECKO_API_KEY", "").strip()
        if not key or key.startswith("your-"):
            raise SystemExit("COINGECKO_API_KEY is missing. Copy .env.example to .env and paste your Pro key in it.")
        return key

    def date_window(self) -> tuple[dt.date, dt.date]:
        start = dt.date.fromisoformat(str(self.cfg.get("start_date", "2014-01-01")))
        last_complete = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
        end_raw = self.cfg.get("end_date")
        end = dt.date.fromisoformat(str(end_raw)) if end_raw else last_complete
        return start, min(end, last_complete)

    def ensure_dirs(self) -> None:
        for d in (self.raw_dir, self.meta_dir, self.manual_dir, self.reports_dir, self.panel_dir,
                  self.backtest_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)
