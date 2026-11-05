"""Garde-fous « l'agent ne dit que ce que les outils ont vérifié » : occasion, critique de l'utilisatrice, pièces citées, repli sûr."""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from assistant_fakes import CL, FakeBackends, ScriptedLLM, last_tool, msg, tc, tool_errors   # noqa: E402

from app.modules.assistant.agent import Trace, agent_run                                       # noqa: E402
from app.modules.assistant.backends import BackendError, RealBackends                          # noqa: E402
from app.modules.assistant.cards import build_cards                                            # noqa: E402
from app.modules.assistant.config import AssistantConfig                                       # noqa: E402
from app.modules.assistant.nlu import Session, is_critique, understand                         # noqa: E402
from app.modules.assistant.service import _remember                                            # noqa: E402

CFG = AssistantConfig()
WORK = "generate me an outfit from my wardrobe for work"
NO_WORK_OUTFIT = {"outfits": [], "ok": False, "missing_slots": [], "m4_occasion": "work"}


def run(text, policy, be=None, session=None):
    be = be or FakeBackends()
    intent = understand(text, session=session, use_llm=False)
    return agent_run(intent, text, Trace(), be, CFG, ScriptedLLM(policy), session=session), be


def final(text, **kw):
    return msg(tc("final_answer", message=text, **kw))


def product_outfit(pid="mock:1"):
    return {"outfits": [{"item_ids": [pid, CL["shoes"].item_id], "accessory_ids": [], "score": 0.81, "template": "dress+shoes"}],
            "blocked": False, "reason": "", "unusable": False}


# ------------------------------------------------------------------ 1. le Closet ne peut pas faire la tenue : on le DIT
def test_closet_cannot_make_a_work_outfit_is_reported_not_worked_around():
    be = FakeBackends()
    be.outfits_payload = NO_WORK_OUTFIT

    def policy(n, m):
        if n == 1:
            return msg(tc("suggest_outfits", occasion="work"))
        return final("Your closet has no complete outfit for that occasion yet.", outfit_ids=[])
    r, _ = run(WORK, policy, be)
    assert r.route == "agent" and not r.data["ui"]["outfits"]
    assert "NEVER present another outfit" in r.data["obstacles"][0]


# ------------------------------------------------------------------ 2. avec une pièce du shop : vérifié POUR l'occasion par P5
def test_shop_piece_outfit_is_computed_for_the_occasion():
    be = FakeBackends()
    be.outfits_payload = NO_WORK_OUTFIT
    be.product_outfits_payload = product_outfit("mock:1")

    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="dress", category="dress"))
        if n == 2:
            return msg(tc("evaluate_candidates", product_ids=["P001"]))
        if n == 3:
            return msg(tc("suggest_outfits", required_product_id="P001", occasion="work", n=1))
        return final("A work look: the satin midi dress with your sneakers.", product_ids=["P001"], outfit_ids=["O1"])
    r, be = run(WORK, policy, be)
    assert r.route == "agent", r.data
    call = next(kw for n, kw in be.calls if n == "outfits_with_product")
    assert call["occasion"] == "work" and call["product_id"] == "mock:1"
    o = r.data["ui"]["outfits"][0]
    assert o["occasion_verified"] is True and not r.data["relaxed"]
    assert any(p["source"] == "market" for p in o["pieces"]) and any(p["source"] == "closet" for p in o["pieces"])
    card = build_cards(r.data["ui"], "outfit", "work")[0]
    assert card["title"] == "Work look" and card["occasion_verified"] is True


def test_product_that_makes_no_verified_outfit_for_the_occasion_is_reported():
    be = FakeBackends()
    be.outfits_payload = NO_WORK_OUTFIT
    be.product_outfits_payload = {"outfits": [], "blocked": False, "reason": "", "unusable": False}

    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="dress", category="dress"))
        if n == 2:
            return msg(tc("suggest_outfits", required_product_id="P001", occasion="work"))
        return final("That dress does not make a work outfit with your closet.", outfit_ids=[])
    r, _ = run(WORK, policy, be)
    assert r.route == "agent" and not r.data["ui"]["outfits"] and "cannot make a verified 'work' outfit" in " ".join(r.data["obstacles"])


# ------------------------------------------------------------------ 3. P5 indisponible : tenue du quotidien, JAMAIS « work »
def test_unverified_outfit_cannot_be_called_a_work_outfit():
    be = FakeBackends()
    be.outfits_payload = NO_WORK_OUTFIT                    # product_outfits_payload=None -> P5 indisponible

    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="dress", category="dress"))
        if n == 2:
            return msg(tc("suggest_outfits", required_product_id="P001", occasion="work", n=1))
        if n == 3:
            return final("Here is a professional work outfit.", product_ids=["P001"], outfit_ids=["O1"])
        assert any("NOT verified" in e for e in tool_errors(m))
        return final("Here is an everyday look; I could not build a verified outfit for this occasion.", product_ids=["P001"], outfit_ids=["O1"])
    r, _ = run(WORK, policy, be)
    assert r.route == "agent" and r.stats["replans"] == 1
    o = r.data["ui"]["outfits"][0]
    assert o["occasion_verified"] is False and build_cards(r.data["ui"], "outfit", "work")[0]["title"] == "Look 1"
    assert "NOT verified for 'work'" in r.answer


# ------------------------------------------------------------------ 4. le LLM oublie l'occasion : le registre du code fait foi
def test_llm_forgetting_the_occasion_does_not_unfilter_outfits():
    def policy(n, m):
        return msg(tc("suggest_outfits", n=1)) if n == 1 else final("Here is a look from your wardrobe.", outfit_ids=["O1"])
    r, be = run(WORK, policy)
    assert [kw["occasion"] for n, kw in be.calls if n == "recommend_outfits"] == ["work"]
    assert r.route == "agent" and not r.data["corrections"]


def test_llm_naming_another_occasion_is_corrected():
    def policy(n, m):
        return msg(tc("suggest_outfits", occasion="party", n=1)) if n == 1 else final("Here is a look from your wardrobe.", outfit_ids=["O1"])
    r, be = run(WORK, policy)
    assert [kw["occasion"] for n, kw in be.calls if n == "recommend_outfits"] == ["work"]
    assert any("'party' -> 'work'" in c for c in r.data["corrections"])


# ------------------------------------------------------------------ 5. critique : les tenues refusées ne reviennent pas
@pytest.mark.parametrize("text,expected", [
    ("these are not outfits appropriate for work. Generate a professional outfit for work", True),
    ("these outfits are not appropriate for work", True),
    ("I don't like these", True),
    ("ce n'est pas adapté pour le travail", True),
    ("مش مناسب للخدمة", True),
    (WORK, False), ("thanks, that is perfect", False), ("show me a dress under 150 TND", False),
])
def test_is_critique(text, expected):
    assert is_critique(text) is expected


def test_rejected_outfits_are_excluded_and_the_agent_says_so():
    s = Session("u1", "s1")
    first, _ = run(WORK, lambda n, m: msg(tc("suggest_outfits", occasion="work", n=1)) if n == 1 else final("A look from your wardrobe.", outfit_ids=["O1"]), session=s)
    _remember(s, understand(WORK, use_llm=False), WORK, first, False)
    assert s.shown_outfits and len(s.shown_outfits[0]) == 3
    critique = "these are not outfits appropriate for work. Generate a professional outfit for work"

    def policy(n, m):
        if n == 1:
            return msg(tc("suggest_outfits", occasion="work", n=1))
        assert "excluded" in " ".join(tool_errors(m))
        return final("I have nothing better in your closet right now.", outfit_ids=[])
    r, _ = run(critique, policy, session=s)
    assert r.intent.feedback == "reject" and r.intent.name == "outfit" and r.route == "agent"
    assert not r.data["ui"]["outfits"] and s.rejected_outfits and not s.shown_outfits


# ------------------------------------------------------------------ 6. pièces citées : rien d'inventé
def test_garment_no_tool_returned_is_rejected():
    def policy(n, m):
        if n == 1:
            return msg(tc("suggest_outfits", occasion="work", n=1))
        if n == 2:
            return final("Pair it with a leather jacket.", outfit_ids=["O1"])
        assert any("garments that no tool result contains" in e for e in tool_errors(m))
        return final("Your white shirt, black jeans and sneakers.", outfit_ids=["O1"])
    r, _ = run(WORK, policy)
    assert r.route == "agent" and r.stats["replans"] == 1 and "jacket" not in r.answer


# ------------------------------------------------------------------ 7. texte brut accepté s'il passe les MÊMES vérifications
def test_plain_text_answer_is_accepted_when_it_passes_verification():
    def policy(n, m):
        if n == 1:
            return msg(tc("suggest_outfits", occasion="work", n=1))
        return {"role": "assistant", "content": "Here is a work look: your white shirt, black jeans and white sneakers.", "tool_calls": []}
    r, _ = run(WORK, policy)
    assert r.route == "agent" and r.stats["llm_calls"] == 2 and r.stats["no_tool_turns"] == 0
    assert [o["outfit_id"] for o in r.data["ui"]["outfits"]] == ["O1"]


def test_plain_text_with_an_invented_garment_is_not_accepted():
    def policy(n, m):
        if n == 1:
            return msg(tc("suggest_outfits", occasion="work", n=1))
        return {"role": "assistant", "content": "Wear a leather jacket and heels.", "tool_calls": []}
    r, _ = run(WORK, policy)
    assert "leather jacket" not in r.answer


# ------------------------------------------------------------------ 8. repli sûr : texte écrit par le CODE
def test_safe_fallback_when_the_model_cannot_finish():
    def policy(n, m):
        if n == 1:
            return msg(tc("suggest_outfits", occasion="work", n=1))
        return {"role": "assistant", "content": "I think you should wear a leather jacket and heels.", "tool_calls": []}
    r, _ = run(WORK, policy)
    assert r.route == "agent" and "safe_fallback" in r.data
    assert "white shirt" in r.answer and "jacket" not in r.answer and r.data["ui"]["outfits"]


def test_nothing_to_show_still_ends_in_an_explicit_error():
    r, _ = run(WORK, lambda n, m: {"role": "assistant", "content": "Hmm.", "tool_calls": []})
    assert r.route == "agent_error"


# ------------------------------------------------------------------ 9. M5 : ses « suggestions » n'ont pas d'ids évaluables
def test_wardrobe_gaps_do_not_hand_out_unscorable_product_ids():
    be = FakeBackends()
    be.gaps_payload = {**be.gaps_payload, "suggestions": [{"product_id": "deadbeef", "title": "Linen trousers", "brand": "", "price_tnd": 80.0,
                                                           "category": "bottom", "color": None, "url": "", "image_url": "", "availability": True}]}
    seen = {}

    def policy(n, m):
        if n == 1:
            return msg(tc("get_wardrobe_gaps"))
        seen["gaps"] = last_tool(m, "suggested_categories")
        return final("You are missing trousers.", product_ids=[])
    r, _ = run("what is my closet missing?", policy, be)
    assert seen["gaps"] == ["bottom"]
    assert r.data["ui"]["gaps"]["suggestions"] == []


# ------------------------------------------------------------------ 10. P5 : appel documenté, user_id de la session
def _install_p5(monkeypatch, fn):
    mod = types.ModuleType("app.modules.recommendation.tools")
    mod.compute_outfit_potential = fn
    for name in ("app.modules.recommendation", "app.modules.recommendation.tools"):
        monkeypatch.setitem(sys.modules, name, mod if name.endswith("tools") else types.ModuleType(name))
    return mod


def test_outfits_with_product_calls_p5_with_session_user_and_occasion(monkeypatch):
    seen = {}

    def fake(user_id, product_id, contexts=None, top_k=5):
        seen.update(user_id=user_id, product_id=product_id, contexts=contexts, top_k=top_k)
        return {"gain": 0.5, "per_context": [{"blocked": False, "outfits": [{"items": [{"item_id": "p3:1"}, {"item_id": "c1"}], "scores": {"total": 0.8}, "template": "dress+shoes"}]}]}
    _install_p5(monkeypatch, fake)
    be = RealBackends("user-42", app=None, loop=None, cfg=CFG, repo=object())
    out = be.outfits_with_product("p3:1", "work", 22.0, 0.0, 3)
    assert seen["user_id"] == "user-42" and seen["contexts"] == [{"temp_c": 22.0, "precip_mm": 0.0, "occasion": "work"}]
    assert out["outfits"][0]["item_ids"] == ["p3:1", "c1"] and out["outfits"][0]["score"] == pytest.approx(0.8) and not out["blocked"]


def test_outfits_with_product_error_handling(monkeypatch):
    class P5Err(Exception):
        def __init__(self, code):
            self.code, self.message = code, code

    def unusable(*a, **k):
        raise P5Err("PRODUCT_NOT_USABLE_BY_M4")

    def down(*a, **k):
        raise P5Err("DB_UNAVAILABLE")
    be = RealBackends("u", app=None, loop=None, cfg=CFG, repo=object())
    _install_p5(monkeypatch, unusable)
    assert be.outfits_with_product("p3:1", "work", 22.0, 0.0, 3)["unusable"] is True
    _install_p5(monkeypatch, down)
    with pytest.raises(BackendError):
        be.outfits_with_product("p3:1", "work", 22.0, 0.0, 3)
