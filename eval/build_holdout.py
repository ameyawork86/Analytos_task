"""Add a held-out set to the evaluation: documents never seen while tuning prompts, phrases or settings.

The dev/test documents were both looked at while the prompt was tuned (see README), so test is no longer a clean
estimate. This script appends fresh documents from the latest scan to eval/docs.jsonl, written to
eval/holdout_candidates.jsonl first so they can be labelled from the text alone, before any classifier output for
them is looked at. Labels go into eval/labels.jsonl with "split": "holdout". Existing documents are never changed.

Stratified like build_snapshot.py: supply-chain postings with and without a keyword hit, filing passages, and
negatives (non-supply-chain roles at manufacturers and postings from non-manufacturers) from the raw board cache.

  python -m eval.build_holdout            # writes eval/holdout_candidates.jsonl (does not touch docs.jsonl)
  python -m eval.build_holdout --commit   # appends the candidates to eval/docs.jsonl
"""
from __future__ import annotations

import argparse
import random
import re
from pathlib import Path

from app.config import get_settings
from app.extract.keyword import KeywordMatcher
from app.models import Document
from app.sources.base import parse_dt
from app.store.db import Store
from app.text import html_to_text
from eval.build_snapshot import raw_board_postings

HERE = Path(__file__).resolve().parent
CANDIDATES = HERE / "holdout_candidates.jsonl"

# Companies whose classifier output (quotes, signals) was read during the Hot-list spot check of the sample run.
# Their postings are excluded from the supply-chain strata so the labeller has not seen what the model said about them.
# (Negatives come from the raw board cache, which the classifier never processed, so they are not affected.)
SEEN_COMPANIES = {"flyzipline", "zipline", "rocketlab", "formlabs", "divergent", "vast", "relativity", "figureai",
                  "skydio", "formenergy", "saronic", "ursamajor", "redwoodmaterials", "chargepoint"}


def existing_ids() -> set[str]:
    ids = set()
    for line in (HERE / "docs.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            ids.add(Document.model_validate_json(line).id)
    return ids


def build(seed: int = 2026) -> list[Document]:
    rnd = random.Random(seed)
    s = get_settings()
    km = KeywordMatcher(s.catalogue.signals)
    seen_ids = existing_ids()
    docs = [d for d in Store().documents() if d.id not in seen_ids]
    jobs = [d for d in docs if d.source_type == "job_posting" and d.company_key not in SEEN_COMPANIES]
    filings = [d for d in docs if d.source_type == "filing" and d.llm_text and "chargepoint" not in d.company_raw.lower()]

    def one_per_company(pool: list[Document], n: int, taken: set[str]) -> list[Document]:
        pool = pool[:]
        rnd.shuffle(pool)
        out = []
        for d in pool:
            if d.company_key in taken:
                continue
            taken.add(d.company_key)
            out.append(d)
            if len(out) == n:
                break
        return out

    taken: set[str] = set()
    with_kw = one_per_company([d for d in jobs if km.find(d.text)], 6, taken)
    without_kw = one_per_company([d for d in jobs if not km.find(d.text)], 5, taken)
    fil = one_per_company(filings, 3, set())
    fil = [d.model_copy(update={"text": d.llm_text, "llm_text": ""}) for d in fil]  # label the passages the LLM reads

    negatives = []
    for board, n, title_filter in [("kalshi", 1, None), ("olipop", 1, "brand|marketing|finance|people|design|sales"),
                                   ("divergent", 1, "engineer|technician|machinist"),
                                   ("figureai", 1, "engineer|technician")]:
        pool = raw_board_postings(board)
        pool = [j for j in pool if f"greenhouse:{board}:{j['id']}" not in seen_ids]
        if title_filter:
            pool = [j for j in pool if re.search(title_filter, j.get("title", ""), re.I)
                    and not s.catalogue.relevance.title_ok(j["title"])]
        rnd.shuffle(pool)
        for j in pool[:n]:
            negatives.append(Document(
                id=f"greenhouse:{board}:{j['id']}", source="greenhouse", source_type="job_posting",
                url=j.get("absolute_url", ""), title=j["title"], company_raw=j.get("company_name") or board,
                company_key=board, location=(j.get("location") or {}).get("name", ""),
                published_at=parse_dt(j.get("first_published")), fetched_at=parse_dt(j.get("updated_at")),
                text=f"{j['title']}\n\n{html_to_text(j.get('content') or '')}",
            ))
    return with_kw + without_kw + fil + negatives


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", action="store_true", help="append holdout_candidates.jsonl to docs.jsonl")
    a = ap.parse_args()
    if a.commit:
        new = [l for l in CANDIDATES.read_text(encoding="utf-8").splitlines() if l.strip()]
        have = existing_ids()
        new = [l for l in new if Document.model_validate_json(l).id not in have]
        with (HERE / "docs.jsonl").open("a", encoding="utf-8") as f:
            f.write("\n".join(new) + "\n")
        print(f"appended {len(new)} documents to eval/docs.jsonl")
        return
    docs = build()
    CANDIDATES.write_text("\n".join(d.model_dump_json() for d in docs) + "\n", encoding="utf-8")
    print(f"wrote {len(docs)} candidates to {CANDIDATES.name}")


if __name__ == "__main__":
    main()
