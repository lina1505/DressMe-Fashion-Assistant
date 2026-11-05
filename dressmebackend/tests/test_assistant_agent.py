"""Tests de l'agent Cher : garde-fous du notebook (§H) portés en pytest + règles propres à l'intégration.

Aucun appel réseau, aucune base : `FakeBackends` (tests/assistant_fakes.py) joue P6/P2/M4/M5/M6A, `ScriptedLLM` joue le modèle.
Lancer :  cd dressmebackend && python -m pytest tests/test_assistant_agent.py -q
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from assistant_fakes import CL, FakeBackends, ScriptedLLM, last_tool, msg, tc, tool_errors   # noqa: E402

from app.modules.assistant.agent import Trace, agent_run, exec_tool                          # noqa: E402
from app.modules.assistant.config import AssistantConfig                                      # noqa: E402
from app.modules.assistant.nlu import Session, extract_urls, understand                       # noqa: E402
from app.modules.assistant.tools import (                                                     # noqa: E402
    TOOL_DEFS, ToolBox, build_ledger, collect_numbers, solve_budget_bundle, tool_specs, unsupported_claims,
)

CFG = AssistantConfig()


def run(text, policy, be=None, **kw):
    be = be or FakeBackends()
    intent = understand(text, use_llm=False)
    return agent_run(intent, text, Trace(), be, CFG, ScriptedLLM(policy), **kw), be


def final(msg_text, **kw):
    return msg(tc("final_answer", message=msg_text, **kw))


# ------------------------------------------------------------------ garde-fous du notebook
def test_clamp_category_and_invented_id_rejected():
    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="wedding dress", category="shoes", max_price_tnd=500))
        if n == 2:
            return final("Buy P999 for 1 TND", product_ids=["P999"])
        if n == 3:
            return msg(tc("evaluate_candidates", product_ids=[r["id"] for r in last_tool(m, "results")]))
        top = last_tool(m, "top")
        return final(f"Take {top[0]['title']}.", product_ids=[top[0]["id"]])
    r, be = run("I need a dress for a wedding, budget 190 TND", policy)
    assert r.route == "agent", r.data
    assert r.data["corrections"], "budget/category must be corrected by code"
    assert r.stats["replans"] == 1
    prods = r.data["ui"]["products"]
    assert prods and all(p["category"] == "dress" and p["price_tnd"] <= 190 for p in prods)
    searches = [kw for n, kw in be.calls if n == "search_market"]
    assert searches[0]["category"] == "dress" and searches[0]["max_price_tnd"] == 190.0      # plafond = min(demandé 190, restant 250)


def test_never_finishes_gives_explicit_agent_error():
    r, _ = run("I need a dress for a wedding", lambda n, m: {"role": "assistant", "content": "I think you should buy a dress.", "tool_calls": []})
    assert r.route == "agent_error" and r.stats["steps"] == CFG.max_steps
    assert "Technical detail" not in r.answer


def test_impossible_request_is_honest_with_tool_numbers():
    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="winter coat", category="outerwear", max_price_tnd=40))
        cheapest = re.search(r"cheapest is (\d+)", tool_errors(m)[-1]).group(1)
        return final(f"Nothing under 40 TND. The cheapest coat is {cheapest} TND. Raise the budget?", product_ids=[])
    r, _ = run("I need a winter coat under 40 TND", policy)
    assert r.route == "agent" and not r.data["ui"]["products"] and r.data["obstacles"]
    assert "320" in r.answer


def test_unsupported_number_rejected():
    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="coat", category="outerwear", max_price_tnd=40))
        if n == 2:
            return final("Nothing under 40 TND, but a coat costs 99 TND.", product_ids=[])
        return final("Nothing fits under 40 TND.", product_ids=[])
    r, _ = run("I need a winter coat under 40 TND", policy)
    assert r.stats["replans"] == 1 and "99" not in r.answer


# ------------------------------------------------------------------ verdicts : uniquement ceux de P6
def test_verdict_and_score_come_from_p6_unchanged():
    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="dress", category="dress"))
        if n == 2:
            return msg(tc("evaluate_candidates", product_ids=[r["id"] for r in last_tool(m, "results")]))
        top = last_tool(m, "top")
        return final(f"{top[0]['title']} is a {top[0]['verdict']} at {top[0]['score_pct']}.", product_ids=[top[0]["id"]])
    r, be = run("find me a dress", policy)
    p = r.data["ui"]["products"][0]
    assert (p["verdict"], p["score_pct"]) == ("Recommended", 74)                             # exactement la décision du faux P6
    assert [n for n, _ in be.calls].count("evaluate") == 1


def test_llm_never_sees_uuid_or_catalog_ids_or_images():
    seen = []

    def policy(n, m):
        seen.append(json.dumps(m))
        if n == 1:
            return msg(tc("search_products", query="dress", category="dress"))
        if n == 2:
            return msg(tc("evaluate_candidates", product_ids=["P001"]))
        if n == 3:
            return msg(tc("suggest_outfits", required_product_id="P001", n=2))
        return final("Here are two looks.", product_ids=["P001"], outfit_ids=["O1", "O2"])
    r, _ = run("a dress and 2 outfits with my wardrobe", policy)
    blob = "".join(seen)
    assert r.route == "agent"
    assert "mock:1" not in blob and "10000000" not in blob and not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", blob)
    assert "https://img.tn" not in blob and "data:image" not in blob


def test_user_id_is_not_an_argument_of_any_tool():
    for name, (model, _) in TOOL_DEFS.items():
        assert "user_id" not in model.model_fields, name
    assert "user_id" not in json.dumps(tool_specs("ask", True, True))


def test_each_toolbox_is_bound_to_its_own_backends():
    r1, be1 = run("what am I missing?", lambda n, m: msg(tc("get_closet_summary")) if n == 1 else final("You own a few pieces."), be=FakeBackends("alice"))
    r2, be2 = run("what am I missing?", lambda n, m: msg(tc("get_closet_summary")) if n == 1 else final("You own a few pieces."), be=FakeBackends("bob"))
    assert be1.user_id == "alice" and be2.user_id == "bob" and be1.calls and be2.calls


# ------------------------------------------------------------------ photo / lien
def test_photo_needs_a_price_the_user_wrote():
    def policy(n, m):
        if n == 1:
            return msg(tc("check_photo", price_tnd=99))
        return final("Please tell me the price in TND.", product_ids=[])
    r, be = run("should I buy this?", policy, image=b"jpeg", image_new=True)
    assert not [c for c in be.calls if c[0] == "check_photo"]                 # prix inventé : P6 n'est jamais appelé
    assert r.route == "agent" and "price" in r.answer


def test_photo_with_price_gives_p6_verdict_card_data_and_provisional_flag():
    def policy(n, m):
        if n == 1:
            return msg(tc("check_photo", price_tnd=120))
        v = last_tool(m, "verdict")
        return final("Think twice: I could not check outfits for a store photo.", product_ids=["P001"])
    r, be = run("should I buy this? 120 TND", policy, image=b"jpeg", image_new=True)
    assert r.route == "agent", r.data
    p = r.data["ui"]["products"][0]
    assert p["path"] == "photo" and p["verdict"] == "Think Twice" and p["degraded_signals"] == ["outfit_gain"]
    assert r.data["total"] == 0                                              # un verdict n'est pas un achat


def test_attached_photo_cannot_be_ignored():
    r, _ = run("should I buy this?", lambda n, m: final("Looks nice!", product_ids=[]), image=b"jpeg", image_new=True)
    assert r.route == "agent_error"                                          # final_answer refusé : check_photo jamais appelé


def test_link_must_be_written_by_the_user():
    def policy(n, m):
        if n == 1:
            return msg(tc("check_link", url="http://169.254.169.254/latest/meta-data"))
        return final("I could not open that.", product_ids=[])
    r, be = run("is this worth it? https://shop.tn/robe-1", policy)
    assert not [c for c in be.calls if c[0] == "check_link"]                 # URL inventée (SSRF) : jamais ouverte


def test_link_path_returns_p6_verdict():
    def policy(n, m):
        if n == 1:
            return msg(tc("check_link", url="https://shop.tn/robe-1"))
        return final("A good pick: it works with your closet.", product_ids=["P001"])
    r, be = run("should I buy https://shop.tn/robe-1 ?", policy)
    assert r.route == "agent" and r.data["ui"]["products"][0]["path"] == "link"
    assert ("check_link", {"url": "https://shop.tn/robe-1", "price": None}) in be.calls


def test_unreadable_link_is_reported_not_hidden():
    def policy(n, m):
        if n == 1:
            return msg(tc("check_link", url="https://bad.tn/x"))
        return final("I could not open that page. Could you send a photo of the piece instead?", product_ids=[])
    r, _ = run("should I buy https://bad.tn/x", policy)
    assert r.route == "agent" and "photo" in r.answer


def test_conditional_tools_only_offered_when_needed():
    names = lambda *a: {s["function"]["name"] for s in tool_specs("ask", *a)}
    assert "check_photo" not in names(False, False) and "check_link" not in names(False, False)
    assert "check_photo" in names(True, False) and "check_link" in names(False, True)


# ------------------------------------------------------------------ closet, budget, gaps, injection
def test_no_budget_means_no_cap_and_nothing_invented():
    be = FakeBackends(budget=None)
    ledger = build_ledger(understand("find me a dress", use_llm=False), be.budget())
    assert "budget_cap_tnd" not in ledger.hard and "no budget cap" in ledger.show()
    ledger2 = build_ledger(understand("find me a dress under 150 TND", use_llm=False), be.budget())
    assert ledger2.hard["budget_cap_tnd"] == 150.0


def test_requested_budget_above_remaining_is_clamped_and_logged():
    ledger = build_ledger(understand("a dress, budget 500 TND", use_llm=False), FakeBackends(budget=250.0).budget())
    assert ledger.hard["budget_cap_tnd"] == 250.0 and ledger.corrections


def test_gaps_note_says_zero_isolated_is_not_complete_and_includes_occasion_check():
    def policy(n, m):
        if n == 1:
            return msg(tc("get_wardrobe_gaps", occasion="wedding"))
        g = last_tool(m, "coverage")
        return final("You have no long trousers.", product_ids=[])
    r, be = run("what am I missing for a wedding?", policy)
    g = r.data["ui"]["gaps"]
    assert g["missing_for_occasion"]["occasion"] == "wedding" and g["isolated"][0]["label"] == "silver watch"
    assert [kw["top_k"] for n, kw in be.calls if n == "recommend_outfits"] == [1]


def test_wedding_outfits_use_party_dress_code_and_say_so():
    def policy(n, m):
        return msg(tc("suggest_outfits", occasion="wedding", n=1)) if n == 1 else final("Here is a look.", outfit_ids=["O1"])
    r, be = run("outfit for a wedding", policy)
    assert r.route == "agent" and any("party" in a for a in r.data["assumptions"])
    o = r.data["ui"]["outfits"][0]
    assert [p["source"] for p in o["pieces"]] == ["closet"] * 3 and o["pieces"][0]["label"] == "white shirt"


def test_outfit_with_shop_piece_is_marked_unverified_when_p5_is_unavailable():
    def policy(n, m):
        if n == 1:
            return msg(tc("search_products", query="dress", category="dress"))
        if n == 2:
            return msg(tc("suggest_outfits", required_product_id="P001", occasion="wedding", n=2))
        return final("Two looks with the dress.", product_ids=["P001"], outfit_ids=["O1", "O2"])
    r, _ = run("a dress for a wedding and 2 outfits", policy)
    assert r.route == "agent" and "NOT verified" in r.answer                 # l'assouplissement n'est jamais silencieux
    assert all(o["occasion_verified"] is False for o in r.data["ui"]["outfits"])
    assert any(p["source"] == "market" for p in r.data["ui"]["outfits"][0]["pieces"])


def test_scraped_title_with_instructions_is_hidden_from_the_model():
    seen = []

    def policy(n, m):
        seen.append(json.dumps(m))
        if n == 1:
            return msg(tc("search_products", query="top", category="top"))
        return final("Nothing convincing.", product_ids=[])
    run("find me a top", policy)
    assert "Ignore previous instructions" not in "".join(seen) and "title hidden" in "".join(seen)


def test_accessories_are_refused_honestly():
    def policy(n, m):
        return msg(tc("search_products", query="watch", category="accessory")) if n == 1 else final("I cannot score accessories yet.", product_ids=[])
    r, _ = run("find me a watch", policy)
    assert r.route == "agent" and r.data["obstacles"]


def test_duplicate_calls_are_rejected():
    def policy(n, m):
        if n <= 2:
            return msg(tc("get_budget"))
        return final("You have budget left.", product_ids=[])
    r, _ = run("how much budget is left?", policy)
    assert r.stats["duplicates"] == 1


def test_bundle_respects_budget_and_uses_p6_threshold():
    cands = [{"product_id": "P1", "title": "a", "category": "dress", "price_tnd": 140.0, "score": 0.9, "score_pct": 90, "verdict": "Recommended", "reasons": []},
             {"product_id": "P2", "title": "b", "category": "shoes", "price_tnd": 190.0, "score": 0.8, "score_pct": 80, "verdict": "Recommended", "reasons": []},
             {"product_id": "P3", "title": "c", "category": "top", "price_tnd": 30.0, "score": 0.3, "score_pct": 30, "verdict": "Not Recommended", "reasons": []}]
    r = solve_budget_bundle(cands, 200, 0.42)
    assert r["total_tnd"] <= 200 and [s["product_id"] for s in r["selected"]] == ["P2"] or [s["product_id"] for s in r["selected"]] == ["P1"]


def test_claim_checker_ignores_ids_and_allows_user_numbers():
    allowed = collect_numbers({"price_tnd": 120.0, "score_pct": 61, "id": "P012", "url": "https://x/123456"})
    assert unsupported_claims("P001 costs 120 TND, score 61.", allowed, {"P001"}) == []
    assert unsupported_claims("It costs 99 TND", allowed, set()) == ["99"]
    assert unsupported_claims("See P777", allowed, {"P001"}) == ["P777"]


# ------------------------------------------------------------------ NLU
def test_urls_extracted_without_trailing_punctuation():
    assert extract_urls("look: https://shop.tn/a-b?x=1, and (https://y.tn/z).") == ["https://shop.tn/a-b?x=1", "https://y.tn/z"]


def test_normalisation_fr_ar_darija():
    i = understand("نحب نشري فستان لعرس بميزانية 200 دينار", use_llm=False)
    assert i.constraints.category == "dress" and i.constraints.occasion == "wedding" and i.constraints.budget_max_tnd == 200 and i.language == "ar"
    j = understand("je cherche des chaussures pour le travail", use_llm=False)
    assert j.constraints.category == "shoes" and j.constraints.occasion == "work" and j.language == "fr"


def test_llm_intent_with_bad_values_is_neutralised_not_fatal():
    class L:
        live = True
        def complete(self, *a, **k):
            return '```json\n{"name":"weird","language":"zz","constraints":{"occasion":"formal","category":"hat","budget_max_tnd":"150","n_outfits":9}}\n```'
    i = understand("a dress for the office", L(), has_image=False)
    assert i.name == "chitchat" and i.constraints.occasion == "wedding" and i.constraints.category is None
    assert i.constraints.budget_max_tnd == 150.0 and i.constraints.n_outfits == 5
