"""Fast keyword pass for direct mentions. Regexes come from `direct_phrases` in signals.yaml."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import Signal
from app.text import sentence_around


@dataclass
class KeywordCandidate:
    signal_id: str
    sentence: str
    start: int
    pattern: str


class KeywordMatcher:
    def __init__(self, signals: list[Signal], max_per_signal: int = 3):
        self.max_per_signal = max_per_signal
        self.rules = []
        for s in signals:
            if s.detection != "text" or not s.direct_phrases:
                continue
            pats = [re.compile(p, re.I) for p in s.direct_phrases]
            negs = [n.lower() for n in s.negative_phrases]
            self.rules.append((s.id, pats, negs))

    def find(self, text: str) -> list[KeywordCandidate]:
        out: list[KeywordCandidate] = []
        for sid, pats, negs in self.rules:
            seen: set[str] = set()
            found: list[KeywordCandidate] = []
            for p in pats:
                for m in p.finditer(text):
                    sent, off = sentence_around(text, m.start(), m.end())
                    if not sent or sent in seen:
                        continue
                    low = sent.lower()
                    if any(n in low for n in negs):
                        continue
                    seen.add(sent)
                    found.append(KeywordCandidate(sid, sent, off, p.pattern))
                    if len(found) >= self.max_per_signal:
                        break
                if len(found) >= self.max_per_signal:
                    break
            out.extend(found)
        return out
