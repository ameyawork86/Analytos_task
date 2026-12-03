"""Adzuna job search API. Needs ADZUNA_APP_ID and ADZUNA_APP_KEY; skipped when not set.

Docs: https://developer.adzuna.com/docs/search
Adzuna returns a truncated description, so quotes can only come from that snippet (the verifier enforces it).
Not exercised in the committed sample run (no key was available).
"""
from __future__ import annotations

import os
from typing import Iterator

from app.models import Document
from app.sources.base import ScanRequest, SourceConnector, parse_dt, register
from app.text import detect_country


@register
class AdzunaConnector(SourceConnector):
    name = "adzuna"

    def available(self):
        ok = os.environ.get("ADZUNA_APP_ID") and os.environ.get("ADZUNA_APP_KEY")
        return (True, "") if ok else (False, "ADZUNA_APP_ID / ADZUNA_APP_KEY not set")

    def collect(self, scan: ScanRequest) -> Iterator[Document]:
        queries = [scan.query] if scan.query else self.cfg.get("queries", [])
        for q in queries:
            params = {"app_id": os.environ["ADZUNA_APP_ID"], "app_key": os.environ["ADZUNA_APP_KEY"], "what": q,
                      "results_per_page": int(self.cfg.get("results_per_query", 50)), "content-type": "application/json"}
            if scan.region:
                params["where"] = scan.region
            try:
                data, _ = self.ctx.fetcher.fetch(self.name, "https://api.adzuna.com/v1/api/jobs/us/search/1", params=params)
            except Exception as e:
                self.ctx.runlog.error(self.name, "search_failed", f"{q}: {e}")
                continue
            self.ctx.runlog.source_hit(self.name)
            results = data.get("results") or []
            self.ctx.runlog.incr(docs_fetched=len(results))
            for j in results:
                title = j.get("title") or ""
                text = j.get("description") or ""
                loc = (j.get("location") or {}).get("display_name", "")
                company = (j.get("company") or {}).get("display_name", "")
                if scan.companies and not scan.wants_company(company):
                    continue
                if not self.keep_posting(ScanRequest(), title, text, loc):
                    continue
                yield Document(
                    id=f"adzuna:{j.get('id')}", source=self.name, source_type="job_posting",
                    url=j.get("redirect_url") or "", title=title, company_raw=company,
                    location=loc, country=detect_country(loc, "US"), published_at=parse_dt(j.get("created")),
                    fetched_at=self.now(), text=f"{title}\n\n{text}", meta={"query": q, "truncated": True},
                )
