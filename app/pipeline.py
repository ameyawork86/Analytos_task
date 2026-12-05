"""End-to-end run: source -> extract -> resolve -> score -> output."""
from __future__ import annotations

import hashlib
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from app.config import DATA_DIR, Settings, get_settings
from app.extract.detector import Detector
from app.extract.llm import LlmClient
from app.extract.patterns import detect_patterns
from app.http import Fetcher
from app.models import EmployerInfo, RunStats
from app.output.export import write_exports
from app.resolve.icp import evaluate_icp
from app.resolve.resolver import Resolver, build_companies
from app.runlog import RunLog
from app.score.handoff import make_handoff
from app.score.scorer import score_company
from app.sources import REGISTRY, ScanRequest
from app.sources.base import SourceContext
from app.store.db import Store

log = logging.getLogger("radar")


def _expand_companies(settings: Settings, store: Store, scan: ScanRequest) -> None:
    """Let users pass domains: add the matching company names/keys so every connector can filter on them."""
    extra = []
    for c in scan.companies:
        if "." in c and " " not in c:
            dom = re.sub(r"^https?://(www\.)?", "", c.lower()).split("/")[0]
            for o in settings.overrides:
                if o.domain == dom:
                    extra += [o.key, o.name]
            for co in store.companies():
                if co.domain == dom:
                    extra.append(co.name)
    scan.companies = list(dict.fromkeys(scan.companies + extra))


def new_runlog(scan: ScanRequest, mode: str, offline: bool, store: Store, settings: Settings) -> RunLog:
    return RunLog(store, mode, {**asdict(scan), "offline": offline}, settings.config_hash)


def run_scan(scan: ScanRequest, mode: str = "on_demand", offline: bool = False, refresh: bool = False,
             store: Store | None = None, settings: Settings | None = None, export: bool = True,
             runlog: RunLog | None = None) -> RunStats:
    settings = settings or get_settings()
    store = store or Store()
    runlog = runlog or new_runlog(scan, mode, offline, store, settings)
    try:
        _run(scan, mode, offline, refresh, store, settings, runlog, export)
        return runlog.finish("done")
    except Exception as e:  # keep the run record even when something unexpected breaks
        log.exception("run failed")
        runlog.error("pipeline", "run_failed", repr(e))
        return runlog.finish("failed", repr(e))


def _run(scan, mode, offline, refresh, store, settings, runlog: RunLog, export: bool) -> None:
    fetcher = Fetcher(runlog, settings.sources.http, offline=offline, refresh=refresh)
    llm = LlmClient(settings, runlog, offline=offline)
    runlog.stats.llm_mode = (f"{settings.llm.provider}:{settings.llm.model} (effort {settings.llm.effort})" if llm.enabled
                             else f"keyword-only ({llm.disabled_reason}); cached LLM results reused if present")
    runlog.info("pipeline", "start", f"mode={mode} llm={runlog.stats.llm_mode} config={settings.config_hash}")
    _expand_companies(settings, store, scan)

    # 1) SOURCE ---------------------------------------------------------------------------
    ctx = SourceContext(settings, fetcher, runlog)
    docs = {}
    for name, cfg in settings.sources.sources.items():
        if not cfg.get("enabled", True) or (scan.sources and name not in scan.sources):
            continue
        cls = REGISTRY.get(name)
        if not cls:
            runlog.warn("pipeline", "unknown_source", name)
            continue
        conn = cls(cfg, ctx)
        ok, why = conn.available()
        if not ok:
            runlog.info(name, "skipped", why)
            continue
        n0 = len(docs)
        try:
            for d in conn.collect(scan):
                docs.setdefault(d.id, d)
                if scan.max_docs and len(docs) >= scan.max_docs:
                    break
        except Exception as e:
            runlog.error(name, "connector_failed", repr(e))
        runlog.info(name, "done", f"{len(docs) - n0} documents")
        runlog.flush()
        if scan.max_docs and len(docs) >= scan.max_docs:
            break
    for d in docs.values():
        h = hashlib.sha256((d.title + "\n" + d.text).encode()).hexdigest()[:16]
        store.upsert_document(d, h, runlog.run_id)
    runlog.incr(docs_relevant=len(docs))
    runlog.info("pipeline", "sourced", f"{len(docs)} documents kept for detection")

    # 2) RESOLVE (first pass, from the source's own employer name) ------------------------
    resolver = Resolver(settings, store)
    doc_company = {}
    for d in docs.values():
        cid, method = resolver.resolve(d)
        doc_company[d.id] = cid
        store.set_document_company(d.id, cid)
        if cid is None:
            runlog.info("resolve", "dropped", f"{d.id}: {method}")

    # 3) EXTRACT --------------------------------------------------------------------------
    detector = Detector(settings, llm)
    llm_tag = "llm" if llm.enabled else "kw"
    todo = []
    for d in docs.values():
        row = store.query("SELECT content_hash FROM documents WHERE id=?", (d.id,))
        key = hashlib.sha256(f"{row[0]['content_hash']}|{settings.config_hash}|{llm_tag}".encode()).hexdigest()[:16]
        if store.classified_hash(d.id) != key or refresh:
            todo.append((d, key))
    runlog.info("extract", "start", f"{len(todo)} documents to classify ({len(docs) - len(todo)} unchanged, reused)")

    def work(item):
        d, key = item
        return d, key, detector.detect(d)

    employer_by_doc: dict[str, EmployerInfo] = {}
    with ThreadPoolExecutor(max_workers=max(1, settings.llm.concurrency)) as ex:
        for i, (d, key, res) in enumerate(ex.map(work, todo), 1):
            store.replace_matches(d.id, res.matches, key, runlog.run_id)
            store.add_rejections(runlog.run_id, res.rejections)
            if res.employer:
                store.set_employer_info(d.id, res.employer.model_dump())
                employer_by_doc[d.id] = res.employer
            runlog.incr(matches=len(res.matches), rejections=len(res.rejections), docs_classified=int(res.llm_used))
            if i % 25 == 0:
                runlog.info("extract", "progress", f"{i}/{len(todo)}")
                runlog.flush()

    # 2b) RESOLVE again where the LLM found a staffing agency / real employer -------------
    for doc_id, emp in employer_by_doc.items():
        d = docs[doc_id]
        cid, method = resolver.resolve(d, emp)
        if cid != doc_company.get(doc_id):
            runlog.info("resolve", "re-resolved", f"{doc_id}: {method} -> {cid}")
            doc_company[doc_id] = cid
            store.set_document_company(doc_id, cid)

    # 3b) PATTERN signals across all postings ---------------------------------------------
    all_docs = store.documents()
    all_company = {r["id"]: r["company_id"] for r in store.query("SELECT id, company_id FROM documents")}
    patterns = detect_patterns(settings, all_docs, all_company)
    store.replace_pattern_matches(patterns, runlog.run_id)
    runlog.info("extract", "patterns", f"{len(patterns)} planner-hiring pattern matches")
    # report all matches on this run's documents (newly classified + reused from cache)
    runlog.stats.matches = len(store.matches(list(docs))) if docs else 0

    # 4) COMPANIES + ICP + SCORE -----------------------------------------------------------
    emp_info = store.employer_info()
    doc_by_id = {d.id: d for d in all_docs}
    companies = {}
    for co, posting_countries in build_companies(settings, all_docs, all_company, emp_info):
        co = evaluate_icp(co, settings.icp, posting_countries)
        store.upsert_company(co)
        companies[co.id] = co

    by_company: dict[str, list] = {}
    for m in store.matches():
        cid = all_company.get(m["document_id"])
        if cid:
            by_company.setdefault(cid, []).append((m, doc_by_id[m["document_id"]]))
    scores = []
    for cid, ev in by_company.items():
        s = score_company(settings, cid, ev, icp_status=companies[cid].icp_status if cid in companies else None)
        if s:
            quotes = {}
            for m, _ in sorted(ev, key=lambda x: -x[0]["confidence"]):
                quotes.setdefault(m["signal_id"], m["quote"])
            for line in s.breakdown:  # quote of the exact evidence that set the signal score
                q = next((m["quote"] for m, d in ev if d.id == line.best_document_id and m["signal_id"] == line.signal_id), None)
                if q:
                    quotes[line.signal_id] = q
            if companies[cid].icp_status != "not_icp":
                s = make_handoff(settings, llm, companies[cid], s, doc_by_id, quotes)
            scores.append(s)
    store.save_scores(runlog.run_id, scores)
    tiers = {t: sum(1 for s in scores if s.tier == t and companies[s.company_id].icp_status != "not_icp")
             for t in ("Hot", "Warm", "Watch")}
    runlog.info("score", "done", f"{len(scores)} companies scored; ICP/unverified tiers: {tiers}")

    # 5) OUTPUT -----------------------------------------------------------------------------
    if export:
        paths = write_exports(settings, store, DATA_DIR / "exports")
        runlog.info("output", "exported", ", ".join(str(p) for p in paths.values()))
