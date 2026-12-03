"""LLM classifier for indirect signals (and review of keyword hits), via the Anthropic API.

- System prompt = agent personality + signal catalogue rendered from signals.yaml (stable, prompt-cached)
- Structured output: JSON schema enforced by the API (output_config.format)
- Every response is cached on disk by prompt hash, so re-runs and evaluation are reproducible and free
- Tokens and cost are added to the run log; a per-run cost cap stops further calls
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

from app.config import DATA_DIR, Settings
from app.models import Document
from app.runlog import RunLog


def llm_available() -> tuple[bool, str]:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True, ""
    return False, "ANTHROPIC_API_KEY not set"


def render_catalogue(settings: Settings) -> str:
    lines = []
    for s in settings.catalogue.signals:
        if s.detection != "text":
            continue
        lines.append(f"- {s.id} ({s.strength}): {s.name}. {s.description}")
        if s.indirect_hints:
            lines.append("  Indirect wordings that imply it: " + "; ".join(f'"{h}"' for h in s.indirect_hints))
    return "\n".join(lines)


def classifier_schema(signal_ids: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "employer": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "is_staffing_agency": {"type": "boolean"},
                    "real_employer": {"type": "string"},
                    "is_manufacturer": {"type": "string", "enum": ["yes", "no", "unclear"]},
                },
                "required": ["name", "is_staffing_agency", "real_employer", "is_manufacturer"],
                "additionalProperties": False,
            },
            "keyword_review": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "candidate_id": {"type": "integer"},
                        "verdict": {"type": "string", "enum": ["confirm", "reject"]},
                        "reason": {"type": "string"},
                    },
                    "required": ["candidate_id", "verdict", "reason"],
                    "additionalProperties": False,
                },
            },
            "matches": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "signal_id": {"type": "string", "enum": signal_ids},
                        "match_type": {"type": "string", "enum": ["direct", "indirect"]},
                        "evidence_quote": {"type": "string"},
                        "confidence": {"type": "number"},
                        "reason": {"type": "string"},
                    },
                    "required": ["signal_id", "match_type", "evidence_quote", "confidence", "reason"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["employer", "keyword_review", "matches"],
        "additionalProperties": False,
    }


OUTREACH_SCHEMA = {
    "type": "object",
    "properties": {"persona": {"type": "string"}, "outreach": {"type": "string"}},
    "required": ["persona", "outreach"],
    "additionalProperties": False,
}


class LlmClient:
    """Thin wrapper: cache, cost tracking, cost cap, error handling."""

    def __init__(self, settings: Settings, runlog: RunLog | None, offline: bool = False):
        self.settings = settings
        self.cfg = settings.llm
        self.runlog = runlog
        self.offline = offline
        self.cache_dir = DATA_DIR / "llm_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        ok, why = llm_available()
        self.enabled = self.cfg.enabled and ok
        self.disabled_reason = "" if self.enabled else (why or "disabled in llm.yaml")
        self._client = None
        self._lock = threading.Lock()
        self._cap_warned = False

    def _anthropic(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(max_retries=4)
        return self._client

    def _cost(self, usage: dict) -> float:
        p = self.cfg.pricing.get(self.cfg.model, {})
        return (
            usage.get("input_tokens", 0) * p.get("input", 0)
            + usage.get("output_tokens", 0) * p.get("output", 0)
            + usage.get("cache_read_input_tokens", 0) * p.get("cache_read", 0)
            + usage.get("cache_creation_input_tokens", 0) * p.get("cache_write", 0)
        ) / 1_000_000

    def call_json(self, system: str, user: str, schema: dict, tag: str) -> dict | None:
        """Return parsed JSON or None (disabled, cost cap, refusal, API error). Cached by prompt hash."""
        key = hashlib.sha256(
            json.dumps([self.cfg.model, self.cfg.effort, system, user, schema], sort_keys=True).encode()
        ).hexdigest()[:32]
        path: Path = self.cache_dir / f"{key}.json"
        if path.exists():
            if self.runlog:
                self.runlog.incr(llm_cache_hits=1)
            return json.loads(path.read_text(encoding="utf-8"))["result"]
        if not self.enabled or self.offline:
            return None
        if self.runlog and self.runlog.stats.cost_usd >= self.cfg.cost_cap_usd:
            with self._lock:
                if not self._cap_warned:
                    self._cap_warned = True
                    self.runlog.warn("llm", "cost_cap", f"reached ${self.cfg.cost_cap_usd}; remaining documents run keyword-only")
            return None

        import anthropic

        try:
            resp = self._anthropic().messages.create(
                model=self.cfg.model,
                max_tokens=self.cfg.max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.cfg.effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.RateLimitError as e:
            self._err(tag, f"rate limited: {e}")
            return None
        except anthropic.APIStatusError as e:
            self._err(tag, f"API error {e.status_code}: {getattr(e, 'message', e)}")
            return None
        except anthropic.APIConnectionError as e:
            self._err(tag, f"connection error: {e}")
            return None

        u = resp.usage
        usage = {
            "input_tokens": u.input_tokens or 0,
            "output_tokens": u.output_tokens or 0,
            "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
        }
        if self.runlog:
            self.runlog.incr(
                llm_calls=1, input_tokens=usage["input_tokens"], output_tokens=usage["output_tokens"],
                cache_read_tokens=usage["cache_read_input_tokens"], cache_write_tokens=usage["cache_creation_input_tokens"],
                cost_usd=self._cost(usage),
            )
        if resp.stop_reason == "refusal":
            self._err(tag, "model declined (refusal)")
            return None
        if resp.stop_reason == "max_tokens":
            self._err(tag, "hit max_tokens before finishing JSON")
            return None
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            self._err(tag, "response was not valid JSON")
            return None
        path.write_text(json.dumps({"model": self.cfg.model, "usage": usage, "result": result}), encoding="utf-8")
        return result

    def _err(self, tag: str, msg: str) -> None:
        if self.runlog:
            self.runlog.error("llm", "call_failed", f"{tag}: {msg}")


class Classifier:
    def __init__(self, settings: Settings, client: LlmClient):
        self.settings = settings
        self.client = client
        self.signal_ids = [s.id for s in settings.catalogue.signals if s.detection == "text"]
        self.system = settings.classifier_prompt_template.replace("{catalogue}", render_catalogue(settings))
        self.schema = classifier_schema(self.signal_ids)

    def classify(self, doc: Document, candidates: list[tuple[int, str, str]]) -> dict | None:
        """candidates: (candidate_id, signal_id, sentence). Returns the parsed JSON or None."""
        body = doc.llm_text or doc.text
        limit = self.settings.llm.max_chars_per_document
        if len(body) > limit:
            body = body[:limit]
        cand = "\n".join(f"[{cid}] {sid}: {sent}" for cid, sid, sent in candidates) or "(none)"
        published = doc.published_at.date().isoformat() if doc.published_at else "unknown"
        user = (
            f"Source type: {doc.source_type}\nEmployer as listed: {doc.company_raw or 'unknown'}\n"
            f"Title: {doc.title}\nLocation: {doc.location or 'unknown'}\nPublished: {published}\n\n"
            f"Keyword candidates to review:\n{cand}\n\n"
            f"Document text (quote only from here):\n<document>\n{body}\n</document>"
        )
        return self.client.call_json(self.system, user, self.schema, tag=doc.id)
