"""Observability for Cher: one RUN record per chat turn, a bounded in-memory store (+ JSONL file), and aggregate metrics.

A run records, with timings relative to the start of the turn (so a UI can draw a waterfall):
  * llm_calls      every HTTP call to Groq/Gemini: provider, model, stage (understand|agent), step, latency, tokens (prompt /
                   completion / reasoning / cached), provider timings, finish_reason, errors + failover, the tool calls the
                   model REQUESTED and its short "thought".
  * steps          one entry per agent-loop iteration: outcome (tools | rejected | malformed | no_tool | error), thought, tool names.
  * tool_calls     every tool the agent called: arguments, validity, status (ok | error | invalid | duplicate | timeout |
                   rejected), latency, parallel group size, result preview / error.
  * backend_calls  the internal calls a tool made (closet, M4 outfits, M5 gaps, M6A search, P6 evaluate...) with latency.
  * totals / agent quality signals (invalid-call rate, duplicates, replans, forced final answer, relaxed constraints...).

Privacy: the user id is stored hashed; message / answer text is stored (truncated) unless ASSISTANT_METRICS_STORE_TEXT=0;
photos are never stored. Nothing here reaches the LLM.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
from collections import Counter, OrderedDict, defaultdict, deque
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("dressme.assistant.metrics")
_ROOT = Path(__file__).resolve().parents[3]                        # dressmebackend/


def hash_user(user_id: str) -> str:
    return hashlib.sha256(("dressme-metrics:" + str(user_id)).encode()).hexdigest()[:10]


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


# =============================================================================== per-turn recorder
class TurnMetrics:
    """Collects everything about ONE chat turn. Thread-safe (tools run in parallel threads)."""

    def __init__(self, request_id: str = "", user_id: str = "", session_id: str = "", text: str = "", *, store_text: bool = True, had_image: bool = False):
        self.request_id, self.user, self.session = request_id, hash_user(user_id) if user_id else "", (session_id or "")[:8]
        self.text, self.store_text, self.had_image = text, store_text, had_image
        self.t0 = time.perf_counter()
        self.started_at = time.time()
        self.stage, self.step = "understand", 0
        self.llm_calls: list[dict] = []
        self.tool_calls: list[dict] = []
        self.backend_calls: list[dict] = []
        self.steps: list[dict] = []
        self.phases: dict[str, float] = {}
        self._lock = threading.Lock()
        self._tl = threading.local()

    # ---- helpers
    def offset_ms(self, perf: Optional[float] = None) -> float:
        return _ms((perf if perf is not None else time.perf_counter()) - self.t0)

    def begin_phase(self, name: str) -> None:
        self.stage = name
        self.phases[f"_{name}_t0"] = time.perf_counter()

    def end_phase(self, name: str) -> None:
        t = self.phases.pop(f"_{name}_t0", None)
        if t is not None:
            self.phases[f"{name}_ms"] = _ms(time.perf_counter() - t)

    # ---- events
    def llm(self, event: dict) -> None:
        with self._lock:
            self.llm_calls.append({**event, "stage": self.stage, "step": self.step if self.stage == "agent" else 0})

    def add_step(self, entry: dict) -> None:
        with self._lock:
            self.steps.append(entry)

    def set_current_tool(self, name: Optional[str]) -> None:
        self._tl.tool = name                                         # lets backend calls know which tool triggered them

    def backend(self, name: str, ms: float, ok: bool, started_perf: float) -> None:
        with self._lock:
            self.backend_calls.append({"name": name, "tool": getattr(self._tl, "tool", None), "ms": round(ms, 1), "ok": ok, "t_start_ms": self.offset_ms(started_perf)})

    def tool(self, event: dict) -> None:
        with self._lock:
            self.tool_calls.append(event)

    # ---- result
    def finish(self, *, route: str, intent: Any = None, answer: str = "", cards: Optional[list] = None, data: Optional[dict] = None,
               stats: Optional[dict] = None, replans: int = 0, error: Optional[str] = None) -> dict:
        data = data or {}
        total_ms = self.offset_ms()
        sums = Counter()
        for c in self.llm_calls:
            for k in ("prompt_tokens", "completion_tokens", "reasoning_tokens", "cached_tokens", "total_tokens"):
                sums[k] += int(c.get(k) or 0)
        ok_llm = [c for c in self.llm_calls if c.get("ok")]
        ok_tools = [t for t in self.tool_calls if t["status"] == "ok"]
        llm_ms = round(sum(c.get("latency_ms", 0) for c in self.llm_calls), 1)
        # wall-clock time spent in tools: parallel calls overlap, so merge their intervals instead of summing
        spans = sorted((t["t_start_ms"], t["t_start_ms"] + t["ms"]) for t in self.tool_calls if t.get("t_start_ms") is not None)
        tool_wall, cur_s, cur_e = 0.0, None, None
        for s_, e_ in spans:
            if cur_e is None or s_ > cur_e:
                tool_wall += (cur_e - cur_s) if cur_e is not None else 0
                cur_s, cur_e = s_, e_
            else:
                cur_e = max(cur_e, e_)
        if cur_e is not None:
            tool_wall += cur_e - cur_s
        st = dict(stats or {})
        run = {
            "request_id": self.request_id, "ts": round(self.started_at, 3), "user": self.user, "session": self.session,
            "text": self.text[:300] if self.store_text else None, "answer": (answer or "")[:600] if self.store_text else None,
            "had_image": self.had_image, "route": route, "error": (error or None) and str(error)[:300],
            "intent": ({"name": intent.name, "language": intent.language, "source": intent.source, "engines": list(intent.engines or [])} if intent is not None else None),
            "latency_ms": total_ms, "phases": {k: v for k, v in self.phases.items() if not k.startswith("_")},
            "totals": {"llm_calls": len(self.llm_calls), "llm_errors": len(self.llm_calls) - len(ok_llm), "llm_ms": llm_ms, "tool_calls": len(self.tool_calls),
                       "tool_ok": len(ok_tools), "tool_wall_ms": round(tool_wall, 1), "backend_calls": len(self.backend_calls),
                       "rate_wait_s": round(sum(c.get("rate_wait_s", 0) for c in self.llm_calls), 2),
                       "failovers": len({c["provider"] for c in self.llm_calls if c.get("stage") == "agent"}) - 1 if self.llm_calls else 0,
                       **{k: sums[k] for k in ("prompt_tokens", "completion_tokens", "reasoning_tokens", "cached_tokens", "total_tokens")}},
            "agent": {"steps": st.get("steps", 0), "llm_calls": st.get("llm_calls", 0), "tool_calls": st.get("tool_calls", 0), "valid_calls": st.get("valid_calls", 0),
                      "invalid_calls": st.get("invalid_calls", 0), "duplicates": st.get("duplicates", 0), "no_tool_turns": st.get("no_tool_turns", 0),
                      "retries": st.get("retries", 0), "replans": replans, "forced_final": any(s.get("forced") for s in self.steps),
                      "relaxed": len(data.get("relaxed") or []), "corrections": len(data.get("corrections") or []), "obstacles": len(data.get("obstacles") or []),
                      "assumptions": len(data.get("assumptions") or []), "provider": data.get("provider")},
            "cards": [c.get("type") if isinstance(c, dict) else getattr(c, "type", None) for c in (cards or [])],
            "llm_calls": self.llm_calls, "steps": self.steps, "tool_calls": self.tool_calls, "backend_calls": self.backend_calls,
            "feedback": None,
        }
        return run


# =============================================================================== store
class MetricsStore:
    def __init__(self, max_runs: int = 500, file: str = "", file_max_mb: int = 20):
        self.max_runs, self.file_max = max_runs, file_max_mb * 1024 * 1024
        self._runs: "OrderedDict[str, dict]" = OrderedDict()
        self._lock = threading.Lock()
        self.counters: Counter = Counter()                           # rejected before reaching the agent (rate_limited, busy...)
        self.path: Optional[Path] = None
        if file:
            p = Path(file)
            self.path = p if p.is_absolute() else _ROOT / p
            self._load()

    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            rows = deque(maxlen=self.max_runs * 3)
            with self.path.open(encoding="utf-8") as f:
                rows.extend(f)
            for line in rows:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if obj.get("type") == "feedback":
                    r = self._runs.get(obj.get("request_id"))
                    if r is not None:
                        r["feedback"] = {"rating": obj.get("rating"), "comment": obj.get("comment")}
                elif obj.get("request_id"):
                    self._runs[obj["request_id"]] = obj
            while len(self._runs) > self.max_runs:
                self._runs.popitem(last=False)
        except Exception:
            log.exception("could not load the metrics file")

    def _append(self, obj: dict) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > self.file_max:
                return                                               # cap reached: keep the in-memory window, stop writing
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(obj, default=str, ensure_ascii=False) + "\n")
        except Exception:
            log.exception("could not write the metrics file")

    def add(self, run: dict) -> None:
        with self._lock:
            self._runs[run["request_id"]] = run
            while len(self._runs) > self.max_runs:
                self._runs.popitem(last=False)
            self._append(run)

    def bump(self, key: str) -> None:
        with self._lock:
            self.counters[key] += 1

    def get(self, request_id: str) -> Optional[dict]:
        with self._lock:
            return self._runs.get(request_id)

    def runs(self, limit: int = 200) -> list[dict]:
        with self._lock:
            return list(self._runs.values())[-max(1, limit):]

    def feedback(self, request_id: str, user: str, rating: str, comment: str = "") -> bool:
        with self._lock:
            r = self._runs.get(request_id)
            if r is None or r.get("user") != user:                   # only the author of the turn can rate it
                return False
            r["feedback"] = {"rating": rating, "comment": (comment or "")[:300]}
            self._append({"type": "feedback", "request_id": request_id, "rating": rating, "comment": (comment or "")[:300], "ts": round(time.time(), 3)})
            return True


_store: Optional[MetricsStore] = None
_store_lock = threading.Lock()


def get_store(cfg=None) -> MetricsStore:
    global _store
    with _store_lock:
        if _store is None:
            if cfg is None:
                from app.modules.assistant.config import load_config
                cfg = load_config()
            _store = MetricsStore(cfg.metrics_max_runs, cfg.metrics_file, cfg.metrics_file_max_mb)
        return _store


def compact(run: dict) -> dict:
    """List-view of a run (no per-call detail)."""
    return {k: run.get(k) for k in ("request_id", "ts", "text", "route", "error", "latency_ms", "intent", "cards", "feedback", "had_image")} | {
        "totals": run.get("totals"), "agent": {k: (run.get("agent") or {}).get(k) for k in ("steps", "replans", "invalid_calls", "duplicates", "forced_final", "provider")},
        "tools": [t["name"] for t in run.get("tool_calls", [])]}


# =============================================================================== aggregates
def pct(values: list[float], p: float) -> Optional[float]:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    return round(v[min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))], 1)          # nearest-rank


def _lat(values: list[float]) -> dict:
    return {"n": len(values), "avg": round(sum(values) / len(values), 1) if values else None, "p50": pct(values, 50), "p90": pct(values, 90), "p95": pct(values, 95), "max": round(max(values), 1) if values else None}


def _rate(num: float, den: float) -> Optional[float]:
    return round(num / den, 3) if den else None


def tool_sequence(run: dict) -> str:
    """'get_closet_summary → suggest_outfits + search_products → final_answer': calls of the same step joined by '+'."""
    by_step: "OrderedDict[int, list[str]]" = OrderedDict()
    for t in sorted(run.get("tool_calls", []), key=lambda t: (t.get("step", 0), t.get("t_start_ms") or 0)):
        by_step.setdefault(t.get("step", 0), []).append(t["name"] + ("✗" if t["status"] not in ("ok",) else ""))
    return " → ".join(" + ".join(v) for v in by_step.values()) or "(no tool)"


def summarize(runs: list[dict], counters: Optional[dict] = None) -> dict:
    n = len(runs)
    out: dict = {"runs": n, "window": {"from": runs[0]["ts"] if runs else None, "to": runs[-1]["ts"] if runs else None}, "rejected_before_agent": dict(counters or {})}
    if not runs:
        return out
    routes = Counter(r["route"] for r in runs)
    out["routes"] = dict(routes)
    out["error_rate"] = _rate(routes.get("agent_error", 0), n)
    out["ask_rate"] = _rate(routes.get("agent_ask", 0), n)
    out["latency_ms"] = {"total": _lat([r["latency_ms"] for r in runs]), "understand": _lat([r["phases"].get("understand_ms") for r in runs if r["phases"].get("understand_ms") is not None]),
                         "agent": _lat([r["phases"].get("agent_ms") for r in runs if r["phases"].get("agent_ms") is not None]),
                         "llm_per_turn": _lat([r["totals"]["llm_ms"] for r in runs]), "tools_wall_per_turn": _lat([r["totals"]["tool_wall_ms"] for r in runs])}
    toks = [r["totals"]["total_tokens"] for r in runs]
    out["tokens"] = {"per_turn": _lat(toks), "total": sum(toks), "prompt": sum(r["totals"]["prompt_tokens"] for r in runs), "completion": sum(r["totals"]["completion_tokens"] for r in runs),
                     "reasoning": sum(r["totals"]["reasoning_tokens"] for r in runs), "cached": sum(r["totals"]["cached_tokens"] for r in runs)}
    # ---- LLM calls
    calls = [dict(c, _run=r["request_id"]) for r in runs for c in r["llm_calls"]]
    by_model: dict = defaultdict(list)
    for c in calls:
        by_model[f"{c.get('provider')}:{c.get('model')}"].append(c)
    models = {}
    for k, cs in by_model.items():
        ok = [c for c in cs if c.get("ok")]
        comp, secs = sum(c.get("completion_tokens") or 0 for c in ok), sum((c.get("completion_time") or c["latency_ms"] / 1000) for c in ok)
        models[k] = {"calls": len(cs), "errors": len(cs) - len(ok), "error_rate": _rate(len(cs) - len(ok), len(cs)), "latency_ms": _lat([c["latency_ms"] for c in ok]),
                     "prompt_tokens": sum(c.get("prompt_tokens") or 0 for c in cs), "completion_tokens": comp, "reasoning_tokens": sum(c.get("reasoning_tokens") or 0 for c in cs),
                     "avg_prompt_tokens": _rate(sum(c.get("prompt_tokens") or 0 for c in ok), len(ok)), "tokens_per_s": round(comp / secs, 1) if secs else None,
                     "rate_wait_s": round(sum(c.get("rate_wait_s") or 0 for c in cs), 1), "finish": dict(Counter(c.get("finish_reason") for c in ok)),
                     "error_kinds": dict(Counter(c.get("error_kind") for c in cs if not c.get("ok")))}
    out["llm"] = {"calls": len(calls), "per_turn": _lat([r["totals"]["llm_calls"] for r in runs]), "by_model": models,
                  "by_stage": {s: {"calls": sum(1 for c in calls if c["stage"] == s), "tokens": sum(c.get("total_tokens") or 0 for c in calls if c["stage"] == s),
                                   "latency_ms": _lat([c["latency_ms"] for c in calls if c["stage"] == s and c.get("ok")])} for s in ("understand", "agent")},
                  "failover_turns": sum(1 for r in runs if r["totals"]["failovers"] > 0), "forced_tool_calls": sum(1 for c in calls if c.get("forced_tool"))}
    # ---- agent behaviour / quality signals
    ag = [r["agent"] for r in runs]
    tc_total, tc_valid = sum(a["tool_calls"] for a in ag), sum(a["valid_calls"] for a in ag)
    clean = sum(1 for a in ag if a["replans"] == 0 and a["invalid_calls"] == 0 and a["duplicates"] == 0 and a["no_tool_turns"] == 0)
    out["agent"] = {"steps": _lat([a["steps"] for a in ag]), "tool_calls_per_turn": _lat([a["tool_calls"] for a in ag]), "valid_call_rate": _rate(tc_valid, tc_total),
                    "invalid_call_rate": _rate(sum(a["invalid_calls"] for a in ag), tc_total), "duplicate_call_rate": _rate(sum(a["duplicates"] for a in ag), tc_total),
                    "clean_run_rate": _rate(clean, n), "replan_rate": _rate(sum(1 for a in ag if a["replans"]), n), "forced_final_rate": _rate(sum(1 for a in ag if a["forced_final"]), n),
                    "no_tool_turn_rate": _rate(sum(1 for a in ag if a["no_tool_turns"]), n), "retry_rate": _rate(sum(1 for a in ag if a["retries"]), n),
                    "relaxed_constraints_rate": _rate(sum(1 for a in ag if a["relaxed"]), n), "assumption_rate": _rate(sum(1 for a in ag if a["assumptions"]), n),
                    "steps_histogram": dict(sorted(Counter(a["steps"] for a in ag).items()))}
    # ---- tools
    tools: dict = defaultdict(list)
    for r in runs:
        for t in r["tool_calls"]:
            tools[t["name"]].append(t)
    out["tools"] = {}
    for name, ts in sorted(tools.items(), key=lambda kv: -len(kv[1])):
        errs = Counter((t.get("error") or "")[:90] for t in ts if t["status"] in ("error", "invalid", "rejected", "timeout"))
        out["tools"][name] = {"calls": len(ts), "ok_rate": _rate(sum(1 for t in ts if t["status"] == "ok"), len(ts)), "status": dict(Counter(t["status"] for t in ts)),
                              "latency_ms": _lat([t["ms"] for t in ts if t["status"] in ("ok", "error", "rejected")]), "top_errors": errs.most_common(3)}
    out["tool_sequences"] = [{"sequence": s, "count": c} for s, c in Counter(tool_sequence(r) for r in runs).most_common(12)]
    per_intent: dict = defaultdict(Counter)
    for r in runs:
        for t in r["tool_calls"]:
            per_intent[(r["intent"] or {}).get("name", "?")][t["name"]] += 1
    out["tools_by_intent"] = {k: dict(v.most_common()) for k, v in per_intent.items()}
    out["intents"] = dict(Counter((r["intent"] or {}).get("name", "?") for r in runs))
    out["languages"] = dict(Counter((r["intent"] or {}).get("language", "?") for r in runs))
    # ---- internal services called by tools
    be: dict = defaultdict(list)
    for r in runs:
        for b in r["backend_calls"]:
            be[b["name"]].append(b)
    out["backends"] = {k: {"calls": len(v), "ok_rate": _rate(sum(1 for b in v if b["ok"]), len(v)), "latency_ms": _lat([b["ms"] for b in v])} for k, v in sorted(be.items(), key=lambda kv: -len(kv[1]))}
    # ---- user feedback (the only 'quality' metric that needs no labelled dataset)
    fb = [r["feedback"]["rating"] for r in runs if r.get("feedback")]
    out["feedback"] = {"rated": len(fb), "up": fb.count("up"), "down": fb.count("down"), "satisfaction": _rate(fb.count("up"), len(fb))}
    return out


# =============================================================================== text rendering (CLI / logs)
def format_run_trace(run: dict) -> str:
    """Human-readable timeline of one run: which LLM call asked for which tools, and what came back."""
    L = [f"run {run['request_id']}  route={run['route']}  intent={(run.get('intent') or {}).get('name')}/{(run.get('intent') or {}).get('language')}  total={run['latency_ms']}ms",
         f"  user:   {run.get('text')}", f"  answer: {(run.get('answer') or '')[:200]}", f"  phases: {run['phases']}   totals: {run['totals']}"]
    events = ([("llm", c["t_start_ms"], c) for c in run["llm_calls"]] + [("tool", t["t_start_ms"], t) for t in run["tool_calls"]] +
              [("backend", b["t_start_ms"], b) for b in run["backend_calls"]])
    for kind, t0, e in sorted(events, key=lambda x: x[1] or 0):
        if kind == "llm":
            req = ", ".join(f"{c['name']}({c['args'][:70]})" for c in e.get("requested_calls") or []) or "-"
            L.append(f"  {t0:>8.0f}ms  LLM  [{e['stage']}#{e['step']}] {e['provider']}:{e['model']} {e['latency_ms']:.0f}ms tok={e.get('prompt_tokens')}+{e.get('completion_tokens')}"
                     f"(r{e.get('reasoning_tokens')}) {e.get('finish_reason') or e.get('error_kind')}{'' if e['ok'] else ' ERR ' + str(e.get('error'))[:80]}  asked: {req}")
        elif kind == "tool":
            L.append(f"  {t0:>8.0f}ms  TOOL [step {e['step']}] {e['name']}({e['args'][:80]}) -> {e['status']} {e['ms']:.0f}ms  {(e.get('error') or e.get('result') or '')[:90]}")
        else:
            L.append(f"  {t0:>8.0f}ms    └ backend {e['name']} {e['ms']:.0f}ms {'ok' if e['ok'] else 'FAIL'}  (from {e.get('tool')})")
    for s in run["steps"]:
        if s.get("thought"):
            L.append(f"  step {s['step']} thought: {s['thought'][:160]}")
    return "\n".join(L)
