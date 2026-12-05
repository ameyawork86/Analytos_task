"""Load and validate the YAML config. Everything the GTM team edits lives in config/."""
from __future__ import annotations

import csv
import hashlib
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("RADAR_CONFIG_DIR", ROOT / "config"))
DATA_DIR = Path(os.environ.get("RADAR_DATA_DIR", ROOT / "data"))

load_dotenv(ROOT / ".env")


class Signal(BaseModel):
    id: str
    name: str
    strength: str
    description: str
    detection: str = "text"
    direct_phrases: list[str] = []
    negative_phrases: list[str] = []
    indirect_hints: list[str] = []
    filing_queries: list[str] = []
    stockly_alignment: list[str] = []
    personas: list[str] = []
    outreach_hook: str = ""
    weight: float = 0.0  # filled from `strengths`

    @field_validator("id")
    @classmethod
    def _snake(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", v):
            raise ValueError(f"signal id must be snake_case: {v!r}")
        return v

    @field_validator("direct_phrases", "negative_phrases")
    @classmethod
    def _valid_regex(cls, v: list[str]) -> list[str]:
        for p in v:
            re.compile(p)
        return v


class Relevance(BaseModel):
    title_regex: str
    title_exclude_regex: str = ""
    text_terms: list[str]

    def title_ok(self, title: str) -> bool:
        if not re.search(self.title_regex, title or ""):
            return False
        return not (self.title_exclude_regex and re.search(self.title_exclude_regex, title or ""))


class SignalCatalogue(BaseModel):
    strengths: dict[str, float]
    relevance: Relevance
    signals: list[Signal]
    patterns: dict[str, dict[str, Any]] = {}

    @model_validator(mode="after")
    def _weights(self) -> "SignalCatalogue":
        seen = set()
        for s in self.signals:
            if s.strength not in self.strengths:
                raise ValueError(f"{s.id}: unknown strength {s.strength!r}")
            if s.id in seen:
                raise ValueError(f"duplicate signal id {s.id}")
            seen.add(s.id)
            s.weight = self.strengths[s.strength]
        return self

    def by_id(self) -> dict[str, Signal]:
        return {s.id: s for s in self.signals}


class TierHot(BaseModel):
    min_score: float
    eligible_strengths: list[str]
    anchor_strengths: list[str]
    anchor_min_confidence: float
    require_icp: bool = False  # only companies whose ICP checks all pass can be Hot; unverified ones cap at Warm


class TierWarm(BaseModel):
    min_score: float
    single_very_high_min_confidence: float
    single_very_high_min_score: float = 0.0  # ...and its decayed evidence score must reach this (stale evidence stays Watch)


class Tiers(BaseModel):
    hot: TierHot
    warm: TierWarm


class ScoringConfig(BaseModel):
    min_confidence: float
    keyword_confidence: dict[str, float] = {"confirmed": 0.9, "unreviewed": 0.75, "unreviewed_hedged": 0.5, "llm_rejected": 0.3}
    hedge_regex: str = ""
    filing_min_fragment_words: int = 8
    half_life_days: dict[str, float]
    source_diversity: dict[str, float]
    tiers: Tiers

    def half_life(self, source_type: str) -> float:
        return self.half_life_days.get(source_type, self.half_life_days.get("default", 90))


class IcpConfig(BaseModel):
    industry: dict[str, Any]
    geography: dict[str, Any]
    size: dict[str, Any]
    staffing: dict[str, list[str]]


class LlmConfig(BaseModel):
    enabled: bool = True
    provider: str = "openai"
    model: str

    @field_validator("provider")
    @classmethod
    def _provider(cls, v: str) -> str:
        if v not in ("openai", "anthropic"):
            raise ValueError(f"llm.provider must be 'openai' or 'anthropic', got {v!r}")
        return v
    effort: str = "low"
    max_tokens: int = 8000
    concurrency: int = 4
    cost_cap_usd: float = 15.0
    max_chars_per_document: int = 24000
    pricing: dict[str, dict[str, float]]
    outreach: dict[str, Any] = {}


class SourcesConfig(BaseModel):
    http: dict[str, Any]
    limits: dict[str, Any] = {}
    sources: dict[str, dict[str, Any]]


class CompanyOverride(BaseModel):
    key: str
    name: str
    domain: str = ""
    aliases: list[str] = Field(default_factory=list)
    naics: str = ""
    employees: int | None = None
    hq_country: str = ""
    hq_location: str = ""
    note: str = ""


class Settings(BaseModel):
    catalogue: SignalCatalogue
    scoring: ScoringConfig
    icp: IcpConfig
    llm: LlmConfig
    sources: SourcesConfig
    overrides: list[CompanyOverride]
    classifier_prompt_template: str
    outreach_prompt_template: str
    config_hash: str


def _yaml(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _overrides() -> list[CompanyOverride]:
    path = CONFIG_DIR / "company_overrides.csv"
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            out.append(
                CompanyOverride(
                    key=row["key"].strip(),
                    name=row["name"].strip(),
                    domain=row.get("domain", "").strip().lower(),
                    aliases=[a.strip() for a in row.get("aliases", "").split("|") if a.strip()],
                    naics=row.get("naics", "").strip(),
                    employees=int(row["employees"]) if row.get("employees", "").strip() else None,
                    hq_country=row.get("hq_country", "").strip().upper(),
                    hq_location=row.get("hq_location", "").strip(),
                    note=row.get("note", "").strip(),
                )
            )
    return out


def _hash_config() -> str:
    h = hashlib.sha256()
    for p in sorted(CONFIG_DIR.rglob("*")):
        if p.is_file():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def load_settings() -> Settings:
    return Settings(
        catalogue=SignalCatalogue(**_yaml("signals.yaml")),
        scoring=ScoringConfig(**_yaml("scoring.yaml")),
        icp=IcpConfig(**_yaml("icp.yaml")),
        llm=LlmConfig(**_yaml("llm.yaml")),
        sources=SourcesConfig(**_yaml("sources.yaml")),
        overrides=_overrides(),
        classifier_prompt_template=(CONFIG_DIR / "prompts" / "classifier_system.md").read_text(encoding="utf-8"),
        outreach_prompt_template=(CONFIG_DIR / "prompts" / "outreach_system.md").read_text(encoding="utf-8"),
        config_hash=_hash_config(),
    )


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()
