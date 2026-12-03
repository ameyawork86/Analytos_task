"""Greenhouse public Job Board API (no key). Docs: https://developers.greenhouse.io/job-board.html"""
from __future__ import annotations

from app.sources.base import parse_dt, register
from app.sources.boards import BoardConnector, Posting
from app.text import html_to_text


@register
class GreenhouseConnector(BoardConnector):
    name = "greenhouse"

    def list_postings(self, board: str) -> list[Posting]:
        data, _ = self.ctx.fetcher.fetch(
            self.name, f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", params={"content": "true"}
        )
        self.ctx.runlog.source_hit(self.name)
        out = []
        for j in data.get("jobs", []):
            offices = j.get("offices") or []
            office_loc = "; ".join(o.get("location") or o.get("name") or "" for o in offices)
            loc = (j.get("location") or {}).get("name", "")
            out.append(
                Posting(
                    native_id=str(j["id"]),
                    title=(j.get("title") or "").strip(),
                    text=html_to_text(j.get("content") or ""),
                    url=j.get("absolute_url") or "",
                    location=f"{loc}; {office_loc}" if office_loc and office_loc not in loc else loc,
                    country_hint="",
                    published_at=parse_dt(j.get("first_published") or j.get("updated_at")),
                    company_name=j.get("company_name") or "",
                    department=", ".join(d.get("name", "") for d in j.get("departments") or []),
                )
            )
        return out
