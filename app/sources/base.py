"""Connector interface. A connector turns one public source into normalised Documents."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterator

from app.config import Settings
from app.http import Fetcher
from app.models import Document
from app.runlog import RunLog
from app.text import in_region

REGISTRY: dict[str, type["SourceConnector"]] = {}


def register(cls: type["SourceConnector"]) -> type["SourceConnector"]:
    REGISTRY[cls.name] = cls
    return cls


@dataclass
class ScanRequest:
    """What to scan. All fields optional; empty means 'everything configured'."""

    query: str = ""                       # free-text filter (job title/description) or search term for search APIs
    region: str = ""                      # US state code, state name, or midwest/northeast/south/west
    companies: list[str] = field(default_factory=list)   # names or domains to restrict to
    sources: list[str] = field(default_factory=list)     # connector names to use (default: all enabled)
    max_docs: int | None = None           # overall cap on documents (useful for quick runs)

    def wants_company(self, *names: str) -> bool:
        if not self.companies:
            return True
        wanted = [c.lower().strip() for c in self.companies]
        hay = [n.lower() for n in names if n]
        return any(w in h or h in w for w in wanted for h in hay if len(h) > 2)


@dataclass
class SourceContext:
    settings: Settings
    fetcher: Fetcher
    runlog: RunLog


class SourceConnector(ABC):
    name: str = ""
    source_type: str = "job_posting"

    def __init__(self, cfg: dict, ctx: SourceContext):
        self.cfg = cfg
        self.ctx = ctx

    def available(self) -> tuple[bool, str]:
        """Return (ok, reason). Connectors needing API keys override this."""
        return True, ""

    @abstractmethod
    def collect(self, scan: ScanRequest) -> Iterator[Document]:
        ...

    # helpers shared by job-board connectors
    def keep_posting(self, scan: ScanRequest, title: str, text: str, location: str) -> bool:
        if not self.ctx.settings.catalogue.relevance.title_ok(title):
            return False
        if scan.query:
            terms = [t for t in re.split(r"\s+", scan.query.lower()) if t]
            hay = f"{title}\n{text}".lower()
            if not all(t in hay for t in terms):
                return False
        return in_region(location, scan.region)

    @staticmethod
    def now() -> datetime:
        return datetime.now(timezone.utc)


def parse_dt(value) -> datetime | None:
    if value in (None, "", 0):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, tz=timezone.utc)
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z", "%Y-%m-%d"):
            try:
                d = datetime.strptime(str(value), fmt)
                return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def board_title_priority(title: str, planner_re: re.Pattern) -> int:
    """Sort key: planner/materials roles first so the per-company cap keeps the most telling postings."""
    t = title.lower()
    if planner_re.search(title):
        return 0
    if any(k in t for k in ("material", "expedit", "buyer", "production control", "inventory", "supply chain")):
        return 1
    if any(k in t for k in ("procure", "purchas", "sourcing", "scheduler", "planning", "demand")):
        return 2
    return 3
