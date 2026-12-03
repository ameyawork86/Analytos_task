"""Freeze a sample of documents into eval/docs.jsonl for hand labelling.

Selection is stratified so recall is not only measured on keyword-friendly text:
  - supply-chain postings WITH a keyword hit and WITHOUT one (indirect signals hide in the latter)
  - filing passages (the text the LLM sees; labels are made on that same text)
  - negatives: non-manufacturing employers and non-supply-chain roles at manufacturers, taken from the raw board cache
Run once; labels then live in eval/labels.jsonl and the snapshot never changes.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from app.config import DATA_DIR, get_settings
from app.extract.keyword import KeywordMatcher
from app.models import Document
from app.sources.base import parse_dt
from app.store.db import Store
from app.text import html_to_text

HERE = Path(__file__).resolve().parent
random.seed(7)


def raw_board_postings(board: str) -> list[dict]:
    for p in (DATA_DIR / "raw" / "greenhouse").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        if f"/boards/{board}/jobs" in d["url"]:
            return d["payload"].get("jobs", [])
    return []


def main() -> None:
    s = get_settings()
    km = KeywordMatcher(s.catalogue.signals)
    store = Store()
    docs = store.documents()
    jobs = [d for d in docs if d.source_type == "job_posting" and d.company_key not in ("kalshi", "nuro", "fervoenergy")]
    with_kw = [d for d in jobs if km.find(d.text)]
    without_kw = [d for d in jobs if not km.find(d.text)]
    filings = [d for d in docs if d.source_type == "filing"]

    def one_per_company(pool, n):
        random.shuffle(pool)
        seen, out = set(), []
        for d in pool:
            if d.company_key in seen:
                continue
            seen.add(d.company_key)
            out.append(d)
            if len(out) == n:
                break
        return out

    picked = one_per_company(with_kw, 16) + one_per_company(without_kw, 8) + one_per_company(filings, 8)

    # negatives from the raw cache: non-manufacturers and non-supply-chain roles at manufacturers
    negatives = []
    for board, n, title_filter in [("kalshi", 3, None), ("nuro", 2, None), ("fervoenergy", 1, None),
                                   ("formlabs", 2, "production specialist|technician|engineer"),
                                   ("rocketlab", 2, "engineer|technician"), ("zipline", 1, "engineer")]:
        import re
        pool = raw_board_postings(board if board != "zipline" else "flyzipline")
        if title_filter:
            pool = [j for j in pool if re.search(title_filter, j.get("title", ""), re.I) and not s.catalogue.relevance.title_ok(j["title"])]
        random.shuffle(pool)
        for j in pool[:n]:
            negatives.append(Document(
                id=f"greenhouse:{board}:{j['id']}", source="greenhouse", source_type="job_posting",
                url=j.get("absolute_url", ""), title=j["title"], company_raw=j.get("company_name") or board,
                company_key=board, location=(j.get("location") or {}).get("name", ""),
                published_at=parse_dt(j.get("first_published")), fetched_at=parse_dt(j.get("updated_at")),
                text=f"{j['title']}\n\n{html_to_text(j.get('content') or '')}",
            ))

    out = []
    for d in picked + negatives:
        if d.source_type == "filing":  # label exactly the passages the LLM reads
            d = d.model_copy(update={"text": d.llm_text, "llm_text": ""})
        out.append(d)
    (HERE / "docs.jsonl").write_text("\n".join(d.model_dump_json() for d in out) + "\n", encoding="utf-8")
    print(f"wrote {len(out)} documents: {len(picked)} candidates + {len(negatives)} negatives")


if __name__ == "__main__":
    main()
