"""Pattern signals: evidence that lives across many postings, not inside one.

planner_hiring_difficulty fires when a company has a planner role open for >= N days, or >= M planner/buyer
roles open at the same time. The evidence quote is the job title (verbatim from the posting).
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.models import Document, Match

SIGNAL_ID = "planner_hiring_difficulty"


def detect_patterns(settings: Settings, docs: list[Document], doc_company: dict[str, str | None]) -> list[Match]:
    cfg = settings.catalogue.patterns.get(SIGNAL_ID)
    if not cfg or SIGNAL_ID not in settings.catalogue.by_id():
        return []
    title_re = re.compile(cfg["title_regex"])
    min_days = int(cfg.get("min_days_open", 90))
    min_concurrent = int(cfg.get("min_concurrent_roles", 3))
    now = datetime.now(timezone.utc)
    fresh = now - timedelta(days=3)  # only postings seen in a recent fetch count as "still open"

    open_by_company: dict[str, list[Document]] = defaultdict(list)
    for d in docs:
        cid = doc_company.get(d.id)
        if not cid or d.source_type != "job_posting" or not title_re.search(d.title):
            continue
        if d.fetched_at and d.fetched_at < fresh:
            continue
        open_by_company[cid].append(d)

    out: list[Match] = []
    for cid, postings in open_by_company.items():
        long_open = [d for d in postings if d.published_at and (now - d.published_at).days >= min_days]
        for d in long_open:
            days = (now - d.published_at).days
            out.append(Match(
                document_id=d.id, signal_id=SIGNAL_ID, match_type="indirect", quote=d.title, quote_start=0,
                confidence=float(cfg.get("confidence_long_open", 0.8)),
                reason=f"Planner role open since {d.published_at.date().isoformat()} ({days} days) and still listed.",
                detector="pattern", verified=True,
            ))
        if len(postings) >= min_concurrent:
            newest = max(postings, key=lambda d: d.published_at or now)
            titles = "; ".join(sorted({d.title for d in postings}))[:300]
            if not any(m.document_id == newest.id for m in out):
                out.append(Match(
                    document_id=newest.id, signal_id=SIGNAL_ID, match_type="indirect", quote=newest.title,
                    quote_start=0, confidence=float(cfg.get("confidence_concurrent", 0.7)),
                    reason=f"{len(postings)} planner/buyer roles open at once: {titles}.",
                    detector="pattern", verified=True,
                ))
    return out
