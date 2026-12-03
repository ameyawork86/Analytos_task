from app.extract.verifier import QuoteVerifier

TEXT = """Material Planner

What you'll do:
- Own the morning hot list of short parts for production.
- Chase past‑due POs and tell production which jobs will slip.
We’re growing   fast.
"""


def test_exact_quote_passes():
    ok, start, _ = QuoteVerifier().verify("Own the morning hot list of short parts for production", TEXT)
    assert ok and TEXT[start:].startswith("Own the morning")


def test_curly_quotes_dashes_and_whitespace_are_normalised():
    v = QuoteVerifier()
    assert v.verify("Chase past-due POs and tell production which jobs will slip.", TEXT)[0]
    assert v.verify("We're growing fast.", TEXT)[0]


def test_case_differences_allowed_words_are_not():
    v = QuoteVerifier()
    assert v.verify("own the MORNING hot list of short parts", TEXT)[0]
    ok, _, why = v.verify("Own the daily hot list of short parts", TEXT)
    assert not ok and "not found" in why


def test_paraphrase_and_stitching_rejected():
    v = QuoteVerifier()
    assert not v.verify("Prepare the daily shortage report for production", TEXT)[0]
    assert not v.verify("Own the morning hot list ... which jobs will slip", TEXT)[0]


def test_quote_spanning_a_line_break_matches():
    assert QuoteVerifier().verify("for production. Chase past-due POs", TEXT.replace("\n- ", "\n"))[0]


def test_too_short_quote_rejected():
    ok, _, why = QuoteVerifier().verify("hot list", TEXT)
    assert not ok and "too short" in why
