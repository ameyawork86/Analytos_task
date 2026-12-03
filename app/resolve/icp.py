"""ICP filter. Each check is pass / fail / unknown; any fail -> not_icp, all pass -> icp, else unverified."""
from __future__ import annotations

from app.config import IcpConfig
from app.models import Company


def evaluate_icp(co: Company, cfg: IcpConfig, posting_countries: set[str] | None = None) -> Company:
    flags: list[str] = []
    results: list[str] = []

    # industry
    prefixes = cfg.industry.get("naics_prefixes", ["31", "32", "33"])
    lo, hi = cfg.industry.get("sic_range", [2000, 3999])
    if co.naics:
        ok = any(co.naics.startswith(p) for p in prefixes)
        results.append("pass" if ok else "fail")
        if not ok:
            flags.append(f"industry: NAICS {co.naics} is not manufacturing")
    elif co.sic and str(co.sic).isdigit():
        ok = lo <= int(co.sic) <= hi
        results.append("pass" if ok else "fail")
        if not ok:
            flags.append(f"industry: SIC {co.sic} is not manufacturing")
    elif co.is_manufacturer == "yes":
        results.append("pass")
        flags.append("industry: inferred by LLM from posting text (unverified)")
    elif co.is_manufacturer == "no":
        results.append("fail")
        flags.append("industry: LLM judged the employer not a manufacturer")
    else:
        results.append("unknown")
        flags.append("industry: unknown")

    # geography
    countries = [c.upper() for c in cfg.geography.get("countries", ["US"])]
    if co.hq_country:
        ok = co.hq_country.upper() in countries
        results.append("pass" if ok else "fail")
        if not ok:
            flags.append(f"geography: HQ in {co.hq_country}")
    elif posting_countries and posting_countries & set(countries):
        results.append("pass")
        flags.append("geography: from US job postings (HQ unknown)")
    else:
        results.append("unknown")
        flags.append("geography: unknown")

    # size
    mn, mx = cfg.size.get("min_employees", 50), cfg.size.get("max_employees", 5000)
    if co.employees is not None:
        ok = mn <= co.employees <= mx
        results.append("pass" if ok else "fail")
        if not ok:
            flags.append(f"size: ~{co.employees:,} employees outside {mn:,}-{mx:,}")
    else:
        results.append("unknown")
        flags.append("size: headcount unknown")

    if "fail" in results:
        co.icp_status = "not_icp"
    elif all(r == "pass" for r in results):
        co.icp_status = "icp"
    else:
        co.icp_status = "unverified"
    co.icp_flags = flags
    return co
