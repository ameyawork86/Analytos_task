"""Staffing-agency handling: a posting by an agency is credited to the named client, or dropped."""
from __future__ import annotations

import re

from app.models import Document, EmployerInfo
from app.resolve.normalize import normalize_name

FIRST_PARTY_SOURCES = {"greenhouse", "lever", "ashby", "edgar"}  # the employer's own board / filing


class StaffingFilter:
    def __init__(self, staffing_cfg: dict):
        self.agencies = {normalize_name(a) for a in staffing_cfg.get("agency_names", [])}
        self.phrases = [re.compile(r"\b" + re.escape(p) + r"\b", re.I) for p in staffing_cfg.get("agency_phrases", [])]

    def is_agency_name(self, name: str) -> bool:
        n = normalize_name(name)
        return any(n == a or n.startswith(a + " ") for a in self.agencies)

    def check(self, doc: Document, employer: EmployerInfo | None) -> tuple[bool, str]:
        """Return (is_agency_posting, real_employer_name_or_empty)."""
        if doc.source in FIRST_PARTY_SOURCES:
            return False, ""
        agency = self.is_agency_name(doc.company_raw)
        if employer and employer.is_staffing_agency:
            agency = True
        if not agency and any(p.search(doc.text) for p in self.phrases):
            agency = True
        if not agency:
            return False, ""
        real = (employer.real_employer if employer else "") or ""
        if real and self.is_agency_name(real):
            real = ""
        return True, real
