"""Company-name normalisation: "ACME Mfg. Inc." and "Acme Manufacturing" -> "acme manufacturing"."""
from __future__ import annotations

import re
import unicodedata

ABBREV = {
    "mfg": "manufacturing", "mfrs": "manufacturers", "mfr": "manufacturer", "manuf": "manufacturing",
    "intl": "international", "int'l": "international", "tech": "technologies", "techs": "technologies",
    "technology": "technologies", "sys": "systems", "inds": "industries", "ind": "industries",
    "bros": "brothers", "natl": "national", "&": "and", "svcs": "services", "eng": "engineering",
}
SUFFIXES = {
    "inc", "incorporated", "llc", "l.l.c", "ltd", "limited", "corp", "corporation", "co", "company", "plc",
    "lp", "llp", "gmbh", "ag", "sa", "nv", "bv", "pbc", "holdings", "holding", "the", "usa", "us", "group",
}
GENERIC = {"manufacturing", "industries", "technologies", "systems", "international", "products", "solutions",
           "enterprises", "and"}


def normalize_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s)              # "(CIK 000...)" / "(NASDAQ: X)"
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    tokens = [ABBREV.get(t, t) for t in s.split()]
    while tokens and tokens[-1] in SUFFIXES:     # strip trailing legal suffixes
        tokens.pop()
    tokens = [t for t in tokens if t != "the"]
    return " ".join(tokens).strip()


def core_name(normalized: str) -> str:
    """Name without generic industry words, for fuzzy comparison ("acme manufacturing" -> "acme")."""
    toks = [t for t in normalized.split() if t not in GENERIC]
    return " ".join(toks) or normalized


def slug(normalized: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")


def pretty_name(raw: str) -> str:
    """EDGAR names are upper case ("VELO3D, INC."): title-case them for display."""
    keep = {"LLC", "USA", "PLC", "II", "III", "IV", "AG", "NV"}
    if raw and raw.isupper():
        return " ".join(w if w.strip(".,") in keep else w.capitalize() for w in raw.split())
    return raw
