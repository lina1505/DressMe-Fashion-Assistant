"""photo (ItemAnalysis P1) -> Item M4, avec le VRAI adaptateur de M4 (m4_adapter / catalog / taxonomy_m4).
Ignoré automatiquement si les modules M4 ne sont pas importables (environnement hors dépôt complet)."""
from __future__ import annotations

import dataclasses
import uuid
from types import SimpleNamespace as NS

import numpy as np
import pytest

pytest.importorskip("app.modules.recommendation.m4_adapter")
pytest.importorskip("app.modules.recommendation.catalog")

from app.contracts.purchase import TemporaryCandidate                              # noqa: E402
from app.modules.purchase.m4_photo import build_m4_candidate_item                    # noqa: E402
from app.modules.purchase.provider import OutfitSignalUnavailable                    # noqa: E402
from app.modules.recommendation.catalog import NS_PRODUCT, Catalog, EmbeddingSpace    # noqa: E402

SPACE = EmbeddingSpace.expected()


def analysis(**kw):
    v = np.random.default_rng(1).normal(size=SPACE.dim)
    base = dict(
        upload_kind=NS(value="clothing"), family="garment", category="tshirt", master_category="topwear", subcategory=None,
        attributes={"primary_color": "black", "style_tags": ["casual"], "season": "Summer", "sleeve_length": "short sleeve"},
        prediction_metadata={"category": {"score": 0.9, "raw_value": "tshirt"}}, needs_review=False, review_reasons=[],
        embedding_vector=v.tolist(), embedding_model_revision=SPACE.revision, embedding_source_scope="full_image")
    base.update(kw)
    return NS(**base)


def cand(a): return TemporaryCandidate(candidate_id="tmp-abc123", category="TOP", price_tnd=40, analysis=a)


def test_clothing_photo_becomes_a_valid_m4_candidate():
    item = build_m4_candidate_item(cand(analysis()), SPACE)
    assert (item.namespace, item.public_id, item.slot, item.article, item.colour) == (NS_PRODUCT, "tmp-abc123", "TOP", "Tshirts", "Black")
    assert item.usage == "Casual" and "market_product" in item.flags and "uploaded_candidate" in item.flags
    assert item.embedding_space == SPACE and item.warmth is not None
    Catalog((item,), SPACE)                                                       # M4 l'accepte : espace, normalisation, ids


def test_candidate_is_built_like_a_closet_item_but_relabelled():
    from app.modules.recommendation.m4_adapter import adapt_wardrobe
    item = build_m4_candidate_item(cand(analysis()), SPACE)
    assert dataclasses.is_dataclass(item) and item.id != 0
    assert item.classification in ("recognized", "low_confidence", "defaulted")


def test_footwear_photo_gets_a_shoe_slot():
    a = analysis(family="footwear", category="sneakers", master_category="footwear", upload_kind=NS(value="shoes"))
    item = build_m4_candidate_item(cand(a), SPACE)
    assert item.slot == "SHOES" and item.article == "Casual Shoes"               # type non précisé : défaut explicite de M4


def test_wrong_embedding_revision_is_refused_not_compared():
    with pytest.raises(OutfitSignalUnavailable, match="embedding_incompatible"):
        build_m4_candidate_item(cand(analysis(embedding_model_revision="another-revision")), SPACE)


def test_non_garment_and_accessory_photos_are_refused():
    with pytest.raises(OutfitSignalUnavailable, match="excluded"):
        build_m4_candidate_item(cand(analysis(category="scarf", master_category="accessories")), SPACE)
    with pytest.raises(OutfitSignalUnavailable, match="accessory"):
        build_m4_candidate_item(cand(analysis(family="watch", category="watch", master_category="accessories")), SPACE)


def test_wrong_dimension_embedding_is_refused():
    with pytest.raises(OutfitSignalUnavailable):
        build_m4_candidate_item(cand(analysis(embedding_vector=[1.0, 2.0, 3.0])), SPACE)
