from __future__ import annotations

import io

import pandas as pd

from ..http import HttpClient


class CarverFutures:
    RAW = "https://raw.githubusercontent.com/robcarver17/pysystemtrade/master/data/futures"
    API = "https://api.github.com/repos/robcarver17/pysystemtrade/contents/data/futures/adjusted_prices_csv"

    def __init__(self, client: HttpClient, base: str | None = None):
        self.client = client
        self.base = base or self.RAW

    def _csv(self, path: str) -> pd.DataFrame:
        return pd.read_csv(io.StringIO(self.client.get_text(f"{self.base}/{path}")))

    def config(self) -> pd.DataFrame:
        inst = self._csv("csvconfig/instrumentconfig.csv").set_index("Instrument")
        spread = self._csv("csvconfig/spreadcosts.csv").set_index("Instrument")
        return inst.join(spread, how="left")

    def available(self) -> list[str]:
        listing = self.client.get(self.API)
        return sorted(x["name"][:-4] for x in listing if x.get("name", "").endswith(".csv"))

    @staticmethod
    def daily(df: pd.DataFrame, col: str) -> pd.Series:
        t = pd.to_datetime(df["DATETIME"])
        s = pd.Series(df[col].astype(float).to_numpy(), index=t.dt.normalize()).dropna()
        s = s.sort_index()
        s = s[~s.index.duplicated(keep="last")]
        s.index.name = "date"
        return s

    def adjusted(self, code: str) -> pd.Series:
        return self.daily(self._csv(f"adjusted_prices_csv/{code}.csv"), "price").rename("adjusted")

    def contract(self, code: str) -> pd.Series:
        return self.daily(self._csv(f"multiple_prices_csv/{code}.csv"), "PRICE").rename("contract")
