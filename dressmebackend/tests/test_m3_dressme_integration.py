"""Tests of the M3 integration without SQLite or real model artifacts.

Full signed-session / PostgreSQL tests are performed on the user's running backend.
"""
from uuid import uuid4
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.modules.compatibility.adapter import M3Item
from app.modules.compatibility.api import create_app
from app.modules.compatibility.pair_cache import MemoryPairCache
from app.modules.compatibility.scoring import Calibrator, PairScorer, SiameseCompat
from app.modules.compatibility.service import M3Service
from app.modules.compatibility.similarity import SimilarityThresholds

BACKBONE = "Marqo/marqo-fashionSigLIP@c56244cc94f92419e8369fa71efdaf403b124ce8"


def fixture_svc():
    import torch
    torch.manual_seed(5)
    model = SiameseCompat(768, 32, 64, 0.0)
    scorer = PairScorer(model, Calibrator("identity"), BACKBONE)
    info = {"threshold": 0.9, "precision": .8, "recall": .6}
    thresholds = SimilarityThresholds({"top": info}, info, "test", "precision", None)
    return M3Service(scorer, thresholds)


def item(seed, label="top"):
    v = np.random.default_rng(seed).normal(size=768).astype(np.float32)
    v /= np.linalg.norm(v)
    return M3Item(item_id=str(uuid4()), category=label, raw_category=label,
                  family="garment", embedding=v, model_version=BACKBONE)


def test_cache_is_memory_only_and_fingerprint_changes():
    cache = MemoryPairCache()
    svc = fixture_svc().scoped(pair_cache=cache)
    a, b = item(1), item(2, "bottom")
    first = svc.predict_pair_compatibility(a, b)
    assert first.cached is False
    assert svc.predict_pair_compatibility(a, b).cached is True
    a.embedding = -a.embedding
    assert svc.predict_pair_compatibility(a, b).cached is False
    assert not hasattr(svc, "db")


def test_user_scope_and_forget_requires_resolvable_item():
    base = fixture_svc()
    a, b, foreign = item(3), item(4, "bottom"), item(5)
    visible = {a.item_id: a, b.item_id: b}
    svc = base.scoped(item_resolver=lambda iid: visible.get(iid),
                      pair_cache=MemoryPairCache())
    assert svc.predict_pair_compatibility(a.item_id, b.item_id).probability >= 0
    with pytest.raises(KeyError):
        svc.predict_pair_compatibility(a.item_id, foreign.item_id)
    with pytest.raises(KeyError):
        svc.forget(foreign.item_id)
    svc.forget(a.item_id)
    assert svc.predict_pair_compatibility(a.item_id, b.item_id).cached is False


def test_style_from_server_in_explanation_and_no_client_override():
    base = fixture_svc()
    a, b = item(1), item(2, "bottom")
    ids = {a.item_id: a, b.item_id: b}
    taste = a.embedding.copy()
    svc = base.scoped(item_resolver=lambda iid: ids.get(iid),
                      taste_vector_provider=lambda: taste,
                      pair_cache=MemoryPairCache())
    api = TestClient(create_app(svc))
    response = api.post("/m3/explain", json={"item_ids": list(ids)})
    assert response.status_code == 200, response.text
    fact = next(f for f in response.json()["evidence"]["facts"] if f["facet"] == "personal_style")
    assert fact["source"] == "p2:taste_vector" and fact["value"] is not None
    injected = api.post("/m3/explain", json={"item_ids": list(ids),
                  "user_taste_vector": (-taste).tolist()})
    assert injected.status_code == 422


def test_server_style_missing_is_unknown_not_fake_centroid():
    base = fixture_svc()
    a, b = item(6), item(7, "bottom")
    ids={a.item_id:a,b.item_id:b}
    svc=base.scoped(item_resolver=ids.get, taste_vector_provider=lambda:None)
    ev=svc.build_fashion_evidence(ids, wardrobe_taste=False)
    fact=next(f for f in ev.facts if f.facet=="personal_style")
    assert fact.status=="unknown"
