"""Tests sans PostgreSQL ni secrets, sur vrais moteurs M5 et contrats."""
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest
from app.modules.gaps.models import WardrobeItem
from app.modules.gaps.m3_compat import M3CompatIndex, check_same_space, CatalogSpaceMismatch
from app.modules.gaps.engine import detect_gaps
from app.contracts.gap import GapAnalysis

D = 768
BACKBONE = 'Marqo/marqo-fashionSigLIP@c56244cc94f92419e8369fa71efdaf403b124ce8'

class ConstantScore:
    backbone_version = BACKBONE
    model_version = BACKBONE+'|siamese-test'
    calibrator = SimpleNamespace(transform=lambda logits: np.full(len(logits), .85))
    def encode(self, x): return np.asarray(x, np.float32)
    def logits_from_z(self, a, b): return np.zeros(len(a), np.float32)

class LowScore(ConstantScore):
    calibrator = SimpleNamespace(transform=lambda logits: np.full(len(logits), .15))

class Thresholds:
    def get(self, category): return {"threshold": .96}


def e(i):
    v=np.zeros(D,np.float32)
    v[i]=1
    return v


def index(style=None, scorer=None):
    rows=[]
    spec=[('base_bottom','bottom',e(0)),('styled_bottom','bottom',e(1)),('shoes','shoes',e(1))]
    for j,(pid,cat,_) in enumerate(spec):
        rows.append(dict(id=pid,title=pid,brand='Boutique',category=cat,price_tnd=80.,
                         url=f'https://example.tn/{pid}',image_url=f'https://example.tn/{pid}.jpg',
                         embedding_idx=j))
    return M3CompatIndex(scorer or ConstantScore(),Thresholds(),
                         [WardrobeItem(id='my_top',category='top')],{'my_top':e(0)},
                         pd.DataFrame(rows),np.stack([t[2] for t in spec]),
                         m3_category={'my_top':'top'},taste_vector=style)


def test_original_gap_detection_preserved():
    result=detect_gaps('user1',index())
    assert result.n_items_checked==1 and len(result.gaps)==1
    assert result.gaps[0].n_wardrobe_partners==0
    assert result.gaps[0].resolved
    assert result.style_status=='unavailable'
    assert all(p.compatibility >= .5 for p in result.gaps[0].suggestions)


def test_personal_style_changes_order_but_not_m3_score():
    neutral=index().complete_item('my_top',top_k=3)
    styled=index(e(1)).complete_item('my_top',top_k=3)
    assert neutral[0]['product_id']=='base_bottom'
    assert styled[0]['product_id']=='styled_bottom'
    assert neutral[0]['style_match'] is None
    assert styled[0]['style_match'] is not None
    assert neutral[0]['compatibility']==styled[0]['compatibility']==.85
    assert {x['category'] for x in styled}=={'bottom','shoes'}


def test_low_compat_never_recommended_even_if_style_high():
    res=detect_gaps('user1',index(e(1),scorer=LowScore()))
    assert res.gaps[0].suggestions==[]
    assert res.gaps[0].resolved is False


def test_budget_optional_and_no_purchase_url_manufactured():
    r=detect_gaps('u',index(e(1)),budget_tnd=20)
    assert not r.gaps[0].resolved
    r=detect_gaps('u',index(e(1)),budget_tnd=90)
    assert r.gaps[0].resolved
    assert all(p.url.startswith('https://example.tn/') for p in r.gaps[0].suggestions)


def test_style_revision_and_vector_guards():
    check_same_space({'model_id':'Marqo/marqo-fashionSigLIP',
        'model_revision':'c56244cc94f92419e8369fa71efdaf403b124ce8'},BACKBONE)
    with pytest.raises(CatalogSpaceMismatch):
        check_same_space({'model_id':'Marqo/marqo-fashionSigLIP','model_revision':'wrong'},BACKBONE)
    with pytest.raises(ValueError): index(np.zeros(D))
    with pytest.raises(ValueError): index(np.ones(17))


def test_contract_exposes_transparent_score_and_status():
    r=detect_gaps('user1',index(e(1)))
    d=GapAnalysis.model_validate(r.model_dump())
    assert d.style_status=='ready'
    assert d.ranking_method=='m3_compatibility_plus_p2_style'
    assert d.style_weight==.25
    assert d.gaps[0].suggestions[0].ranking_score is not None


def test_authenticated_owner_guard_rejects_cross_user_records():
    from uuid import uuid4
    from fastapi import HTTPException
    from app.api.routes.gaps import _build_index
    user, other = uuid4(), uuid4()
    class ForeignRow:
        user_id = other
    with pytest.raises(HTTPException) as err:
        _build_index(user, lambda u: [ForeignRow()], None, None, None)
    assert err.value.status_code == 500


def test_p2_style_source_is_server_side_and_revision_locked():
    from app.api.routes.gaps import _style_from_profile
    from types import SimpleNamespace
    scorer = SimpleNamespace(backbone_version=BACKBONE)
    profile = lambda user: dict(vector_status='ready',
                              model_revision='c56244cc94f92419e8369fa71efdaf403b124ce8',
                              taste_vector=e(1).tolist())
    vec, status = _style_from_profile('authenticated_user', profile, scorer)
    assert status == 'ready' and np.allclose(vec,e(1))
    bad = lambda user: dict(vector_status='ready', model_revision='another',taste_vector=e(1).tolist())
    vec, status = _style_from_profile('authenticated_user', bad, scorer)
    assert vec is None and status == 'revision_mismatch'


def test_m5_rejects_anonymous_and_dev_headers(monkeypatch):
    from uuid import uuid4
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.routes.gaps import router
    from app.core import p1_config
    monkeypatch.setattr(p1_config, 'DEV_AUTH', False)
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        assert client.get('/gaps').status_code == 401
        assert client.get('/gaps', headers={'X-Dev-User-Id': str(uuid4())}).status_code == 401
