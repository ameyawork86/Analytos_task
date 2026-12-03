"""Pydantic models shared by every stage. They double as the JSON contract of the API."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SourceType = Literal["job_posting", "filing", "news"]
MatchType = Literal["direct", "indirect"]
Detector = Literal["keyword", "llm", "pattern"]
Tier = Literal["Hot", "Warm", "Watch"]


class Document(BaseModel):
    """One normalised source document (posting, filing, article)."""

    id: str                      # stable: "{source}:{native id}"
    source: str                  # connector name, e.g. greenhouse
    source_type: SourceType
    url: str
    title: str
    company_raw: str             # employer name as the source gives it
    company_key: str = ""        # board/override key when the source knows it (e.g. greenhouse token)
    company_domain: str = ""
    location: str = ""
    country: str = ""
    published_at: datetime | None = None
    fetched_at: datetime
    text: str                    # full plain text the quote verifier checks against
    llm_text: str = ""           # optional shorter text for the LLM (filing passages); falls back to text
    raw_path: str = ""
    meta: dict = Field(default_factory=dict)


class Match(BaseModel):
    """A signal found in one document, with verified evidence."""

    document_id: str
    signal_id: str
    match_type: MatchType
    quote: str
    quote_start: int = -1
    confidence: float
    reason: str
    detector: Detector
    verified: bool = False


class Rejection(BaseModel):
    document_id: str
    signal_id: str
    quote: str
    reason: str
    detector: Detector


class EmployerInfo(BaseModel):
    name: str = ""
    is_staffing_agency: bool = False
    real_employer: str = ""
    is_manufacturer: Literal["yes", "no", "unclear"] = "unclear"


class Company(BaseModel):
    id: str
    name: str
    domain: str = ""
    location: str = ""
    hq_country: str = ""
    naics: str = ""
    sic: str = ""
    employees: int | None = None
    is_manufacturer: str = "unclear"
    icp_status: Literal["icp", "not_icp", "unverified"] = "unverified"
    icp_flags: list[str] = Field(default_factory=list)
    firmographics_source: str = ""


class ScoreLine(BaseModel):
    signal_id: str
    signal_name: str
    strength: str
    weight: float
    confidence: float
    age_days: float
    decay: float
    source_types: list[str]
    source_boost: float
    signal_score: float
    counts_for_hot: bool
    best_document_id: str


class CompanyScore(BaseModel):
    company_id: str
    score: float
    hot_eligible_score: float
    tier: Tier
    breakdown: list[ScoreLine]
    persona: str = ""
    outreach: str = ""
    outreach_method: Literal["llm", "template", ""] = ""
    last_seen: datetime | None = None


class RunStats(BaseModel):
    run_id: str
    mode: str
    params: dict
    status: Literal["running", "done", "failed"] = "running"
    started_at: datetime
    finished_at: datetime | None = None
    config_hash: str = ""
    sources_hit: list[str] = Field(default_factory=list)
    docs_fetched: int = 0
    docs_relevant: int = 0
    docs_classified: int = 0
    matches: int = 0
    rejections: int = 0
    errors: int = 0
    retries: int = 0
    http_requests: int = 0
    cache_hits: int = 0
    llm_calls: int = 0
    llm_cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    llm_mode: str = ""
    message: str = ""
