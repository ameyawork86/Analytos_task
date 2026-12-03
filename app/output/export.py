"""Build the ranked company list and the per-signal drill-down, and write them as CSV / JSON."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from app.config import Settings
from app.store.db import Store

TIER_ORDER = {"Hot": 0, "Warm": 1, "Watch": 2}

COMPANY_COLUMNS = ["rank", "company", "domain", "location", "score", "tier", "num_signals", "top_signals",
                   "stockly_modules", "last_seen", "persona", "outreach", "icp_status", "icp_flags", "employees",
                   "industry_code", "sources", "company_id"]
SIGNAL_COLUMNS = ["company", "company_id", "signal_id", "signal", "strength", "match_type", "evidence_quote",
                  "source_type", "source", "source_url", "document_title", "date_posted", "confidence", "reason",
                  "detector", "stockly_alignment", "counted_in_score", "also_seen_in"]


def drilldown(settings: Settings, store: Store, company_id: str) -> list[dict]:
    sigs = settings.catalogue.by_id()
    co = store.get_company(company_id)
    docs = {r["id"]: r for r in store.query(
        "SELECT id, url, title, source, source_type, published_at, fetched_at FROM documents WHERE company_id=?", (company_id,))}
    rows = []
    for m in store.matches(list(docs)):
        s = sigs.get(m["signal_id"])
        if not s:
            continue
        d = docs[m["document_id"]]
        rows.append({
            "company": co.name if co else company_id, "company_id": company_id, "signal_id": s.id, "signal": s.name,
            "strength": s.strength, "match_type": m["match_type"], "evidence_quote": m["quote"],
            "source_type": d["source_type"], "source": d["source"], "source_url": d["url"], "document_title": d["title"],
            "date_posted": (d["published_at"] or d["fetched_at"] or "")[:10], "confidence": round(m["confidence"], 2),
            "reason": m["reason"], "detector": m["detector"], "stockly_alignment": ", ".join(s.stockly_alignment),
            "counted_in_score": bool(m["verified"]) and m["confidence"] >= settings.scoring.min_confidence,
        })
    # the same posting is often listed several times (one per location): show each (signal, quote) once
    rows.sort(key=lambda r: (-s_weight(settings, r["signal_id"]), -r["confidence"], r["date_posted"]), reverse=False)
    seen: dict[tuple, dict] = {}
    for r in rows:
        key = (r["signal_id"], " ".join(r["evidence_quote"].lower().split()))
        if key in seen:
            seen[key]["also_seen_in"] += 1
            continue
        r["also_seen_in"] = 0
        seen[key] = r
    return list(seen.values())


def s_weight(settings: Settings, sid: str) -> float:
    s = settings.catalogue.by_id().get(sid)
    return s.weight if s else 0


def company_list(settings: Settings, store: Store, include_non_icp: bool = False) -> list[dict]:
    sigs = settings.catalogue.by_id()
    companies = {c.id: c for c in store.companies()}
    sources = {r["company_id"]: r["s"] for r in store.query(
        "SELECT company_id, group_concat(DISTINCT source_type) AS s FROM documents WHERE company_id IS NOT NULL GROUP BY company_id")}
    rows = []
    for sc in store.scores():
        co = companies.get(sc.company_id)
        if not co or (co.icp_status == "not_icp" and not include_non_icp):
            continue
        modules: list[str] = []
        for line in sc.breakdown:
            for mod in sigs[line.signal_id].stockly_alignment if line.signal_id in sigs else []:
                if mod not in modules and mod != "Context only":
                    modules.append(mod)
        rows.append({
            "company": co.name, "domain": co.domain, "location": co.location, "score": round(sc.score, 2),
            "tier": sc.tier, "num_signals": len(sc.breakdown),
            "top_signals": "; ".join(f"{l.signal_name} ({l.strength})" for l in sc.breakdown[:3]),
            "stockly_modules": ", ".join(modules), "last_seen": sc.last_seen.date().isoformat() if sc.last_seen else "",
            "persona": sc.persona, "outreach": sc.outreach, "icp_status": co.icp_status,
            "icp_flags": "; ".join(co.icp_flags), "employees": co.employees or "",
            "industry_code": f"NAICS {co.naics}" if co.naics else (f"SIC {co.sic}" if co.sic else ""),
            "sources": sources.get(co.id, ""), "company_id": co.id,
            "_breakdown": [b.model_dump() for b in sc.breakdown], "_outreach_method": sc.outreach_method,
        })
    rows.sort(key=lambda r: (TIER_ORDER[r["tier"]], -r["score"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def write_exports(settings: Settings, store: Store, out_dir: Path, prefix: str = "latest",
                  include_non_icp: bool = False) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    companies = company_list(settings, store, include_non_icp)
    signals = [r for c in companies for r in drilldown(settings, store, c["company_id"])]
    paths = {
        "companies_csv": out_dir / f"{prefix}_companies.csv",
        "signals_csv": out_dir / f"{prefix}_signals.csv",
        "json": out_dir / f"{prefix}.json",
    }
    with open(paths["companies_csv"], "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COMPANY_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(companies)
    with open(paths["signals_csv"], "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SIGNAL_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(signals)
    payload = []
    for c in companies:
        item = {k: v for k, v in c.items() if not k.startswith("_")}
        item["score_breakdown"] = c["_breakdown"]
        item["outreach_method"] = c["_outreach_method"]
        item["signals"] = [r for r in signals if r["company_id"] == c["company_id"]]
        payload.append(item)
    paths["json"].write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return paths
