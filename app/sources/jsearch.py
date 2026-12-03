"""JSearch (Google for Jobs aggregator on RapidAPI). Needs RAPIDAPI_KEY; skipped when not set.

Docs: https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch
Note: not exercised in the committed sample run (no key was available); field names follow the public docs.
"""
from __future__ import annotations

import os
import re
from typing import Iterator

from app.models import Document
from app.sources.base import ScanRequest, SourceConnector, parse_dt, register
from app.text import detect_country


@register
class JSearchConnector(SourceConnector):
    name = "jsearch"

    def available(self):
        return (True, "") if os.environ.get("RAPIDAPI_KEY") else (False, "RAPIDAPI_KEY not set")

    def collect(self, scan: ScanRequest) -> Iterator[Document]:
        key = os.environ["RAPIDAPI_KEY"]
        queries = [scan.query] if scan.query else self.cfg.get("queries", [])
        if scan.companies:
            queries = [f"{q} {c}" for q in queries[:2] for c in scan.companies]
        for q in queries:
            if scan.region:
                q = f"{q} in {scan.region}"
            try:
                data, _ = self.ctx.fetcher.fetch(
                    self.name, "https://jsearch.p.rapidapi.com/search",
                    params={"query": q, "page": 1, "num_pages": int(self.cfg.get("pages", 1)),
                            "country": self.cfg.get("country", "us"), "date_posted": "month"},
                    headers={"X-RapidAPI-Key": key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"},
                )
            except Exception as e:
                self.ctx.runlog.error(self.name, "search_failed", f"{q}: {e}")
                continue
            self.ctx.runlog.source_hit(self.name)
            jobs = data.get("data") or []
            self.ctx.runlog.incr(docs_fetched=len(jobs))
            for j in jobs:
                title = j.get("job_title") or ""
                text = j.get("job_description") or ""
                loc = ", ".join(x for x in (j.get("job_city"), j.get("job_state"), j.get("job_country")) if x)
                if not self.keep_posting(ScanRequest(region=scan.region), title, text, loc):
                    continue
                site = (j.get("employer_website") or "").lower()
                domain = re.sub(r"^https?://(www\.)?", "", site).split("/")[0]
                yield Document(
                    id=f"jsearch:{j.get('job_id')}",
                    source=self.name, source_type="job_posting",
                    url=j.get("job_apply_link") or j.get("job_google_link") or "",
                    title=title, company_raw=j.get("employer_name") or "", company_domain=domain,
                    location=loc, country=detect_country(loc, j.get("job_country") or ""),
                    published_at=parse_dt(j.get("job_posted_at_datetime_utc")), fetched_at=self.now(),
                    text=f"{title}\n\n{text}", meta={"publisher": j.get("job_publisher"), "query": q},
                )
