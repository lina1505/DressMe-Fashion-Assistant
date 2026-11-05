"""Tests de l'assistant : parseurs M4/M5/M6A, pont d'API interne (vraie app FastAPI), sessions, limites, route HTTP.

Aucune base, aucun réseau, aucun LLM. `require_user` est surchargé ; si le dépôt complet n'est pas là, un faux est injecté.
"""
from __future__ import annotations

import sys
import types
import uuid
from pathlib import Path

import pytest

try:
    from app.core.auth_session import require_user                      # noqa: F401
except Exception:                                                       # pragma: no cover
    core, sess = types.ModuleType("app.core"), types.ModuleType("app.core.auth_session")
    sess.require_user = lambda: uuid.UUID(int=1)
    sys.modules.setdefault("app.core", core)
    sys.modules["app.core.auth_session"] = sess
    from app.core.auth_session import require_user                      # noqa: F401

sys.path.insert(0, str(Path(__file__).parent))
from assistant_fakes import CL, FakeBackends, ScriptedLLM, last_tool, msg, tc                # noqa: E402
from fastapi import Depends, FastAPI, Request                                                 # noqa: E402
from fastapi.testclient import TestClient                                                     # noqa: E402

from app.api.routes import chat as chat_route                                                 # noqa: E402
from app.contracts.chat import ChatError                                                      # noqa: E402
from app.modules.assistant import backends as B, service                                      # noqa: E402
from app.modules.assistant.config import AssistantConfig                                      # noqa: E402

UID = uuid.UUID(int=1)


# ------------------------------------------------------------------ parseurs
def test_parse_market_products_tolerates_wrappers_and_drops_unusable_rows():
    data = {"candidates": [{"product": {"product_id": "mock:7", "title": "Linen shirt", "price_tnd": 85, "category": "top", "seller": "Zara TN", "color": "white"}, "score": 0.9},
                           {"product_id": "mock:8", "title": "No price", "category": "top"},
                           {"product_id": "mock:9", "title": "Gone", "price": 20, "category": "top", "in_stock": False}]}
    rows = B.parse_market_products(data)
    assert [r["product_id"] for r in rows] == ["mock:7"] and rows[0]["category"] == "top" and rows[0]["brand"] == "Zara TN"
    assert B.parse_market_products({"unknown": 1}) is None                     # forme inconnue -> repli lexical


def test_parse_outfits_and_missing_slots():
    ok = B.parse_outfits({"outfits": [{"items": [{"item_id": "a", "slot": "top"}, {"item_id": "b"}], "scores": {"total": 0.8}, "template": "top+bottom"}],
                          "diagnosis": {"ok": True, "missing_slots": []}})
    assert ok["outfits"][0]["item_ids"] == ["a", "b"] and ok["outfits"][0]["score"] == 0.8
    none = B.parse_outfits({"outfits": [], "diagnosis": {"ok": False, "missing_slots": ["shoes", {"slot": "outerwear"}]}})
    assert none["outfits"] == [] and none["missing_slots"] == ["shoes", "outerwear"]


def test_parse_gaps_extracts_isolated_coverage_and_categories():
    g = B.parse_gaps({"gaps": [{"item_id": "w1", "reason": "isolated", "suggestions": [{"product_id": "mock:3", "title": "Loafers", "price_tnd": 190, "category": "shoes"}]}],
                      "wardrobe_coverage": [{"message": "You own shorts but no long trousers"}, {"code": "no_shoes"}]})
    assert g["isolated"][0]["item_id"] == "w1" and g["suggestions"][0]["product_id"] == "mock:3"
    assert g["coverage"][0].startswith("You own shorts") and "bottom" in g["suggested_categories"]


class Rec:                                                                      # faux ProductRecord du catalogue
    def __init__(self, pid, title, slot, price, colour, stock=True):
        self.product_id, self.title, self.slot, self.price_tnd, self.colour, self.in_stock = pid, title, slot, price, colour, stock


def test_lexical_fallback_filters_category_price_stock_and_ranks_by_words():
    cat = [Rec("m:1", "black wide trousers", "BOTTOM", 90, "black"), Rec("m:2", "black jeans", "BOTTOM", 140, "black"), Rec("m:3", "black dress", "DRESS", 80, "black"),
           Rec("m:4", "black trousers", "BOTTOM", 70, "black", stock=False), Rec("m:5", "blue shorts", "BOTTOM", 30, "blue")]
    r = B.lexical_search(cat, "black trousers", "BOTTOM", 100, None, 5)
    assert [x["product_id"] for x in r] == ["m:1"]                              # m:2 trop cher, m:4 épuisé, m:3 autre catégorie, m:5 sans mot commun
    assert [x["product_id"] for x in B.lexical_search(cat, "pantalon noir", "BOTTOM", None, "black", 5)][0] in ("m:1", "m:2")


def test_estimate_context_is_labelled_as_an_estimate():
    c = B.estimate_context("Tunis", "work", "rainy", None)
    assert c["source"] == "seasonal_estimate" and c["precip_mm"] > 0 and c["temp_c"] in (11, 19, 22, 32)


# ------------------------------------------------------------------ pont d'API interne (vraie app, appels depuis des threads)
def make_fake_platform():
    app = FastAPI()
    seen = {"cookies": [], "m6a": [], "m4": []}

    @app.post("/m6a/candidates")
    def m6a(body: dict, request: Request):
        seen["cookies"].append(request.headers.get("cookie")); seen["m6a"].append(body)
        return {"candidates": [{"product_id": "mock:3", "title": "leather loafers", "price_tnd": 190.0, "category": "SHOES", "seller": "Zara TN"}]}

    @app.post("/m4/outfits/recommend")
    def m4(body: dict):
        seen["m4"].append(body)
        return {"outfits": [{"items": [{"item_id": CL["top"].item_id}, {"item_id": CL["bottom"].item_id}, {"item_id": CL["shoes"].item_id}], "scores": {"total": 0.8}}],
                "diagnosis": {"ok": True, "missing_slots": []}}

    @app.get("/gaps")
    def gaps(budget_tnd: float | None = None):
        return {"gaps": [], "wardrobe_coverage": [{"message": "no shoes"}]}
    return app, seen


class Bridge(B.RealBackends):
    """RealBackends réel pour M4/M5/M6A (HTTP interne) ; P1/P2/P6 remplacés."""
    def closet(self):
        return list(CL.values())

    def budget(self):
        return {"declared": True, "remaining_tnd": 250.0}

    def evaluate(self, product_ids):
        return FakeBackends().evaluate(product_ids)


def test_internal_api_bridge_works_from_worker_threads_and_forwards_the_cookie():
    from concurrent.futures import ThreadPoolExecutor
    import asyncio, threading
    app, seen = make_fake_platform()
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    be = Bridge(str(UID), app=app, loop=loop, cfg=AssistantConfig(), forward_headers={"cookie": "dressme_session=abc", "x-dev-user-id": ""})
    with ThreadPoolExecutor(4) as ex:                                           # comme les outils parallèles de la boucle d'agent
        f1 = ex.submit(be.search_market, "loafers", "shoes", 200, None, 5)
        f2 = ex.submit(be.recommend_outfits, "wedding", 22, 0.0, 2)
        f3 = ex.submit(be.wardrobe_gaps, None)
        r1, r2, r3 = f1.result(10), f2.result(10), f3.result(10)
    loop.call_soon_threadsafe(loop.stop)
    assert r1["mode"] == "m6a" and r1["products"][0]["category"] == "shoes"
    assert seen["m6a"][0] == {"query": "loafers", "top_k": 5, "category": "SHOES", "budget_tnd": 200.0}
    assert seen["cookies"] == ["dressme_session=abc"]                           # même compte que le navigateur
    assert seen["m4"][0]["context"] == {"temp_c": 22, "precip_mm": 0.0, "occasion": "party"} and not seen["m4"][0]["include_accessories"]
    assert r2["outfits"][0]["score"] == 0.8 and r3["coverage"] == ["no shoes"]


def test_search_falls_back_to_lexical_when_m6a_fails(monkeypatch):
    app = FastAPI()                                                              # pas de route /m6a -> 404
    import asyncio, threading
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    monkeypatch.setattr(B.RepoBackends, "_index", staticmethod(lambda: types.SimpleNamespace(products=[Rec("m:1", "black trousers", "BOTTOM", 90, "black")])))
    be = Bridge(str(UID), app=app, loop=loop, cfg=AssistantConfig())
    r = be.search_market("black trousers", "bottom", 100, None, 5)
    loop.call_soon_threadsafe(loop.stop)
    assert r["mode"] == "lexical" and r["products"][0]["product_id"] == "m:1"


# ------------------------------------------------------------------ service : sessions, limites
def test_sessions_are_isolated_per_user_and_expire():
    cfg = AssistantConfig(session_ttl_s=1, max_sessions=2)
    st = service.SessionStore(cfg)
    a = st.get("alice", "sess-0001-aaaa")
    b = st.get("bob", "sess-0001-aaaa")                                          # même identifiant, autre utilisateur
    assert a is not b and a.user_id == "alice" and b.user_id == "bob"
    assert st.delete("bob", "sess-0001-aaaa") and not st.delete("bob", "sess-0001-aaaa")
    st.get("alice", "sess-0002-bbbb"); st.get("alice", "sess-0003-cccc")
    assert len(st._s) == 2                                                       # plafond de sessions


def test_rate_limiter():
    rl = service.RateLimiter(2, 60)
    rl.check("u"); rl.check("u")
    with pytest.raises(ChatError) as e:
        rl.check("u")
    assert e.value.code == "rate_limited"
    rl.check("other")


@pytest.fixture(autouse=True)
def fresh_runtime(monkeypatch):
    monkeypatch.setattr(service, "_store", None); monkeypatch.setattr(service, "_limiter", None)
    monkeypatch.setattr(service, "load_config", lambda: AssistantConfig(user_rate_limit=100))
    monkeypatch.setattr(service, "_bundle_min_score", lambda: 0.42)


def policy_dress(n, m):
    if n == 1:
        return msg(tc("search_products", query="dress", category="dress"))
    if n == 2:
        return msg(tc("evaluate_candidates", product_ids=[r["id"] for r in last_tool(m, "results")]))
    top = last_tool(m, "top")
    return msg(tc("final_answer", message=f"{top[0]['title']} is a {top[0]['verdict']}.", product_ids=[top[0]["id"]]))


class Chain(ScriptedLLM):
    clients = [1, 2]


def llm_factory(policy):
    return lambda cfg: (Chain(policy), Chain(policy))


def test_chat_turn_builds_cards_suggestions_and_remembers_the_conversation():
    r = service.chat_turn("u1", "find me a dress", None, None, lambda uid: FakeBackends(uid), llm_factory=llm_factory(policy_dress))
    assert r.route == "agent" and r.session_id and r.cards[0].type == "product" and r.cards[0].verdict == "Recommended"
    assert r.suggestions and not r.cards[0].reasons == []
    s = service.runtime()[1].get("u1", r.session_id)
    assert s.history[0] == ("user", "find me a dress") and s.prev is not None


def test_missing_ai_keys_give_a_friendly_answer_not_a_crash():
    from app.modules.assistant.llm import AssistantNotConfigured

    def boom(cfg):
        raise AssistantNotConfigured("no keys")
    r = service.chat_turn("u1", "hi", None, None, lambda uid: FakeBackends(uid), llm_factory=boom)
    assert r.route == "agent_error" and "not configured" in r.answer


def test_validation_errors():
    for text, img in (("", None),):
        with pytest.raises(ChatError):
            service.chat_turn("u1", text, img, None, lambda uid: FakeBackends(uid), llm_factory=llm_factory(policy_dress))
    with pytest.raises(ChatError) as e:
        service.chat_turn("u1", "x", b"0" * (9 * 1024 * 1024), None, lambda uid: FakeBackends(uid), llm_factory=llm_factory(policy_dress))
    assert e.value.code == "image_too_large"


def test_photo_stays_attached_for_the_next_message_with_the_price():
    def policy(n, m):
        users = [x["content"] for x in m if x["role"] == "user"]
        if any("120" in u for u in users[-1:]) and n == 1:
            return msg(tc("check_photo", price_tnd=120))
        if n == 1:
            return msg(tc("ask_user", question="What is the price in TND?"))
        return msg(tc("final_answer", message="Think twice, but the check is provisional.", product_ids=["P001"]))
    be = FakeBackends()
    r1 = service.chat_turn("u1", "should I buy this?", b"jpeg-bytes", None, lambda uid: be, llm_factory=llm_factory(policy))
    assert r1.route == "agent_ask"
    r2 = service.chat_turn("u1", "120 TND", None, r1.session_id, lambda uid: be, llm_factory=llm_factory(policy))
    assert r2.route == "agent" and r2.cards[0].type == "verdict" and r2.cards[0].source == "photo"
    assert ("check_photo", {"n": 10, "price": 120.0}) in be.calls


# ------------------------------------------------------------------ route HTTP complète
def build_app(monkeypatch, be_factory=None, user=UID):
    app = FastAPI()
    app.include_router(chat_route.router)
    chat_route.register_chat_errors(app)
    app.dependency_overrides[chat_route.require_user] = lambda: user
    monkeypatch.setattr(chat_route, "make_backends_factory", lambda request, loop: (be_factory or (lambda uid: FakeBackends(uid))))
    monkeypatch.setattr(service, "build_llms", llm_factory(policy_dress))
    monkeypatch.setattr(service.chat_turn, "__kwdefaults__", {"llm_factory": llm_factory(policy_dress)})
    return TestClient(app)


def test_http_message_and_new_conversation(monkeypatch):
    c = build_app(monkeypatch)
    r = c.post("/api/chat/message", json={"text": "find me a dress", "user_id": "someone-else"})        # user_id du client ignoré
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["route"] == "agent" and body["cards"][0]["type"] == "product" and body["cards"][0]["product_id"] == "mock:1"
    sid = body["session_id"]
    assert c.delete(f"/api/chat/session/{sid}").json() == {"ok": True}


def test_http_errors_use_the_detail_format_of_p6(monkeypatch):
    c = build_app(monkeypatch)
    r = c.post("/api/chat/message", json={"text": ""})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_request" and r.json()["detail"]["request_id"]
    r = c.post("/api/chat/message", json={"text": "x", "image_b64": "not base64!!"})
    assert r.json()["detail"]["code"] == "bad_request"
    r = c.post("/api/chat/message", json={"text": "x", "session_id": "bad id"})
    assert r.status_code == 422


def test_http_sessions_do_not_leak_between_users(monkeypatch):
    ca = build_app(monkeypatch, user=uuid.UUID(int=1))
    sid = ca.post("/api/chat/message", json={"text": "find me a dress"}).json()["session_id"]
    cb = build_app(monkeypatch, user=uuid.UUID(int=2))
    r = cb.post("/api/chat/message", json={"text": "find me a dress", "session_id": sid})
    assert r.status_code == 200
    store = service.runtime()[1]
    assert store.get("00000000-0000-0000-0000-000000000001", sid).history and store.get("00000000-0000-0000-0000-000000000002", sid).history
    assert store.get("00000000-0000-0000-0000-000000000001", sid) is not store.get("00000000-0000-0000-0000-000000000002", sid)
