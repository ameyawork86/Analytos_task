"""Shared logic for public applicant-tracking job boards (Greenhouse, Lever, Ashby)."""
from __future__ import annotations

import re
from abc import abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator
from urllib.parse import urlparse

from app.models import Document
from app.sources.base import ScanRequest, SourceConnector, board_title_priority
from app.text import detect_country

ATS_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com")


@dataclass
class Posting:
    native_id: str
    title: str
    text: str
    url: str
    location: str
    country_hint: str
    published_at: datetime | None
    company_name: str = ""
    department: str = ""


class BoardConnector(SourceConnector):
    source_type = "job_posting"

    @abstractmethod
    def list_postings(self, board: str) -> list[Posting]:
        ...

    def collect(self, scan: ScanRequest) -> Iterator[Document]:
        overrides = {o.key: o for o in self.ctx.settings.overrides}
        planner_re = re.compile(self.ctx.settings.catalogue.patterns.get("planner_hiring_difficulty", {}).get("title_regex", "planner"))
        cap = int(self.ctx.settings.sources.limits.get("max_docs_per_company", 12))
        for board in self.cfg.get("boards", []):
            ov = overrides.get(board)
            names = [board] + ([ov.name, ov.domain, *ov.aliases] if ov else [])
            if not scan.wants_company(*names):
                continue
            try:
                postings = self.list_postings(board)
            except Exception as e:  # one bad board must not stop the run
                self.ctx.runlog.error(self.name, "board_failed", f"{board}: {e}")
                continue
            self.ctx.runlog.incr(docs_fetched=len(postings))
            kept = [p for p in postings if self.keep_posting(scan, p.title, p.text, p.location)]
            kept.sort(key=lambda p: (board_title_priority(p.title, planner_re), p.title))
            self.ctx.runlog.info(self.name, "board", f"{board}: {len(postings)} postings, {len(kept)} relevant, keeping {min(cap, len(kept))}")
            for p in kept[:cap]:
                domain = ov.domain if ov and ov.domain else self._domain_from_url(p.url)
                yield Document(
                    id=f"{self.name}:{board}:{p.native_id}",
                    source=self.name,
                    source_type="job_posting",
                    url=p.url,
                    title=p.title,
                    company_raw=(ov.name if ov else "") or p.company_name or board,
                    company_key=board,
                    company_domain=domain,
                    location=p.location,
                    country=detect_country(p.location, p.country_hint),
                    published_at=p.published_at,
                    fetched_at=self.now(),
                    text=f"{p.title}\n\n{p.text}".strip(),
                    meta={"board": board, "department": p.department, "open_roles_on_board": len(postings)},
                )

    @staticmethod
    def _domain_from_url(url: str) -> str:
        host = urlparse(url).netloc.lower()
        if not host or any(h in host for h in ATS_HOSTS):
            return ""
        parts = host.split(".")
        return ".".join(parts[-2:]) if len(parts) >= 2 else host
