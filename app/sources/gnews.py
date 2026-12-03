"""Google News RSS (public feed, no key). Headline + summary only. Disabled by default: Google rate-limits
automated clients (HTTP 429), so use it for small, targeted runs."""
from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from typing import Iterator

from app.models import Document
from app.sources.base import ScanRequest, SourceConnector, parse_dt, register
from app.text import html_to_text


@register
class GoogleNewsConnector(SourceConnector):
    name = "gnews"
    source_type = "news"

    def collect(self, scan: ScanRequest) -> Iterator[Document]:
        queries = [scan.query] if scan.query else self.cfg.get("queries", [])
        if scan.companies:
            queries = [f'"{c}" (shortage OR kanban OR inventory)' for c in scan.companies]
        for q in queries:
            try:
                xml, raw_path = self.ctx.fetcher.fetch(
                    self.name, "https://news.google.com/rss/search",
                    params={"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"}, as_json=False,
                )
            except Exception as e:
                self.ctx.runlog.error(self.name, "feed_failed", f"{q}: {e}")
                continue
            self.ctx.runlog.source_hit(self.name)
            items = ET.fromstring(xml).findall(".//item")
            self.ctx.runlog.incr(docs_fetched=len(items))
            for it in items[:25]:
                title = it.findtext("title") or ""
                link = it.findtext("link") or ""
                desc = html_to_text(it.findtext("description") or "")
                yield Document(
                    id=f"gnews:{hashlib.sha1(link.encode()).hexdigest()[:16]}", source=self.name, source_type="news",
                    url=link, title=title, company_raw="", published_at=parse_dt(it.findtext("pubDate")),
                    fetched_at=self.now(), text=f"{title}\n\n{desc}", raw_path=raw_path,
                    meta={"query": q, "publisher": it.findtext("source") or ""},
                )
