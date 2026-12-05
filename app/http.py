"""HTTP fetcher shared by all connectors.

- caches every raw response under data/raw/<source>/ so a run can be replayed (--offline)
- checks robots.txt per host before the first request
- rate-limits per host and retries with exponential backoff, logging each retry to the run log
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.config import DATA_DIR, ROOT
from app.runlog import RunLog



def _rel(path: Path) -> str:
    """Cache path relative to the project root, so stored documents never carry a machine-specific home directory."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.name

class FetchError(Exception):
    pass


class OfflineMiss(FetchError):
    pass


class RobotsDisallowed(FetchError):
    pass


class Fetcher:
    def __init__(self, runlog: RunLog | None, http_cfg: dict, offline: bool = False, refresh: bool = False):
        self.runlog = runlog
        self.cfg = http_cfg
        self.offline = offline
        self.refresh = refresh
        self.ttl = timedelta(hours=float(http_cfg.get("cache_ttl_hours", 24)))
        self.client = httpx.Client(timeout=float(http_cfg.get("timeout_seconds", 30)), follow_redirects=True)
        self.max_retries = int(http_cfg.get("max_retries", 4))
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last_call: dict[str, float] = {}
        self._min_interval: dict[str, float] = {}
        self._lock = threading.Lock()

    def set_rate(self, host: str, per_second: float) -> None:
        self._min_interval[host] = 1.0 / per_second

    # ---------- cache ----------
    @staticmethod
    def cache_key(method: str, url: str, body: dict | None) -> str:
        raw = method + " " + url + " " + (json.dumps(body, sort_keys=True) if body else "")
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def _cache_path(self, source: str, key: str) -> Path:
        p = DATA_DIR / "raw" / source / f"{key}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    # ---------- robots ----------
    def _allowed(self, url: str, ua: str) -> bool:
        parts = urlparse(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.client.get(host + "/robots.txt", headers={"User-Agent": ua})
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                else:
                    rp = None  # no robots.txt (or not readable) -> allowed
            except httpx.HTTPError:
                rp = None
            self._robots[host] = rp
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(ua, url)

    def _throttle(self, host: str) -> None:
        interval = self._min_interval.get(host, 0.25)
        with self._lock:
            wait = self._last_call.get(host, 0) + interval - time.monotonic()
            self._last_call[host] = max(time.monotonic(), self._last_call.get(host, 0) + interval)
        if wait > 0:
            time.sleep(wait)

    # ---------- main ----------
    def fetch(
        self,
        source: str,
        url: str,
        *,
        method: str = "GET",
        params: dict | None = None,
        body: dict | None = None,
        headers: dict | None = None,
        as_json: bool = True,
        user_agent: str | None = None,
    ) -> tuple[object, str]:
        """Return (payload, raw_path). Payload is parsed JSON or text."""
        full_url = str(httpx.URL(url, params=params)) if params else url
        key = self.cache_key(method, full_url, body)
        path = self._cache_path(source, key)
        ua = user_agent or self.cfg.get("user_agent", "StocklySignalRadar/0.1")

        if path.exists() and not self.refresh:
            cached = json.loads(path.read_text(encoding="utf-8"))
            fetched = datetime.fromisoformat(cached["fetched_at"])
            if self.offline or datetime.now(timezone.utc) - fetched < self.ttl:
                if self.runlog:
                    self.runlog.incr(cache_hits=1)
                return cached["payload"], _rel(path)
        if self.offline:
            raise OfflineMiss(f"not in cache: {full_url}")

        if not self._allowed(full_url, ua):
            raise RobotsDisallowed(f"robots.txt disallows {full_url}")

        host = urlparse(full_url).netloc
        hdrs = {"User-Agent": ua, "Accept": "application/json" if as_json else "*/*", **(headers or {})}
        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._throttle(host)
            try:
                if self.runlog:
                    self.runlog.incr(http_requests=1)
                r = self.client.request(method, full_url, json=body, headers=hdrs)
                if r.status_code in (429, 500, 502, 503, 504):
                    raise FetchError(f"HTTP {r.status_code}")
                if r.status_code >= 400:
                    raise FetchError(f"HTTP {r.status_code} (not retried)")
                payload = r.json() if as_json else r.text
                path.write_text(
                    json.dumps({"url": full_url, "method": method, "body": body,
                                "fetched_at": datetime.now(timezone.utc).isoformat(), "payload": payload}),
                    encoding="utf-8",
                )
                return payload, _rel(path)
            except (httpx.HTTPError, FetchError, ValueError) as e:
                last_err = e
                if "not retried" in str(e) or attempt == self.max_retries:
                    break
                delay = min(2 ** attempt, 30)
                if self.runlog:
                    self.runlog.incr(retries=1)
                    self.runlog.warn(source, "retry", f"{full_url} attempt {attempt + 1}: {e}; sleeping {delay}s")
                time.sleep(delay)
        raise FetchError(f"{full_url}: {last_err}")
