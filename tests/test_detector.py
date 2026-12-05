"""Detector merge logic with a fake LLM (no network)."""
from datetime import datetime, timezone

from app.config import load_settings
from app.extract.detector import Detector
from app.extract.llm import LlmClient, classifier_schema
from app.models import Document

TEXT = """Material Planner

- Log incoming work requests into the Kanban system on the same day.
- Expedite critical materials with suppliers.
- Own the morning hot list of short parts for production.
"""


class FakeLlm(LlmClient):
    def __init__(self, settings, reply):
        super().__init__(settings, runlog=None)
        self.enabled = True
        self.reply = reply

    def call_json(self, system, user, schema, tag):
        assert "Keyword candidates" in user and "<document>" in user
        return self.reply


def doc() -> Document:
    return Document(id="t:1", source="greenhouse", source_type="job_posting", url="u", title="Material Planner",
                    company_raw="Acme", fetched_at=datetime.now(timezone.utc), text=TEXT)


def test_llm_confirms_rejects_and_adds_indirect_with_verified_quotes():
    s = load_settings()
    det = Detector(s, FakeLlm(s, None))
    cands = det.keywords.find(TEXT)
    ids = {c.signal_id: i for i, c in enumerate(cands)}
    assert {"pfep_kanban_implementation", "emergency_purchases_expediting"} <= set(ids)
    reply = {
        "employer": {"name": "Acme", "is_staffing_agency": False, "real_employer": "", "is_manufacturer": "yes"},
        "keyword_review": [
            {"candidate_id": ids["pfep_kanban_implementation"], "verdict": "reject", "reason": "work-request board, not replenishment"},
            {"candidate_id": ids["emergency_purchases_expediting"], "verdict": "confirm", "reason": "expediting materials"},
        ],
        "matches": [
            {"signal_id": "manual_daily_shortage_reports", "match_type": "indirect",
             "evidence_quote": "Own the morning hot list of short parts for production.", "confidence": 0.85,
             "reason": "A morning hot list of short parts is a manual shortage report."},
            {"signal_id": "material_shortages_disrupt_production", "match_type": "indirect",
             "evidence_quote": "Shortages regularly stop our assembly line.", "confidence": 0.9, "reason": "invented"},
        ],
    }
    det = Detector(s, FakeLlm(s, reply))
    res = det.detect(doc())
    got = {m.signal_id: m for m in res.matches}
    kept = got["pfep_kanban_implementation"]                           # LLM-rejected keyword hit: kept for review, never scored
    assert kept.confidence == s.scoring.keyword_confidence["llm_rejected"] < s.scoring.min_confidence
    assert "kept for review" in kept.reason and "work-request board" in kept.reason
    assert got["emergency_purchases_expediting"].confidence == s.scoring.keyword_confidence["confirmed"]
    assert got["manual_daily_shortage_reports"].match_type == "indirect"
    assert "material_shortages_disrupt_production" not in got          # invented quote rejected by the verifier
    reasons = {r.signal_id: r.reason for r in res.rejections}
    assert "not found" in reasons["material_shortages_disrupt_production"]
    assert "LLM rejected" in reasons["pfep_kanban_implementation"]
    assert res.employer.is_manufacturer == "yes"


def test_schema_is_strict():
    sch = classifier_schema(["a", "b"])
    assert sch["additionalProperties"] is False
    item = sch["properties"]["matches"]["items"]
    assert item["properties"]["signal_id"]["enum"] == ["a", "b"] and item["additionalProperties"] is False
