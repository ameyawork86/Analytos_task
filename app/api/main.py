"""FastAPI backend: start scans, list companies, drill into a company's evidence, export.

Run:  uvicorn app.api.main:app --reload
"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.config import get_settings, reload_settings
from app.output.export import COMPANY_COLUMNS, SIGNAL_COLUMNS, company_list, drilldown
from app.pipeline import new_runlog, run_scan
from app.sources import ScanRequest
from app.store.db import Store

app = FastAPI(title="Stockly Signal Radar", version="0.1.0")
store = Store()
_scan_lock = threading.Lock()


class ScanIn(BaseModel):
    query: str = ""
    region: str = ""
    companies: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    max_docs: int | None = None
    offline: bool = False
    mode: Literal["on_demand", "lookup", "scheduled"] = "on_demand"


@app.get("/health")
def health():
    s = get_settings()
    return {"ok": True, "config_hash": s.config_hash, "signals": len(s.catalogue.signals)}


@app.get("/signals")
def signals():
    s = get_settings()
    return [{"id": x.id, "name": x.name, "strength": x.strength, "weight": x.weight,
             "stockly_alignment": x.stockly_alignment, "detection": x.detection} for x in s.catalogue.signals]


@app.post("/scans", status_code=202)
def start_scan(body: ScanIn):
    if not _scan_lock.acquire(blocking=False):
        raise HTTPException(409, "a scan is already running")
    settings = reload_settings()  # pick up YAML edits without restarting the API
    scan = ScanRequest(query=body.query, region=body.region, companies=body.companies, sources=body.sources,
                       max_docs=body.max_docs)
    runlog = new_runlog(scan, body.mode, body.offline, store, settings)

    def work():
        try:
            run_scan(scan, mode=body.mode, offline=body.offline, store=store, settings=settings, runlog=runlog)
        finally:
            _scan_lock.release()

    threading.Thread(target=work, daemon=True).start()
    return {"run_id": runlog.run_id, "status": "running"}


@app.get("/scans")
def list_scans(limit: int = 20):
    return [r.model_dump() for r in store.runs(limit)]


@app.get("/scans/{run_id}")
def get_scan(run_id: str):
    r = store.get_run(run_id)
    if not r:
        raise HTTPException(404, "unknown run")
    return {"stats": r.model_dump(), "events": store.events(run_id)}


def _filtered(tier: list[str] | None, signal_id: list[str] | None, source_type: list[str] | None,
              min_score: float, include_non_icp: bool) -> list[dict]:
    settings = get_settings()
    rows = company_list(settings, store, include_non_icp)
    out = []
    for r in rows:
        if tier and r["tier"] not in tier:
            continue
        if r["score"] < min_score:
            continue
        if signal_id and not {b["signal_id"] for b in r["_breakdown"]} & set(signal_id):
            continue
        if source_type and not set((r["sources"] or "").split(",")) & set(source_type):
            continue
        out.append(r)
    return out


@app.get("/companies")
def companies(tier: list[str] | None = Query(None), signal_id: list[str] | None = Query(None),
              source_type: list[str] | None = Query(None), min_score: float = 0.0, include_non_icp: bool = False):
    return [{k: v for k, v in r.items() if not k.startswith("_")}
            for r in _filtered(tier, signal_id, source_type, min_score, include_non_icp)]


@app.get("/companies/{company_id}")
def company(company_id: str):
    settings = get_settings()
    co = store.get_company(company_id)
    if not co:
        raise HTTPException(404, "unknown company")
    score = next((s for s in store.scores() if s.company_id == company_id), None)
    return {
        "company": co.model_dump(),
        "score": score.model_dump() if score else None,
        "signals": drilldown(settings, store, company_id),
    }


@app.get("/companies/{company_id}/signals")
def company_signals(company_id: str):
    if not store.get_company(company_id):
        raise HTTPException(404, "unknown company")
    return drilldown(get_settings(), store, company_id)


@app.get("/lookup")
def lookup(domain: str, refresh: bool = False, offline: bool = False):
    """Single-company lookup: return stored signals for the domain; scan it first if unknown or refresh=true."""
    dom = re.sub(r"^https?://(www\.)?", "", domain.lower()).split("/")[0]

    def find():
        return [c for c in store.companies() if c.domain == dom or dom.split(".")[0] in c.id]

    found = find()
    run = None
    if refresh or not found:
        if not _scan_lock.acquire(blocking=False):
            raise HTTPException(409, "a scan is already running")
        try:
            run = run_scan(ScanRequest(companies=[dom]), mode="lookup", offline=offline, store=store,
                           settings=reload_settings()).model_dump()
        finally:
            _scan_lock.release()
        found = find()
    return {"domain": dom, "run": run, "companies": [company(c.id) for c in found]}


@app.get("/export")
def export(format: Literal["csv", "json"] = "csv", kind: Literal["companies", "signals"] = "companies",
           tier: list[str] | None = Query(None), signal_id: list[str] | None = Query(None),
           source_type: list[str] | None = Query(None), min_score: float = 0.0, include_non_icp: bool = False):
    settings = get_settings()
    rows = _filtered(tier, signal_id, source_type, min_score, include_non_icp)
    if kind == "signals":
        rows = [s for r in rows for s in drilldown(settings, store, r["company_id"])]
        cols = SIGNAL_COLUMNS
    else:
        cols = COMPANY_COLUMNS
    if format == "json":
        clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
        return Response(json.dumps(clean, indent=2, default=str), media_type="application/json",
                        headers={"Content-Disposition": f"attachment; filename=signal_radar_{kind}.json"})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=signal_radar_{kind}.csv"})
