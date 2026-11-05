"""Non-régression du contexte M4 enrichi. Aucune DB, aucun modèle M3/GPU requis."""
from __future__ import annotations

from uuid import uuid4
import numpy as np

from app.modules.recommendation.catalog import Catalog, EmbeddingSpace, Item, NS_WARDROBE
from app.modules.recommendation.context_provider import UserContextRules
from app.modules.recommendation.m4_adapter import adapt_wardrobe
from app.modules.recommendation.m4_engine import M4Engine, make_user_state
from app.modules.recommendation.ports import P1ItemRecord
from app.modules.recommendation.providers_mock import NotebookContextRules, StandinCompatibility

SPACE = EmbeddingSpace.expected()


def _rec(category, master, tags, family="garment", n=0):
    emb = np.zeros(SPACE.dim, dtype=np.float32)
    emb[n] = 1.0
    return P1ItemRecord(
        item_id=uuid4(), upload_kind="clothing", family=family,
        category=category, master_category=master, subcategory=None,
        attributes={"style_tags": tags, "primary_color": "white", "secondary_colors": ["blue"],
                    "season": "Spring", "pattern": "striped"},
        prediction_metadata={}, needs_review=False, review_reasons=(), created_at=None,
        embedding=emb, embedding_model_id=SPACE.model_id,
        embedding_revision=SPACE.revision, embedding_normalized=True,
        embedding_scope="full_image",
    )


def _closet(top_tags):
    records = [
        _rec("top", "topwear", top_tags, n=0),
        _rec("pants", "bottomwear", ["sporty", "casual"], n=1),
        _rec("casual_shoes", None, ["casual", "sporty"], family="footwear", n=2),
        _rec("dress", "dress", ["romantic", "chic"], n=3),
    ]
    adapted = adapt_wardrobe(records, SPACE)
    return adapted, Catalog(adapted.items, SPACE)


def test_all_p1_tags_retained_and_first_tag_only_baseline_preserved():
    _, cat = _closet(["casual", "chic"])
    shoes = cat.items[2]
    assert shoes.usage == "Casual"  # Le moteur historique n'est pas modifié.
    assert shoes.style_tags == ("casual", "sporty")
    assert shoes.secondary_colours == ("Blue",)
    assert shoes.pattern == "striped"


def test_sport_uses_all_tags_and_keeps_dresses_excluded(monkeypatch):
    monkeypatch.setenv("M4_ENRICHED_CONTEXT", "1")
    _, cat = _closet(["casual", "chic"])
    context = {"occasion": "sport", "temp_c": 22, "precip_mm": 0}
    rules = UserContextRules()
    assert not rules.item_allowed(cat, 0, context)
    assert rules.item_allowed(cat, 1, context)  # Trousers explicitement sportifs
    assert rules.item_allowed(cat, 2, context)  # Casual Shoes avec tag sporty
    assert not rules.item_allowed(cat, 3, context)  # robe exclue
    assert not NotebookContextRules().item_allowed(cat, 2, context)


def test_sport_diagnosis_reports_top_not_dress(monkeypatch):
    monkeypatch.setenv("M4_ENRICHED_CONTEXT", "1")
    ad, cat = _closet(["casual", "chic"])
    eng = M4Engine(cat, StandinCompatibility(), UserContextRules())
    # Filtrage effectué dans M4Service.recommend pour le contexte Sport.
    eng.cfg["templates"] = {k: v for k, v in eng.cfg["templates"].items() if "DRESS" not in v}
    tv = np.ones(SPACE.dim) / np.sqrt(SPACE.dim)
    user = make_user_state(cat, ad.core, ad.accessories, tv)
    context = {"occasion": "sport", "temp_c": 22, "precip_mm": 0}
    outfits = eng.recommend(user, context, top_k=5, variant="+context")
    diag = eng.diagnose(user, context, n_outfits=len(outfits))
    assert not outfits
    assert diag["status"] == "missing_slots"
    assert diag["closest_template"] == "top_bottom_shoes"
    assert [g["slot"] for g in diag["gaps"]] == ["TOP"]


def test_sport_outfit_when_sports_top_is_available(monkeypatch):
    monkeypatch.setenv("M4_ENRICHED_CONTEXT", "1")
    ad, cat = _closet(["casual", "sporty"])
    eng = M4Engine(cat, StandinCompatibility(), UserContextRules())
    eng.cfg["templates"] = {k: v for k, v in eng.cfg["templates"].items() if "DRESS" not in v}
    tv = np.ones(SPACE.dim) / np.sqrt(SPACE.dim)
    user = make_user_state(cat, ad.core, ad.accessories, tv)
    context = {"occasion": "sport", "temp_c": 22, "precip_mm": 0}
    outfits = eng.recommend(user, context, top_k=5, variant="+context")
    assert outfits
    assert set(x["slot"] for x in outfits[0]["items"]) == {"TOP", "BOTTOM", "SHOES"}


def test_party_and_work_can_differ_and_rollback_is_exact(monkeypatch):
    _, cat = _closet(["edgy", "casual"])
    monkeypatch.setenv("M4_ENRICHED_CONTEXT", "1")
    enriched = UserContextRules()
    assert enriched.affinity_for_item(cat, 0, "party") > enriched.affinity_for_item(cat, 0, "work")
    monkeypatch.setenv("M4_ENRICHED_CONTEXT", "0")
    baseline = UserContextRules()
    assert not baseline.enabled
    assert baseline.affinity_for_item(cat, 0, "party") == baseline.affinity_for_item(cat, 0, "work")
    ctx = {"occasion": "sport", "temp_c": 22, "precip_mm": 0}
    for i in range(len(cat)):
        assert baseline.item_allowed(cat, i, ctx) == NotebookContextRules().item_allowed(cat, i, ctx)
