"""Retry / fallback logic tested with a fake Gemini client (no network, no quota)."""

import time
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors
from google.genai import types

from ytsum import llm


def api_error(code: int, message: str, retry_delay: str | None = None, quota_id: str | None = None):
    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}] if retry_delay else []
    if quota_id:
        details.append({"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota_id, "quotaValue": "20"}]})
    return genai_errors.APIError(code, {"error": {"code": code, "message": message, "details": details}})


def ok_response(text='{"a": 1}'):
    usage = SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=0, prompt_tokens_details=[])
    return SimpleNamespace(text=text, usage_metadata=usage, candidates=[])


class FakeClient:
    """Plays back a script of outcomes per model; records every call."""

    def __init__(self, script: dict):
        self.script = {m: list(v) for m, v in script.items()}
        self.calls = []
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls.append((model, config.thinking_config.thinking_level))
        outcome = self.script[model].pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def fake(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(llm, "_limiter", llm._RateLimiter(0))
    llm.reset_circuit_breaker()

    def install(script):
        c = FakeClient(script)
        monkeypatch.setattr(llm, "client", lambda: c)
        return c, sleeps

    return install


def test_success_first_try(fake):
    c, _ = fake({"m1": [ok_response()]})
    data, usage = llm.generate_json(["m1"], "x", {}, "test")
    assert data == {"a": 1} and usage.model == "m1" and len(c.calls) == 1


def test_503_retries_then_falls_back_to_next_model(fake):
    c, sleeps = fake({"m1": [api_error(503, "overloaded")] * 3, "m2": [ok_response()]})
    data, usage = llm.generate_json(["m1", "m2"], "x", {}, "test")
    assert usage.model == "m2" and [m for m, _ in c.calls] == ["m1", "m1", "m1", "m2"]
    assert sleeps == [2.0, 4.0]  # exponential backoff between the 3 attempts


def test_429_honours_server_retry_delay(fake):
    c, sleeps = fake({"m1": [api_error(429, "quota", retry_delay="37s"), ok_response()]})
    llm.generate_json(["m1"], "x", {}, "test")
    assert sleeps == [38.0]


def test_429_without_hint_waits_longer_than_503(fake):
    c, sleeps = fake({"m1": [api_error(429, "quota"), ok_response()]})
    llm.generate_json(["m1"], "x", {}, "test")
    assert sleeps == [20.0]


def test_unsupported_thinking_level_retries_with_low(fake):  # real: gemini-3.8-flash rejected MINIMAL
    c, _ = fake({"m1": [api_error(400, "Thinking level MINIMAL is not supported for this model."), ok_response()]})
    llm.generate_json(["m1"], "x", {}, "test", thinking=types.ThinkingLevel.MINIMAL)
    assert [lvl for _, lvl in c.calls] == [types.ThinkingLevel.MINIMAL, types.ThinkingLevel.LOW]


def test_non_transient_400_goes_straight_to_next_model(fake):
    c, sleeps = fake({"m1": [api_error(400, "bad request")], "m2": [ok_response()]})
    _, usage = llm.generate_json(["m1", "m2"], "x", {}, "test")
    assert usage.model == "m2" and sleeps == []


def test_malformed_json_retried_once_then_next_model(fake):
    c, _ = fake({"m1": [ok_response("not json"), ok_response("{bad")], "m2": [ok_response()]})
    _, usage = llm.generate_json(["m1", "m2"], "x", {}, "test")
    assert usage.model == "m2"


def test_all_models_fail_raises_with_every_reason(fake):
    fake({"m1": [api_error(400, "nope")], "m2": [api_error(400, "also nope")]})
    with pytest.raises(llm.AllModelsFailed) as e:
        llm.generate_json(["m1", "m2"], "x", {}, "test")
    assert len(e.value.errors) == 2


def test_rate_limiter_spaces_requests():
    lim = llm._RateLimiter(rpm=600)  # 0.1 s interval
    t0 = time.monotonic()
    for _ in range(4):
        lim.wait()
    assert time.monotonic() - t0 >= 0.29


def test_daily_quota_skips_model_immediately_and_remembers_it(fake):
    # Real error seen: GenerateRequestsPerDayPerProjectPerModel-FreeTier, retryDelay 76591s
    daily = api_error(429, "quota", retry_delay="76591s", quota_id="GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    c, sleeps = fake({"m1": [daily], "m2": [ok_response(), ok_response()]})
    llm.generate_json(["m1", "m2"], "x", {}, "test")
    llm.generate_json(["m1", "m2"], "x", {}, "test")  # second call must not touch m1 at all
    assert [m for m, _ in c.calls] == ["m1", "m2", "m2"] and sleeps == []
