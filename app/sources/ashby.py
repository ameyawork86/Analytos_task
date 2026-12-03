"""Ashby public Job Board API (no key). Docs: https://developers.ashbyhq.com/docs/public-job-posting-api"""
from __future__ import annotations

from app.sources.base import parse_dt, register
from app.sources.boards import BoardConnector, Posting
from app.text import html_to_text


@register
class AshbyConnector(BoardConnector):
    name = "ashby"

    def list_postings(self, board: str) -> list[Posting]:
        data, _ = self.ctx.fetcher.fetch(self.name, f"https://api.ashbyhq.com/posting-api/job-board/{board}")
        self.ctx.runlog.source_hit(self.name)
        out = []
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            addr = ((j.get("address") or {}).get("postalAddress") or {})
            locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
            country = addr.get("addressCountry") or ""
            out.append(
                Posting(
                    native_id=j["id"],
                    title=(j.get("title") or "").strip(),
                    text=html_to_text(j.get("descriptionHtml") or "") or (j.get("descriptionPlain") or ""),
                    url=j.get("jobUrl") or "",
                    location="; ".join(l for l in locs if l),
                    country_hint="US" if country in ("United States", "USA", "US") else country,
                    published_at=parse_dt(j.get("publishedAt")),
                    department=j.get("department") or "",
                )
            )
        return out
