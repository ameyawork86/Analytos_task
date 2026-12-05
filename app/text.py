"""Text helpers: HTML to plain text, sentence splitting, US-location detection."""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "section", "td", "th"}


class _Stripper(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in _BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)


def html_to_text(raw: str) -> str:
    """Convert HTML (possibly entity-escaped, as Greenhouse returns it) to readable plain text."""
    if not raw:
        return ""
    if "&lt;" in raw and "<" not in raw[:200]:
        raw = html.unescape(raw)
    p = _Stripper()
    p.feed(raw)
    text = "".join(p.out).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_SENT_END = re.compile(r"(?<=[.!?;])\s+(?=[A-Z(\"'])|\n+")


def _hard_newline(text: str, i: int) -> bool:
    """A newline ends a sentence unless it is a soft wrap: a single newline, not after sentence punctuation,
    followed by a lowercase word. SEC filings wrap lines mid-sentence ("Kanban\\nkitting on products ...")."""
    if text[i + 1 : i + 2] == "\n" or (i > 0 and text[i - 1] == "\n"):
        return True
    prev = text[:i].rstrip(" \t")[-1:]
    nxt = text[i + 1 : i + 2]
    return not (nxt.islower() and prev not in (".", "!", "?", ";", ":", ""))


def _rfind_hard_newline(text: str, before: int) -> int:
    i = text.rfind("\n", 0, before)
    while i != -1 and not _hard_newline(text, i):
        i = text.rfind("\n", 0, i)
    return i


def _find_hard_newline(text: str, after: int) -> int:
    i = text.find("\n", after)
    while i != -1 and not _hard_newline(text, i):
        i = text.find("\n", i + 1)
    return i


def sentence_around(text: str, start: int, end: int, max_len: int = 400) -> tuple[str, int]:
    """Return the sentence/bullet containing text[start:end] and its start offset."""
    left = max(_rfind_hard_newline(text, start), max(text.rfind(". ", 0, start), text.rfind("; ", 0, start)) + 1)
    s = left + 1 if left >= 0 and text[left : left + 1] in ("\n", " ") else max(left, 0)
    s = max(s, 0)
    candidates = [i for i in (_find_hard_newline(text, end), text.find(". ", end), text.find("; ", end)) if i != -1]
    e = min(candidates) + 1 if candidates else len(text)
    sent = text[s:e].strip()
    if sent.startswith("- "):
        sent = sent[2:]
    if len(sent) > max_len:  # very long run-on line: trim around the hit, on word boundaries
        a = max(start - max_len // 2, s)
        b = min(a + max_len, e)
        a = text.find(" ", a) + 1 if a > s else a
        b = text.rfind(" ", a, b) if b < e else b
        sent = text[a:b].strip()
    off = text.find(sent, max(0, s - 2))
    return sent, off


US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}
REGIONS = {
    "midwest": ["IL", "IN", "IA", "KS", "MI", "MN", "MO", "NE", "ND", "OH", "SD", "WI"],
    "northeast": ["CT", "ME", "MA", "NH", "RI", "VT", "NJ", "NY", "PA"],
    "south": ["AL", "AR", "DE", "DC", "FL", "GA", "KY", "LA", "MD", "MS", "NC", "OK", "SC", "TN", "TX", "VA", "WV"],
    "west": ["AK", "AZ", "CA", "CO", "HI", "ID", "MT", "NV", "NM", "OR", "UT", "WA", "WY"],
}
_STATE_RE = re.compile(r"(?:,\s*|\b)(" + "|".join(US_STATES) + r")\b")
_STATE_NAME_RE = re.compile(r"\b(" + "|".join(re.escape(n) for n in US_STATES.values()) + r")\b", re.I)


def detect_states(location: str) -> set[str]:
    found = {m.group(1) for m in _STATE_RE.finditer(location or "")}
    name_to_code = {v.lower(): k for k, v in US_STATES.items()}
    found |= {name_to_code[m.group(1).lower()] for m in _STATE_NAME_RE.finditer(location or "")}
    return found


def detect_country(location: str, hint: str = "") -> str:
    hint = (hint or "").strip().upper()
    if hint in ("US", "USA", "UNITED STATES"):
        return "US"
    loc = location or ""
    if re.search(r"united states|\bUSA\b|\bU\.S\.|\bUS\b|remote\s*[-(,]?\s*us", loc, re.I):
        return "US"
    if detect_states(loc):
        return "US"
    if hint:
        return hint
    return ""


def in_region(location: str, region: str) -> bool:
    if not region:
        return True
    r = region.strip().lower()
    states = detect_states(location)
    if r in REGIONS:
        return bool(states & set(REGIONS[r]))
    if r.upper() in US_STATES:
        return r.upper() in states
    return r in (location or "").lower()
