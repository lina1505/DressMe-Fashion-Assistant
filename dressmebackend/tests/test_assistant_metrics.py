"""Metrics tests: LLM call recording (tokens, retries, failover), agent/tool timeline, aggregates, store, endpoints, feedback.
No network, no database, no real model."""
from __future__ import annotations

import json
import sys
import time
import types
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
try:
    from app.core.auth_session import require_user                       # noqa: F401
except Exception:
    core, sess = types.ModuleType("app.core"), types.ModuleType("app.core.auth_session")
    sess.require_user = lambda: uuid.UUID(int=1)
    sys.modules.setdefault("app.core", core)
    sys.modules["app.core.auth_session"] = sess

from fastapi import FastAPI                                               # noqa: E402
from fastapi.testclient import TestClient                                 # noqa: E402

from app.api.routes import chat as chat_route                             # noqa: E402
from app.modules.assistant import llm, telemetry as T                     # noqa: E402
from app.modules.assistant.config import AssistantConfig                  # noqa: E402


UID = uuid.UUID(int=1)


# ------------------------------------------------------------------ LLM client recording
def groq_payload(tools=(), content="", finish="tool_calls", usage=None):
    msg = {"role": "assistant", "content": content, "tool_calls": [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(tools)]}
    return {"choices": [{"message": msg, "finish_reason": finish}],
            "usage": usage or {"prompt_tokens": 1200, "completion_tokens": 80, "total_tokens": 1280, "completion_tokens_details": {"reasoning_tokens": 30},
                               "queue_time": 0.01, "prompt_time": 0.05, "completion_time": 0.2}}


class Resp:
    def __init__(self, status, payload=None, text="", headers=None):
        self.status_code, self._p, self.text, self.headers, self.ok = status, payload, text, headers or {}, status < 400

    def json(self):
        return self._p


def patch_post(monkeypatch, responses):
    import requests
    it = iter(responses)
    monkeypatch.setattr(requests, "post", lambda *a, **k: next(it))
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)


def test_groq_call_records_tokens_finish_reason_and_requested_tools(monkeypatch):
    patch_post(monkeypatch, [Resp(200, groq_payload([("search_products", {"query": "dress"})], content="I will search"))])
    tm = T.TurnMetrics("r1", "u1")
    tm.stage, tm.step = "agent", 2
    c = llm.GroqClient("openai/gpt-oss-120b", "k")
    c.metrics = tm
    c.chat_tools([{"role": "user", "content": "hi"}], [{"type": "function", "function": {"name": "x"}}], force_tool="final_answer")
    e = tm.llm_calls[0]
    assert (e["provider"], e["model"], e["stage"], e["step"], e["ok"]) == ("groq", "openai/gpt-oss-120b", "agent", 2, True)
    assert (e["prompt_tokens"], e["completion_tokens"], e["reasoning_tokens"], e["finish_reason"], e["forced_tool"]) == (1200, 80, 30, "tool_calls", "final_answer")
    assert e["requested_calls"] == [{"name": "search_products", "args": '{"query": "dress"}'}] and e["thought"] == "I will search" and e["completion_time"] == 0.2


def test_rate_limit_retry_and_provider_error_are_recorded(monkeypatch):
    patch_post(monkeypatch, [Resp(429, text="slow down", headers={"retry-after": "2"}), Resp(200, groq_payload())])
    tm = T.TurnMetrics()
    c = llm.GroqClient("m", "k")
    c.metrics = tm
    c.chat_tools([], [])
    assert tm.llm_calls[0]["attempts"] == 2 and tm.llm_calls[0]["rate_wait_s"] > 0
    patch_post(monkeypatch, [Resp(400, text='{"error":{"message":"tool_use_failed"}}')])
    with pytest.raises(RuntimeError):
        c.chat_tools([], [])
    assert tm.llm_calls[1]["ok"] is False and tm.llm_calls[1]["error_kind"] == "tool_use_failed"


def test_failover_shows_both_providers(monkeypatch):
    patch_post(monkeypatch, [Resp(429, text="requests per day (TPD) limit"), Resp(200, groq_payload(usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}))])
    tm = T.TurnMetrics()
    chain = llm.FallbackClient([llm.GroqClient("g", "k1"), llm.GeminiClient("gem", "k2")])
    chain.attach_metrics(tm)
    chain.chat_tools([], [])
    assert [(c["provider"], c["ok"], c.get("error_kind")) for c in tm.llm_calls] == [("groq", False, "daily_limit"), ("gemini", True, None)]


# ------------------------------------------------------------------ agent + tools timeline (uses the shared fakes)
def test_agent_run_records_steps_tools_backend_calls_and_duplicates():
    fakes = pytest.importorskip("assistant_fakes")
    from app.modules.assistant.agent import Trace, agent_run
    from app.modules.assistant.nlu import understand
    calls = []

    def policy(n, m):
        calls.append(n)
        if n == 1:
            return fakes.msg(fakes.tc("get_budget"), fakes.tc("search_products"))                # 2nd call has no query -> invalid
        if n == 2:
            return fakes.msg(fakes.tc("get_budget"))                                  # identical call -> duplicate
        return fakes.msg(fakes.tc("final_answer", message="You have 250 TND left.", product_ids=[]))
    tm = T.TurnMetrics("rid", "u1")
    r = agent_run(understand("how much budget is left?", use_llm=False), "how much budget is left?", Trace(), fakes.FakeBackends(), AssistantConfig(), fakes.ScriptedLLM(policy), metrics=tm)
    assert r.route in ("agent", "agent_error")
    names = [(t["step"], t["name"], t["status"]) for t in tm.tool_calls]
    assert (1, "get_budget", "ok") in names and (1, "search_products", "invalid") in names and (2, "get_budget", "duplicate") in names
    first = [t for t in tm.tool_calls if t["step"] == 1]
    assert all(t["parallel"] == 2 and t["ms"] >= 0 and t["t_start_ms"] is not None for t in first)
    assert {b["name"] for b in tm.backend_calls} >= {"budget"} and all(b["tool"] for b in tm.backend_calls)
    assert [s["outcome"] for s in tm.steps][:2] == ["tools", "tools"] and tm.steps[0]["calls"] == ["get_budget", "search_products"]
    run = tm.finish(route=r.route, answer=r.answer, stats=r.stats, replans=r.replans, data=r.data)
    assert run["agent"]["duplicates"] == 1 and run["agent"]["invalid_calls"] >= 1 and T.tool_sequence(run).startswith("get_budget + search_products✗ → get_budget✗")


# ------------------------------------------------------------------ aggregates, store, rendering
def make_run(i, route="agent", ms=1000, tools=(("get_budget", "ok", 20),), tokens=1000, fb=None, intent="product_search", err=None):
    tm = T.TurnMetrics(f"req{i:04d}", str(UID), "s", "hello")
    tm.begin_phase("understand"); tm.end_phase("understand")
    tm.llm({"provider": "groq", "model": "m", "ok": True, "latency_ms": 300, "t_start_ms": 0, "prompt_tokens": tokens - 100, "completion_tokens": 100, "total_tokens": tokens,
            "reasoning_tokens": 10, "completion_time": 0.5, "finish_reason": "tool_calls"})
    for k, (n, st, t_ms) in enumerate(tools):
        tm.step = 1
        tm.tool({"step": 1, "name": n, "args": "{}", "valid": True, "ok": st == "ok", "status": st, "ms": t_ms, "t_start_ms": 300 + k, "parallel": len(tools), "error": None if st == "ok" else "boom", "result": "{}"})
    run = tm.finish(route=route, intent=types.SimpleNamespace(name=intent, language="fr", source="llm", engines=[]), answer="a", stats={"steps": 2, "tool_calls": len(tools), "valid_calls": len(tools)}, error=err)
    run["latency_ms"] = ms
    run["feedback"] = fb
    return run


def test_summarize_percentiles_rates_sequences_and_feedback():
    runs = [make_run(i, ms=100 * (i + 1), tools=(("search_products", "ok", 50), ("get_wardrobe_gaps", "ok", 90))) for i in range(9)]
    runs.append(make_run(9, route="agent_error", ms=5000, err="LLM failed", tools=(("search_products", "error", 10),), fb={"rating": "down"}))
    runs[0]["feedback"] = {"rating": "up"}
    s = T.summarize(runs, {"rate_limited": 2})
    assert s["runs"] == 10 and s["routes"] == {"agent": 9, "agent_error": 1} and s["error_rate"] == 0.1 and s["rejected_before_agent"] == {"rate_limited": 2}
    assert s["latency_ms"]["total"]["p50"] == 500 and s["latency_ms"]["total"]["max"] == 5000
    assert s["tokens"]["total"] == 10000 and s["llm"]["by_model"]["groq:m"]["calls"] == 10 and s["llm"]["by_model"]["groq:m"]["tokens_per_s"] == 200.0
    assert s["tools"]["search_products"]["calls"] == 10 and s["tools"]["search_products"]["ok_rate"] == 0.9 and s["tools"]["search_products"]["top_errors"][0][0] == "boom"
    assert s["tool_sequences"][0] == {"sequence": "search_products + get_wardrobe_gaps", "count": 9}
    assert s["feedback"] == {"rated": 2, "up": 1, "down": 1, "satisfaction": 0.5} and s["tools_by_intent"]["product_search"]["search_products"] == 10
    assert T.summarize([])["runs"] == 0


def test_tool_wall_time_merges_parallel_calls():
    tm = T.TurnMetrics()
    for n, start, ms in (("a", 100, 400), ("b", 120, 300), ("c", 900, 50)):
        tm.tool({"step": 1, "name": n, "args": "", "valid": True, "ok": True, "status": "ok", "ms": ms, "t_start_ms": start, "parallel": 3})
    assert tm.finish(route="agent")["totals"]["tool_wall_ms"] == 450.0               # 100-500 merged + 900-950, not 750


def test_store_persists_window_feedback_and_ownership(tmp_path):
    f = tmp_path / "m.jsonl"
    st = T.MetricsStore(max_runs=3, file=str(f))
    for i in range(5):
        st.add(make_run(i))
    assert [r["request_id"] for r in st.runs()] == ["req0002", "req0003", "req0004"]
    me = T.hash_user(str(UID))
    assert st.feedback("req0004", me, "up", "nice") and not st.feedback("req0004", "someone-else", "down") and not st.feedback("nope", me, "up")
    again = T.MetricsStore(max_runs=3, file=str(f))                                   # reload from disk, feedback line applied
    assert again.get("req0004")["feedback"]["rating"] == "up" and len(again.runs()) == 3
    assert "TOOL" in T.format_run_trace(again.get("req0004")) and "LLM" in T.format_run_trace(again.get("req0004"))
    assert str(UID) not in json.dumps(again.get("req0004"))


# ------------------------------------------------------------------ endpoints
def client(monkeypatch, tmp_path, *, open_=True, user=uuid.UUID(int=1), ids=""):
    cfg = AssistantConfig(metrics_open=open_, metrics_user_ids=ids, metrics_file="")
    store = T.MetricsStore(10, "")
    for i in range(3):
        store.add(make_run(i))
    monkeypatch.setattr(chat_route.service, "runtime", lambda: (cfg, None, None))
    monkeypatch.setattr(T, "get_store", lambda cfg=None: store)
    app = FastAPI()
    app.include_router(chat_route.router)
    chat_route.register_chat_errors(app)
    app.dependency_overrides[chat_route.require_user] = lambda: user
    return TestClient(app), store


def test_metrics_endpoints_and_access_control(monkeypatch, tmp_path):
    c, store = client(monkeypatch, tmp_path)
    assert c.get("/api/chat/metrics/summary").json()["runs"] == 3
    runs = c.get("/api/chat/metrics/runs?limit=2").json()["runs"]
    assert [r["request_id"] for r in runs] == ["req0002", "req0001"] and runs[0]["tools"] == ["get_budget"]
    one = c.get("/api/chat/metrics/runs/req0001").json()
    assert one["tool_calls"][0]["name"] == "get_budget" and "trace_text" in one and c.get("/api/chat/metrics/runs/zzz").status_code == 404
    closed, _ = client(monkeypatch, tmp_path, open_=False)
    assert closed.get("/api/chat/metrics/summary").status_code == 404
    allowed, _ = client(monkeypatch, tmp_path, open_=False, ids=str(uuid.UUID(int=1)).upper())
    assert allowed.get("/api/chat/metrics/summary").status_code == 200


def test_feedback_endpoint_only_for_the_author(monkeypatch, tmp_path):
    c, store = client(monkeypatch, tmp_path)
    assert c.post("/api/chat/feedback", json={"request_id": "req0001", "rating": "up"}).json() == {"ok": True}
    assert store.get("req0001")["feedback"]["rating"] == "up"
    other, _ = client(monkeypatch, tmp_path, user=uuid.UUID(int=2))
    monkeypatch.setattr(T, "get_store", lambda cfg=None: store)
    r = other.post("/api/chat/feedback", json={"request_id": "req0001", "rating": "down"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_request"
    assert c.post("/api/chat/feedback", json={"request_id": "req0001", "rating": "meh"}).status_code == 422
