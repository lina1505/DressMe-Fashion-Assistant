"""Provider chain tests: gpt-oss -> Qwen -> Gemini. No network: `requests.post` is replaced by a scripted fake.

    cd dressmebackend && python -m pytest tests/test_llm_chain.py -q
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import requests

from app.modules.assistant import llm
from app.modules.assistant.llm import (
    FallbackClient, GeminiClient, GroqClient, ProviderChainError, ProviderError, QwenClient,
    _parse_wait, _salvage_tool_calls, build_chain, clean_text, friendly_llm_error,
)

TOOLS = [{"type": "function", "function": {"name": "final_answer", "description": "d", "parameters": {"type": "object", "properties": {"message": {"type": "string"}}, "required": ["message"]}}},
         {"type": "function", "function": {"name": "search_products", "description": "d", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}]
MSGS = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]


class Resp:
    def __init__(self, status=200, body=None, text=None, headers=None):
        self.status_code, self.headers = status, headers or {}
        self._body = body
        self.text = text if text is not None else json.dumps(body if body is not None else {})
        self.ok = status < 400

    def json(self):
        return self._body


def ok(content=None, tool_calls=None, finish="stop"):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return Resp(200, {"choices": [{"message": msg, "finish_reason": finish}], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})


def call(name, **args):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    llm._PROVIDER_BLOCK.clear()
    llm._BLOCK_CAT.clear()
    sleeps, skew, real_time = [], [0.0], llm.time.time

    def fake_sleep(s):                                   # sleeping advances the clock, like in real life
        sleeps.append(s)
        skew[0] += s
    monkeypatch.setattr(llm.time, "sleep", fake_sleep)
    monkeypatch.setattr(llm.time, "time", lambda: real_time() + skew[0])
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GEMINI_API_KEY", "m")
    monkeypatch.delenv("QWEN_ENABLED", raising=False)
    monkeypatch.delenv("GROQ_QWEN_MODEL", raising=False)
    return sleeps


def script(monkeypatch, handlers):
    """handlers: {model_name: [Resp | Exception, ...]} consumed in order; records (model, body) of every request."""
    seen = []

    def post(url, headers=None, json=None, timeout=None):
        model = json["model"]
        seen.append((model, __import__("copy").deepcopy(json)))
        h = handlers[model]
        r = h.pop(0) if len(h) > 1 else h[0]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(requests, "post", post)
    return seen


def chain(cooldown=900):
    return FallbackClient([GroqClient("oss"), QwenClient("qwen"), GeminiClient("gem")], cooldown)


TPM = "Rate limit reached for model `oss` on tokens per minute (TPM): Limit 8000, Used 7000, Requested 3000. Please try again in 7.5s."
TPD = "Rate limit reached for model `oss` on tokens per day (TPD): Limit 200000, Used 199000, Requested 3000. Please try again in 6m30s."


# ------------------------------------------------------------------ failover and blocking
def test_tpm_429_fails_fast_to_qwen_without_sleeping_then_skips_oss(monkeypatch, _clean):
    seen = script(monkeypatch, {"oss": [Resp(429, text=TPM, headers={"retry-after": "7"})], "qwen": [ok("from qwen")]})
    c = chain()
    assert c.chat_tools(MSGS, TOOLS)["content"] == "from qwen"
    assert _clean == [], "a provider with a fallback behind it must NOT sleep on a 429"
    assert c.active.kind == "qwen"
    n_before = len(seen)
    c.chat_tools(MSGS, TOOLS)
    assert [m for m, _ in seen[n_before:]] == ["qwen"], "gpt-oss is blocked for its retry-after: no request to it"


def test_daily_limit_blocks_for_the_providers_own_reset_time(monkeypatch):
    script(monkeypatch, {"oss": [Resp(429, text=TPD)], "qwen": [Resp(429, text=TPD)], "gem": [ok("from gemini")]})
    c = chain()
    assert c.chat_tools(MSGS, TOOLS)["content"] == "from gemini"
    assert 6 * 60 <= llm._PROVIDER_BLOCK[("groq", "oss")] - llm.time.time() <= 6 * 60 + 40       # "6m30s" parsed, not a fixed 15 min
    assert llm._BLOCK_CAT[("qwen", "qwen")] == "daily_limit"


def test_last_provider_waits_on_a_short_429_then_succeeds(monkeypatch, _clean):
    script(monkeypatch, {"gem": [Resp(429, text="slow down", headers={"retry-after": "3"}), ok("done")]})
    c = FallbackClient([GeminiClient("gem")])
    assert c.chat_tools(MSGS, TOOLS)["content"] == "done"
    assert _clean and 3 <= _clean[0] <= 4 and c.rate_wait_s >= 3


def test_everyone_rate_limited_for_a_few_seconds_waits_once(monkeypatch, _clean):
    script(monkeypatch, {"oss": [Resp(429, text=TPM, headers={"retry-after": "4"}), ok("ok again")], "qwen": [Resp(429, text=TPM, headers={"retry-after": "4"})],
                         "gem": [Resp(429, text="x", headers={"retry-after": "4"})]})
    c = chain()
    with pytest.raises(ProviderChainError):
        c.chat_tools(MSGS, TOOLS)                       # all three limited -> error, and all three are now blocked ~4 s
    assert c.chat_tools(MSGS, TOOLS)["content"] == "ok again"
    assert _clean and _clean[-1] < 6, "waited for the short block instead of failing the turn"


def test_timeout_and_503_open_the_circuit_breaker(monkeypatch):
    seen = script(monkeypatch, {"oss": [Resp(503, text="high demand")], "qwen": [requests.exceptions.ReadTimeout("slow")], "gem": [ok("late but fine")]})
    c = chain()
    assert c.chat_tools(MSGS, TOOLS)["content"] == "late but fine"
    n = len(seen)
    c.chat_tools(MSGS, TOOLS)
    assert [m for m, _ in seen[n:]] == ["gem"], "dead providers are skipped on the next step (no 30-45 s timeout per step)"


def test_connection_reset_is_a_network_failover(monkeypatch):
    script(monkeypatch, {"oss": [requests.exceptions.ConnectionError("WinError 10054")], "qwen": [ok("fine")]})
    assert chain().chat_tools(MSGS, TOOLS)["content"] == "fine"


def test_unknown_model_is_skipped_for_an_hour(monkeypatch):
    script(monkeypatch, {"oss": [ok("primary")], "qwen": [Resp(404, text='{"error":{"code":"model_not_found"}}')]})
    c = FallbackClient([QwenClient("qwen"), GroqClient("oss")])
    assert c.chat_tools(MSGS, TOOLS)["content"] == "primary"
    assert llm._PROVIDER_BLOCK[("qwen", "qwen")] - llm.time.time() > 3000


# ------------------------------------------------------------------ tool-call failures
def test_malformed_tool_call_is_tried_on_the_next_provider(monkeypatch):
    bad = Resp(400, text='{"error":{"code":"tool_use_failed","message":"Failed to parse tool call"}}')
    script(monkeypatch, {"oss": [bad], "qwen": [ok(tool_calls=[call("final_answer", message="hello")])]})
    m = chain().chat_tools(MSGS, TOOLS)
    assert m["tool_calls"][0]["function"]["name"] == "final_answer"


def test_malformed_tool_call_everywhere_reaches_the_agent_repair_loop(monkeypatch):
    bad = Resp(400, text='{"error":{"code":"tool_use_failed"}}')
    script(monkeypatch, {"oss": [bad], "qwen": [bad], "gem": [bad]})
    with pytest.raises(ProviderError) as e:
        chain().chat_tools(MSGS, TOOLS)
    assert e.value.category == "tool_use_failed" and "tool_use_failed" in str(e.value)       # agent.py matches on this text


def test_plain_400_is_not_a_failover(monkeypatch):
    seen = script(monkeypatch, {"oss": [Resp(400, text="bad request: messages empty")], "qwen": [ok("x")]})
    with pytest.raises(ProviderError):
        chain().chat_tools(MSGS, TOOLS)
    assert [m for m, _ in seen] == ["oss"]


# ------------------------------------------------------------------ compatibility shims
def test_reasoning_effort_rejected_is_dropped_and_remembered(monkeypatch):
    seen = script(monkeypatch, {"qwen": [Resp(400, text='{"error":{"message":"reasoning_effort is not supported for this model"}}'), ok("ok")]})
    c = FallbackClient([QwenClient("qwen", reasoning_effort="none")])
    assert c.chat_tools(MSGS, TOOLS)["content"] == "ok"
    assert "reasoning_effort" in seen[0][1] and "reasoning_effort" not in seen[1][1]
    c.chat_tools(MSGS, TOOLS)
    assert "reasoning_effort" not in seen[-1][1]


def test_tool_choice_required_rejected_falls_back_to_auto(monkeypatch):
    seen = script(monkeypatch, {"oss": [Resp(400, text='{"error":{"message":"tool_choice required is not supported"}}'), ok("ok")]})
    c = FallbackClient([GroqClient("oss")])
    c.chat_tools(MSGS, TOOLS, tool_choice="required")
    assert seen[0][1]["tool_choice"] == "required" and seen[1][1]["tool_choice"] == "auto"
    c.chat_tools(MSGS, TOOLS, tool_choice="required")
    assert seen[-1][1]["tool_choice"] == "auto", "remembered: no more wasted 400s"


def test_forced_tool_still_wins_over_required(monkeypatch):
    seen = script(monkeypatch, {"oss": [ok("ok")]})
    GroqClient("oss").chat_tools(MSGS, TOOLS, force_tool="final_answer", tool_choice="required")
    assert seen[0][1]["tool_choice"] == {"type": "function", "function": {"name": "final_answer"}}


# ------------------------------------------------------------------ output cleaning
def test_qwen_think_block_and_zero_width_junk_are_removed(monkeypatch):
    script(monkeypatch, {"qwen": [ok("<think>let me plan</think>\u200b\u200bHello there\u2060")]})
    assert QwenClient("qwen").chat_tools(MSGS, TOOLS)["content"] == "Hello there"
    assert clean_text("\u200b\u200b\u200b") == ""


def test_hermes_style_tool_call_text_becomes_a_real_tool_call(monkeypatch):
    script(monkeypatch, {"qwen": [ok('<tool_call>{"name": "search_products", "arguments": {"query": "dress"}}</tool_call>')]})
    m = QwenClient("qwen").chat_tools(MSGS, TOOLS)
    assert m["content"] is None and m["tool_calls"][0]["function"]["name"] == "search_products"
    assert json.loads(m["tool_calls"][0]["function"]["arguments"]) == {"query": "dress"}
    assert _salvage_tool_calls('<tool_call>{"name":"rm_rf","arguments":{}}</tool_call>', {"final_answer"}) == [], "unknown tool names are never salvaged"


def test_tool_arguments_given_as_an_object_are_normalised(monkeypatch):
    tc = {"id": "c", "type": "function", "function": {"name": "search_products", "arguments": {"query": "x"}}}
    script(monkeypatch, {"oss": [ok(tool_calls=[tc])]})
    assert json.loads(GroqClient("oss").chat_tools(MSGS, TOOLS)["tool_calls"][0]["function"]["arguments"]) == {"query": "x"}


# ------------------------------------------------------------------ Gemini
def test_gemini_merges_consecutive_user_turns_and_keeps_string_tool_choice(monkeypatch):
    seen = script(monkeypatch, {"gem": [ok("ok")]})
    GeminiClient("gem").chat_tools(MSGS + [{"role": "user", "content": "STEP CONTEXT"}], TOOLS, tool_choice="required")
    body = seen[0][1]
    assert [m["role"] for m in body["messages"]] == ["system", "user"] and "STEP CONTEXT" in body["messages"][1]["content"]
    assert body["tool_choice"] == "required"


# ------------------------------------------------------------------ errors shown to the user
def test_quota_plus_unreachable_is_not_reported_as_not_a_usage_limit(monkeypatch):
    script(monkeypatch, {"oss": [Resp(429, text=TPD)], "qwen": [Resp(429, text=TPD)], "gem": [requests.exceptions.ReadTimeout("x")]})
    with pytest.raises(ProviderChainError) as e:
        chain().chat_tools(MSGS, TOOLS)
    msg = friendly_llm_error(str(e.value)[:300], 3)
    assert "quota" in msg and "not a usage limit" not in msg


def test_error_messages_by_class():
    assert "usage limit" in friendly_llm_error("All AI providers out of quota [daily_limit]: x", 3)
    assert "lot of requests" in friendly_llm_error("All AI providers out of quota [rate_limit]: x", 3)
    assert "overloaded" in friendly_llm_error("All AI providers unavailable [overloaded,timeout]: x", 3)
    assert friendly_llm_error("some other failure") is None
    assert "usage limit" in friendly_llm_error("groq HTTP 429: x DAILY TOKEN LIMIT", 1)            # legacy single-provider text


def test_parse_wait():
    assert _parse_wait("x", "7") == 7
    assert _parse_wait("Please try again in 7.5s.") == 7.5
    assert _parse_wait("Please try again in 6m30.2s") == pytest.approx(390.2)
    assert _parse_wait("try again in 250ms") == pytest.approx(0.25)
    assert _parse_wait('"retryDelay": "34s"') == 34
    assert _parse_wait("nothing here") is None


# ------------------------------------------------------------------ chain construction
def test_build_chain_order_and_switches(monkeypatch):
    cfg = SimpleNamespace(understand_model="oss20", agent_model="oss120", gemini_model="gem", gemini_reasoning_effort="low", provider_cooldown_s=900)
    c = build_chain("oss120", cfg)
    assert [(x.kind, x.model) for x in c.clients] == [("groq", "oss120"), ("qwen", llm.DEFAULT_QWEN_MODEL), ("gemini", "gem")]
    monkeypatch.setenv("GROQ_QWEN_MODEL", "qwen/other")
    assert build_chain("oss120", cfg).clients[1].model == "qwen/other"
    monkeypatch.setenv("QWEN_ENABLED", "0")
    assert [x.kind for x in build_chain("oss120", cfg).clients] == ["groq", "gemini"]
    monkeypatch.delenv("GROQ_API_KEY")
    assert [x.kind for x in build_chain("oss120", cfg).clients] == ["gemini"]
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(llm.AssistantNotConfigured):
        build_chain("oss120", cfg)
