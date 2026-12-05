"""LlmClient with a fake OpenAI SDK client: request shape, parsing, usage/cost, failure handling (no network)."""
import json
from types import SimpleNamespace as NS

import pytest

from app.config import load_settings
from app.extract.llm import LlmClient, classifier_schema
from app.runlog import RunLog
from app.store.db import Store


class FakeCompletions:
    def __init__(self, content, finish="stop", refusal=None):
        self.content, self.finish, self.refusal, self.calls = content, finish, refusal, []

    def create(self, **kw):
        self.calls.append(kw)
        usage = NS(prompt_tokens=3000, completion_tokens=800, prompt_tokens_details=NS(cached_tokens=2000))
        msg = NS(content=self.content, refusal=self.refusal)
        return NS(choices=[NS(message=msg, finish_reason=self.finish)], usage=usage)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("app.extract.llm.DATA_DIR", tmp_path)
    s = load_settings()
    s.llm.provider, s.llm.model, s.llm.effort = "openai", "gpt-6.2-sol", "low"  # fixed, independent of llm.yaml
    runlog = RunLog(Store(tmp_path / "t.db"), "test", {}, "h")
    c = LlmClient(s, runlog)
    return c, runlog


def attach(c, fake):
    c._client = NS(chat=NS(completions=fake))


def test_openai_request_shape_parse_and_cost(client):
    c, runlog = client
    fake = FakeCompletions(json.dumps({"employer": {}, "keyword_review": [], "matches": []}))
    attach(c, fake)
    schema = classifier_schema(["a"])
    out = c.call_json("SYSTEM", "USER", schema, tag="d1")
    assert out == {"employer": {}, "keyword_review": [], "matches": []}
    kw = fake.calls[0]
    assert kw["model"] == "gpt-6.2-sol" and kw["reasoning_effort"] == "low"
    assert kw["messages"][0] == {"role": "developer", "content": "SYSTEM"}
    rf = kw["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True and rf["json_schema"]["schema"] == schema
    # 1000 uncached x $2 + 2000 cached x $0.10 + 800 out x $10 per 1M
    assert runlog.stats.cost_usd == pytest.approx((1000 * 2 + 2000 * 0.10 + 800 * 10) / 1e6)
    assert runlog.stats.input_tokens == 3000 and runlog.stats.cache_read_tokens == 2000
    # second identical call is served from the disk cache: no new API call, no new cost
    assert c.call_json("SYSTEM", "USER", schema, tag="d1") == out
    assert len(fake.calls) == 1 and runlog.stats.llm_cache_hits == 1


def test_openai_refusal_and_truncation_return_none_but_are_billed(client):
    c, runlog = client
    attach(c, FakeCompletions(None, refusal="I can't help with that"))
    assert c.call_json("S", "U1", classifier_schema(["a"]), tag="d2") is None
    attach(c, FakeCompletions('{"employer":', finish="length"))
    assert c.call_json("S", "U2", classifier_schema(["a"]), tag="d3") is None
    assert runlog.stats.errors == 2 and runlog.stats.llm_calls == 2 and runlog.stats.cost_usd > 0


def test_missing_key_disables_llm(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    s = load_settings()
    s.llm.provider = "openai"
    c = LlmClient(s, None)
    assert not c.enabled and "OPENAI_API_KEY" in c.disabled_reason
