"""No GPU, no Hugging Face download, no PostgreSQL required for these tests."""
from uuid import UUID,uuid4
from PIL import Image
import numpy as np
import pytest
from app.modules.segmentation.service import (
    selective_parts,remove_tiny_islands,confidence_edge_alpha,
    attach_neighbor_components,normalize_category,
)
from app.core import p1_config
from app.services import vto_sessions as vto
from app.contracts.tryon import CoreRequest,AccessoryRequest


def test_segformer_spatial_no_holes_or_distant_parts():
    grid=np.zeros((100,100),dtype=np.uint8)
    grid[20:65,35:67]=4
    grid[25:60,14:35]=32
    grid[25:60,67:87]=32
    grid[85:94,5:14]=32
    grid[47:50,48:52]=0
    mask,stats=selective_parts(grid,{4},{32},proximity_px=3)
    assert mask[30,20] and mask[30,75] and not mask[89,7]
    assert not mask[48,49]
    alpha=confidence_edge_alpha(mask,np.ones((100,100),dtype=np.float32))
    assert alpha[40,50]==255 and alpha[89,7]==0


def test_two_shoes_and_spatial_sole_rescue():
    seg=np.zeros((60,90),np.uint8)
    seg[10:40,10:30]=24
    seg[10:40,55:75]=24
    seg[40:47,10:30]=2
    seg[40:47,55:75]=2
    seg[47:49,10:30]=32
    seg[2:7,40:45]=2  # unrelated distant region
    before,_=remove_tiny_islands(seg==24)
    rescued,info=attach_neighbor_components(seg,(2,32),near_px=7,initial_mask=before)
    assert rescued[45,15] and rescued[48,15] and rescued[45,60]
    assert not rescued[4,42]
    assert {x['class_id'] for x in info}=={2,32}


def test_category_normalization_and_contracts():
    assert normalize_category('casual_shoes','footwear')=='shoe'
    assert normalize_category('necklace','jewelry') is None
    assert normalize_category('jeans','garment')=='pants'
    with pytest.raises(ValueError):
        CoreRequest(upper_item_id=uuid4(),onepiece_item_id=uuid4())
    with pytest.raises(ValueError):
        AccessoryRequest(item_id=uuid4(),kind='jewelry')


def test_vto_persistence_replacement_undo_reset(tmp_path,monkeypatch):
    monkeypatch.setattr(p1_config,'VTO_ROOT',tmp_path)
    user=uuid4()
    st=vto.create(user,Image.new('RGB',(40,40),'white'),False)
    sid=UUID(st['session_id'])
    assert vto.last_image(user,sid,st).name=='person.png'
    core={'upper':'abc','lower':None,'onepiece':None}
    st=vto.commit_render(user,sid,st,Image.new('RGB',(40,40),'blue'),
        {'stage':'core','core':core},retain_steps=0,core=core)
    bag=uuid4()
    st=vto.commit_render(user,sid,st,Image.new('RGB',(40,40),'red'),
        {'stage':'accessory','kind':'bag','item_id':str(bag)},retain_steps=1,core=core)
    watch=uuid4()
    st=vto.commit_render(user,sid,st,Image.new('RGB',(40,40),'yellow'),
        {'stage':'accessory','kind':'watch','item_id':str(watch)},retain_steps=2,core=core)
    assert len(st['steps'])==3
    old_ids=[x['image_id'] for x in st['steps'][1:]]
    st=vto.commit_render(user,sid,st,Image.new('RGB',(40,40),'green'),
        {'stage':'accessory','kind':'bag','item_id':str(uuid4())},retain_steps=1,core=core)
    assert len(st['steps'])==2
    assert all(not (tmp_path/'users'/str(user)/str(sid)/'renders'/f'{img}.png').exists() for img in old_ids)
    st=vto.undo(user,sid,st)
    assert len(st['steps'])==1 and st['core']==core
    st=vto.reset(user,sid,st)
    assert not st['steps'] and st['core'] is None
    with pytest.raises(vto.SessionNotFound):
        vto.load(uuid4(),sid)
