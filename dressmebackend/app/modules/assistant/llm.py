"""LLM clients and provider chain:
    Groq gpt-oss (account 1) -> Groq gpt-oss (account 2) -> Qwen (account 1) -> Qwen (account 2) -> OpenRouter gpt-oss -> Gemini.
Every entry is optional: a missing key just removes it. Account 2 = GROQ_API_KEY_2 (a different Groq organization: its own quota
for every model). OpenRouter = OPENROUTER_API_KEY (same gpt-oss model, completely separate quota).

What changed compared with the previous version (all of it comes from the production logs):
  * Qwen is a real second provider. It lives on Groq but has its OWN rate-limit bucket (limits are per model),
    so a gpt-oss 429 no longer means "sleep 15 s", it means "use Qwen now".
  * A provider that still has a fallback behind it FAILS FAST on 429 / 5xx instead of sleeping and retrying
    (the logs show 777 s of rate-limit sleeping in 17 requests). Only the last live provider waits.
  * Circuit breaker: a provider that returned a daily limit / 429 / timeout / 5xx is skipped for a while
    (parsed from the provider's own "try again in ..." text), so a dead Gemini no longer costs 45 s on every step.
  * A malformed tool call (HTTP 400 tool_use_failed) is first tried on the NEXT provider; only if every provider
    fails does it go back to the agent's repair loop.
  * Compatibility shims, so the exact model ids / parameters never take the whole chain down:
      - 400 mentioning reasoning_effort  -> the parameter is dropped and remembered,
      - 400 on tool_choice="required"    -> falls back to "auto" and remembered,
      - 404 / model_not_found / decommissioned -> that provider is skipped for an hour,
      - Qwen "<think>..</think>" blocks and zero-width junk are stripped from every answer,
      - Qwen/hermes-style  <tool_call>{...}</tool_call>  text is converted into a real tool call.
  * Error classes are structured (ProviderError.category), so the user-facing message is accurate
    ("out of quota" is no longer reported as "overloaded, this is not a usage limit").

Nothing is built at import time: a missing key must not prevent FastAPI from starting.
One chain per REQUEST (notes / active / rate_wait_s are not shared); only the provider blocks are global.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

from app.modules.assistant.config import AssistantConfig

log = logging.getLogger("dressme.assistant")

_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"          # dressmebackend/.env

DEFAULT_QWEN_MODEL = "qwen/qwen3.8-27b"      # Groq model id; override with GROQ_QWEN_MODEL (check console.groq.com/docs/models)
QUOTA_CATS = {"daily_limit", "rate_limit"}
FAILOVER_CATS = {"daily_limit", "rate_limit", "overloaded", "timeout", "network", "auth", "model_unavailable"}


class AssistantNotConfigured(RuntimeError):
    """No GROQ_API_KEY / GEMINI_API_KEY."""


class ProviderError(RuntimeError):
    """One provider call failed. `category` drives failover, blocking and the message shown to the user."""

    def __init__(self, category: str, message: str, retry_after: Optional[float] = None):
        super().__init__(message)
        self.category = category
        self.retry_after = retry_after


class ProviderChainError(RuntimeError):
    """Every provider of the chain failed or is cooling down. str() keeps the legacy 'All AI providers ...' prefix."""

    def __init__(self, errors: list[dict]):
        self.errors = errors
        cats = sorted({e["category"] for e in errors})
        quota_only = bool(errors) and all(e["category"] in QUOTA_CATS for e in errors)
        head = "All AI providers out of quota" if quota_only else "All AI providers unavailable"
        super().__init__(f"{head} [{','.join(cats)}]: " + " | ".join(f"{e['provider']}: {e['message'][:150]}" for e in errors))


# ----------------------------------------------------------------------------- secrets
def _dotenv_value(name: str) -> Optional[str]:
    try:
        for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == name:
                return v.strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def get_secret(name: str, default: Optional[str] = None) -> Optional[str]:
    """Environment variable -> dressmebackend/.env -> default. Never logged."""
    return os.getenv(name) or _dotenv_value(name) or default


# ----------------------------------------------------------------------------- text helpers
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u00ad]")
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)


def clean_text(s: Optional[str]) -> str:
    """Strip Qwen <think> blocks and zero-width junk (one gpt-oss answer in the logs was 100% zero-width characters)."""
    if not isinstance(s, str):
        return ""
    s = _THINK.sub("", s)
    if "</think>" in s.lower():                                 # unbalanced: only the closing tag survived
        s = re.split(r"</think>", s, flags=re.I)[-1]
    return _ZERO_WIDTH.sub("", s).strip()


def _parse_wait(text: str, header: Optional[str] = None) -> Optional[float]:
    """Seconds the provider asks us to wait: Retry-After header, Groq 'try again in 6m39.1s', Gemini 'retryDelay: 34s'."""
    if header:
        try:
            return max(0.0, float(header))
        except (TypeError, ValueError):
            pass
    m = re.search(r"try again in\s+((?:\d+(?:\.\d+)?\s*(?:ms|h|m|s)\s*)+)", text, re.I)
    if m:
        mult = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
        return sum(float(v) * mult[u.lower()] for v, u in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|h|m|s)", m.group(1), re.I))
    m = re.search(r"retrydelay\W+(\d+(?:\.\d+)?)s", text, re.I)
    return float(m.group(1)) if m else None


def _salvage_tool_calls(content: str, tool_names: set[str]) -> list[dict]:
    """Qwen / hermes-style tool calls written as text:  <tool_call>{"name": ..., "arguments": {...}}</tool_call>
    (or the whole reply being that JSON object). Only known tool names are accepted."""
    blobs = re.findall(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", content, re.S)
    if not blobs and content.strip().startswith("{") and content.strip().endswith("}"):
        blobs = [content.strip()]
    out = []
    for i, blob in enumerate(blobs):
        try:
            o = json.loads(blob)
        except Exception:
            continue
        name = o.get("name") if isinstance(o, dict) else None
        if name in tool_names:
            args = o.get("arguments", o.get("parameters", {}))
            out.append({"id": f"salvaged_{i}", "type": "function",
                        "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args or {})}})
    return out


# ======================= Groq (also used for Qwen) =======================
def _strip_extra(messages: list[dict]) -> list[dict]:
    """Groq does not know `extra_content` (Gemini thought signatures): remove it from tool calls."""
    out = []
    for m in messages:
        if m.get("tool_calls"):
            m = {**m, "tool_calls": [{k: v for k, v in tc.items() if k != "extra_content"} for tc in m["tool_calls"]]}
        out.append(m)
    return out


class GroqClient:
    """OpenAI-compatible Groq client. Never falls back to an 'offline' answer."""
    BASE = "https://api.groq.com/openai/v1"
    reasoning_effort: Optional[str] = "low"       # without it gpt-oss "thinks" 15-25 s per step
    read_timeout = 30.0
    connect_timeout = 5.0
    max_5xx_retries = 1
    metrics = None                                # TurnMetrics of the current turn (set by FallbackClient.attach_metrics)

    def __init__(self, model: str, api_key: Optional[str] = None, label: str = "groq"):
        self.key = api_key or get_secret("GROQ_API_KEY")
        if not self.key or not self.key.strip():
            raise AssistantNotConfigured("Missing GROQ_API_KEY.")
        self.model = model
        self.client = True
        self.kind = label                         # "groq" / "groq2": the circuit breaker is keyed by (kind, model), so each ACCOUNT needs its own label
        self.rate_wait_s = 0.0                    # seconds spent waiting on an HTTP 429 (visible in the trace)
        self.rate_wait_cap = 20.0                 # longest 429 wait we accept; FallbackClient sets 0 when a fallback exists
        self._attempts = 1
        self._no_required = False                 # provider rejected tool_choice="required"

    @property
    def live(self):
        return bool(self.client and self.key)

    # ------------------------------------------------------------------ HTTP
    def _post(self, body: dict, call: str = "chat_tools") -> dict:
        """One provider call (retries included), measured: latency, tokens, finish_reason, error."""
        started, wait0 = time.perf_counter(), self.rate_wait_s
        self._attempts = 0
        try:
            payload = self._http(body)
        except Exception as e:
            self._record(call, body, started, wait0, None, e)
            raise
        self._record(call, body, started, wait0, payload, None)
        choice = payload["choices"][0]
        msg = dict(choice.get("message") or {})
        msg["content"] = clean_text(msg.get("content")) or None
        calls = msg.get("tool_calls") or []
        for tc in calls:                                           # some providers return arguments as an object
            fn = tc.get("function") or {}
            if not isinstance(fn.get("arguments"), str):
                fn["arguments"] = json.dumps(fn.get("arguments") or {})
        if not calls and msg["content"] and body.get("tools"):
            names = {t["function"]["name"] for t in body["tools"]}
            salvaged = _salvage_tool_calls(msg["content"], names)
            if salvaged:
                msg["tool_calls"], msg["content"] = salvaged, None
        msg["_finish"] = choice.get("finish_reason")
        return msg

    def _record(self, call: str, body: dict, started: float, wait0: float, payload: Optional[dict], error: Optional[Exception]) -> None:
        tm = self.metrics
        if tm is None:
            return
        try:
            ev = {"provider": self.kind, "model": self.model, "call": call, "ok": error is None, "attempts": max(1, self._attempts),
                  "t_start_ms": tm.offset_ms(started), "latency_ms": round((time.perf_counter() - started) * 1000, 1), "rate_wait_s": round(self.rate_wait_s - wait0, 2),
                  "n_messages": len(body.get("messages") or []), "n_tools": len(body.get("tools") or []), "prompt_chars": len(str(body.get("messages"))),
                  "max_tokens": body.get("max_completion_tokens") or body.get("max_tokens"),
                  "forced_tool": ((body.get("tool_choice") or {}).get("function") or {}).get("name") if isinstance(body.get("tool_choice"), dict) else None,
                  "tool_choice": body.get("tool_choice") if isinstance(body.get("tool_choice"), str) else "function"}
            if error is not None:
                t = str(error)
                ev["error"] = t[:300]
                ev["error_kind"] = getattr(error, "category", None) or ("daily_limit" if "DAILY TOKEN LIMIT" in t else "rate_limit" if "429" in t
                                                                          else "tool_use_failed" if ("tool_use_failed" in t or "output_parse_failed" in t)
                                                                          else "overloaded" if re.search(r"HTTP 5\d\d", t) else "other")
            else:
                choice = payload["choices"][0]
                msg_, u = choice.get("message") or {}, payload.get("usage") or {}
                ev.update(finish_reason=choice.get("finish_reason"), prompt_tokens=u.get("prompt_tokens"), completion_tokens=u.get("completion_tokens"), total_tokens=u.get("total_tokens"),
                          reasoning_tokens=(u.get("completion_tokens_details") or {}).get("reasoning_tokens"), cached_tokens=(u.get("prompt_tokens_details") or {}).get("cached_tokens"),
                          queue_time=u.get("queue_time"), prompt_time=u.get("prompt_time"), completion_time=u.get("completion_time"),
                          requested_calls=[{"name": c["function"]["name"], "args": str(c["function"].get("arguments") or "")[:300]} for c in (msg_.get("tool_calls") or []) if c.get("function")],
                          thought=(msg_.get("content") or msg_.get("reasoning") or "")[:400])
            tm.llm(ev)
        except Exception:                                          # measuring must never break an answer
            log.exception("metrics recording failed")

    def _compat_fix(self, body: dict, low: str) -> bool:
        """A 400 caused by an optional parameter this model does not accept: drop it once and retry (instead of failing the turn)."""
        if "reasoning_effort" in body and "reasoning_effort" in low:
            body.pop("reasoning_effort", None)
            self.reasoning_effort = None
            log.warning("%s:%s rejected reasoning_effort: disabled for this provider", self.kind, self.model)
            return True
        if body.get("tool_choice") == "required" and "tool_choice" in low and "tool_use_failed" not in low:
            body["tool_choice"] = "auto"
            self._no_required = True
            log.warning("%s:%s rejected tool_choice=required: using auto", self.kind, self.model)
            return True
        return False

    def _http(self, body: dict) -> dict:
        import requests
        n_rate = n_5xx = 0
        while True:
            self._attempts += 1
            try:
                response = requests.post(f"{self.BASE}/chat/completions",
                                         headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
                                         json=body, timeout=(self.connect_timeout, self.read_timeout))
            except requests.exceptions.Timeout as e:
                raise ProviderError("timeout", f"{self.kind} timeout after {self.read_timeout:g}s ({type(e).__name__})") from e
            except requests.exceptions.RequestException as e:
                raise ProviderError("network", f"{self.kind} network error: {type(e).__name__}: {str(e)[:120]}") from e
            code, text = response.status_code, response.text
            low = text.lower()
            if response.ok:
                payload = response.json()
                if not payload.get("choices"):
                    raise ProviderError("overloaded", f"{self.kind} returned no choices: {str(payload)[:300]}")
                return payload
            if code == 400 and self._compat_fix(body, low):
                continue
            if code == 429:
                wait = _parse_wait(text, response.headers.get("retry-after"))
                if any(k in low for k in ("per day", "perday", "per-day", "(tpd)", "(rpd)")):   # a DAILY limit does not lift in seconds (OpenRouter: "free-models-per-day")
                    raise ProviderError("daily_limit", f"DAILY TOKEN LIMIT reached for {self.kind}:{self.model} (free tier). Detail: " + text[:300], wait)
                n_rate += 1
                if wait is None:
                    wait = 2.0 * n_rate
                if wait <= self.rate_wait_cap and n_rate <= 3:         # only the last live provider waits; the others fail fast
                    slept = max(wait, 1.0) + 0.25
                    self.rate_wait_s += slept
                    time.sleep(slept)
                    continue
                raise ProviderError("rate_limit", f"{self.kind} HTTP 429: {text[:300]}", wait)
            if code in (500, 502, 503, 504):
                n_5xx += 1
                if n_5xx <= self.max_5xx_retries:
                    time.sleep(1.5 * n_5xx)
                    continue
                raise ProviderError("overloaded", f"{self.kind} HTTP {code}: {text[:300]}")
            if code in (401, 403):
                raise ProviderError("auth", f"{self.kind} HTTP {code}: {text[:200]}")
            if code == 404 or (any(k in low for k in ("model_not_found", "decommissioned", "does not exist")) and "model" in low):
                raise ProviderError("model_unavailable", f"{self.kind} HTTP {code}: model '{self.model}' unavailable: {text[:200]}")
            cat = "tool_use_failed" if ("tool_use_failed" in low or "output_parse_failed" in low) else "bad_request"
            raise ProviderError(cat, f"{self.kind} HTTP {code}: {text[:1200]}")

    # ------------------------------------------------------------------ API used by nlu.py and agent.py
    def _effort(self, body: dict) -> dict:
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        return body

    def complete(self, system: str, user: str, max_tokens: int = 1600, json_mode: bool = False) -> str:
        body = self._effort({"model": self.model, "max_completion_tokens": max_tokens, "temperature": 0,
                             "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        # gpt-oss may refuse provider-side JSON validation: JSON is requested in the prompt and parsed/validated by nlu.understand().
        content = self._post(body, "complete").get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("overloaded", f"{self.kind} returned an empty text response.")
        return content

    def _tool_choice(self, force_tool: Optional[str], tool_choice: Optional[str]):
        if force_tool:
            return {"type": "function", "function": {"name": force_tool}}
        if tool_choice == "required" and self._no_required:
            return "auto"
        return tool_choice or "auto"

    def chat_tools(self, messages: list[dict], tools: list[dict], max_tokens: int = 1800, force_tool: Optional[str] = None,
                   tool_choice: Optional[str] = None) -> dict:
        body = self._effort({
            "model": self.model,
            "messages": _strip_extra(messages),
            "tools": tools,
            "tool_choice": self._tool_choice(force_tool, tool_choice),
            "temperature": 0,
            "max_completion_tokens": max_tokens,       # reasoning tokens count: too small truncates the call (HTTP 400)
        })
        return self._post(body)


class QwenClient(GroqClient):
    """Qwen served by Groq (same API key, separate per-model rate limits => an independent quota bucket)."""

    def __init__(self, model: str, api_key: Optional[str] = None, reasoning_effort: Optional[str] = "none", label: str = "qwen"):
        super().__init__(model, api_key, label)
        self.kind = label                                  # "qwen" / "qwen2"
        self.reasoning_effort = reasoning_effort or None   # "none" = no thinking (fast, few tokens); dropped automatically if the model rejects it


DEFAULT_OPENROUTER_MODEL = "openai/gpt-oss-120b:free"      # override with OPENROUTER_MODEL


class OpenRouterClient(GroqClient):
    """gpt-oss-120b from OpenRouter's free pool. OpenAI-compatible, so it reuses GroqClient's HTTP / retry / error classes.
    Differences handled here: `max_tokens` (not max_completion_tokens) and a `reasoning: {effort}` object (not `reasoning_effort`).
    Free pool limits: ~20 requests/min and ~50 requests/day (1000/day after a one-time $10 credit top-up). The agent makes several
    LLM calls per user message, so the daily cap is reached after a few messages: this is a backup bucket, not a primary."""
    BASE = "https://openrouter.ai/api/v1"
    read_timeout = 40.0

    def __init__(self, model: str, api_key: Optional[str] = None, reasoning_effort: Optional[str] = "low"):
        self.key = api_key or get_secret("OPENROUTER_API_KEY")
        if not self.key or not self.key.strip():
            raise AssistantNotConfigured("Missing OPENROUTER_API_KEY.")
        self.model, self.client, self.kind, self.rate_wait_s = model, True, "openrouter", 0.0
        self.rate_wait_cap, self._attempts, self._no_required = 20.0, 1, False
        self.reasoning_effort = None                    # the Groq-style top-level parameter is never sent to OpenRouter
        self._reasoning = reasoning_effort or None

    def _post(self, body: dict, call: str = "chat_tools") -> dict:
        if "max_completion_tokens" in body:
            body["max_tokens"] = body.pop("max_completion_tokens")
        if self._reasoning:
            body["reasoning"] = {"effort": self._reasoning}
        return super()._post(body, call)

    def _compat_fix(self, body: dict, low: str) -> bool:
        if "reasoning" in body and "reasoning" in low:           # model/provider rejects the reasoning object: drop it once, remember
            body.pop("reasoning", None)
            self._reasoning = None
            log.warning("%s:%s rejected reasoning: disabled for this provider", self.kind, self.model)
            return True
        return super()._compat_fix(body, low)


# ======================= Gemini (last resort) =======================
_G_TYPES = {"string", "number", "integer", "boolean", "array", "object"}
_SIG_SKIP = "skip_thought_signature_validator"          # documented value for a call without a real signature


def _gem_schema(node: dict) -> dict:
    """Gemini's OpenAI-compatible endpoint accepts only a subset of JSON-schema: a single `type`, no unions with null,
    no min/max. Pydantic validates everything on our side, nothing is lost."""
    out = {}
    t = node.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "string")
    if t in _G_TYPES:
        out["type"] = t
    if node.get("description"):
        out["description"] = node["description"]
    if isinstance(node.get("enum"), list):
        out["enum"] = [x for x in node["enum"] if x is not None]
    if isinstance(node.get("properties"), dict):
        out["properties"] = {k: _gem_schema(v) for k, v in node["properties"].items()}
    if node.get("required"):
        out["required"] = list(node["required"])
    if isinstance(node.get("items"), dict):
        out["items"] = _gem_schema(node["items"])
    return out


def _gem_tools(tools: list[dict]) -> list[dict]:
    out = []
    for t in tools:
        f = t["function"]
        params = _gem_schema(f.get("parameters") or {})
        fn = {"name": f["name"], "description": f.get("description", "")}
        if params.get("properties"):
            fn["parameters"] = params                  # tool without arguments: no `parameters`
        out.append({"type": "function", "function": fn})
    return out


class GeminiClient(GroqClient):
    """Google Gemini through its OpenAI-compatible endpoint. Same interface as GroqClient."""
    BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
    read_timeout = 40.0
    max_5xx_retries = 1

    def __init__(self, model: str, api_key: Optional[str] = None, reasoning_effort: Optional[str] = "low"):
        self.key = api_key or get_secret("GEMINI_API_KEY")
        if not self.key or not self.key.strip():
            raise AssistantNotConfigured("Missing GEMINI_API_KEY.")
        self.model, self.client, self.kind, self.rate_wait_s = model, True, "gemini", 0.0
        self.rate_wait_cap, self._attempts, self._no_required = 20.0, 1, False
        self.reasoning_effort = reasoning_effort

    def complete(self, system: str, user: str, max_tokens: int = 1600, json_mode: bool = False) -> str:
        body = self._effort({"model": self.model, "max_tokens": max(max_tokens, 1500), "temperature": 0,
                             "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        content = self._post(body, "complete").get("content")
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("overloaded", "Gemini returned an empty text response.")
        return content

    def chat_tools(self, messages: list[dict], tools: list[dict], max_tokens: int = 1800, force_tool: Optional[str] = None,
                   tool_choice: Optional[str] = None) -> dict:
        names, fixed = {}, []
        for m in messages:                       # Gemini wants the function name on tool results and null (not "") content
            if m.get("role") == "assistant" and m.get("tool_calls"):
                for tc in m["tool_calls"]:
                    names[tc["id"]] = tc["function"]["name"]
                tcs = []
                for tc in m["tool_calls"]:       # Gemini 3 requires a thought_signature on every function call of the history
                    ec = dict(tc.get("extra_content") or {})
                    gg = dict(ec.get("google") or {})
                    gg.setdefault("thought_signature", _SIG_SKIP)
                    ec["google"] = gg
                    tcs.append({**tc, "extra_content": ec})
                m = {**m, "content": m.get("content") or None, "tool_calls": tcs}
            if m.get("role") == "tool":
                m = {**m, "name": names.get(m.get("tool_call_id"), "tool")}
            if fixed and m.get("role") == "user" and fixed[-1].get("role") == "user" and isinstance(m.get("content"), str) and isinstance(fixed[-1].get("content"), str):
                fixed[-1] = {**fixed[-1], "content": fixed[-1]["content"] + "\n\n" + m["content"]}     # merge consecutive user turns
                continue
            fixed.append(m)
        body = self._effort({"model": self.model, "messages": fixed, "tools": _gem_tools(tools), "temperature": 0, "max_tokens": max_tokens,
                             "tool_choice": self._tool_choice(force_tool, tool_choice)})
        return self._post(body)


# ======================= provider chain =======================
_PROVIDER_BLOCK: dict = {}                      # (kind, model) -> instant until which the provider is skipped
_BLOCK_CAT: dict = {}                           # (kind, model) -> why (category)
_BLOCK_LOCK = threading.Lock()
_BLOCK_WAIT_MAX = 20.0                          # if EVERY provider is blocked for less than this, wait instead of failing


def _classify(e: Exception) -> tuple[str, Optional[float]]:
    """(category, retry_after) of any exception raised by a provider call."""
    cat = getattr(e, "category", None)
    if cat:
        return cat, getattr(e, "retry_after", None)
    t = str(e)
    if "DAILY TOKEN LIMIT" in t:
        return "daily_limit", None
    if "HTTP 429" in t:
        return "rate_limit", None
    if re.search(r"HTTP 5\d\d", t):
        return "overloaded", None
    if type(e).__name__ in ("ConnectionError", "Timeout", "ReadTimeout", "ConnectTimeout", "ChunkedEncodingError"):
        return "timeout" if "Timeout" in type(e).__name__ else "network", None
    if "tool_use_failed" in t or "output_parse_failed" in t:
        return "tool_use_failed", None
    return "other", None


def _is_failover_error(e) -> bool:
    return _classify(e)[0] in FAILOVER_CATS


def _categories(text: str) -> set[str]:
    m = re.search(r"All AI providers [a-z ]+ \[([a-z_,]+)\]", text)
    if m:
        return set(m.group(1).split(","))
    cats = set()
    if "DAILY TOKEN LIMIT" in text:
        cats.add("daily_limit")
    if "HTTP 429" in text:
        cats.add("rate_limit")
    if re.search(r"HTTP 5\d\d", text):
        cats.add("overloaded")
    return cats


def _is_limit_error(e) -> bool:
    cats = _categories(str(e))
    return bool(cats) and cats <= QUOTA_CATS


def limit_message(n_providers: int = 1) -> str:
    base = "I've reached today's free AI usage limit, so I can't answer right now. "
    if n_providers > 1:
        return base + "All configured AI providers are out of quota. Limits reset automatically (usually within 24 hours), so please try again later."
    return base + "A backup model is not configured yet, so please try again after the limit resets (usually within 24 hours)."


def friendly_llm_error(text, n_providers: int = 1) -> Optional[str]:
    """Message for the user after a provider failure; None for anything else. Accurate about WHY (quota vs. outage)."""
    t = str(text)
    cats = _categories(t)
    if not cats:
        return None
    if cats <= QUOTA_CATS:
        if "daily_limit" in cats:
            return limit_message(n_providers)
        return "Cher is getting a lot of requests right now. Please try again in a minute."
    if cats & QUOTA_CATS:                                       # mixed: some providers out of quota, the others unreachable
        return ("The AI providers are out of free quota or temporarily unreachable right now. "
                "Please try again in a few minutes (quota limits reset automatically, usually within 24 hours).")
    return ("The AI service is temporarily overloaded or unreachable (for example a 503 'high demand' error from the provider). "
            "Please try again in a minute.")


class FallbackClient:
    """Tries providers in order (gpt-oss -> Qwen -> Gemini). Quota / availability errors (429, 5xx, timeouts, network,
    auth, unknown model) switch provider, and the failing provider is blocked for as long as ITS OWN message says
    (daily limit: until reset; per-minute limit: the retry-after; outage: a short circuit-breaker window).
    A malformed tool call (400 tool_use_failed) is tried on the next provider; if all fail, it is raised so the agent loop
    can repair it."""

    def __init__(self, clients: list, cooldown_s: int = 900):
        self.clients = list(clients)
        self.cooldown_s = cooldown_s
        self.active = self.clients[0]
        self.notes: list[str] = []
        self._wait_s = 0.0

    def attach_metrics(self, tm) -> None:
        """Every HTTP call of every provider of the chain is recorded in `tm` (failures and switches included)."""
        for c in self.clients:
            c.metrics = tm

    @property
    def live(self):
        return any(c.live for c in self.clients)

    @property
    def model(self):
        return self.active.model

    @property
    def rate_wait_s(self):
        return self._wait_s + sum(getattr(c, "rate_wait_s", 0.0) for c in self.clients)

    # ---- blocks
    @staticmethod
    def _key(c):
        return (c.kind, c.model)

    def _remaining(self, c) -> float:
        with _BLOCK_LOCK:
            return max(0.0, _PROVIDER_BLOCK.get(self._key(c), 0.0) - time.time())

    def _block(self, c, category: str, retry_after: Optional[float]) -> None:
        if category == "daily_limit":
            secs = min(max(retry_after or self.cooldown_s, 60.0), 6 * 3600.0)
        elif category == "rate_limit":
            secs = min(max(retry_after or 5.0, 1.0), 60.0)
        elif category in ("auth", "model_unavailable"):
            secs = 3600.0
        elif category == "timeout":
            secs = 60.0
        elif category in ("overloaded", "network"):
            secs = 15.0
        else:
            return
        with _BLOCK_LOCK:
            _PROVIDER_BLOCK[self._key(c)] = time.time() + secs
            _BLOCK_CAT[self._key(c)] = category

    def _call(self, method: str, *a, **kw):
        errors: list[dict] = []
        waited = False
        live = [c for c in self.clients if c.live]
        while True:
            cands = [c for c in live if self._remaining(c) <= 0]
            if cands or waited or not live:
                break
            soonest = min(self._remaining(c) for c in live)
            if soonest > _BLOCK_WAIT_MAX:
                break
            time.sleep(soonest + 0.25)                         # everyone is rate-limited for a few seconds: wait once
            self._wait_s += soonest + 0.25
            waited = True
        for c in live:
            if c not in cands:
                with _BLOCK_LOCK:
                    cat = _BLOCK_CAT.get(self._key(c), "rate_limit")
                errors.append({"provider": c.kind, "category": cat, "message": f"{'DAILY TOKEN LIMIT' if cat == 'daily_limit' else cat} (cooling down)"})
        first_tool_error: Optional[Exception] = None
        for i, c in enumerate(cands):
            c.rate_wait_cap = 0.0 if i < len(cands) - 1 else 20.0      # only the LAST candidate is allowed to sleep on a 429
            try:
                out = getattr(c, method)(*a, **kw)
            except Exception as e:
                cat, retry_after = _classify(e)
                if cat == "tool_use_failed" and i < len(cands) - 1:     # let the next model try to produce a valid tool call
                    first_tool_error = first_tool_error or e
                    self.notes.append(f"{c.kind}:{c.model} produced a malformed tool call -> trying next provider")
                    continue
                if cat == "tool_use_failed":
                    raise (first_tool_error or e)
                if cat not in FAILOVER_CATS:
                    raise
                self._block(c, cat, retry_after)
                self.notes.append(f"{c.kind}:{c.model} unavailable ({cat}: {str(e)[:90]}) -> trying next provider")
                errors.append({"provider": c.kind, "category": cat, "message": str(e)})
                continue
            if c is not self.active:
                self.notes.append(f"now using {c.kind}:{c.model}")
                self.active = c
            return out
        if first_tool_error is not None:
            raise first_tool_error
        raise ProviderChainError(errors)

    def complete(self, *a, **kw):
        return self._call("complete", *a, **kw)

    def chat_tools(self, *a, **kw):
        return self._call("chat_tools", *a, **kw)


def _cfg(cfg, name, default):
    v = getattr(cfg, name, None)
    return default if v in (None, "") else v


def build_chain(groq_model: str, cfg: AssistantConfig) -> FallbackClient:
    """gpt-oss (Groq) -> Qwen (Groq, own quota bucket) -> Gemini. A missing key just removes that provider from the chain."""
    chain = []
    groq_keys: list[str] = []                                       # one entry per Groq ACCOUNT (limits are per organization)
    for env_name in ("GROQ_API_KEY", "GROQ_API_KEY_2"):
        k = (get_secret(env_name) or "").strip()
        if k and k not in groq_keys:                                # the same key twice = same quota: ignored
            groq_keys.append(k)
    labels = ["groq", "groq2"]
    for i, k in enumerate(groq_keys):                               # gpt-oss on account 1, then gpt-oss on account 2
        chain.append(GroqClient(groq_model, k, labels[i]))
    qwen_model = _cfg(cfg, "qwen_model", None) or get_secret("GROQ_QWEN_MODEL") or DEFAULT_QWEN_MODEL
    if groq_keys and str(get_secret("QWEN_ENABLED", "1")).lower() not in ("0", "false", "no", "off") and qwen_model != groq_model:
        effort = _cfg(cfg, "qwen_reasoning_effort", None) or get_secret("QWEN_REASONING_EFFORT") or "none"
        for i, k in enumerate(groq_keys):                           # then Qwen on account 1, Qwen on account 2 (own rate-limit bucket each)
            chain.append(QwenClient(qwen_model, k, None if str(effort).lower() == "off" else effort, label=("qwen", "qwen2")[i]))
    or_key = get_secret("OPENROUTER_API_KEY")
    if or_key and or_key.strip() and str(get_secret("OPENROUTER_ENABLED", "1")).lower() not in ("0", "false", "no", "off"):
        or_model = _cfg(cfg, "openrouter_model", None) or get_secret("OPENROUTER_MODEL") or DEFAULT_OPENROUTER_MODEL
        or_effort = _cfg(cfg, "openrouter_reasoning_effort", None) or get_secret("OPENROUTER_REASONING_EFFORT") or "low"
        chain.append(OpenRouterClient(or_model, or_key, None if str(or_effort).lower() in ("off", "none") else or_effort))
    gem_key = get_secret("GEMINI_API_KEY")
    if gem_key and gem_key.strip():
        chain.append(GeminiClient(cfg.gemini_model, gem_key, cfg.gemini_reasoning_effort))
    if not chain:
        raise AssistantNotConfigured("Set GROQ_API_KEY, OPENROUTER_API_KEY and/or GEMINI_API_KEY (environment or dressmebackend/.env).")
    return FallbackClient(chain, cfg.provider_cooldown_s)


def build_llms(cfg: AssistantConfig) -> tuple[FallbackClient, FallbackClient]:
    """(intent-extraction llm, agent-loop llm): two independent chains, created per request."""
    return build_chain(cfg.understand_model, cfg), build_chain(cfg.agent_model, cfg)
