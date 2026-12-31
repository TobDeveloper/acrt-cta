from __future__ import annotations

import logging
import time
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str):
        super().__init__(f"HTTP {status} for {url}: {body[:300]}")
        self.status = status
        self.url = url
        self.body = body


class HttpClient:
    RETRY_STATUS = {408, 418, 425, 429, 500, 502, 503, 504}

    def __init__(self, min_interval: dict | None = None, timeout: float = 30, max_retries: int = 6):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "acrt-cta-pipeline/1.0"})
        self.min_interval = min_interval or {}
        self.timeout = timeout
        self.max_retries = max_retries
        self._last_call: dict[str, float] = {}

    @classmethod
    def from_settings(cls, cfg: dict) -> "HttpClient":
        http = cfg.get("http", {})
        return cls(http.get("min_interval_sec", {}), http.get("timeout_sec", 30), http.get("max_retries", 6))

    def _throttle(self, host: str) -> None:
        gap = float(self.min_interval.get(host, 0.0))
        wait = self._last_call.get(host, 0.0) + gap - time.monotonic()
        if gap > 0 and wait > 0:
            time.sleep(wait)
        self._last_call[host] = time.monotonic()

    def request(self, method: str, url: str, retries: int | None = None, as_text: bool = False, as_bytes: bool = False, **kwargs):
        host = urlparse(url).netloc
        kwargs.setdefault("timeout", self.timeout)
        attempts = retries or self.max_retries
        delay = 2.0
        for attempt in range(1, attempts + 1):
            self._throttle(host)
            try:
                resp = self.session.request(method, url, **kwargs)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == attempts:
                    raise
                log.warning("%s %s failed (%s), retry %d in %.0fs", method, host, exc, attempt, delay)
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            if resp.status_code in self.RETRY_STATUS and attempt < attempts:
                retry_after = resp.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
                log.warning("%s %s -> HTTP %d, retry %d in %.0fs", method, host, resp.status_code, attempt, wait)
                time.sleep(wait)
                delay = min(delay * 2, 60)
                continue
            if resp.status_code >= 400:
                raise HttpError(resp.status_code, url, resp.text)
            return resp.content if as_bytes else resp.text if as_text else resp.json()
        raise RuntimeError("unreachable")

    def get(self, url: str, params: dict | None = None, headers: dict | None = None, retries: int | None = None):
        return self.request("GET", url, retries=retries, params=params, headers=headers)

    def get_text(self, url: str, retries: int | None = None) -> str:
        return self.request("GET", url, retries=retries, as_text=True)

    def get_bytes(self, url: str, retries: int | None = None) -> bytes:
        return self.request("GET", url, retries=retries, as_bytes=True)

    def post(self, url: str, json: dict, retries: int | None = None):
        return self.request("POST", url, retries=retries, json=json)
