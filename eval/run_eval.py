"""Evaluate signal detection against the hand-labelled set.

  python -m eval.run_eval                 # current config; uses the LLM if the configured provider key is set (cached afterwards)
  python -m eval.run_eval --keyword-only  # ablation: keyword pass only
  python -m eval.run_eval --split holdout # report on one split (default: every split, holdout first)

Unit of evaluation: (document, signal). A prediction counts only if it passes the verifier and its confidence
is >= scoring.min_confidence (exactly what the scorer counts). Precision/recall are reported separately for
direct and indirect matches; a prediction with the right signal but the wrong match type counts as a miss for
both types and is listed as a type error.
The cross-document pattern signal (planner_hiring_difficulty) is excluded: it cannot be judged from one document.
"""
from __future__ import annotations

import argparse
import json
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.extract.detector import Detector
from app.extract.llm import LlmClient
from app.models import Document, RunStats

HERE = Path(__file__).resolve().parent
EXCLUDED = {"planner_hiring_difficulty"}
SPLIT_ORDER = ["holdout", "test", "dev"]  # cleanest estimate first; "all" is added last


class EvalLog:
    """The slice of RunLog the LLM client uses: counts tokens, cost and failed calls during an evaluation."""

    def __init__(self):
        self.stats = RunStats(run_id="eval", mode="eval", params={}, started_at=datetime.now(timezone.utc))
        self.errors: list[str] = []
        self._lock = threading.Lock()

    def incr(self, **counters: float) -> None:
        with self._lock:
            for k, v in counters.items():
                setattr(self.stats, k, getattr(self.stats, k, 0) + v)

    def warn(self, source: str, event: str, detail: str = "") -> None:
        with self._lock:
            self.errors.append(f"warning {source}/{event}: {detail}")

    def error(self, source: str, event: str, detail: str = "") -> None:
        with self._lock:
            self.errors.append(f"{source}/{event}: {detail}")


def load_docs() -> dict[str, Document]:
    out = {}
    for line in (HERE / "docs.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = Document.model_validate_json(line)
            out[d.id] = d
    return out


def load_labels() -> list[dict]:
    return [json.loads(l) for l in (HERE / "labels.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": f}


def score(per_doc: list[dict], splits: set[str] | None = None) -> dict:
    """Precision/recall per match type over the documents in `splits` (None = all)."""
    counts = {t: Counter() for t in ("direct", "indirect", "any")}
    for d in per_doc:
        if splits and d["split"] not in splits:
            continue
        pred = {k: v[0] for k, v in d["pred"].items()}
        for sid in set(pred) | set(d["gold"]):
            p, g = pred.get(sid), d["gold"].get(sid)
            if p and g:
                counts["any"]["tp"] += 1
                if p == g:
                    counts[g]["tp"] += 1
                else:
                    counts[p]["fp"] += 1
                    counts[g]["fn"] += 1
            elif p:
                counts["any"]["fp"] += 1
                counts[p]["fp"] += 1
            else:
                counts["any"]["fn"] += 1
                counts[g]["fn"] += 1
    return {t: prf(c["tp"], c["fp"], c["fn"]) for t, c in counts.items()}


def evaluate(keyword_only: bool = False, split: str | None = None) -> dict:
    settings = get_settings()
    elog = EvalLog()
    llm = LlmClient(settings, runlog=elog)
    if keyword_only:
        llm.enabled = False
        llm.cache_dir = HERE / "_no_cache"  # never read cached LLM answers in the ablation
    detector = Detector(settings, llm)
    docs = load_docs()
    labels = [l for l in load_labels() if not split or l.get("split") == split]
    min_conf = settings.scoring.min_confidence

    errors, per_doc = [], []
    llm_docs = 0
    workers = 1 if keyword_only else max(1, settings.llm.concurrency)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda lab: detector.detect(docs[lab["doc_id"]]), labels))
    for lab, res in zip(labels, results):
        doc = docs[lab["doc_id"]]
        llm_docs += int(res.llm_used)
        pred = {m.signal_id: m for m in res.matches if m.confidence >= min_conf and m.signal_id not in EXCLUDED}
        gold = {g["signal_id"]: g["match_type"] for g in lab["labels"] if g["signal_id"] not in EXCLUDED}
        for sid in set(pred) | set(gold):
            p, g = pred.get(sid), gold.get(sid)
            if p and g:
                if p.match_type != g:
                    errors.append({"kind": "wrong match type", "split": lab.get("split"), "doc_id": doc.id, "title": doc.title, "company": doc.company_raw,
                                   "signal_id": sid, "gold": g, "pred": p.match_type, "quote": p.quote, "reason": p.reason,
                                   "detector": p.detector, "confidence": p.confidence})
            elif p:
                errors.append({"kind": "false positive", "split": lab.get("split"), "doc_id": doc.id, "title": doc.title, "company": doc.company_raw,
                               "signal_id": sid, "pred": p.match_type, "quote": p.quote, "reason": p.reason,
                               "detector": p.detector, "confidence": p.confidence, "note": lab.get("note", "")})
            else:
                note = next((x.get("note", "") for x in lab["labels"] if x["signal_id"] == sid), "")
                errors.append({"kind": "false negative", "split": lab.get("split"), "doc_id": doc.id, "title": doc.title, "company": doc.company_raw,
                               "signal_id": sid, "gold": g, "note": note})
        per_doc.append({"doc_id": doc.id, "split": lab.get("split", "dev"), "gold": gold, "pred": {k: [v.match_type, v.confidence, v.detector] for k, v in pred.items()}})

    n_neg = sum(1 for l in labels if not [g for g in l["labels"] if g["signal_id"] not in EXCLUDED])
    present = {l.get("split", "dev") for l in labels}
    by_split = {sp: score(per_doc, {sp}) for sp in SPLIT_ORDER + sorted(present - set(SPLIT_ORDER)) if sp in present}
    by_split["all"] = score(per_doc)
    st = elog.stats
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "keyword-only" if keyword_only else ("hybrid (keyword + LLM)" if llm_docs else "keyword-only (no LLM available)"),
        "model": f"{settings.llm.provider}:{settings.llm.model}" if llm_docs else None,
        "split": split or "all",
        "documents": len(labels), "negatives": n_neg, "docs_with_llm": llm_docs,
        "gold_matches": {t: sum(1 for l in labels for g in l["labels"] if g["match_type"] == t and g["signal_id"] not in EXCLUDED)
                         for t in ("direct", "indirect")},
        "metrics": by_split["all"],
        "by_split": by_split,
        "split_sizes": {sp: sum(1 for l in labels if l.get("split", "dev") == sp) for sp in by_split if sp != "all"},
        "llm": {"calls": st.llm_calls, "cache_hits": st.llm_cache_hits, "failed_calls": len(elog.errors),
                "failures": elog.errors[:20], "input_tokens": st.input_tokens, "output_tokens": st.output_tokens,
                "cost_usd": round(st.cost_usd, 4)},
        "errors": errors,
        "per_doc": per_doc,
    }


def fmt(x):
    return "n/a" if x is None else f"{x:.2f}"


def render(results: list[dict]) -> str:
    lines = ["# Evaluation report", ""]
    r0 = results[0]
    lines += [f"Generated {r0['generated_at']} on {r0['documents']} hand-labelled documents "
              f"({r0['negatives']} negatives). Gold matches: {r0['gold_matches']['direct']} direct, "
              f"{r0['gold_matches']['indirect']} indirect. Unit: (document, signal); a prediction counts if it passes the "
              f"quote verifier and has confidence >= scoring.min_confidence.", ""]
    sizes = r0.get("split_sizes") or {}
    if sizes:
        lines += ["Splits: " + ", ".join(f"{k} {v} docs" for k, v in sizes.items()) + ". **holdout** is the headline: those "
                  "documents were picked and labelled after the last tuning round and never used for tuning. **test** was "
                  "meant to be held out, but one prompt revision was written from errors on both dev and test, so it is "
                  "optimistic. **dev** is the tuning set. All labels are first-pass drafts awaiting human review "
                  "(`LABEL_REVIEW.md`).", ""]
    lines += ["| Mode | Split | Type | Precision | Recall | F1 | TP | FP | FN |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in results:
        for sp, met in (r.get("by_split") or {r["split"]: r["metrics"]}).items():
            for t in ("direct", "indirect", "any"):
                m = met[t]
                lines.append(f"| {r['mode']} | {sp} | {t if t != 'any' else 'signal (type ignored)'} | {fmt(m['precision'])} | "
                             f"{fmt(m['recall'])} | {fmt(m['f1'])} | {m['tp']} | {m['fp']} | {m['fn']} |")
    lines.append("")
    for r in results:
        llm = r.get("llm") or {}
        if llm.get("calls") or llm.get("cache_hits"):
            lines += [f"LLM ({r['model']}): {r['docs_with_llm']} of {r['documents']} documents classified (the rest failed the "
                      f"relevance gate), {llm['calls']} new calls, {llm['cache_hits']} cached, {llm['failed_calls']} failed, "
                      f"new-call cost ${llm['cost_usd']:.2f}.", ""]
            lines += [f"- failed: {e}" for e in llm.get("failures", [])]
    fc = HERE / "failure_cases.md"
    if fc.exists():
        lines += [fc.read_text(encoding="utf-8").strip(), ""]
    main = results[-1]
    lines += [f"## All errors ({main['mode']}, {main['split']})", ""]
    for e in main["errors"]:
        q = f' quote: "{e["quote"][:160]}"' if e.get("quote") else ""
        lines.append(f"- **{e['kind']}** · {e.get('split', '')} · `{e['signal_id']}` · {e['company']} / {e['title']}{q}"
                     + (f" — gold {e['gold']}" if e.get("gold") else "") + (f" — pred {e['pred']}" if e.get("pred") else ""))
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keyword-only", action="store_true")
    ap.add_argument("--split", default=None)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    runs = []
    if not a.keyword_only:
        runs.append(evaluate(keyword_only=True, split=a.split))  # ablation baseline, always shown
    runs.append(evaluate(keyword_only=a.keyword_only, split=a.split))
    if a.keyword_only:
        runs = runs[-1:]
    for r in runs:
        for sp, met in (r.get("by_split") or {}).items():
            print(f"{r['mode']:24} {sp:8}", "  ".join(f"{t}: P={fmt(m['precision'])} R={fmt(m['recall'])} ({m['tp']}/{m['fp']}/{m['fn']})"
                                                     for t, m in met.items()))
        if r.get("llm", {}).get("failed_calls"):
            print("  LLM failures:", r["llm"]["failures"])
    if not a.no_write:
        (HERE / "results.json").write_text(json.dumps(runs, indent=2, default=str), encoding="utf-8")
        (HERE / "report.md").write_text(render(runs), encoding="utf-8")
        print("wrote eval/results.json and eval/report.md")


if __name__ == "__main__":
    main()
