"""Run log: counters plus an event stream per run, persisted to SQLite for the UI."""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone

from app.models import RunStats
from app.store.db import Store

log = logging.getLogger("radar")


class RunLog:
    def __init__(self, store: Store, mode: str, params: dict, config_hash: str):
        self.store = store
        self._lock = threading.Lock()
        self.stats = RunStats(
            run_id=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4],
            mode=mode,
            params=params,
            started_at=datetime.now(timezone.utc),
            config_hash=config_hash,
        )
        self.store.save_run(self.stats)

    @property
    def run_id(self) -> str:
        return self.stats.run_id

    def incr(self, **counters: float) -> None:
        with self._lock:
            for k, v in counters.items():
                setattr(self.stats, k, getattr(self.stats, k) + v)

    def source_hit(self, name: str) -> None:
        with self._lock:
            if name not in self.stats.sources_hit:
                self.stats.sources_hit.append(name)

    def event(self, level: str, source: str, event: str, detail: str = "") -> None:
        getattr(log, "warning" if level == "warn" else level, log.info)(f"[{source}] {event} {detail}".strip())
        if level == "error":
            self.incr(errors=1)
        self.store.add_event(self.run_id, level, source, event, detail)

    def info(self, source: str, event: str, detail: str = "") -> None:
        self.event("info", source, event, detail)

    def warn(self, source: str, event: str, detail: str = "") -> None:
        self.event("warn", source, event, detail)

    def error(self, source: str, event: str, detail: str = "") -> None:
        self.event("error", source, event, detail)

    def flush(self) -> None:
        with self._lock:
            self.store.save_run(self.stats)

    def finish(self, status: str = "done", message: str = "") -> RunStats:
        with self._lock:
            self.stats.status = status
            self.stats.finished_at = datetime.now(timezone.utc)
            self.stats.message = message
            self.stats.cost_usd = round(self.stats.cost_usd, 4)
        self.flush()
        return self.stats
