"""Explainable company scoring.

  evidence score   s_e = weight(strength) x confidence x 2^(-age_days / half_life(source_type))
  signal score     S_k = max_e s_e x min(1 + per_extra_source x (n_source_types - 1), cap)
  company score    Score = sum of S_k over distinct signals   (breadth beats repetition)

Tiers: Hot needs Score over Very high/High/Medium-high signals >= hot.min_score AND one Very high/High match with
confidence >= anchor_min_confidence (so Conditional/Low signals can never make a company Hot). Warm needs
Score >= warm.min_score or a single Very high match with confidence >= single_very_high_min_confidence whose decayed
evidence score is >= single_very_high_min_score (so one stale mention cannot make a company Warm).
Watch is everything else with at least one counted signal. With hot.require_icp, a company whose ICP status is
not "icp" (unverified) is capped at Warm.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from app.config import Settings
from app.models import CompanyScore, Document, ScoreLine


def decay(age_days: float, half_life: float) -> float:
    return 2 ** (-max(age_days, 0.0) / half_life)


def evidence_date(doc: Document) -> datetime:
    return doc.published_at or doc.fetched_at


def score_company(settings: Settings, company_id: str, evidence: list[tuple[dict, Document]],
                  now: datetime | None = None, icp_status: str | None = None) -> CompanyScore | None:
    """evidence: (match row as dict, its document). Returns None if nothing counts."""
    now = now or datetime.now(timezone.utc)
    sc = settings.scoring
    sigs = settings.catalogue.by_id()
    per_signal: dict[str, list[tuple[float, dict, Document, float, float]]] = defaultdict(list)
    for m, d in evidence:
        s = sigs.get(m["signal_id"])
        if not s or not m.get("verified") or m["confidence"] < sc.min_confidence:
            continue
        age = (now - evidence_date(d)).total_seconds() / 86400
        dec = decay(age, sc.half_life(d.source_type))
        per_signal[s.id].append((s.weight * m["confidence"] * dec, m, d, age, dec))
    if not per_signal:
        return None

    lines: list[ScoreLine] = []
    hot_cfg, warm_cfg = sc.tiers.hot, sc.tiers.warm
    per_extra = sc.source_diversity.get("per_extra_source", 0.25)
    cap = sc.source_diversity.get("cap", 1.5)
    for sid, items in per_signal.items():
        s = sigs[sid]
        best = max(items, key=lambda x: x[0])
        types = sorted({d.source_type for _, _, d, _, _ in items})
        boost = min(1 + per_extra * (len(types) - 1), cap)
        lines.append(ScoreLine(
            signal_id=sid, signal_name=s.name, strength=s.strength, weight=s.weight,
            confidence=round(best[1]["confidence"], 3), age_days=round(best[3], 1), decay=round(best[4], 3),
            source_types=types, source_boost=round(boost, 3), signal_score=round(best[0] * boost, 3),
            counts_for_hot=s.strength in hot_cfg.eligible_strengths, best_document_id=best[2].id,
        ))
    lines.sort(key=lambda l: l.signal_score, reverse=True)
    total = round(sum(l.signal_score for l in lines), 3)
    hot_score = round(sum(l.signal_score for l in lines if l.counts_for_hot), 3)

    anchors = [m for items in per_signal.values() for _, m, _, _, _ in items
               if sigs[m["signal_id"]].strength in hot_cfg.anchor_strengths and m["confidence"] >= hot_cfg.anchor_min_confidence]
    single_vh = any(m["confidence"] >= warm_cfg.single_very_high_min_confidence and ev_score >= warm_cfg.single_very_high_min_score
                    for items in per_signal.values() for ev_score, m, _, _, _ in items
                    if sigs[m["signal_id"]].strength == "Very high")
    if hot_score >= hot_cfg.min_score and anchors and not (hot_cfg.require_icp and icp_status not in (None, "icp")):
        tier = "Hot"
    elif total >= warm_cfg.min_score or single_vh:
        tier = "Warm"
    else:
        tier = "Watch"
    last_seen = max(evidence_date(d) for items in per_signal.values() for _, _, d, _, _ in items)
    return CompanyScore(company_id=company_id, score=total, hot_eligible_score=hot_score, tier=tier,
                        breakdown=lines, last_seen=last_seen)
