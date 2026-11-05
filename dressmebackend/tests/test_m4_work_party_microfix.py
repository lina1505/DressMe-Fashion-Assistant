"""M4 micro-correction Work / Party : toutes les autres occasions restent identiques à V1."""
from __future__ import annotations
from uuid import uuid4
import numpy as np
import pytest

from app.modules.recommendation.catalog import Catalog, EmbeddingSpace, Item, NS_WARDROBE
from app.modules.recommendation.context_provider import UserContextRules

SPACE = EmbeddingSpace.expected()


def _cat(spec):
    items = []
    for n, (slot, article, tags) in enumerate(spec):
        vec = np.zeros(SPACE.dim, dtype=np.float32)
        vec[n] = 1.0
        items.append(Item(
            public_id=str(uuid4()), namespace=NS_WARDROBE, slot=slot,
            article=article, colour='Black', usage='Casual', season='Spring',
            gender='Unisex', embedding=vec, embedding_space=SPACE,
            style_tags=tuple(tags),
        ))
    return Catalog(items, SPACE)


@pytest.fixture(autouse=True)
def _enabled(monkeypatch):
    monkeypatch.setenv('M4_ENRICHED_CONTEXT', '1')
    monkeypatch.setenv('M4_WORK_PARTY_TUNING', '1')


def test_work_rejects_streetwear_pants_but_keeps_classic_pants():
    cat = _cat([
        ('BOTTOM', 'Trousers', ['streetwear', 'trendy', 'casual']),
        ('BOTTOM', 'Trousers', ['classic', 'chic']),
        ('TOP', 'Tops', ['edgy', 'chic', 'trendy']),
        ('TOP', 'Tops', ['casual', 'chic']),
        ('DRESS', 'Dresses', ['romantic', 'chic']),
        ('SHOES', 'Casual Shoes', ['casual', 'sporty']),
    ])
    rules = UserContextRules()
    assert not rules.item_ok_for_occasion(cat, 0, 'work')
    assert rules.item_ok_for_occasion(cat, 1, 'work')
    assert not rules.item_ok_for_occasion(cat, 2, 'work')
    assert rules.item_ok_for_occasion(cat, 3, 'work')
    assert not rules.item_ok_for_occasion(cat, 4, 'work')
    assert rules.item_ok_for_occasion(cat, 5, 'work')  # sneakers souples, pénalisées
    assert rules.affinity_for_item(cat, 5, 'work') == 0.35


def test_party_favors_evening_looks_but_never_hard_blocks_casual():
    cat = _cat([
        ('TOP', 'Tops', ['casual', 'chic']),
        ('BOTTOM', 'Trousers', ['streetwear', 'trendy', 'casual']),
        ('TOP', 'Tops', ['edgy', 'chic', 'trendy']),
        ('BOTTOM', 'Trousers', ['edgy', 'streetwear']),
        ('DRESS', 'Dresses', ['romantic', 'chic']),
    ])
    rules = UserContextRules()
    assert rules.affinity_for_item(cat, 2, 'party') > rules.affinity_for_item(cat, 0, 'party')
    assert rules.affinity_for_item(cat, 3, 'party') > rules.affinity_for_item(cat, 1, 'party')
    assert rules.affinity_for_item(cat, 4, 'party') > rules.affinity_for_item(cat, 0, 'party')
    assert rules.item_ok_for_occasion(cat, 0, 'party')
    assert rules.item_ok_for_occasion(cat, 1, 'party')


def test_casual_and_sport_scores_unchanged_and_toggle_exact(monkeypatch):
    cat = _cat([
        ('TOP', 'Tops', ['edgy', 'chic', 'casual']),
        ('BOTTOM', 'Trousers', ['sporty', 'casual']),
        ('SHOES', 'Casual Shoes', ['casual', 'sporty']),
        ('DRESS', 'Dresses', ['romantic', 'chic']),
    ])
    a = UserContextRules()
    snapshot = {(i, occ): (a.affinity_for_item(cat, i, occ), a.item_ok_for_occasion(cat, i, occ))
                for i in range(len(cat)) for occ in ('sport', 'casual', 'work', 'party')}
    monkeypatch.setenv('M4_WORK_PARTY_TUNING', '0')
    b = UserContextRules()
    for i in range(len(cat)):
        for occ in ('sport', 'casual'):
            assert (b.affinity_for_item(cat, i, occ), b.item_ok_for_occasion(cat, i, occ)) == snapshot[i, occ]
    assert b.affinity_for_item(cat, 0, 'work') > snapshot[0, 'work'][0]
    assert b.affinity_for_item(cat, 0, 'party') < snapshot[0, 'party'][0]
    monkeypatch.setenv('M4_ENRICHED_CONTEXT', '0')
    c = UserContextRules()
    assert not c.enabled
    assert c.affinity_for_item(cat, 0, 'work') == c.occasion_affinity('work', cat.use[0])
