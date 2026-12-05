from app.config import load_settings
from app.extract.keyword import KeywordMatcher

KM = KeywordMatcher(load_settings().catalogue.signals)


def ids(text: str) -> set[str]:
    return {c.signal_id for c in KM.find(text)}


def test_direct_examples_from_brief():
    assert "pfep_kanban_implementation" in ids("Lead our Kanban and PFEP rollout across 3 plants.")
    assert "manual_daily_shortage_reports" in ids("Prepare the daily shortage report.")
    assert "emergency_purchases_expediting" in ids("Expedite critical materials.")
    assert "supplier_delay_manual_investigation" in ids("Investigate supplier delays and their impact on orders.")
    assert "inventory_reduction_mandate" in ids("Reduce inventory 20% while keeping on-time delivery.")


def test_negatives_and_false_friends():
    assert "pfep_kanban_implementation" not in ids("Manage the team's Jira kanban board during sprints.")
    assert "emergency_purchases_expediting" not in ids("We will expeditiously produce and ship replacement components.")
    assert "inventory_reduction_mandate" not in ids("Reduce inventory discrepancies through cycle counts.")


def test_quote_is_the_containing_sentence():
    text = "About us. We build rockets.\n- Maintain safety stock levels for 2,000 parts.\n- Other duties."
    c = [x for x in KM.find(text) if x.signal_id == "safety_stock_lead_time_review"][0]
    assert c.sentence == "Maintain safety stock levels for 2,000 parts."


def test_soft_line_wraps_in_filings_stay_in_one_sentence():
    text = "Activities:\n\n-\n\nKanban\nkitting on products with consistent weekly ship quantities\n\n-\n\nDaily\nreview of yields"
    c = [x for x in KM.find(text) if x.signal_id == "pfep_kanban_implementation"][0]
    assert " ".join(c.sentence.split()) == "Kanban kitting on products with consistent weekly ship quantities"
    # bullets and headings in postings still split: next line starts with a capital or a dash
    text2 = "Responsibilities\nMaintain safety stock levels.\n- Expedite parts"
    c2 = [x for x in KM.find(text2) if x.signal_id == "safety_stock_lead_time_review"][0]
    assert c2.sentence == "Maintain safety stock levels."
