"""Lever public Postings API (no key). Docs: https://github.com/lever/postings-api"""
from __future__ import annotations

from app.sources.base import parse_dt, register
from app.sources.boards import BoardConnector, Posting
from app.text import html_to_text


@register
class LeverConnector(BoardConnector):
    name = "lever"

    def list_postings(self, board: str) -> list[Posting]:
        data, _ = self.ctx.fetcher.fetch(self.name, f"https://api.lever.co/v0/postings/{board}", params={"mode": "json"})
        self.ctx.runlog.source_hit(self.name)
        out = []
        for j in data if isinstance(data, list) else []:
            parts = [j.get("openingPlain") or "", j.get("descriptionBodyPlain") or j.get("descriptionPlain") or ""]
            for lst in j.get("lists") or []:
                items = html_to_text(lst.get("content") or "")
                parts.append(f"{lst.get('text', '')}\n{items}")
            parts.append(j.get("additionalPlain") or "")
            cats = j.get("categories") or {}
            locs = cats.get("allLocations") or [cats.get("location") or ""]
            out.append(
                Posting(
                    native_id=j["id"],
                    title=(j.get("text") or "").strip(),
                    text="\n\n".join(p.strip() for p in parts if p and p.strip()),
                    url=j.get("hostedUrl") or "",
                    location="; ".join(l for l in locs if l),
                    country_hint=j.get("country") or "",
                    published_at=parse_dt(j.get("createdAt")),
                    department=cats.get("department") or "",
                )
            )
        return out
