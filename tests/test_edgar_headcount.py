"""Headcount extraction from 10-K human-capital sections (real wordings from 2025-26 filings)."""
from app.sources.edgar import extract_headcount


def test_common_10k_wordings():
    assert extract_headcount("we had approximately 17,000 regular full-time employees and approximately 200 part-time "
                             "and temporary employees in facilities") == 17000
    assert extract_headcount("we had a total workforce of approximately 10,300 individuals, excluding contracted employees. "
                             "Approximately 10,200 were employees") == 10300
    assert extract_headcount("As of March 28, 2026, we employed the full-time equivalent of 3,009 persons.") == 3009
    assert extract_headcount("As of December 31, 2025, we had over 6,000 employees worldwide") == 6000
    assert extract_headcount("We employ approximately 450 full-time employees.") == 450


def test_ignores_percentages_and_unrelated_counts():
    assert extract_headcount("Approximately 31% of our regular full-time employees are located in the U.S.") is None
    assert extract_headcount("We serve approximately 50,000 customers.") is None
