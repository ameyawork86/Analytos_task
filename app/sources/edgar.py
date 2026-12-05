"""SEC EDGAR full-text search (no key; SEC asks for a User-Agent with a contact, max 10 requests/second).

Docs: https://www.sec.gov/edgar/search/  and  https://www.sec.gov/os/accessing-edgar-data
Flow: phrase search -> keep manufacturers (SIC range from icp.yaml) based in the US -> fetch the filing
document -> keep full text for quote verification and keyword passages for the LLM.
"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Iterator

from app.models import Document
from app.sources.base import ScanRequest, SourceConnector, parse_dt, register
from app.text import US_STATES, html_to_text, in_region

EMPLOYEES_RE = re.compile(
    r"(?:approximately|about|over|more than|nearly|had|employ(?:ed|s)?|total of|workforce of|equivalent of)\s+"
    r"([\d,]{2,7})\s+"
    r"(?:[a-z][a-z-]*\s+){0,3}?"  # up to three qualifiers: "regular full-time", "full-time equivalent", "global"
    r"(?:employees|associates|team members|people|personnel|individuals|persons|workers)\b",
    re.I,
)


def extract_headcount(text: str) -> int | None:
    """Largest 'approximately N employees' figure in a 10-K (sub-counts like '518 employees in R&D' are smaller)."""
    nums = [int(m.group(1).replace(",", "")) for m in EMPLOYEES_RE.finditer(text)]
    nums = [n for n in nums if 10 <= n <= 2_000_000]
    return max(nums) if nums else None


@register
class EdgarConnector(SourceConnector):
    name = "edgar"
    source_type = "filing"

    def __init__(self, cfg, ctx):
        super().__init__(cfg, ctx)
        contact = os.environ.get("SEC_CONTACT", "").strip()
        tmpl = ctx.settings.sources.http.get("sec_user_agent_template", "StocklySignalRadar/0.1 {contact}")
        self.ua = tmpl.format(contact=contact or "(research prototype)").strip()
        self.has_contact = bool(contact)
        for host in ("efts.sec.gov", "www.sec.gov", "data.sec.gov"):
            ctx.fetcher.set_rate(host, 5)  # half of SEC's 10/s ceiling

    def collect(self, scan: ScanRequest) -> Iterator[Document]:
        if not self.has_contact:
            self.ctx.runlog.warn(self.name, "no_contact", "SEC_CONTACT is not set; SEC asks automated clients to include a contact in the User-Agent")
        icp = self.ctx.settings.icp.industry
        sic_lo, sic_hi = icp.get("sic_range", [2000, 3999])
        end = date.today()
        start = end - timedelta(days=int(self.cfg.get("lookback_days", 400)))
        forms = ",".join(self.cfg.get("forms", ["10-K", "10-Q"]))
        per_query = int(self.cfg.get("max_hits_per_query", 40))

        queries = []
        for s in self.ctx.settings.catalogue.signals:
            queries += [(s.id, q) for q in s.filing_queries]
        if scan.query:
            queries = [("query", scan.query)]

        hits_by_cik: dict[str, dict[str, dict]] = defaultdict(dict)
        for signal_id, q in queries:
            try:
                data, _ = self.ctx.fetcher.fetch(
                    self.name, "https://efts.sec.gov/LATEST/search-index",
                    params={"q": f'"{q}"', "forms": forms, "dateRange": "custom",
                            "startdt": start.isoformat(), "enddt": end.isoformat()},
                    user_agent=self.ua,
                )
            except Exception as e:
                self.ctx.runlog.error(self.name, "search_failed", f"{q}: {e}")
                continue
            self.ctx.runlog.source_hit(self.name)
            hits = (data.get("hits") or {}).get("hits") or []
            kept = 0
            for h in hits[:per_query]:
                src = h.get("_source") or {}
                sics = [int(x) for x in src.get("sics") or [] if str(x).isdigit()]
                states = [s for s in src.get("biz_states") or [] if s in US_STATES]
                name = (src.get("display_names") or [""])[0]
                if not sics or not any(sic_lo <= x <= sic_hi for x in sics) or not states:
                    continue
                if not scan.wants_company(name) or not in_region(", ".join(states), scan.region):
                    continue
                cik = (src.get("ciks") or [""])[0]
                adsh = src.get("adsh") or h["_id"].split(":")[0]
                hits_by_cik[cik].setdefault(adsh, {**src, "_id": h["_id"], "_queries": []})["_queries"].append(q)
                kept += 1
            self.ctx.runlog.info(self.name, "search", f'"{q}": {len(hits)} hits, {kept} US manufacturers')

        per_co = int(self.cfg.get("max_filings_per_company", 2))
        for cik, filings in hits_by_cik.items():
            company = self._company(cik)
            chosen = sorted(filings.values(), key=lambda f: f.get("file_date", ""), reverse=True)[:per_co]
            docs = [d for d in (self._document(cik, f, company) for f in chosen) if d]
            headcount = next((d.meta["employees"] for d in docs if d.meta.get("employees")), None)
            if headcount is None and company.get("latest_10k_url"):
                headcount = self._headcount_from(company["latest_10k_url"])
            for d in docs:
                d.meta["employees"] = headcount
                yield d

    def _headcount_from(self, url: str) -> int | None:
        try:
            raw, _ = self.ctx.fetcher.fetch(self.name, url, as_json=False, user_agent=self.ua)
        except Exception as e:
            self.ctx.runlog.warn(self.name, "headcount_10k_failed", f"{url}: {e}")
            return None
        return extract_headcount(html_to_text(raw))

    def _company(self, cik: str) -> dict:
        try:
            data, _ = self.ctx.fetcher.fetch(self.name, f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", user_agent=self.ua)
        except Exception as e:
            self.ctx.runlog.warn(self.name, "submissions_failed", f"{cik}: {e}")
            return {}
        biz = (data.get("addresses") or {}).get("business") or {}
        recent = (data.get("filings") or {}).get("recent") or {}
        latest_10k = ""
        for form, acc, doc in zip(recent.get("form", []), recent.get("accessionNumber", []), recent.get("primaryDocument", [])):
            if form == "10-K":
                latest_10k = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}"
                break
        return {
            "latest_10k_url": latest_10k,
            "name": data.get("name", ""), "sic": data.get("sic", ""), "sic_description": data.get("sicDescription", ""),
            "state": biz.get("stateOrCountry", ""), "city": biz.get("city", ""), "website": data.get("website", ""),
            "tickers": data.get("tickers", []),
        }

    def _document(self, cik: str, f: dict, company: dict) -> Document | None:
        adsh = f.get("adsh") or f["_id"].split(":")[0]
        filename = f["_id"].split(":", 1)[1]
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{filename}"
        try:
            raw, raw_path = self.ctx.fetcher.fetch(self.name, url, as_json=False, user_agent=self.ua)
        except Exception as e:
            self.ctx.runlog.error(self.name, "filing_failed", f"{url}: {e}")
            return None
        self.ctx.runlog.incr(docs_fetched=1)
        text = html_to_text(raw)
        employees = extract_headcount(text) if f.get("form", "").startswith("10-K") else None
        name = company.get("name") or re.sub(r"\s+\(.*$", "", (f.get("display_names") or [""])[0]).strip()
        state = company.get("state") or (f.get("biz_states") or [""])[0]
        city = company.get("city", "")
        return Document(
            id=f"edgar:{adsh}:{filename}",
            source=self.name,
            source_type="filing",
            url=url,
            title=f"{f.get('form', '')} filed {f.get('file_date', '')} (period {f.get('period_ending', '')})",
            company_raw=name,
            company_key=f"cik{int(cik)}",
            company_domain=_domain(company.get("website", "")),
            location=f"{city.title()}, {state}" if city else state,
            country="US" if state in US_STATES else "",
            published_at=parse_dt(f.get("file_date")),
            fetched_at=self.now(),
            text=text,
            llm_text=self._passages(text),
            raw_path=raw_path,
            meta={"cik": cik, "sic": str((f.get("sics") or [company.get("sic", "")])[0]), "employees": employees,
                  "form": f.get("form"), "queries": f.get("_queries", []), "tickers": company.get("tickers", [])},
        )

    def _passages(self, text: str) -> str:
        """Windows of text around every keyword hit, so the LLM reads ~20k chars instead of a 500k-char 10-K."""
        span = int(self.cfg.get("passage_chars", 1500))
        limit = int(self.ctx.settings.llm.max_chars_per_document)
        pats = []
        for s in self.ctx.settings.catalogue.signals:
            pats += [re.compile(p, re.I) for p in s.direct_phrases]
            pats += [re.compile(re.escape(q), re.I) for q in s.filing_queries]
        windows = []
        for p in pats:
            for m in p.finditer(text):
                windows.append((max(0, m.start() - span), min(len(text), m.end() + span)))
        if not windows:
            return text[:limit]
        windows.sort()
        merged = [list(windows[0])]
        for a, b in windows[1:]:
            if a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        out, total = [], 0
        for a, b in merged:
            # snap to line/sentence boundaries so passages start and end on whole sentences
            a2 = text.rfind("\n", 0, a) + 1 if text.rfind("\n", 0, a) > a - 300 else a
            b2 = text.find("\n", b) if 0 <= text.find("\n", b) < b + 300 else b
            chunk = text[a2:b2].strip()
            if total + len(chunk) > limit:
                break
            out.append(chunk)
            total += len(chunk)
        return "\n\n[...]\n\n".join(out)


def _domain(website: str) -> str:
    w = (website or "").lower().strip()
    w = re.sub(r"^https?://", "", w).split("/")[0]
    return w[4:] if w.startswith("www.") else w
