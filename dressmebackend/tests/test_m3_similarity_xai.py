"""XAI similarity: faithful to cosine + per-category thresholds + color gate.
No real database/model weights necessary; production authentication remains at /m3 router dependency.
"""
from uuid import uuid4
from types import SimpleNamespace
import numpy as np
import pytest
from fastapi.testclient import TestClient
from app.modules.compatibility.adapter import M3Item
from app.modules.compatibility.similarity import SimilarityThresholds
from app.modules.compatibility.service import M3Service
from app.modules.compatibility.api import create_app

REV='Marqo/marqo-fashionSigLIP@test-revision'

def vec(x):
    x=np.array(x,dtype=np.float32)
    a=np.zeros(768,dtype=np.float32);a[:len(x)]=x
    return a/np.linalg.norm(a)

def service():
    scorer=SimpleNamespace(backbone_version=REV, model=SimpleNamespace(config={'d_in':768}))
    info={'threshold':.95,'neg_median':.5,'precision':.9,'target_met':True}
    svc=M3Service(scorer,SimilarityThresholds({'top':info}, info,'fixture', color_gate=30.0))
    return svc

def item(v,col='black',cat='top',tags=('casual',), season=('summer',),pattern='plain'):
    return M3Item(item_id=str(uuid4()),category=cat,raw_category='shirt',family='garment', embedding=v,
                  model_version=REV,colors=[{'name':col}],style_tags=set(tags),season_tags=set(season),pattern=pattern)

def test_duplicate_still_uses_existing_decision_and_no_siamese():
    s=service();a=item(vec([1,0]));b=item(vec([1,0]));s.register(a);s.register(b)
    ev, ex=s.explain_similarity(a.item_id,b.item_id,'fr')
    sim=s.compute_similarity(a.item_id,b.item_id)
    assert ev.verdict=='duplicate' and sim.is_near_duplicate
    assert ex.validated and 'Doublon' in ex.text
    assert not any(f.facet=='personal_style' for f in ev.facts)
    assert {'visual_similarity','color_match','category_match','attribute_match','style_overlap','season_overlap'} == {f.facet for f in ev.facts}


def test_color_gate_blocks_duplicate_even_above_threshold():
    s=service();a=item(vec([1,0]),col='red');b=item(vec([1,0]),col='blue')
    ev=s.build_similarity_evidence(a,b)
    assert ev.verdict=='similar' and ev.similarity.is_near_duplicate is False
    assert 'color_gate' in ev.decision
    assert 'pas un doublon' in s.explain_similarity(a,b,'fr')[1].text.lower()


def test_different_category_does_not_claim_duplicate():
    s=service();a=item(vec([1,0]));b=item(vec([1,0]),cat='bottom')
    ev=s.build_similarity_evidence(a,b)
    assert ev.verdict=='different' and ev.similarity.threshold is None


def test_xai_validator_rejects_fake_similarity_percentage():
    s=service();a=item(vec([1,0]));b=item(vec([1,0]));ev=s.build_similarity_evidence(a,b)
    assert s.validate_similarity_claims('Similarité visuelle de 3%.',ev).valid is False


def test_xai_api_routes_function():
    s=service();a=item(vec([1,0]));b=item(vec([1,0]));s.register(a);s.register(b)
    client=TestClient(create_app(s))
    r=client.post('/m3/similarity/explain',json={'item_a':a.item_id,'item_b':b.item_id,'lang':'fr'})
    assert r.status_code==200, r.text
    assert r.json()['evidence']['verdict']=='duplicate'
    # Unknown IDs do not pass through to a global registry
    unknown=client.post('/m3/similarity/explain',json={'item_a':str(uuid4()),'item_b':b.item_id})
    assert unknown.status_code==404
    invalid=client.post('/m3/similarity/explain/validate',json={'item_a':a.item_id,'item_b':b.item_id,'text':'Doublon de 23%.'})
    assert invalid.status_code==200 and invalid.json()['valid'] is False
