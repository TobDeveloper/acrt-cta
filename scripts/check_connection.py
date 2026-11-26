import _bootstrap  # noqa: F401
from acrt.config import Settings
from acrt.http import HttpClient

CHECKS = [
    ("CoinGecko Pro", "GET", "https://pro-api.coingecko.com/api/v3/ping", None),
    ("CoinGecko RWA list", "GET", "https://pro-api.coingecko.com/api/v3/rwas/list", None),
    ("Binance spot", "GET", "https://api.binance.com/api/v3/ping", None),
    ("Binance spot mirror", "GET", "https://data-api.binance.vision/api/v3/ping", None),
    ("Binance USD-M perps", "GET", "https://fapi.binance.com/fapi/v1/ping", None),
    ("KuCoin", "GET", "https://api.kucoin.com/api/v1/timestamp", None),
    ("Hyperliquid", "POST", "https://api.hyperliquid.xyz/info", {"type": "perpDexs"}),
]

if __name__ == "__main__":
    s = Settings()
    http = s.section("http")
    client = HttpClient(http.get("min_interval_sec", {}), http.get("timeout_sec", 30), 1)
    key = s.coingecko_key()
    for name, method, url, body in CHECKS:
        try:
            if method == "GET":
                client.get(url, headers={"x-cg-pro-api-key": key} if "coingecko" in url else None)
            else:
                client.post(url, json=body)
            print(f"  OK    {name}")
        except Exception as exc:
            print(f"  FAIL  {name}: {str(exc)[:150]}")
    try:
        import yfinance  # noqa: F401
        print("  OK    yfinance installed")
    except ImportError:
        print("  FAIL  yfinance not installed (pip install -r requirements.txt)")
