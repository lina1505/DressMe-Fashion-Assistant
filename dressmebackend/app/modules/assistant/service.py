"""Un tour de conversation : limites, session, intention, agent, cartes. Pas de HTTP ici (voir api/routes/chat.py).

Historique : en mémoire du processus (suffisant pour la démo ; il se perd au redémarrage et n'est pas partagé entre
plusieurs workers uvicorn). Les sessions sont rangées par (user_id, session_id) : un utilisateur ne peut jamais lire
la conversation d'un autre, même en devinant son identifiant.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from typing import Callable, Optional

from app.contracts.chat import ChatError, ChatMessageResponse
from app.modules.assistant.agent import ChatResponse, Trace, agent_run
from app.modules.assistant.backends import Backends
from app.modules.assistant.cards import build_cards, suggestions_for
from app.modules.assistant.config import AssistantConfig, load_config
from app.modules.assistant.llm import AssistantNotConfigured, build_llms, friendly_llm_error
from app.modules.assistant.nlu import Intent, Session, understand
from app.modules.assistant.telemetry import TurnMetrics, get_store

log = logging.getLogger("dressme.assistant")
_SID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_DEFAULT_PHOTO_TEXT = "Should I buy this piece?"


class SessionStore:
    def __init__(self, cfg: AssistantConfig):
        self.cfg = cfg
        self._s: "OrderedDict[tuple[str, str], Session]" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, user_id: str, session_id: Optional[str]) -> Session:
        sid = session_id if session_id and _SID.match(session_id) else uuid.uuid4().hex
        key, now = (user_id, sid), time.time()
        with self._lock:
            for k in [k for k, s in self._s.items() if now - s.touched > self.cfg.session_ttl_s]:
                del self._s[k]
            s = self._s.get(key)
            if s is None:
                s = self._s[key] = Session(user_id, sid)
                while len(self._s) > self.cfg.max_sessions:
                    self._s.popitem(last=False)
            s.touched = now
            self._s.move_to_end(key)
            return s

    def delete(self, user_id: str, session_id: str) -> bool:
        with self._lock:
            return self._s.pop((user_id, session_id), None) is not None


class RateLimiter:
    def __init__(self, limit: int, window_s: int):
        self.limit, self.window, self._hits, self._lock = limit, window_s, {}, threading.Lock()

    def check(self, user_id: str) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(user_id, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise ChatError("rate_limited", "You're chatting very fast! Please wait a few minutes before sending more messages.")
            q.append(now)


_store: Optional[SessionStore] = None
_limiter: Optional[RateLimiter] = None


def runtime() -> tuple[AssistantConfig, SessionStore, RateLimiter]:
    global _store, _limiter
    cfg = load_config()
    if _store is None:
        _store, _limiter = SessionStore(cfg), RateLimiter(cfg.user_rate_limit, cfg.user_rate_window_s)
    return cfg, _store, _limiter


def _bundle_min_score() -> float:
    """Seuil de P6 (`t_think_twice`) : le bundle n'a pas de seuil de score propre."""
    try:
        from app.modules.purchase.service import get_runtime
        return float(get_runtime()[0].t_think_twice)
    except Exception:
        log.warning("P6 config unavailable: bundle min score defaults to 0.42")
        return 0.42


def _remember(session: Session, intent: Intent, user_text: str, resp: ChatResponse, had_image: bool) -> None:
    if intent.name != "chitchat":
        session.prev = intent
    shown = [o.get("item_ids") for o in ((resp.data.get("ui") or {}).get("outfits") or []) if o.get("item_ids")]
    if shown:
        session.shown_outfits = shown
    total = resp.data.get("total")
    if total:
        session.last_total = float(total)
    session.history += [("user", ("[photo attached] " if had_image else "") + user_text), ("assistant", resp.answer)]
    session.history = session.history[-20:]


def chat_turn(user_id: str, text: str, image: Optional[bytes], session_id: Optional[str], backends_factory: Callable[[str], Backends],
              *, llm_factory=build_llms) -> ChatMessageResponse:
    cfg, store, limiter = runtime()
    text = (text or "").strip()
    if image is not None and len(image) > cfg.max_image_bytes:
        raise ChatError("image_too_large", f"This photo is too large ({cfg.max_image_bytes // (1024 * 1024)} MB max).")
    if not text and image is None:
        raise ChatError("bad_request", "Please write a message or attach a photo.")
    text = text or _DEFAULT_PHOTO_TEXT
    if len(text) > cfg.max_text_chars:
        raise ChatError("bad_request", "That message is too long.")
    try:
        limiter.check(user_id)
    except ChatError as e:
        get_store(cfg).bump(e.code)
        raise
    session = store.get(user_id, session_id)
    if not session.lock.acquire(timeout=cfg.session_busy_wait_s):
        get_store(cfg).bump("busy")
        raise ChatError("busy", "Cher is still answering your previous message.")
    rid, t0 = uuid.uuid4().hex[:12], time.perf_counter()
    tm = TurnMetrics(rid, user_id, session.session_id, text, store_text=cfg.metrics_store_text, had_image=image is not None)
    try:
        now = time.time()
        if image is not None:
            session.image, session.image_at = image, now
        elif session.image is not None and now - session.image_at > cfg.image_keep_s:
            session.image = None                                   # photo périmée : on la laisse partir
        tr = Trace()
        try:
            understand_llm, agent_llm = llm_factory(cfg)
        except AssistantNotConfigured as e:
            log.error("assistant not configured: %s", e)
            return _record(cfg, tm, _simple(rid, session, "Cher can't answer yet: the AI service is not configured on this server.", "agent_error", cfg, tr, str(e)), error=str(e))
        for llm_ in (understand_llm, agent_llm):                       # chaque appel HTTP aux fournisseurs est enregistré dans `tm`
            getattr(llm_, "attach_metrics", lambda _tm: None)(tm)
        n_prov = len(agent_llm.clients)
        tm.begin_phase("understand")
        try:
            intent = understand(text, understand_llm, session, has_image=image is not None)
        except Exception as e:
            tm.end_phase("understand")
            log.warning("intent extraction failed: %s", e)
            msg = friendly_llm_error(e, n_prov) or "Sorry, I didn't catch that. Could you rephrase it?"
            return _record(cfg, tm, _simple(rid, session, msg, "agent_error", cfg, tr, str(e)[:300]), error=str(e))
        tm.end_phase("understand")
        tr.emit("understand", f"{intent.name} via {intent.source}; engines={intent.engines}")
        tm.begin_phase("agent")
        resp = agent_run(intent, text, tr, backends_factory(user_id), cfg, agent_llm, session=session, image=session.image,
                         image_new=image is not None, bundle_min_score=_bundle_min_score(), metrics=tm)
        tm.end_phase("agent")
        resp.latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        _remember(session, intent, text, resp, image is not None)
        tm.begin_phase("cards")
        cards = build_cards(resp.data.get("ui") or {}, intent.name, intent.constraints.occasion) if resp.route == "agent" else []
        tm.end_phase("cards")
        log.info(json.dumps({"module": "assistant", "request_id": rid, "route": resp.route, "intent": intent.name, "lang": intent.language,
                             "stats": resp.data.get("stats"), "provider": resp.data.get("provider"), "cards": [c["type"] for c in cards],
                             "latency_ms": resp.latency_ms, "error": resp.data.get("error")}))
        run = tm.finish(route=resp.route, intent=intent, answer=resp.answer, cards=cards, data=resp.data, stats=resp.stats, replans=resp.replans, error=resp.data.get("error"))
        if cfg.metrics_enabled:
            get_store(cfg).add(run)
        debug = {"trace": tr.events, "stats": resp.stats, "obstacles": resp.data.get("obstacles"), "metrics": {"totals": run["totals"], "phases": run["phases"]}} if cfg.debug_trace else None
        return ChatMessageResponse(request_id=rid, session_id=session.session_id, answer=resp.answer, route=resp.route, cards=cards,
                                   suggestions=suggestions_for(resp.route, cards, intent.language), assumptions=resp.data.get("assumptions", []),
                                   language=intent.language if intent.language in ("en", "fr", "ar") else None, debug=debug)
    finally:
        session.lock.release()


def _record(cfg: AssistantConfig, tm: TurnMetrics, resp: ChatMessageResponse, error: Optional[str] = None) -> ChatMessageResponse:
    """Turns that end before the agent runs (no key, intent extraction failed) are measured too."""
    if cfg.metrics_enabled:
        get_store(cfg).add(tm.finish(route=resp.route, answer=resp.answer, error=error))
    return resp


def _simple(rid: str, session: Session, answer: str, route: str, cfg: AssistantConfig, tr: Trace, detail: str) -> ChatMessageResponse:
    return ChatMessageResponse(request_id=rid, session_id=session.session_id, answer=answer, route=route,
                               debug={"error": detail, "trace": tr.events} if cfg.debug_trace else None)
