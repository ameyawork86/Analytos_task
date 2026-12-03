"""No quote, no signal.

A match survives only if its evidence quote appears word for word in the source text. Before comparing we
normalise only what does not change the words: Unicode compatibility forms, curly quotes, dash variants,
non-breaking spaces, runs of whitespace/newlines, and letter case. Paraphrases, stitched fragments and
ellipses fail.
"""
from __future__ import annotations

import re
import unicodedata

_TRANS = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-",
    " ": " ", " ": " ", " ": " ", "​": "",
    "•": " ", "·": " ",
})


def _norm_char(ch: str) -> str:
    return unicodedata.normalize("NFKC", ch).translate(_TRANS).lower()


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each normalised char, the index of the source char it came from."""
    out: list[str] = []
    idx: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        n = _norm_char(ch)
        for c in n:
            if c.isspace():
                if prev_space:
                    continue
                c = " "
                prev_space = True
            else:
                prev_space = False
            out.append(c)
            idx.append(i)
    while out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def normalize(text: str) -> str:
    return normalize_with_map(text)[0]


def clean_quote(quote: str) -> str:
    q = (quote or "").strip()
    q = re.sub(r'^[\s"\'“”‘’\-•*]+', "", q)
    q = re.sub(r'[\s"\'“”‘’]+$', "", q)
    return q.strip()


class QuoteVerifier:
    def __init__(self, min_words: int = 3, max_words: int = 80):
        self.min_words = min_words
        self.max_words = max_words
        self._cache: dict[int, tuple[str, list[int]]] = {}

    def verify(self, quote: str, text: str, min_words: int | None = None) -> tuple[bool, int, str]:
        """Return (ok, start offset in the original text, reason)."""
        q = clean_quote(quote)
        if not q:
            return False, -1, "empty quote"
        if "..." in q or "…" in q or "[...]" in q:
            return False, -1, "quote contains an ellipsis (stitched or shortened)"
        nwords = len(q.split())
        if nwords < (self.min_words if min_words is None else min_words):
            return False, -1, f"quote too short ({nwords} words)"
        if nwords > self.max_words:
            return False, -1, f"quote too long ({nwords} words)"
        key = hash(text)
        if key not in self._cache:
            if len(self._cache) > 64:
                self._cache.clear()
            self._cache[key] = normalize_with_map(text)
        nt, idx = self._cache[key]
        nq = normalize(q)
        pos = nt.find(nq)
        if pos == -1:
            return False, -1, "quote not found word for word in source"
        return True, idx[pos], "ok"
