"""Tests of the agent-LOOP fixes (not of the tools): the loop is run against a tiny fake ToolBox and a scripted LLM, so these tests do not
depend on the backends, P5/P6 or the catalog.

    cd dressmebackend && python -m pytest tests/test_agent_loop_fixes.py -q
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.modules.assistant import agent as ag
from app.modules.assistant.llm import ProviderChainError, friendly_llm_error
from app.modules.assistant.nlu import understand


# ------------------------------------------------------------------ fakes
class FinalArgs(BaseModel):
    message: str
    product_ids: list[str] = []
    outfit_ids: list[str] = []
    assumptions: list[str] = []


class SearchArgs(BaseModel):
    query: str


class AskArgs(BaseModel):
    question: str


class ToolError(Exception):
    pass


class FakeLedger:
    hard, soft, relaxed, corrections, assumed = {"budget_cap_tnd": 100.0}, {}, [], [], []

    def show(self):
        return "CONSTRAINT LEDGER fake\nHARD: budget_cap_tnd=100\n"


class FakeTM:
    stage = step = None

    def offset_ms(self, t=None): return 0.0
    def set_current_tool(self, n): pass
    def add_step(self, r): self.steps = getattr(self, "steps", []) + [r]
    def tool(self, r): self.tools = getattr(self, "tools", []) + [r]
    def llm(self, e): pass


class FakeBox:
    """search_products(args) can be scripted through FakeBox.search_script (list of callables / values)."""
    search_script: list = []
    searches = 0

    def __init__(self, be, intent, ledger, cfg, ask_mode, **kw):
        self.image, self.allowed_urls, self.link_now = None, [], False
        self.L, self.metrics, self.question, self.final, self.obstacles, self.checked = ledger, None, None, None, [], set()
        self.plain_accepts = True

    def search_products(self, a):
        FakeBox.searches += 1
        item = FakeBox.search_script.pop(0) if FakeBox.search_script else {"results": [{"id": "P001"}]}
        return item() if callable(item) else item

    def final_answer(self, a: FinalArgs):
        self.final = a
        return {"accepted": True}

    def ask_user(self, a: AskArgs):
        self.question = a.question
        return {"asked": True}

    def try_plain_final(self, content):
        if "ACCEPT" in content:
            self.final = FinalArgs(message=content)
            return True
        return False

    def safe_answer(self): return None
    def ui(self, a): return {"products": [], "outfits": []}


class FakeLLM:
    live, model, clients = True, "fake", [1]

    def __init__(self, policy):
        self.policy, self.n, self.calls = policy, 0, []

    def chat_tools(self, messages, tools, max_tokens=0, force_tool=None, tool_choice=None):
        self.n += 1
        self.calls.append({"messages": [dict(m) for m in messages], "force": force_tool, "choice": tool_choice})
        out = self.policy(self.n, messages)
        if isinstance(out, Exception):
            raise out
        return out


def tc(name, **args):
    import json
    return {"id": f"call_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def msg(*calls, content=None):
    return {"role": "assistant", "content": content, "tool_calls": list(calls)}


def final(text="All good."):
    return msg(tc("final_answer", message=text))


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    monkeypatch.setattr(ag, "ToolBox", FakeBox)
    monkeypatch.setattr(ag, "FinalArgs", FinalArgs)
    monkeypatch.setattr(ag, "ToolError", ToolError)
    monkeypatch.setattr(ag, "TOOL_MODELS", {"search_products": SearchArgs, "final_answer": FinalArgs, "ask_user": AskArgs})
    monkeypatch.setattr(ag, "build_ledger", lambda intent, budget: FakeLedger())
    monkeypatch.setattr(ag, "tool_specs", lambda *a, **k: [{"type": "function", "function": {"name": n}} for n in ("search_products", "final_answer", "ask_user")])
    FakeBox.search_script, FakeBox.searches = [], 0


CFG = SimpleNamespace(max_steps=6, max_retries=2, max_replans=2, tool_workers=2, tool_timeouts={}, tool_timeout_s=0.3, ask_mode="assume")
BE = SimpleNamespace(budget=lambda: {"declared": False})


def run(policy, text="I need a dress", cfg=CFG):
    llm = FakeLLM(policy)
    r = ag.agent_run(understand(text, use_llm=False), text, ag.Trace(), BE, cfg, llm, metrics=FakeTM())
    return r, llm


# ------------------------------------------------------------------ prompt caching: static prefix, dynamic tail
def test_system_prompt_is_identical_on_every_step_and_context_is_a_trailing_message():
    def policy(n, m):
        return msg(tc("search_products", query=f"dress {n}")) if n < 3 else final()
    r, llm = run(policy)
    assert r.route == "agent"
    systems = {c["messages"][0]["content"] for c in llm.calls}
    assert len(systems) == 1, "the system message must never change (Groq caches identical prefixes; cached tokens are free for rate limits)"
    sys_text = systems.pop()
    assert "budget_cap_tnd=100" not in sys_text and "Steps left:" not in sys_text, "ledger values and the step counter belong in the trailing context, not the system prompt"
    for i, c in enumerate(llm.calls):
        last = c["messages"][-1]
        assert last["role"] == "user" and last["content"].startswith("[STEP CONTEXT") and f"Steps left: {CFG.max_steps - i}" in last["content"]
        assert sum("[STEP CONTEXT" in str(x.get("content")) for x in c["messages"][1:]) == 1, "contexts of earlier steps must not pile up in the history"


def test_history_prefix_is_stable_between_steps():
    def policy(n, m):
        return msg(tc("search_products", query=f"dress {n}")) if n < 4 else final()
    _, llm = run(policy)
    a, b = llm.calls[1]["messages"][:-1], llm.calls[2]["messages"][:-1]
    assert b[:len(a)] == a, "every message before the trailing context must be byte-identical to the previous step (cache hit)"


# ------------------------------------------------------------------ tool_choice
def test_every_normal_step_requires_a_tool_call_and_the_last_steps_force_final_answer():
    def policy(n, m):
        return msg(tc("search_products", query=f"q{n}"))                  # never finishes by itself
    _, llm = run(policy)
    normal = [c for c in llm.calls if c["force"] is None]
    assert normal and all(c["choice"] == "required" for c in normal)
    assert llm.calls[-1]["force"] == "final_answer" and llm.calls[-2]["force"] == "final_answer"


def test_require_tool_call_can_be_switched_off_in_config():
    cfg = SimpleNamespace(**{**CFG.__dict__, "require_tool_call": False})
    _, llm = run(lambda n, m: final(), cfg=cfg)
    assert llm.calls[0]["choice"] is None


# ------------------------------------------------------------------ no-tool turns
def test_a_turn_without_a_tool_call_does_not_replay_the_models_leaked_reasoning():
    def policy(n, m):
        return {"role": "assistant", "content": None, "reasoning": "We need to call final_answer with the outfit", "tool_calls": []} if n == 1 else final()
    r, llm = run(policy)
    assert r.route == "agent" and r.stats["no_tool_turns"] == 1
    replay = llm.calls[1]["messages"]
    assert not any(x["role"] == "assistant" and "We need to call" in str(x.get("content")) for x in replay)
    assert any("must reply with a tool call" in str(x.get("content")) for x in replay)


def test_two_no_tool_turns_in_a_row_force_final_answer():
    def policy(n, m):
        return {"role": "assistant", "content": "hmm", "tool_calls": []} if n <= 2 else final()
    r, llm = run(policy)
    assert r.route == "agent" and llm.calls[2]["force"] == "final_answer"


def test_a_model_that_never_calls_a_tool_ends_in_an_explicit_error_not_a_hang():
    r, llm = run(lambda n, m: {"role": "assistant", "content": "I think you should buy a dress.", "tool_calls": []})
    assert r.route == "agent_error" and r.stats["steps"] == CFG.max_steps          # same contract as before: bounded by max_steps, explicit error


# ------------------------------------------------------------------ garbage plain-text answers (the 'rain' bug)
@pytest.mark.parametrize("junk", ['\u200b\u200b{"assumptions": [], "outfit_ids": []}\u200b', "\u200b" * 60, '{"assumptions": ["rain"]}  ACCEPT', "<b>ACCEPT ACCEPT</b>"])
def test_json_blob_or_invisible_text_is_never_accepted_as_a_final_answer(junk):
    def policy(n, m):
        return {"role": "assistant", "content": junk, "tool_calls": []} if n == 1 else final("Real answer for the user.")
    r, _ = run(policy)
    assert r.route == "agent" and r.answer.startswith("Real answer"), r.answer


def test_a_real_plain_sentence_that_passes_verification_is_still_accepted():
    r, llm = run(lambda n, m: {"role": "assistant", "content": "ACCEPT: wear your white shirt and black jeans.", "tool_calls": []})
    assert r.route == "agent" and llm.n == 1 and r.stats["no_tool_turns"] == 0


def test_raw_json_final_answer_is_still_salvaged():
    r, _ = run(lambda n, m: {"role": "assistant", "content": '{"message": "Here you go."}', "tool_calls": []})
    assert r.route == "agent" and r.answer.startswith("Here you go")


# ------------------------------------------------------------------ timeouts vs duplicates
def test_a_timed_out_call_can_be_retried_once_and_is_not_flagged_duplicate():
    FakeBox.search_script = [lambda: time.sleep(0.6) or {"results": []}, {"results": [{"id": "P001"}]}]
    def policy(n, m):
        return msg(tc("search_products", query="shirt")) if n <= 2 else final()
    r, llm = run(policy)
    assert r.route == "agent" and r.stats["duplicates"] == 0 and FakeBox.searches == 2
    assert "tool timeout" in llm.calls[1]["messages"][-2]["content"] and "retry" in llm.calls[1]["messages"][-2]["content"].lower()


def test_a_successful_call_repeated_is_still_a_duplicate():
    def policy(n, m):
        return msg(tc("search_products", query="shirt")) if n <= 2 else final()
    r, _ = run(policy)
    assert r.stats["duplicates"] == 1 and FakeBox.searches == 1


def test_a_call_that_keeps_timing_out_is_only_retried_once():
    FakeBox.search_script = [lambda: time.sleep(0.6) or {}, lambda: time.sleep(0.6) or {}]
    def policy(n, m):
        return msg(tc("search_products", query="shirt")) if n <= 3 else final()
    r, _ = run(policy)
    assert FakeBox.searches == 2 and r.stats["duplicates"] == 1


# ------------------------------------------------------------------ provider failures shown to the user
def test_quota_plus_outage_message_is_accurate():
    err = ProviderChainError([{"provider": "groq", "category": "daily_limit", "message": "DAILY TOKEN LIMIT"}, {"provider": "qwen", "category": "daily_limit", "message": "DAILY TOKEN LIMIT"},
                              {"provider": "gemini", "category": "timeout", "message": "timeout"}])
    r, _ = run(lambda n, m: err)
    assert r.route == "agent_error" and "quota" in r.answer and "not a usage limit" not in r.answer
    assert friendly_llm_error(str(err), 3) == r.answer


def test_malformed_tool_call_reaches_the_repair_nudge_without_costing_a_step():
    def policy(n, m):
        return RuntimeError('groq HTTP 400: {"error":{"code":"tool_use_failed","message":"bad json"}}') if n == 1 else final()
    r, llm = run(policy)
    assert r.route == "agent" and r.stats["invalid_calls"] == 1 and r.stats["steps"] == 1       # provider rejections do not consume a step
