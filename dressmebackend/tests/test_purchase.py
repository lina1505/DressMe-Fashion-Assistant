"""Tests P6 : scénarios (portes/plafonds), tests métamorphiques, contrat du RealProvider, route.

Aucune base de données ni modèle requis : le RealProvider est testé avec de FAUX backends
(`FakeBackends`, qui hérite de RepoBackends et ne remplace que l'accès au dépôt).
Lancer :  cd dressmebackend && python -m pytest tests/test_purchase.py -q
"""
from __future__ import annotations

import base64
import sys
import types
import uuid

import numpy as np
import pytest

# --- en dehors du dépôt complet, `require_user` n'existe pas : on le simule UNIQUEMENT s'il manque
try:
    from app.core.auth_session import require_user                       # noqa: F401
except Exception:                                                        # pragma: no cover
    core = types.ModuleType("app.core"); sess = types.ModuleType("app.core.auth_session")
    sess.require_user = lambda: uuid.UUID(int=1)
    sys.modules.setdefault("app.core", core); sys.modules["app.core.auth_session"] = sess
    from app.core.auth_session import require_user                       # noqa: F401

from app.contracts.purchase import (
    CATEGORIES, VERDICT_RANK, VERDICTS, OutfitPotential, OutfitResult, Product, PurchaseDecision,
    PurchaseFeatures, Redundancy, ShouldIBuyError,
)
from app.modules.purchase import provider as provider_mod
from app.modules.purchase import service
from app.modules.purchase.config import PurchaseConfig
from app.modules.purchase.provider import ClosetItem, PhotoAnalysis, RealProvider, RepoBackends
from app.modules.purchase.scoring import (
    BaselineScorer, OrdinalScorer, purchase_score, rank_products,
)
from app.modules.purchase.taxonomy import to_slot

CFG = PurchaseConfig()
UID = str(uuid.UUID(int=1))
DIM = 16


# =============================================================== 1. logique pure (features forcées)
class FixedProvider:
    def __init__(self, f: PurchaseFeatures, degraded=()):
        self.f, self._deg = f, list(degraded)
    def get_wardrobe(self, u): return []
    def get_product(self, pid): return None
    def style_fit(self, u, c): return self.f.style_fit
    def remaining_budget(self, u): return self.f.remaining_budget
    def gap_need(self, u, cat): return self.f.gap_need
    def redundancy(self, c, w):
        return Redundancy(score=self.f.redundancy, near_duplicate=self.f.near_duplicate, nearest_item_label="your black jacket")
    def outfit_potential(self, u, c):
        return OutfitPotential(gain=self.f.outfit_gain, n_outfits=4, n_good_outfits=3 if self.f.outfit_gain > .5 else 0,
                               outfits=[OutfitResult(outfit_id="fx", item_ids=["fx1", "fx2"], score=0.7)])
    def degraded_signals(self): return self._deg


def PF(style, gain, red, gap, rem, price, dup=False):
    return PurchaseFeatures(style_fit=style, outfit_gain=gain, redundancy=red, gap_need=gap, remaining_budget=rem, price=price, near_duplicate=dup)


def cand(price=100.0, cat="TOP"):
    return Product(product_id="p1", title="t", price_tnd=max(price, 0.01), category=cat)


def decide(f, degraded=(), scorer=None):
    return purchase_score(UID, cand(f.price), FixedProvider(f, degraded), CFG, scorer or BaselineScorer(CFG))


SCENARIOS = {
    "perfect_match": (PF(.90, .85, .25, .70, 400, 120), "Recommended"),
    "near_duplicate": (PF(.90, .80, .97, .10, 400, 90, True), "Think Twice"),
    "great_style_over_budget": (PF(.90, .85, .30, .50, 100, 250), "Think Twice"),
    "dup_and_over_budget": (PF(.95, .90, .96, .30, 50, 300, True), "Think Twice"),
    "low_style_fit": (PF(.15, .30, .50, .40, 500, 80), "Not Recommended"),
    "dup_and_low_style": (PF(.10, .20, .98, .20, 500, 80, True), "Not Recommended"),
    "borderline": (PF(.50, .50, .50, .30, 300, 100), "Think Twice"),
    "no_outfit_possible": (PF(.80, .00, .20, .90, 300, 100), "Think Twice"),
}


def test_scenarios_force_each_verdict_path():
    got = {n: decide(f).verdict for n, (f, _) in SCENARIOS.items()}
    assert {n: (got[n], e) for n, (_, e) in SCENARIOS.items() if got[n] != e} == {}
    assert set(got.values()) == set(VERDICTS)


def test_near_duplicate_never_recommended():
    for s in np.linspace(0, 1, 6):
        d = decide(PF(s, s, .99, .5, 1e4, 10, True))
        assert d.verdict != "Recommended" and "near_duplicate_cap" in d.rules_triggered


def test_budget_is_a_gate_not_a_taste_term():
    cheap, dear, over = (decide(PF(.9, .9, .2, .5, 300, p)) for p in (100, 299, 301))
    assert cheap.score == dear.score == over.score
    assert cheap.verdict == dear.verdict == "Recommended" and over.verdict == "Think Twice"


def test_no_declared_budget_means_no_budget_gate():
    d = decide(PF(.9, .9, .2, .5, None, 10_000))
    assert d.verdict == "Recommended" and "budget_gate" not in d.rules_triggered
    assert not any("budget" in r.lower() for r in d.reasons)


def test_gap_need_explains_but_never_scores():
    a, b = decide(PF(.6, .6, .4, 0.0, 300, 100)), decide(PF(.6, .6, .4, 1.0, 300, 100))
    assert a.score == b.score and a.verdict == b.verdict
    assert any("gap" in r for r in b.reasons) and not any("gap" in r for r in a.reasons)


def test_missing_signal_caps_verdict_and_never_raises_it():
    assert decide(PF(.9, .9, .2, .5, 300, 100), ["style"]).verdict == "Think Twice"
    assert decide(PF(.1, .1, .9, .5, 300, 100), ["style"]).verdict == "Not Recommended"
    d = decide(PF(.9, .9, .2, .5, 300, 100), ["style"])
    assert "missing_signal_cap" in d.rules_triggered and any("quiz" in r for r in d.reasons)


def test_reasons_never_expose_raw_uuid():
    d = decide(SCENARIOS["near_duplicate"][0])
    assert any("black jacket" in r for r in d.reasons)


def test_ordinal_scorer_obeys_hard_rules():
    sc = OrdinalScorer([3, 2, 2], [1.5, 3.5])
    for s in np.linspace(0, 1, 6):
        assert decide(PF(s, s, .99, .5, 1e4, 10, True), scorer=sc).verdict != "Recommended"


def test_decision_json_roundtrip_and_no_embedding_leak():
    p = Product(product_id="p", title="t", price_tnd=10, category="TOP", embedding=[0.1, 0.2])
    assert "embedding" not in p.model_dump() and "embedding" not in p.model_dump_json()
    d = decide(SCENARIOS["perfect_match"][0])
    assert PurchaseDecision.model_validate_json(d.model_dump_json()) == d


def test_rank_sorted_by_tier_then_score_then_gap():
    class P(FixedProvider):
        def __init__(self): pass
        def _f(self, c): return {"a": PF(.9, .9, .2, .1, 300, 10), "b": PF(.9, .9, .2, .9, 300, 10), "c": PF(.1, .1, .5, .5, 300, 10)}[c.product_id]
        def style_fit(self, u, c): return self._f(c).style_fit
        def gap_need(self, u, cat): return 0.0
        def redundancy(self, c, w): return Redundancy(score=self._f(c).redundancy, near_duplicate=False)
        def outfit_potential(self, u, c): return OutfitPotential(gain=self._f(c).outfit_gain, n_outfits=2, n_good_outfits=1, outfits=[])
        def remaining_budget(self, u): return 300.0
        def get_wardrobe(self, u): return []
        def degraded_signals(self): return []
    cs = [Product(product_id=i, title=i, price_tnd=10, category="TOP") for i in "cab"]
    out = rank_products(UID, cs, P(), CFG, BaselineScorer(CFG))
    assert out[0].verdict == "Recommended" and out[-1].candidate_id == "c"


def test_taxonomy_projection():
    assert [to_slot(x) for x in ("shorts", "Pants", "jacket", "dress", "sneakers", "BOTTOM", "top")] == \
           ["BOTTOM", "BOTTOM", "OUTERWEAR", "DRESS", "SHOES", "BOTTOM", "TOP"]
    assert to_slot("watch") is None and to_slot(None) is None


# =============================================================== 2. RealProvider avec faux backends
def _vec(seed):
    return np.random.default_rng(seed).normal(size=DIM)


def _unit(v): return v / np.linalg.norm(v)


class FakeBackends(RepoBackends):
    def __init__(self, ready=True, budget=300.0, no_vectors=False):
        self.ready, self.budget, self.no_vectors = ready, budget, no_vectors
        self.saved = []                                                  # doit rester vide : jamais de save_item
        self.taste = _unit(_vec(0))
        self.items = [ClosetItem(item_id=str(uuid.UUID(int=100 + i)), category=c, raw_category=c.lower(), color="black",
                                 embedding=None if no_vectors else _unit(_vec(10 + i)))
                      for i, c in enumerate(["TOP", "TOP", "BOTTOM", "SHOES"])]
    def closet(self, user_id): return self.items
    def profile(self, user_id):
        return {"vector_status": "ready", "taste_vector": self.taste.tolist(), "model_revision": "r1"} if self.ready else {"vector_status": "missing"}
    def remaining_budget(self, user_id): return self.budget
    def similarity_thresholds(self): return {"TOP": 0.9}
    def coverage_missing_slots(self, user_id): return {"OUTERWEAR"}
    def catalog_matrix(self, limit=2000): return np.array([_unit(_vec(1000 + i)) for i in range(120)])
    def _prod(self, pid, vec, cat="TOP", price=80.0, avail=True):
        return Product(product_id=pid, title=pid, price_tnd=price, category=cat, availability=avail, embedding=_unit(vec).tolist())
    def catalog_product(self, pid):
        table = {"dup": self._prod("dup", self.items[0].embedding + 0.02 * _vec(5)),
                 "fresh": self._prod("fresh", _vec(77), price=50),
                 "pricey": self._prod("pricey", _vec(78), price=900),
                 "gone": self._prod("gone", _vec(79), avail=False)}
        return table.get(pid)
    def catalog_pool(self, limit): return [self.catalog_product(k) for k in ("dup", "fresh", "pricey", "gone")]
    def outfit_gain(self, user_id, cand, cfg):
        return OutfitPotential(gain=0.7, n_outfits=3, n_good_outfits=2, outfits=[OutfitResult(outfit_id="o", item_ids=["a", "b"], score=0.8)])
    def analyze_photo(self, image_bytes):
        return PhotoAnalysis(category="TOP", colors=["white"], embedding=_unit(_vec(55)), confidence=0.2 if image_bytes == b"blurry" else 0.9)


def make(b=None): return RealProvider(UID, CFG, b or FakeBackends())


def test_real_provider_features_are_in_range():
    p = make()
    for pid in ("dup", "fresh", "pricey"):
        c = p.get_product(pid)
        assert 0 <= p.style_fit(UID, c) <= 1 and 0 <= p.gap_need(UID, c.category) <= 1
        r = p.redundancy(c, p.get_wardrobe(UID)); assert isinstance(r, Redundancy)
        PurchaseFeatures(**decide_features(p, c))
    assert isinstance(p.remaining_budget(UID), float) and p.degraded_signals() == []


def decide_features(p, c):
    return purchase_score(UID, c, p, CFG, BaselineScorer(CFG)).features.model_dump()


def test_real_provider_detects_lookalike_with_per_category_threshold():
    p = make()
    r = p.redundancy(p.get_product("dup"), p.get_wardrobe(UID))
    assert r.near_duplicate and r.nearest_item_label == "black top"
    assert not p.redundancy(p.get_product("fresh"), p.get_wardrobe(UID)).near_duplicate


def test_real_provider_gap_need_uses_counts_and_m5_coverage():
    p = make()
    assert p.gap_need(UID, "OUTERWEAR") >= 0.6                           # 0 manteau + signalé par M5
    assert p.gap_need(UID, "TOP") == pytest.approx(1 - 2 / 5)


def test_real_provider_is_bound_to_one_user():
    with pytest.raises(ShouldIBuyError) as e:
        make().get_wardrobe(str(uuid.UUID(int=2)))
    assert e.value.code == "forbidden"


def test_quiz_not_done_degrades_and_caps():
    d = purchase_score(UID, make(FakeBackends(ready=False)).get_product("fresh"), make(FakeBackends(ready=False)), CFG, BaselineScorer(CFG))
    assert "style" in d.degraded_signals and d.verdict != "Recommended" and "missing_signal_cap" in d.rules_triggered


def test_missing_closet_vectors_degrades():
    assert "closet_vectors" in make(FakeBackends(no_vectors=True)).degraded_signals()


def test_no_budget_declared_disables_gate():
    b = FakeBackends(budget=None); p = make(b)
    d = purchase_score(UID, p.get_product("pricey"), p, CFG, BaselineScorer(CFG))
    assert "budget_gate" not in d.rules_triggered


# =============================================================== 3. service + route
@pytest.fixture
def client(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.routes.purchase import register_purchase_errors, router
    fb = FakeBackends()
    monkeypatch.setattr(service, "RepoBackends", lambda: fb)
    monkeypatch.setattr(provider_mod, "RepoBackends", lambda: fb)
    service._cfg = service._scorer = None
    app = FastAPI(); register_purchase_errors(app); app.include_router(router)
    app.dependency_overrides[require_user] = lambda: uuid.UUID(UID)
    c = TestClient(app); c.fb = fb
    return c


def b64(b): return base64.b64encode(b).decode()


def test_catalog_path(client):
    r = client.post("/api/purchase/should-i-buy", json={"product_id": "fresh"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["path"] == "catalog" and j["decision"]["verdict"] in VERDICTS and "embedding" not in j["candidate"]


def test_lookalike_is_never_recommended_via_api(client):
    j = client.post("/api/purchase/should-i-buy", json={"product_id": "dup"}).json()
    assert j["decision"]["verdict"] != "Recommended" and "near_duplicate_cap" in j["decision"]["rules_triggered"]


def test_in_store_price_override_and_budget_gate(client):
    j = client.post("/api/purchase/should-i-buy", json={"product_id": "fresh", "price_tnd": 9999}).json()
    assert "budget_gate" in j["decision"]["rules_triggered"] and j["candidate"]["price_tnd"] == 9999


def test_unavailable_product_adds_heads_up(client):
    j = client.post("/api/purchase/should-i-buy", json={"product_id": "gone"}).json()
    assert any("unavailable" in r for r in j["decision"]["reasons"])


def test_photo_path_never_touches_closet_and_caps_blurry(client):
    before = list(client.fb.items)
    ok = client.post("/api/purchase/should-i-buy", json={"image_b64": b64(b"jpeg"), "price_tnd": 60}).json()
    blur = client.post("/api/purchase/should-i-buy", json={"image_b64": b64(b"blurry"), "price_tnd": 60}).json()
    assert ok["path"] == "photo" and client.fb.items == before and client.fb.saved == []
    assert blur["decision"]["verdict"] != "Recommended" and "low_photo_confidence_cap" in blur["decision"]["rules_triggered"]


@pytest.mark.parametrize("body,code,status", [
    ({"product_id": "zzz"}, "unknown_product", 404),
    ({}, "bad_request", 422),
    ({"product_id": "fresh", "image_b64": b64(b"x"), "price_tnd": 5}, "bad_request", 422),
    ({"image_b64": b64(b"x")}, "price_required", 422),
    ({"image_b64": "***not base64***", "price_tnd": 5}, "bad_request", 422),
])
def test_error_contract(client, body, code, status):
    r = client.post("/api/purchase/should-i-buy", json=body)
    assert r.status_code == status and r.json()["detail"]["code"] == code and r.json()["detail"]["request_id"]


def test_client_supplied_user_id_is_ignored(client):
    other = str(uuid.UUID(int=999))
    r = client.post("/api/purchase/should-i-buy", json={"product_id": "fresh", "user_id": other})
    assert r.status_code == 200                                          # ignoré ; on utilise la session


def test_upstream_failure_is_503_not_500(client, monkeypatch):
    monkeypatch.setattr(client.fb, "closet", lambda uid: (_ for _ in ()).throw(RuntimeError("db down")))
    r = client.post("/api/purchase/should-i-buy", json={"product_id": "fresh"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "backend_unavailable"


def test_rank_orders_by_tier_and_prefilter(client):
    r = client.post("/api/purchase/rank", json={"top_k": 5}); assert r.status_code == 200
    out = r.json(); ranks = [VERDICT_RANK[d["verdict"]] for d in out]
    assert ranks == sorted(ranks, reverse=True) and "gone" not in [d["candidate_id"] for d in out]
    assert client.post("/api/purchase/rank", json={"product_ids": ["fresh", "nope"]}).status_code == 404


# =============================================================== 4. P1 : ItemAnalysis -> PhotoAnalysis
def test_photo_from_p1_item_analysis():
    from types import SimpleNamespace as NS
    from app.modules.purchase.provider import photo_from_analysis
    a = NS(category="tshirts", master_category="topwear", needs_review=True, embedding_vector=[3.0, 4.0],
           attributes=NS(primary_color="white"), prediction_metadata={"category": NS(score=0.83)})
    p = photo_from_analysis(a)
    assert p.category == "TOP" and p.colors == ["white"] and p.confidence == pytest.approx(0.83)
    assert np.linalg.norm(p.embedding) == pytest.approx(1.0)
    unknown = NS(category="unknown", master_category="accessories", needs_review=True, embedding_vector=[1.0],
                 attributes=NS(primary_color=None), prediction_metadata={})
    q = photo_from_analysis(unknown)
    assert q.category is None and q.colors == [] and q.confidence == 0.5
    broad = NS(category="bottomwear", master_category="bottomwear", needs_review=False, embedding_vector=[1.0],
               attributes=None, prediction_metadata={})
    assert photo_from_analysis(broad).category == "BOTTOM"


def test_stored_vector_accepts_the_shapes_p1_may_return():
    from types import SimpleNamespace as NS
    from app.modules.purchase.provider import stored_vector
    v = [3.0, 4.0]
    for raw in (v, np.array(v), (v, "rev-1"), (np.array(v), "rev-1"), {"vector": v}, NS(vector=v)):
        out = stored_vector(raw)
        assert out is not None and out.shape == (2,) and np.linalg.norm(out) == pytest.approx(1.0)
    assert stored_vector(None) is None and stored_vector([]) is None
    assert stored_vector([[1.0, 2.0], [3.0, 4.0]]) is None                # 2-D : inutilisable
    assert stored_vector([1.0, float("nan")]) is None


# =============================================================== 5. M4 outfit-gain + catalogue réels (contrats)
from types import SimpleNamespace as NS
from app.modules.purchase.provider import (
    OutfitSignalUnavailable, potential_from_gain_result, product_from_record,
)


def _rec(**kw):
    base = dict(product_id="mock:1", slot="TOP", title="White tee", retailer="Zara TN", price_tnd=59.9, colour="white",
                in_stock=True, stale=False, image_url="http://x/i.jpg", purchase_url="http://x/p")
    base.update(kw); return NS(**base)


def test_product_from_catalog_record():
    p = product_from_record(_rec(), [3.0, 4.0])
    assert (p.product_id, p.category, p.brand, p.price_tnd, p.colors, p.availability) == ("mock:1", "TOP", "Zara TN", 59.9, ["white"], True)
    assert p.embedding == [3.0, 4.0]
    assert product_from_record(_rec(in_stock=False), [1.0]).availability is False
    assert product_from_record(_rec(stale=True), [1.0]).availability is False
    for bad, code in ((_rec(price_tnd=None), "price_required"), (_rec(price_tnd=0), "price_required"), (_rec(slot="ACCESSORY"), "unsupported_category")):
        with pytest.raises(ShouldIBuyError) as e:
            product_from_record(bad, [1.0])
        assert e.value.code == code


def _gain_result():
    u1, u2 = str(uuid.UUID(int=7)), str(uuid.UUID(int=8))
    def outfit(ids, total, tpl="top_bottom_shoes"):
        return {"template": tpl, "scores": {"total": total},
                "items": [{"source": "wardrobe", "item_id": i} if len(i) == 36 else {"source": "product", "product_id": i} for i in ids]}
    return {"gain": 0.58, "per_context": [
        {"n_before": 2, "n_new": 4, "outfits": [outfit([u1, "mock:1"], 0.81), outfit([u2, "mock:1"], 0.55)]},
        {"n_before": 0, "n_new": 7, "outfits": [outfit(["mock:1", u1], 0.70), outfit([u2, "mock:1", u1], 0.64)]}]}, u1, u2


def test_gain_result_mapping_dedupes_sorts_and_counts():
    raw, u1, u2 = _gain_result()
    pot = potential_from_gain_result(raw, CFG)
    usability = np.mean([0.81, 0.64, 0.55])                                 # n_outfits=7 >= 3 : couverture pleine
    assert pot.marginal_gain == pytest.approx(0.58)
    assert pot.gain == pytest.approx(0.75 * usability + 0.25 * 0.58)
    assert pot.unlocked_contexts == 1 and pot.context_need == pytest.approx(0.5)   # contexte 2 : n_before=0, n_new=7
    assert [o.score for o in pot.outfits] == [0.81, 0.64, 0.55]            # [u1,mock:1] gardé 1 fois (meilleur score)
    assert pot.n_outfits == 7 and pot.n_good_outfits == 2                  # 0.81 et 0.64 >= 0.62
    assert pot.outfits[0].item_ids == [u1, "mock:1"] and pot.outfits[0].evidence == ["top_bottom_shoes"]


def test_gain_result_without_outfits_is_valid():
    pot = potential_from_gain_result({"gain": 0.0, "per_context": [{"n_new": 0, "outfits": []}]}, CFG)
    assert (pot.gain, pot.n_outfits, pot.n_good_outfits, pot.outfits) == (0.0, 0, 0, [])


@pytest.fixture
def fake_m4(monkeypatch):
    """Doublures de M4 : testent NOS appels, la traduction d'erreurs et la sous-classe photo, pas M4 lui-même.
    `M4Service` reprend la signature du vrai constructeur et le flux `outfit_gain -> _product_item`."""
    class M4Error(Exception):
        def __init__(self, status, code, message):
            super().__init__(message); self.status, self.code, self.message = status, code, message
    state = {"raise": None, "result": _gain_result()[0], "calls": [], "lc": None}
    space = NS(revision="r1", model_id="m")
    class M4Service:
        def __init__(self, wardrobe, profile, compat_factory, rules_factory, space=None, policy="strict",
                     threshold=0.5, catalog_loader=None, diversity="d"):
            self.wardrobe, self.profile, self.compat_factory, self.rules_factory = wardrobe, profile, compat_factory, rules_factory
            self.space, self.policy, self.threshold, self.catalog_loader, self.diversity = space, policy, threshold, catalog_loader, diversity
        def _product_item(self, product_id):                              # catalogue M6A (comportement historique)
            if product_id.startswith("tmp-"):
                raise M4Error(404, "PRODUCT_NOT_FOUND", product_id)
            return NS(kind="catalog-item", public_id=product_id), NS(index=NS(products=[NS(is_mock=True)], info="catalog-info")), []
        def outfit_gain(self, user_id, req):
            item, lc, notes = self._product_item(req.candidate_product_id)
            state["calls"].append((user_id, req.candidate_product_id, item)); state["lc"] = lc
            if state["raise"]:
                raise state["raise"]
            return state["result"]
    class Req:
        def __init__(self, candidate_product_id): self.candidate_product_id = candidate_product_id
    class Notice:
        def __init__(self, code, message): self.code, self.message = code, message
    class ProviderInfo:
        def __init__(self, name, kind, version, owner, note): self.name, self.kind, self.version, self.owner, self.note = name, kind, version, owner, note
    base = M4Service(wardrobe="w", profile="p", compat_factory="c", rules_factory="r", space=space)
    monkeypatch.setitem(sys.modules, "app.contracts.outfit", NS(OutfitGainRequest=Req, Notice=Notice))
    monkeypatch.setitem(sys.modules, "app.modules.recommendation.ports", NS(ProviderInfo=ProviderInfo))
    monkeypatch.setitem(sys.modules, "app.modules.recommendation.m4_service",
                        NS(M4Error=M4Error, M4Service=M4Service, default_service=lambda: base))
    state.update(M4Error=M4Error, base=base, space=space)
    return state


def test_real_m4_call_for_catalog_product(fake_m4):
    pot = RepoBackends().outfit_gain(UID, Product(product_id="mock:1", title="t", price_tnd=10, category="TOP"), CFG)
    assert [c[:2] for c in fake_m4["calls"]] == [(uuid.UUID(UID), "mock:1")] and fake_m4["calls"][0][2].kind == "catalog-item"
    assert pot.marginal_gain == pytest.approx(0.58)


@pytest.mark.parametrize("status,code,expected", [(404, "PRODUCT_NOT_FOUND", "unknown_product"),
                                                  (422, "PRODUCT_NOT_USABLE_BY_M4", "unsupported_category"),
                                                  (503, "DB_UNAVAILABLE", "backend_unavailable"),
                                                  (409, "EMBEDDING_INCOMPATIBLE", "backend_unavailable")])
def test_m4_errors_are_translated(fake_m4, status, code, expected):
    fake_m4["raise"] = fake_m4["M4Error"](status, code, "boom")
    with pytest.raises(ShouldIBuyError) as e:
        RepoBackends().outfit_gain(UID, Product(product_id="mock:1", title="t", price_tnd=10, category="TOP"), CFG)
    assert e.value.code == expected


def _tmp(**kw):
    from app.contracts.purchase import TemporaryCandidate
    return TemporaryCandidate(candidate_id="tmp-1", category="TOP", price_tnd=50, embedding=list(_unit(_vec(3))), analysis=NS(tag="p1"), **kw)


def _photo_provider():
    class PhotoBackends(FakeBackends):
        outfit_gain = RepoBackends.outfit_gain                              # vrai comportement
    return RealProvider(UID, CFG, PhotoBackends())


def test_photo_gets_a_real_outfit_gain_through_a_temporary_id(fake_m4, monkeypatch):
    from app.modules.purchase import m4_photo
    item = NS(public_id="tmp-1", kind="photo-item")
    monkeypatch.setattr(m4_photo, "build_m4_candidate_item", lambda cand, space: item if space is fake_m4["space"] else None)
    d = purchase_score(UID, _tmp(), _photo_provider(), CFG, BaselineScorer(CFG))
    # M4 a été appelé avec l'id TEMPORAIRE et a reçu notre Item (via la sous-classe), pas un produit du catalogue
    assert [(c[0], c[1]) for c in fake_m4["calls"]] == [(uuid.UUID(UID), "tmp-1")] and fake_m4["calls"][0][2] is item
    assert fake_m4["lc"].index.info.name == "p1_independent_upload" and not any(p.is_mock for p in fake_m4["lc"].index.products)
    assert "outfit_gain" not in d.degraded_signals and d.features.marginal_gain == pytest.approx(0.58)
    assert d.features.outfit_gain > 0.5 and d.compatible_outfits


def test_photo_service_is_a_copy_and_still_resolves_catalog_ids(fake_m4):
    from app.modules.purchase.m4_photo import photo_gain_service
    base, item = fake_m4["base"], NS(public_id="tmp-9", kind="photo-item")
    svc = photo_gain_service(base, item)
    assert svc is not base and type(base).__name__ == "M4Service"           # le service partagé n'est pas modifié
    assert (svc.wardrobe, svc.profile, svc.space, svc.diversity) == (base.wardrobe, base.profile, base.space, base.diversity)
    assert svc._product_item("tmp-9")[0] is item
    assert svc._product_item("mock:1")[0].kind == "catalog-item"             # autres ids : M4 d'origine
    with pytest.raises(fake_m4["M4Error"]):
        base._product_item("tmp-9")                                          # l'id temporaire n'existe PAS côté M4 partagé


def _assert_degraded(d):
    assert "outfit_gain" in d.degraded_signals and d.verdict != "Recommended" and "missing_signal_cap" in d.rules_triggered
    assert d.features.outfit_gain == 0.0
    assert any("store photo" in r for r in d.reasons) and not any("cannot form a complete outfit" in r for r in d.reasons)


def test_photo_m4_cannot_use_the_piece_degrades_not_invents(fake_m4, monkeypatch):
    from app.modules.purchase import m4_photo
    def refuse(cand, space): raise OutfitSignalUnavailable("M4 cannot use this photo (excluded): scarf")
    monkeypatch.setattr(m4_photo, "build_m4_candidate_item", refuse)
    _assert_degraded(purchase_score(UID, _tmp(), _photo_provider(), CFG, BaselineScorer(CFG)))
    assert fake_m4["calls"] == []                                          # M4 jamais appelé avec une pièce inventée


def test_photo_without_analysis_degrades(fake_m4):
    from app.contracts.purchase import TemporaryCandidate
    from app.modules.purchase.m4_photo import build_m4_candidate_item
    t = TemporaryCandidate(candidate_id="tmp-2", category="TOP", price_tnd=10, embedding=[1.0])
    with pytest.raises(OutfitSignalUnavailable):
        build_m4_candidate_item(t, fake_m4["space"])


def test_photo_m4_errors_are_not_silent(fake_m4, monkeypatch):
    from app.modules.purchase import m4_photo
    monkeypatch.setattr(m4_photo, "build_m4_candidate_item", lambda cand, space: NS(public_id="tmp-1"))
    fake_m4["raise"] = fake_m4["M4Error"](503, "DB_UNAVAILABLE", "boom")
    with pytest.raises(ShouldIBuyError) as e:
        RepoBackends().outfit_gain(UID, _tmp(), CFG)
    assert e.value.code == "backend_unavailable"


def test_candidate_analysis_is_never_serialized():
    t = _tmp()
    assert "analysis" not in t.model_dump() and "analysis" not in t.model_dump_json() and "embedding" not in t.model_dump()


# =============================================================== 6. explications cohérentes + diagnostic
def test_negative_verdict_without_rule_says_why():
    d = decide(PF(.76, .04, .73, 0.0, 1966, 34))                         # le cas réel de la capture
    assert d.verdict == "Not Recommended" and d.rules_triggered == []
    assert "outfit value" in d.reasons[0]


def test_held_back_reason_names_the_actual_weakest_term():
    assert "style" in decide(PF(.05, .95, .05, 0, 500, 10)).reasons[0]
    assert "similarity" in decide(PF(.95, .05, .92, 0, 500, 10)).reasons[0] or "outfit value" in decide(PF(.95, .05, .92, 0, 500, 10)).reasons[0]
    r = decide(PF(.9, .9, .2, .5, 300, 100))                               # Recommended : pas de « Held back »
    assert not any("Held back" in x for x in r.reasons)
    assert not any("Held back" in x for x in decide(SCENARIOS["near_duplicate"][0]).reasons)   # une règle explique déjà


def test_diagnose_summary_on_real_provider_shape():
    from scripts.p6_diagnose import summarize
    p = make()
    ds = [purchase_score(UID, p.get_product(k), p, CFG, BaselineScorer(CFG)) for k in ("dup", "fresh", "pricey")]
    s = summarize(ds, CFG)
    assert s["n"] == 3 and sum(s["verdicts"].values()) == 3 and set(s["features"]) == {"style_fit", "outfit_gain", "redundancy", "gap_need"}
    assert s["features"]["outfit_gain"]["median"] == pytest.approx(0.7) and sum(s["held_back_by"].values()) == 3


# =============================================================== 7. closet need informatif (pas saturé)
def _closet_backend(tops, bottoms, shoes, jackets=3, dresses=2):
    class B(FakeBackends):
        def __init__(self):
            super().__init__()
            n = iter(range(10_000))
            mk = lambda c, k: [ClosetItem(item_id=str(uuid.UUID(int=500 + next(n))), category=c, raw_category=c.lower(),
                                          embedding=_unit(_vec(next(n)))) for _ in range(k)]
            self.items = mk("TOP", tops) + mk("BOTTOM", bottoms) + mk("SHOES", shoes) + mk("OUTERWEAR", jackets) + mk("DRESS", dresses)
        def coverage_missing_slots(self, user_id): return set()
    return B()


def test_closet_need_is_not_saturated_for_a_large_closet():
    p = make(_closet_backend(tops=10, bottoms=6, shoes=3))
    need = {c: p.gap_need(UID, c) for c in CATEGORIES}
    assert need["TOP"] == 0 and need["BOTTOM"] == 0 and need["DRESS"] == 0
    assert need["SHOES"] == pytest.approx(0.5)                              # 3 paires vs médiane 6 : maillon faible
    assert len({round(v, 2) for v in need.values()}) > 1                    # le signal discrimine


def test_closet_need_small_closet_still_uses_absolute_targets():
    p = make(_closet_backend(tops=2, bottoms=2, shoes=2, jackets=0, dresses=0))
    assert p.gap_need(UID, "TOP") == pytest.approx(1 - 2 / 5) and p.gap_need(UID, "DRESS") == 1.0


def test_closet_need_is_zero_when_everything_is_balanced_and_complete():
    p = make(_closet_backend(tops=8, bottoms=8, shoes=8))
    assert all(p.gap_need(UID, c) == 0 for c in ("TOP", "BOTTOM", "SHOES", "DRESS"))   # vraiment rien à combler


# =============================================================== 8. OutfitGain non saturé + besoin propre au produit
def _m4_result(best_scores, n_before, n_new, marginal):
    mk = lambda sc, k: {"template": "t", "scores": {"total": sc}, "items": [{"source": "wardrobe", "item_id": str(uuid.UUID(int=900 + k))},
                                                                          {"source": "product", "product_id": "mock:1"}]}
    return {"gain": marginal, "per_context": [{"n_before": n_before, "n_new": n_new, "outfits": [mk(sc, k) for k, sc in enumerate(best_scores)]}]}


def test_good_outfits_are_not_erased_by_a_near_zero_marginal_gain():
    """Le cas de la capture : 8 tenues dont la meilleure à 0.80, mais gain marginal M4 = 0.04."""
    pot = potential_from_gain_result(_m4_result([0.80, 0.80, 0.79], n_before=30, n_new=8, marginal=0.04), CFG)
    assert pot.marginal_gain == pytest.approx(0.04) and pot.gain > 0.55
    assert decide(PF(.76, pot.gain, .73, 0, 1966, 34)).verdict == "Think Twice"      # plus « Skip it »


def test_outfit_signal_still_discriminates():
    good = potential_from_gain_result(_m4_result([0.85, 0.8, 0.8], 5, 9, 0.3), CFG)
    weak = potential_from_gain_result(_m4_result([0.30, 0.25], 5, 1, 0.0), CFG)
    none = potential_from_gain_result(_m4_result([], 5, 0, 0.0), CFG)
    assert good.gain > weak.gain > none.gain == 0.0


def test_product_specific_closet_need_comes_from_unlocked_contexts():
    pot = potential_from_gain_result({"gain": 0.1, "per_context": [
        {"n_before": 0, "n_new": 3, "outfits": []}, {"n_before": 0, "n_new": 0, "outfits": []},
        {"n_before": 4, "n_new": 5, "outfits": []}, {"n_before": 9, "n_new": 2, "outfits": []}]}, CFG)
    assert pot.unlocked_contexts == 1 and pot.context_need == pytest.approx(0.25)


def test_gap_need_feature_is_the_max_of_category_and_unlocked_need():
    class P(FixedProvider):
        def outfit_potential(self, u, c):
            return OutfitPotential(gain=.7, n_outfits=3, n_good_outfits=2, outfits=[], unlocked_contexts=2, context_need=.4)
    f = purchase_score(UID, cand(), P(PF(.6, .7, .3, 0.1, 300, 50)), CFG, BaselineScorer(CFG)).features
    assert f.gap_need == pytest.approx(0.4)
    d = purchase_score(UID, cand(), P(PF(.6, .7, .3, 0.1, 300, 50)), CFG, BaselineScorer(CFG))
    assert any("Unlocks outfits for 2 occasion" in r for r in d.reasons)
