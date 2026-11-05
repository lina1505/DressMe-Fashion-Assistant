"""Boucle d'agent « le LLM décide, le code impose » (notebook §F), branchée sur les vrais outils.

    observer le ledger -> le LLM choisit des outils -> le code valide / borne / exécute -> observations -> ...
    sortie : ask_user, final_answer VÉRIFIÉ, ou agent_error explicite (aucune route de secours par gabarit).
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from typing import Literal, Optional

from pydantic import BaseModel

from app.modules.assistant.backends import Backends
from app.modules.assistant.config import AssistantConfig
from app.modules.assistant.llm import friendly_llm_error
from app.modules.assistant.nlu import Intent, Session, _extract_json_object, canon_occasion
from app.modules.assistant.prompts import system_prompt
from app.modules.assistant.telemetry import TurnMetrics
from app.modules.assistant.tools import (
    TOOL_MODELS, FinalArgs, ToolBox, ToolError, build_ledger, tool_specs,
)

log = logging.getLogger("dressme.assistant")


class Trace:
    def __init__(self, verbose: bool = False):
        self.events: list[dict] = []
        self.verbose = verbose
        self.t0 = time.perf_counter()

    def emit(self, stage: str, msg: str, **data):
        event = {"t": round(time.perf_counter() - self.t0, 3), "stage": stage, "msg": msg, **data}
        self.events.append(event)
        if self.verbose:
            print(f"[{event['t']:6.3f}s] {stage:<10} {msg}")


class ChatResponse(BaseModel):
    """Résultat interne de l'agent. Le contrat HTTP est `contracts.chat.ChatMessageResponse` (construit par service.py)."""
    answer: str
    route: Literal["agent", "agent_ask", "agent_error"]
    intent: Intent
    data: dict = {}
    replans: int = 0
    latency_ms: float = 0.0
    trace: list[dict] = []
    stats: dict = {}


def exec_tool(tb: ToolBox, call: dict) -> tuple[bool, bool, dict]:
    """-> (appel_valide, outil_ok, charge utile). Valide = outil connu + arguments conformes au schéma Pydantic."""
    name = call["function"]["name"]
    if name not in TOOL_MODELS:
        return (False, False, {"error": f"unknown tool '{name}'. Allowed: {sorted(TOOL_MODELS)}"})
    if name == "check_photo" and tb.image is None or name == "check_link" and not tb.allowed_urls:
        return (False, False, {"error": f"tool '{name}' is not available for this request."})
    try:
        raw_args = json.loads(call["function"].get("arguments") or "{}")
        if not isinstance(raw_args, dict):
            raise ValueError("tool arguments must be a JSON object")
        raw_args = {k: v for k, v in raw_args.items() if v is not None}                 # DROP_NULLS : null == non fourni
        if "occasion" in raw_args:
            original = str(raw_args["occasion"]).strip().lower()
            canonical = canon_occasion(original)
            if canonical is None:
                # L'occasion est un filtre SOUPLE : une valeur non supportée est écartée au lieu de faire échouer l'appel.
                raw_args["occasion"] = None
                tb.L.correct(f"unsupported occasion '{original}' dropped from {name}")
            else:
                raw_args["occasion"] = canonical
        args = TOOL_MODELS[name](**{k: v for k, v in raw_args.items() if v is not None})
    except Exception as e:
        return (False, False, {"error": f"invalid arguments for {name}: {str(e)[:300]}"})
    try:
        return (True, True, getattr(tb, name)(args))
    except ToolError as e:
        return (True, False, {"error": str(e)})
    except Exception as e:
        log.exception("tool %s crashed", name)
        return (True, False, {"error": f"{type(e).__name__} while running {name}"})


def _timed_exec(tb: ToolBox, call: dict, tm: TurnMetrics) -> tuple:
    """exec_tool + chronomètre (début relatif au tour, durée). Tourne dans le thread de l'outil."""
    started = time.perf_counter()
    tm.set_current_tool(call["function"]["name"])
    try:
        return exec_tool(tb, call), tm.offset_ms(started), round((time.perf_counter() - started) * 1000, 1)
    finally:
        tm.set_current_tool(None)


def nlu_hint(intent: Intent, has_image: bool = False, has_link: bool = False) -> str:
    """La sortie du pré-analyseur est un INDICE que l'agent peut contredire."""
    c = intent.constraints
    flags = [k for k in ("wants_purchase", "wants_outfits", "wardrobe_aware", "asks_gaps") if getattr(c, k)]
    hint = (f"NLU HINT (a pre-parser guess; override it if the user's words say otherwise): intent={intent.name}; "
            f"flags={flags or 'none'}; capabilities likely needed={intent.engines or 'unknown'}.")
    if intent.feedback == "reject":
        hint += (" The user REJECTED the outfits shown before (they did not fit the request). Those outfits are excluded by code and will not come back. "
                 "Do not repeat the same approach: if suggest_outfits has nothing new, say so honestly and offer shop pieces that complete a better look.")
    if has_image:
        hint += " The user attached a photo: use check_photo."
    if has_link:
        hint += " The user pasted a product link: use check_link."
    return hint


def _canon_args(raw: str) -> str:
    try:
        return json.dumps(json.loads(raw or "{}"), sort_keys=True)
    except Exception:
        return raw or ""


def _provider_detail(msg: str) -> str:
    m = re.search(r'"message":"(.{0,220})', msg)
    return m.group(1) if m else ""


_ZW = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")
_STATIC_PROMPTS: dict = {}
FINISH_NOW = " FINISH NOW: call final_answer with what you already have (an honest 'cannot satisfy' is valid)."


def _static_system(ask_mode: str, lang: str) -> str:
    """The system prompt is IDENTICAL on every step and every request (per ask_mode/language). Groq caches identical prompt
    prefixes and cached tokens do not count toward the rate limit; the old prompt embedded the ledger and 'Steps left: N' in the
    system message, which changed the first tokens every step and made the cache useless (cached_tokens was null in all logs)."""
    k = (ask_mode, lang)
    if k not in _STATIC_PROMPTS:
        _STATIC_PROMPTS[k] = system_prompt(ask_mode, lang, "")
    return _STATIC_PROMPTS[k]


def _step_context(hint: str, ledger, left: int, finishing: bool) -> str:
    """Everything that changes between steps goes in ONE trailing message that is sent but never stored in the history."""
    return ("[STEP CONTEXT - written by the app, not by the user]\n" + hint + "\n" + ledger.show() + f"Steps left: {left}." + (FINISH_NOW if finishing else ""))


def _clean_plain(text: str) -> str:
    return _ZW.sub("", re.sub(r"<think>.*?</think>", "", text or "", flags=re.S | re.I)).strip()


def _plain_text_ok(text: str) -> bool:
    """A plain-text reply may only be accepted as a final answer if it is a human sentence. A JSON blob or a reply that is mostly
    invisible characters (seen in the logs: the 'rain' answer) is never shown to the user."""
    t = text.strip()
    if len(t) < 12 or t[0] in "{[<":
        return False
    letters = sum(ch.isalpha() for ch in t)
    return letters >= 0.4 * len(t.replace(" ", "").replace("\n", "")) and letters >= 8


_TRANSIENT = ("tool timeout", "while running")


def agent_run(intent: Intent, user_text: str, tr: Trace, be: Backends, cfg: AssistantConfig, client, *, session: Optional[Session] = None,
              ask_mode: Optional[str] = None, image: Optional[bytes] = None, image_new: bool = False,
              bundle_min_score: float = 0.42, metrics: Optional[TurnMetrics] = None) -> ChatResponse:
    tm = metrics or TurnMetrics()                                    # sans collecteur fourni (tests, scripts) : mesuré mais jamais stocké
    tm.stage = "agent"
    ask_mode = ask_mode or cfg.ask_mode
    try:
        budget = be.budget()
    except Exception:
        log.exception("budget unavailable: the ledger will carry no budget cap")
        budget = {"declared": False}
    ledger = build_ledger(intent, budget)
    tb = ToolBox(be, intent, ledger, cfg, ask_mode, user_text=user_text, prior_user_texts=session.recent_user_texts() if session else [],
                 image=image, image_new=image_new, bundle_min_score=bundle_min_score,
                 rejected_outfits=session.rejected_outfits if session else None)
    tb.metrics = tm
    specs = tool_specs(ask_mode, has_image=image is not None, has_link=bool(tb.allowed_urls))
    S = Counter(steps=0, llm_calls=0, tool_calls=0, valid_calls=0, invalid_calls=0, no_tool_turns=0, replans=0, duplicates=0, retries=0)
    hint = nlu_hint(intent, has_image=image_new, has_link=tb.link_now)
    msgs = [{"role": "system", "content": _static_system(ask_mode, intent.language)}]
    if session:
        for role, text in session.history[-6:]:
            msgs.append({"role": role, "content": text[:600]})
    msgs.append({"role": "user", "content": user_text})
    tr.emit("agent", f"start; model={getattr(client, 'model', 'scripted')}; ledger hard={ledger.hard} soft={ledger.soft}")
    max_steps = cfg.max_steps
    max_attempts = max_steps + cfg.max_retries + 2
    failure_reason, seen, attempts, can_force = None, set(), 0, True
    transient, consec_no_tool, require_tool = Counter(), 0, bool(getattr(cfg, "require_tool_call", True))
    last_wait = getattr(client, "rate_wait_s", 0.0)
    seen_n = [len(getattr(client, "notes", None) or [])]

    def note_wait():
        nonlocal last_wait
        w = getattr(client, "rate_wait_s", 0.0)
        if w - last_wait > 0.5:
            tr.emit("agent", f"rate limit (429): waited {w - last_wait:.1f}s on that call")
            last_wait = w
        ns = getattr(client, "notes", None)
        if ns is not None:
            for n_ in ns[seen_n[0]:]:
                tr.emit("agent", n_)                                 # les changements de fournisseur apparaissent dans la trace
            seen_n[0] = len(ns)

    while S["steps"] < max_steps and attempts < max_attempts:        # les rejets du fournisseur ne consomment PAS d'étape
        attempts += 1
        left = max_steps - S["steps"]
        finishing = left <= 2
        force = "final_answer" if ((finishing or consec_no_tool >= 2) and can_force) else None
        ctx = _step_context(hint, ledger, left, finishing)
        tm.step = S["steps"] + 1
        t_llm = time.perf_counter()
        step_rec = {"step": tm.step, "attempt": attempts, "left": left, "forced": bool(force), "t_start_ms": tm.offset_ms(t_llm)}
        try:
            m = client.chat_tools(msgs + [{"role": "user", "content": ctx}], specs, force_tool=force, tool_choice="required" if require_tool else None)
            S["llm_calls"] += 1
            step_rec["llm_ms"] = round((time.perf_counter() - t_llm) * 1000, 1)
        except Exception as e:
            err = str(e)
            step_rec.update(llm_ms=round((time.perf_counter() - t_llm) * 1000, 1), outcome="error", error=err[:200])
            tm.add_step(step_rec)
            note_wait()
            if S["retries"] < cfg.max_retries:
                if "tool_use_failed" in err or "output_parse_failed" in err:
                    S["retries"] += 1
                    S["invalid_calls"] += 1
                    tr.emit("agent", "provider rejected the model's tool call -> retry (not counted as a step)")
                    msgs.append({"role": "user", "content": "Your last output was rejected or could not be parsed (" + _provider_detail(err) + "). Reply ONLY with a tool call, never plain text. "
                                 "Do NOT repeat tool calls that already succeeded. Omit optional arguments instead of passing null. "
                                 "If you already have enough information, call final_answer."})
                    continue
                if force:
                    can_force = False
                    S["retries"] += 1
                    tr.emit("agent", "forced final_answer not accepted by the provider -> continue without forcing")
                    continue
            failure_reason = f"LLM request failed: {type(e).__name__}: {err[:300]}"
            tr.emit("agent", failure_reason)
            break
        note_wait()
        S["steps"] += 1
        if m.get("_invalid"):
            tm.add_step({**step_rec, "outcome": "malformed"})
            S["invalid_calls"] += 1
            tr.emit("agent", "malformed tool call from the model")
            msgs.append({"role": "user", "content": "Your previous tool call was malformed. Call a tool again with valid JSON arguments."})
            continue
        thought = _clean_plain(m.get("content") or m.get("reasoning") or "")
        if thought:
            tr.emit("thought", thought[:220])
        calls = m.get("tool_calls") or []
        if not calls and thought:       # RESCUE: gpt-oss sometimes writes the arguments of final_answer as raw JSON
            try:
                obj = _extract_json_object(thought)
                if isinstance(obj.get("message"), str) and set(obj) <= set(FinalArgs.model_fields):
                    calls = [{"id": f"salvaged_{S['steps']}", "type": "function", "function": {"name": "final_answer", "arguments": json.dumps(obj)}}]
                    tr.emit("agent", "salvaged final_answer from a plain-JSON reply (still verified by code)")
            except Exception:
                pass
        plain = _clean_plain(m.get("content") or "")
        if not calls and plain and _plain_text_ok(plain) and tb.try_plain_final(plain):
            tm.add_step({**step_rec, "outcome": "plain_final", "thought": thought[:400]})
            tr.emit("agent", "plain-text answer accepted: it passed the same verification as final_answer")
            break
        if not calls:
            # No tool call. The nudge is short and does NOT replay the model's leaked reasoning (that only bloated every following prompt);
            # after two in a row final_answer is forced. (tool_choice="required" makes this rare; the step is still counted, as before.)
            consec_no_tool += 1
            tm.add_step({**step_rec, "outcome": "no_tool", "thought": thought[:400]})
            S["no_tool_turns"] += 1
            tr.emit("agent", "model replied without a tool call -> nudge")
            msgs.append({"role": "user", "content": "You must reply with a tool call: final_answer" + (" or ask_user" if ask_mode == "ask" else "") + " when you are done, otherwise the next tool. Do not answer in plain text."})
            continue
        consec_no_tool = 0
        calls = [{"id": c.get("id") or f"call_{S['steps']}_{i}", "type": "function",
                  "function": {"name": c["function"]["name"], "arguments": c["function"].get("arguments") or "{}"},
                  **({"extra_content": c["extra_content"]} if c.get("extra_content") else {})} for i, c in enumerate(calls)]
        msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})

        terminal = [c for c in calls if c["function"]["name"] in ("final_answer", "ask_user")]
        results, normal, timing, dups, keys = {}, [], {}, set(), {}
        for c in calls:
            if c in terminal:
                continue
            key = keys[c["id"]] = c["function"]["name"] + ":" + _canon_args(c["function"]["arguments"])
            if key in seen:             # garde-fou anti-boucle : appel identique déjà fait, son résultat est dans la conversation
                S["duplicates"] += 1
                dups.add(c["id"])
                results[c["id"]] = (True, False, {"error": "duplicate call: identical to an earlier call whose result you already have. Do not repeat it; use that result or call final_answer."})
            else:
                seen.add(key)
                normal.append(c)
        ex = ThreadPoolExecutor(cfg.tool_workers)                    # les appels indépendants tournent en parallèle
        futs = {c["id"]: (c, ex.submit(_timed_exec, tb, c, tm)) for c in normal}
        batch_t0 = tm.offset_ms()
        for cid, (c, f) in futs.items():
            name = c["function"]["name"]
            limit = cfg.tool_timeouts.get(name, cfg.tool_timeout_s)
            try:
                results[cid], t_off, ms = f.result(timeout=limit)
                timing[cid] = (t_off, ms)
            except FutTimeout:
                results[cid] = (True, False, {"error": "tool timeout: the backend was too slow. You may retry this call ONCE, or finish with what you already have."})
                timing[cid] = (batch_t0, round(limit * 1000, 1))
        ex.shutdown(wait=False)
        for c in terminal:                                           # les outils terminaux s'exécutent en dernier, seuls
            results[c["id"]], t_off, ms = _timed_exec(tb, c, tm)
            timing[c["id"]] = (t_off, ms)

        rejected = False
        for c in calls:
            valid, ok, payload = results[c["id"]]
            name = c["function"]["name"]
            S["tool_calls"] += 1
            S["valid_calls"] += int(valid)
            if not valid:
                S["invalid_calls"] += 1
            if name == "final_answer" and not ok:
                rejected = True
                S["replans"] += 1
            body = {"ok": ok, ("data" if ok else "error"): payload if ok else payload.get("error")}
            if not ok and c["id"] in keys and any(t in str(payload.get("error")) for t in _TRANSIENT):
                transient[keys[c["id"]]] += 1
                if transient[keys[c["id"]]] <= 1:
                    seen.discard(keys[c["id"]])                  # a timed-out / crashed call may be retried once (it was flagged 'duplicate' before)
            msgs.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(body, default=str, separators=(",", ":"))[:3500]})
            tr.emit("action", f"{name}({c['function']['arguments'][:140]})")
            tr.emit("obs", ("ok " if ok else "ERR ") + json.dumps(payload, default=str)[:160])
            t_off, ms = timing.get(c["id"], (None, 0.0))
            err_text = None if ok else str(payload.get("error"))[:300]
            status = ("duplicate" if c["id"] in dups else "invalid" if not valid else "timeout" if (err_text or "").startswith("tool timeout") else
                      "rejected" if (name == "final_answer" and not ok) else "ok" if ok else "error")
            tm.tool({"step": tm.step, "name": name, "args": c["function"]["arguments"][:600], "valid": valid, "ok": ok, "status": status, "ms": ms, "t_start_ms": t_off,
                     "parallel": len(normal) if name not in ("final_answer", "ask_user") else 1, "error": err_text,
                     "result": json.dumps(payload, default=str)[:300] if ok else None})
        tm.add_step({**step_rec, "outcome": "rejected" if rejected else "tools", "thought": thought[:400], "calls": [c["function"]["name"] for c in calls]})
        if tb.question or tb.final:
            break
        if rejected and S["replans"] > cfg.max_replans:
            failure_reason = "Final-answer verification failed after the allowed replans."
            tr.emit("agent", "replan cap reached")
            break

    # ---------------- sorties ----------------
    _act = getattr(client, "active", client)
    n_prov = len(getattr(client, "clients", []) or [1])
    common = {"obstacles": tb.obstacles, "relaxed": ledger.relaxed, "corrections": ledger.corrections, "stats": dict(S),
              "provider": f"{getattr(_act, 'kind', 'scripted')}:{getattr(_act, 'model', '')}"}
    if tb.question:
        return ChatResponse(answer=tb.question, route="agent_ask", intent=intent, data={"asked": True, "assumptions": [], **common},
                            replans=S["replans"], stats=dict(S))
    if tb.final:
        a = tb.final
        ui = tb.ui(a)
        notes = ["Relaxed soft constraints: " + "; ".join(ledger.relaxed) + "."] if ledger.relaxed else []   # jamais silencieux
        assumed = list(dict.fromkeys(a.assumptions + ledger.assumed))
        answer = a.message + ("\n\n" + " ".join(notes) if notes else "")
        total = float(sum(p["price_tnd"] for p in ui["products"] if p["id"] not in tb.checked))
        data = {"ui": ui, "assumptions": assumed, "total": total, "budget_cap": ledger.hard.get("budget_cap_tnd"), **common}
        tr.emit("agent", f"final_answer accepted after {S['steps']} step(s)")
        return ChatResponse(answer=answer, route="agent", intent=intent, data=data, replans=S["replans"], stats=dict(S))
    if failure_reason is None:
        failure_reason = f"The agent did not produce a verified final answer within {max_steps} steps."
    tr.emit("agent_error", failure_reason)
    log.warning("assistant agent failed: %s | last events: %s", failure_reason, [str(e)[:220] for e in tr.events[-10:]])
    safe = tb.safe_answer()                           # des résultats vérifiés existent : on les montre, écrits par le CODE
    if safe is not None:
        tb.final = safe
        common["safe_fallback"] = failure_reason[:300]
        tr.emit("agent", "safe fallback: answer composed by code from verified tool results")
        a = tb.final
        ui = tb.ui(a)
        notes = ["Relaxed soft constraints: " + "; ".join(ledger.relaxed) + "."] if ledger.relaxed else []
        total = float(sum(p["price_tnd"] for p in ui["products"] if p["id"] not in tb.checked))
        data = {"ui": ui, "assumptions": list(ledger.assumed), "total": total, "budget_cap": ledger.hard.get("budget_cap_tnd"), **common}
        return ChatResponse(answer=a.message + ("\n\n" + " ".join(notes) if notes else ""), route="agent", intent=intent, data=data,
                            replans=S["replans"], stats=dict(S))
    answer = friendly_llm_error(failure_reason, n_prov) or "I couldn't complete this request safely. Please try again or rephrase it."
    return ChatResponse(answer=answer, route="agent_error", intent=intent, data={**common, "error": failure_reason, "assumptions": []},
                        replans=S["replans"], stats=dict(S))
