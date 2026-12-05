"""Hybrid detection for one document: keyword pass -> relevance gate -> LLM review/classify -> quote verifier."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.config import Settings
from app.extract.keyword import KeywordMatcher
from app.extract.llm import Classifier, LlmClient
from app.extract.verifier import QuoteVerifier, clean_quote
from app.models import Document, EmployerInfo, Match, Rejection


@dataclass
class DetectionResult:
    matches: list[Match] = field(default_factory=list)
    rejections: list[Rejection] = field(default_factory=list)
    employer: EmployerInfo | None = None
    llm_used: bool = False
    relevant: bool = False


class Detector:
    def __init__(self, settings: Settings, llm: LlmClient):
        self.settings = settings
        self.keywords = KeywordMatcher(settings.catalogue.signals)
        self.verifier = QuoteVerifier()
        self.llm = llm
        self.classifier = Classifier(settings, llm)
        rel = settings.catalogue.relevance
        self.title_re = re.compile(rel.title_regex)
        self.terms = [t.lower() for t in rel.text_terms]
        self.kw_conf = settings.scoring.keyword_confidence
        self.valid_ids = set(self.classifier.signal_ids)

    def _hedged(self, doc: Document, sentence: str) -> bool:
        sc = self.settings.scoring
        if doc.source_type == "job_posting":  # postings describe duties; "mitigate supply risks" is not hedging
            return False
        if sc.hedge_regex and re.search(sc.hedge_regex, sentence):
            return True
        return doc.source_type == "filing" and len(sentence.split()) < sc.filing_min_fragment_words

    def is_relevant(self, doc: Document) -> bool:
        if doc.source_type != "job_posting":
            return True  # filings/news were already fetched by signal-specific queries
        if self.settings.catalogue.relevance.title_ok(doc.title):
            return True
        low = doc.text.lower()
        return sum(1 for t in self.terms if t in low) >= 3

    def _verify(self, doc: Document, quote: str, min_words: int | None = None) -> tuple[bool, int, str]:
        """Filing passages (llm_text) are exact substrings of the full text: check them first (fast), then the full text."""
        if doc.llm_text:
            ok, _, why = self.verifier.verify(quote, doc.llm_text, min_words)
            if ok:
                return True, doc.text.find(clean_quote(quote)), "ok"
        return self.verifier.verify(quote, doc.text, min_words)

    def detect(self, doc: Document) -> DetectionResult:
        res = DetectionResult()
        candidates = self.keywords.find(doc.llm_text or doc.text)
        res.relevant = self.is_relevant(doc)
        llm_out = None
        if res.relevant:  # returns a cached response even without an API key; None when nothing is available
            llm_out = self.classifier.classify(doc, [(i, c.signal_id, c.sentence) for i, c in enumerate(candidates)])
        res.llm_used = llm_out is not None

        best: dict[str, Match] = {}

        def offer(m: Match) -> None:
            cur = best.get(m.signal_id)
            if cur is None or m.confidence > cur.confidence:
                best[m.signal_id] = m

        # 1) keyword candidates, reviewed by the LLM when available
        verdicts = {}
        if llm_out:
            verdicts = {int(v["candidate_id"]): v for v in llm_out.get("keyword_review", []) if "candidate_id" in v}
            e = llm_out.get("employer") or {}
            res.employer = EmployerInfo(
                name=e.get("name", ""), is_staffing_agency=bool(e.get("is_staffing_agency")),
                real_employer=e.get("real_employer", ""), is_manufacturer=e.get("is_manufacturer", "unclear"),
            )
        for i, c in enumerate(candidates):
            v = verdicts.get(i)
            rejected = bool(v and v.get("verdict") == "reject")
            if rejected:  # logged as a rejection, and kept below min_confidence so a reviewer can still see it
                res.rejections.append(Rejection(document_id=doc.id, signal_id=c.signal_id, quote=c.sentence,
                                                reason=f"LLM rejected keyword hit: {v.get('reason', '')}", detector="keyword"))
            ok, start, why = self._verify(doc, c.sentence, min_words=2)
            if not ok:
                res.rejections.append(Rejection(document_id=doc.id, signal_id=c.signal_id, quote=c.sentence, reason=why, detector="keyword"))
                continue
            confirmed = bool(v and v.get("verdict") == "confirm")
            if rejected:
                conf = self.kw_conf.get("llm_rejected", 0.3)
                reason = f"LLM rejected keyword hit /{c.pattern}/ (kept for review, not scored): {v.get('reason', '')}"
            elif confirmed:
                conf, reason = self.kw_conf["confirmed"], v.get("reason", "")
            elif self._hedged(doc, c.sentence):
                conf, reason = self.kw_conf.get("unreviewed_hedged", 0.5), f"Keyword match /{c.pattern}/ in hedged or fragmentary text; needs LLM review"
            else:
                conf, reason = self.kw_conf["unreviewed"], f"Keyword match: /{c.pattern}/"
            offer(Match(
                document_id=doc.id, signal_id=c.signal_id, match_type="direct", quote=clean_quote(c.sentence),
                quote_start=start, confidence=conf, reason=reason, detector="keyword", verified=True,
            ))

        # 2) LLM matches (mostly indirect) must pass the verifier
        for m in (llm_out or {}).get("matches", []):
            sid = m.get("signal_id")
            quote = m.get("evidence_quote", "")
            if sid not in self.valid_ids:
                continue
            ok, start, why = self._verify(doc, quote)
            if not ok:
                res.rejections.append(Rejection(document_id=doc.id, signal_id=sid, quote=quote, reason=why, detector="llm"))
                continue
            conf = max(0.0, min(1.0, float(m.get("confidence", 0))))
            offer(Match(
                document_id=doc.id, signal_id=sid, match_type=m.get("match_type", "indirect"), quote=clean_quote(quote),
                quote_start=start, confidence=round(conf, 3), reason=m.get("reason", ""), detector="llm", verified=True,
            ))

        res.matches = list(best.values())
        return res
