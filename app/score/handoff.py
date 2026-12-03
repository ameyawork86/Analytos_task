"""Sales hand-off: likely buyer persona and a one-line outreach angle grounded in the evidence."""
from __future__ import annotations

import re

from app.config import Settings
from app.extract.llm import OUTREACH_SCHEMA, LlmClient
from app.models import Company, CompanyScore, Document


def _short(quote: str, words: int = 12) -> str:
    w = quote.split()
    return " ".join(w[:words]) + ("..." if len(w) > words else "")


def template_outreach(settings: Settings, score: CompanyScore, docs: dict[str, Document], quotes: dict[str, str]) -> str:
    top = score.breakdown[0]
    sig = settings.catalogue.by_id()[top.signal_id]
    doc = docs.get(top.best_document_id)
    q = _short(quotes.get(top.signal_id, ""))
    if doc and doc.source_type == "job_posting":
        lead = f'Saw your {doc.title} posting mentions "{q}".'
        if top.signal_id == "planner_hiring_difficulty":
            lead = f"Saw you've been hiring for {doc.title} for a while."
    elif doc and doc.source_type == "filing":
        lead = f'Saw your {doc.meta.get("form", "filing")} calls out "{q}".'
    else:
        lead = f'Saw "{q}".'
    return f"{lead} We help teams like yours {sig.outreach_hook}."


def make_handoff(settings: Settings, llm: LlmClient, company: Company, score: CompanyScore,
                 docs: dict[str, Document], quotes: dict[str, str]) -> CompanyScore:
    sigs = settings.catalogue.by_id()
    personas: list[str] = []
    for line in score.breakdown:
        for p in sigs[line.signal_id].personas:
            if p not in personas:
                personas.append(p)
    score.persona = personas[0] if personas else "VP Supply Chain"
    score.outreach = template_outreach(settings, score, docs, quotes)
    score.outreach_method = "template"

    ocfg = settings.llm.outreach
    if not ocfg.get("enabled", True) or score.tier not in ocfg.get("tiers", ["Hot", "Warm"]):
        return score
    max_words = int(ocfg.get("max_words", 30))
    ev = []
    for line in score.breakdown[:2]:
        d = docs.get(line.best_document_id)
        src = f"{d.source_type.replace('_', ' ')} '{d.title}'" if d else "document"
        ev.append(f"- {line.signal_name} ({src}): \"{quotes.get(line.signal_id, '')}\"")
    system = settings.outreach_prompt_template.replace("{max_words}", str(max_words))
    user = (f"Company: {company.name}\nEvidence:\n" + "\n".join(ev) +
            f"\n\nCandidate personas: {', '.join(personas[:5])}\nStockly angles: " +
            "; ".join(sigs[l.signal_id].outreach_hook for l in score.breakdown[:2]))
    out = llm.call_json(system, user, OUTREACH_SCHEMA, tag=f"outreach:{company.id}")
    if out and out.get("outreach"):
        text = re.sub(r"\s+", " ", out["outreach"]).strip()
        if len(text.split()) <= max_words + 5:
            score.outreach = text
            score.outreach_method = "llm"
            if out.get("persona") in personas:
                score.persona = out["persona"]
    return score
