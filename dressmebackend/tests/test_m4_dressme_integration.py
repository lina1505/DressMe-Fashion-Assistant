"""Tests de non-régression de l'intégration M4 avec session, style P2 et frontend.

L'inférence réelle sur une garde-robe requiert PostgreSQL et les poids de M3;
ces tests n'utilisent pas de vrais comptes.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.recommendation.catalog import EmbeddingSpace
from app.modules.recommendation.p2_profile_provider import EyaP2ProfileProvider
from app.modules.recommendation.m4_service import M4Error


SPACE = EmbeddingSpace.expected()


def _fake_catalog():
    return SimpleNamespace(space=SPACE)


def test_profile_uses_real_p2_vector_and_session_uid(monkeypatch):
    from app.services import personalization_service as p2
    uid = uuid4()
    called = []

    def real_profile(user_id):
        called.append(user_id)
        return {'user_id': str(user_id), 'vector_status':'ready',
                'model_revision':SPACE.revision,'taste_vector':[2.0]*SPACE.dim}

    monkeypatch.setattr(p2, 'get_profile', real_profile)
    result=EyaP2ProfileProvider().get_profile(uid,_fake_catalog(),[0,1])
    assert called==[uid]
    assert result.user_id==uid
    assert result.info.kind=='real'
    assert result.taste_vector.shape==(768,)
    assert np.isclose(np.linalg.norm(result.taste_vector),1.0)


def test_profile_rejects_another_account(monkeypatch):
    from app.services import personalization_service as p2
    monkeypatch.setattr(p2,'get_profile',lambda uid:{'user_id':str(uuid4()),
        'vector_status':'ready','model_revision':SPACE.revision,
        'taste_vector':[1.0]*SPACE.dim})
    with pytest.raises(M4Error,match='session') as error:
        EyaP2ProfileProvider().get_profile(uuid4(),_fake_catalog(),[])
    assert error.value.code=='P2_USER_MISMATCH'


def test_profile_refuses_mismatched_embedding_revision(monkeypatch):
    from app.services import personalization_service as p2
    monkeypatch.setattr(p2,'get_profile',lambda uid:{'user_id':str(uid),
        'vector_status':'ready','model_revision':'wrong',
        'taste_vector':[1.0]*SPACE.dim})
    with pytest.raises(M4Error) as error:
        EyaP2ProfileProvider().get_profile(uuid4(),_fake_catalog(),[])
    assert error.value.code=='P2_EMBEDDING_MISMATCH'


def test_profile_unavailable_does_not_use_mock(monkeypatch):
    from app.services import personalization_service as p2
    monkeypatch.setattr(p2,'get_profile',lambda uid:{'user_id':str(uid),
        'model_revision':SPACE.revision,'vector_status':'unavailable','taste_vector':None})
    with pytest.raises(M4Error) as error:
        EyaP2ProfileProvider().get_profile(uuid4(),_fake_catalog(),[])
    assert error.value.code=='P2_STYLE_UNAVAILABLE'


def test_backend_registry_uses_real_p2_and_context_rules():
    from app.modules.recommendation.m4_service import PROFILE_PROVIDERS, CONTEXT_PROVIDERS
    assert PROFILE_PROVIDERS['p2']().info.kind=='real'
    rules=CONTEXT_PROVIDERS['rules']()
    assert rules.info.kind=='rules'
    assert hasattr(rules,'item_allowed')


def test_untrusted_dev_header_cannot_authenticate_when_disabled(monkeypatch):
    from app.api.routes.m4 import router, get_m4_service
    from app.core import p1_config
    monkeypatch.setattr(p1_config,'DEV_AUTH',False)
    app=FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_m4_service]=lambda: SimpleNamespace(wardrobe_report=lambda uid: {})
    with TestClient(app) as client:
        r=client.get('/m4/wardrobe/report',headers={'X-Dev-User-Id':str(uuid4())})
    assert r.status_code==401


def test_original_engine_is_intact():
    engine=Path(__file__).resolve().parents[1]/'app/modules/recommendation/m4_engine.py'
    assert sha256(engine.read_bytes()).hexdigest() == 'a93698cac3a6ecbb2af25173ed9a69dd211c177194e9af7c434355807b2fea6f'


def test_m4_frontend_uses_closet_only_and_mirror_and_save_look():
    root=Path(__file__).resolve().parents[2]
    generator=(root/'dressmefrontend/src/components/OutfitGenerator.jsx').read_text(encoding='utf8')
    mirror=(root/'dressmefrontend/src/pages/VirtualTryOnPage.jsx').read_text(encoding='utf8')
    assert 'searchProducts' not in generator
    assert 'generatedOutfit' in generator and "navigate('/mirror'" in generator
    assert 'onOpenGaps' in generator
    assert 'generatedOutfit' in mirror
    assert "location.state?.source === 'dressme'" in mirror
    assert 'saveLook(' in mirror


def test_authenticated_router_distinct_from_saved_looks():
    from app.api.routes.m4 import router
    assert router.prefix=='/m4'
    paths={r.path for r in router.routes}
    assert '/m4/outfits/recommend' in paths
    assert '/m4/wardrobe/report' in paths
    assert '/m4/outfit-gain' in paths
