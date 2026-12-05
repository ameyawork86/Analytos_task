from datetime import datetime, timedelta, timezone

import pytest

from app.config import load_settings
from app.models import Document
from app.score.scorer import score_company

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
S = load_settings()


def doc(i: str, days_old: float, source_type: str = "job_posting") -> Document:
    return Document(id=i, source="t", source_type=source_type, url="u", title="t", company_raw="c",
                    published_at=NOW - timedelta(days=days_old), fetched_at=NOW, text="t")


def match(doc_id: str, sid: str, conf: float) -> dict:
    return {"document_id": doc_id, "signal_id": sid, "confidence": conf, "verified": 1, "quote": "q", "match_type": "direct"}


def test_prd_worked_example_is_hot():
    # Very high direct (0.95, fresh) = 4.75 ; High indirect (0.8, 30 days) = 4 x 0.8 x 2^(-30/90) = 2.54 -> 7.29 Hot
    d1, d2 = doc("a", 0), doc("b", 30)
    s = score_company(S, "co", [(match("a", "pfep_kanban_implementation", 0.95), d1),
                                (match("b", "manual_daily_shortage_reports", 0.8), d2)], now=NOW)
    assert s.score == pytest.approx(7.29, abs=0.01)
    assert s.tier == "Hot"


def test_each_alone_is_warm():
    s = score_company(S, "co", [(match("a", "pfep_kanban_implementation", 0.95), doc("a", 0))], now=NOW)
    assert s.tier == "Warm"


def test_breadth_beats_repetition():
    same = [(match(f"d{i}", "emergency_purchases_expediting", 0.9), doc(f"d{i}", 0)) for i in range(5)]
    broad = [(match("e1", "emergency_purchases_expediting", 0.9), doc("e1", 0)),
             (match("e2", "manual_daily_shortage_reports", 0.9), doc("e2", 0))]
    assert score_company(S, "a", broad, now=NOW).score > score_company(S, "b", same, now=NOW).score


def test_source_diversity_boost():
    one = score_company(S, "a", [(match("j", "inventory_reduction_mandate", 0.9), doc("j", 0))], now=NOW)
    two = score_company(S, "b", [(match("j", "inventory_reduction_mandate", 0.9), doc("j", 0)),
                                 (match("f", "inventory_reduction_mandate", 0.9), doc("f", 0, "filing"))], now=NOW)
    assert two.score == pytest.approx(one.score * 1.25, rel=1e-3)


def test_conditional_and_low_never_hot():
    ev = [(match(f"d{i}", sid, 1.0), doc(f"d{i}", 0, st))
          for i, (sid, st) in enumerate([("erp_modernization", "job_posting"), ("erp_modernization", "filing"),
                                         ("corporate_ai_initiative", "news"), ("corporate_ai_initiative", "filing")])]
    s = score_company(S, "co", ev, now=NOW)
    assert s.tier == "Watch" and s.hot_eligible_score == 0


def test_low_confidence_matches_do_not_count():
    assert score_company(S, "co", [(match("a", "pfep_kanban_implementation", 0.5), doc("a", 0))], now=NOW) is None


def test_recency_decay():
    fresh = score_company(S, "a", [(match("a", "pfep_kanban_implementation", 0.9), doc("a", 0))], now=NOW)
    old = score_company(S, "b", [(match("b", "pfep_kanban_implementation", 0.9), doc("b", 90))], now=NOW)
    assert old.score == pytest.approx(fresh.score / 2, rel=1e-3)


def test_unverified_company_caps_at_warm():
    ev = [(match("a", "pfep_kanban_implementation", 0.95), doc("a", 0)),
          (match("b", "manual_daily_shortage_reports", 0.8), doc("b", 30))]
    assert score_company(S, "co", ev, now=NOW, icp_status="icp").tier == "Hot"
    capped = score_company(S, "co", ev, now=NOW, icp_status="unverified")
    assert capped.tier == "Warm" and capped.score == pytest.approx(7.29, abs=0.01)  # score unchanged, only the tier


def test_single_stale_very_high_mention_is_watch_not_warm():
    fresh = score_company(S, "a", [(match("a", "inventory_reduction_mandate", 0.9), doc("a", 30, "filing"))], now=NOW)
    stale = score_company(S, "b", [(match("b", "inventory_reduction_mandate", 0.9), doc("b", 400, "filing"))], now=NOW)
    assert fresh.tier == "Warm"   # 5 x 0.9 x 2^(-30/180) = 4.0
    assert stale.tier == "Watch"  # 5 x 0.9 x 2^(-400/180) = 0.96: still listed, but not Warm
