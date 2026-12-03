"""Command line entry point.

  python -m app.cli scan                         # everything configured
  python -m app.cli scan --query "material planner" --region midwest
  python -m app.cli scan --companies "Formlabs,velo3d.com"
  python -m app.cli lookup formlabs.com          # single-company lookup
  python -m app.cli scan --offline               # replay from the raw cache, no network
  python -m app.cli export --out data/exports --prefix sample_run
  python -m app.cli refresh                      # daily mode: report only evidence first seen in this run
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from app.config import DATA_DIR, get_settings
from app.output.export import drilldown, write_exports
from app.pipeline import run_scan
from app.sources import ScanRequest
from app.store.db import Store


def _scan_args(p):
    p.add_argument("--query", default="")
    p.add_argument("--region", default="")
    p.add_argument("--companies", default="", help="comma-separated names or domains")
    p.add_argument("--sources", default="", help="comma-separated connector names")
    p.add_argument("--max-docs", type=int, default=None)
    p.add_argument("--offline", action="store_true", help="use cached raw responses only")
    p.add_argument("--refresh", action="store_true", help="ignore caches and re-classify")


def _req(a) -> ScanRequest:
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
    return ScanRequest(query=a.query, region=a.region, companies=split(a.companies), sources=split(a.sources),
                       max_docs=a.max_docs)


def _print_stats(stats) -> None:
    keys = ["run_id", "status", "llm_mode", "sources_hit", "docs_fetched", "docs_relevant", "docs_classified",
            "matches", "rejections", "errors", "retries", "http_requests", "cache_hits", "llm_calls",
            "llm_cache_hits", "input_tokens", "output_tokens", "cost_usd", "message"]
    d = stats.model_dump()
    print(json.dumps({k: d[k] for k in keys}, indent=2, default=str))


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser(prog="signal-radar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    _scan_args(sub.add_parser("scan", help="run a scan"))
    lk = sub.add_parser("lookup", help="single-company lookup by domain or name")
    lk.add_argument("company")
    lk.add_argument("--offline", action="store_true")
    ex = sub.add_parser("export", help="write CSV/JSON exports of the current results")
    ex.add_argument("--out", default=str(DATA_DIR / "exports"))
    ex.add_argument("--prefix", default="latest")
    ex.add_argument("--include-non-icp", action="store_true")
    rf = sub.add_parser("refresh", help="scheduled daily refresh; prints only new evidence")
    rf.add_argument("--offline", action="store_true")
    a = ap.parse_args(argv)

    store = Store()
    settings = get_settings()
    if a.cmd == "scan":
        _print_stats(run_scan(_req(a), offline=a.offline, refresh=a.refresh, store=store))
    elif a.cmd == "lookup":
        stats = run_scan(ScanRequest(companies=[a.company]), mode="lookup", offline=a.offline, store=store)
        _print_stats(stats)
        target = a.company.lower()
        for co in store.companies():
            if target in (co.domain or "").lower() or target in co.name.lower() or target == co.id:
                print(f"\n== {co.name} ({co.domain}) icp={co.icp_status} {co.icp_flags}")
                for r in drilldown(settings, store, co.id):
                    print(f"  [{r['strength']}] {r['signal']} ({r['match_type']}, {r['confidence']}) "
                          f"\"{r['evidence_quote'][:140]}\" <{r['source_url']}>")
    elif a.cmd == "export":
        for k, p in write_exports(settings, store, Path(a.out), a.prefix, a.include_non_icp).items():
            print(f"{k}: {p}")
    elif a.cmd == "refresh":
        stats = run_scan(ScanRequest(), mode="scheduled", offline=a.offline, store=store)
        _print_stats(stats)
        new = store.query(
            "SELECT m.signal_id, m.quote, d.company_id, d.url FROM matches m JOIN documents d ON d.id=m.document_id "
            "WHERE m.first_seen_run=?", (stats.run_id,))
        print(f"\n{len(new)} new evidence rows in this run")
        for r in new:
            print(f"  {r['company_id']}: {r['signal_id']} \"{r['quote'][:120]}\" <{r['url']}>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
