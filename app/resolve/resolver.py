"""Resolve each document to one company record and merge evidence across sources.

Order of precedence: manual override key -> domain -> exact normalised name/alias -> fuzzy name match -> new company.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from rapidfuzz import fuzz

from app.config import Settings
from app.models import Company, Document, EmployerInfo
from app.resolve.normalize import core_name, normalize_name, pretty_name, slug
from app.resolve.staffing import StaffingFilter
from app.store.db import Store

FUZZY_THRESHOLD = 92


class Resolver:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        self.staffing = StaffingFilter(settings.icp.staffing)
        self.overrides = {o.key: o for o in settings.overrides}
        self.by_domain: dict[str, str] = {}
        self.alias_to_id: dict[str, str] = dict(store.aliases())
        self.names: dict[str, str] = {}  # company id -> core name for fuzzy matching
        for o in settings.overrides:
            if o.domain:
                self.by_domain[o.domain] = o.key
            for n in [o.name, o.key, *o.aliases]:
                self.alias_to_id[normalize_name(n)] = o.key
            self.names[o.key] = core_name(normalize_name(o.name))
        for c in store.companies():
            if c.domain:
                self.by_domain.setdefault(c.domain, c.id)
            self.names.setdefault(c.id, core_name(normalize_name(c.name)))

    def resolve(self, doc: Document, employer: EmployerInfo | None = None) -> tuple[str | None, str]:
        """Return (company_id or None if dropped, method)."""
        name = doc.company_raw
        is_agency, real = self.staffing.check(doc, employer)
        if is_agency:
            if not real:
                return None, "dropped: staffing agency, employer not named"
            name = real
            method_prefix = "staffing->employer, "
        else:
            method_prefix = ""
            if doc.company_key and doc.company_key in self.overrides:
                return doc.company_key, "override key"
            if doc.company_domain and doc.company_domain in self.by_domain:
                return self.by_domain[doc.company_domain], "domain"
        n = normalize_name(name)
        if not n:
            n = normalize_name(employer.name) if employer and employer.name else ""
        if not n:
            return None, "dropped: no employer name"
        if n in self.alias_to_id:
            return self.alias_to_id[n], method_prefix + "exact name"
        core = core_name(n)
        best_id, best = None, 0.0
        for cid, cn in self.names.items():
            score = fuzz.token_sort_ratio(core, cn)
            if score > best:
                best_id, best = cid, score
        if best_id and best >= FUZZY_THRESHOLD:
            self._remember(n, best_id, "fuzzy", best)
            return best_id, method_prefix + f"fuzzy ({best:.0f})"
        cid = slug(n)
        self._remember(n, cid, "new", 100)
        self.names[cid] = core
        if doc.company_domain and not is_agency:
            self.by_domain.setdefault(doc.company_domain, cid)
        return cid, method_prefix + "new company"

    def _remember(self, alias: str, cid: str, method: str, score: float) -> None:
        self.alias_to_id[alias] = cid
        self.store.set_alias(alias, cid, method, score)


def build_companies(settings: Settings, docs: list[Document], doc_company: dict[str, str | None],
                    employer_info: dict[str, dict]) -> list[tuple[Company, set[str]]]:
    """Aggregate firmographics for every company that has at least one document.
    Returns (company, countries of its job postings)."""
    overrides = {o.key: o for o in settings.overrides}
    grouped: dict[str, list[Document]] = defaultdict(list)
    for d in docs:
        cid = doc_company.get(d.id)
        if cid:
            grouped[cid].append(d)

    out = []
    for cid, ds in grouped.items():
        ov = overrides.get(cid)
        filings = [d for d in ds if d.source_type == "filing"]
        names = Counter(pretty_name(d.company_raw) for d in ds if d.company_raw)
        co = Company(id=cid, name=ov.name if ov else (names.most_common(1)[0][0] if names else cid))
        co.domain = (ov.domain if ov else "") or next((d.company_domain for d in ds if d.company_domain), "")
        if ov:
            co.naics, co.employees, co.hq_country, co.location = ov.naics, ov.employees, ov.hq_country, ov.hq_location
            co.firmographics_source = f"company_overrides.csv ({ov.note})" if ov.note else "company_overrides.csv"
        if filings:
            f = max(filings, key=lambda d: d.published_at or d.fetched_at)
            co.sic = co.sic or str(f.meta.get("sic") or "")
            emp = next((d.meta.get("employees") for d in sorted(filings, key=lambda d: d.published_at or d.fetched_at, reverse=True)
                        if d.meta.get("employees")), None)
            if co.employees is None and emp:
                co.employees = int(emp)
            if not co.location:
                co.location = f.location
            if not co.hq_country:
                co.hq_country = f.country
            if not ov:
                co.firmographics_source = "SEC EDGAR (SIC, business address, 10-K headcount)"
        if not co.location:
            co.location = next((d.location for d in ds if d.location), "")
        votes = Counter(employer_info.get(d.id, {}).get("is_manufacturer", "unclear") for d in ds if d.id in employer_info)
        if votes:
            co.is_manufacturer = max(("yes", "no"), key=lambda k: votes.get(k, 0)) if (votes.get("yes", 0) + votes.get("no", 0)) else "unclear"
        out.append((co, {d.country for d in ds if d.source_type == "job_posting" and d.country}))
    return out
