"""API flow without Kaggle, DB or model downloads; requires normal requirements installed."""
from io import BytesIO
from uuid import uuid4
from types import SimpleNamespace
import pytest
pytest.importorskip('psycopg')
pytest.importorskip('pgvector')
from PIL import Image
from fastapi.testclient import TestClient
from app.main import app
from app.core import p1_config as conf
from app.api.routes import tryon


def test_routes_core_accessory_replacement_and_undo(monkeypatch,tmp_path):
    monkeypatch.setattr(conf,'VTO_ROOT',tmp_path/'vto')
    monkeypatch.setattr(conf,'DEV_AUTH',True)
    user=str(uuid4())
    ids={v:uuid4() for v in ('upper','lower','bag','bag2')}
    paths={key:tmp_path/(key+'.png') for key in ids}
    for file in paths.values():Image.new('RGB',(50,80),'white').save(file)
    def get_item(_user,uid):
        slot=next((k for k,v in ids.items() if v==uid),None)
        if slot is None:return None
        category,family=('shirt','garment') if slot=='upper' else ('pants','garment') if slot=='lower' else ('handbag','bag')
        return SimpleNamespace(category=category,family=SimpleNamespace(value=family))
    def get_image(_user,uid):
        slot=next((k for k,v in ids.items() if v==uid),None)
        return (paths[slot],'image/png') if slot else None
    monkeypatch.setattr(tryon.repo,'get_item',get_item)
    monkeypatch.setattr(tryon.repo,'get_image',get_image)
    monkeypatch.setattr(tryon.bridge,'render_core',lambda *x:(Image.new('RGB',(60,100),'blue'),{'seconds':2}))
    monkeypatch.setattr(tryon.bridge,'add_accessory',lambda *x:(Image.new('RGB',(60,100),'green'),{'seconds':2}))
    headers={'X-Dev-User-Id':user}
    photo=BytesIO();Image.new('RGB',(80,150),'red').save(photo,'PNG')
    client=TestClient(app)
    r=client.post('/p1/tryon/sessions',headers=headers,files={'file':('person.png',photo.getvalue(),'image/png')},data={'original_is_dress':'false'})
    assert r.status_code==201,r.text
    sid=r.json()['session_id']
    assert client.get(f'/p1/tryon/sessions/{sid}/image',headers=headers).status_code==200
    r=client.post(f'/p1/tryon/sessions/{sid}/core',headers=headers,json={
        'upper_item_id':str(ids['upper']),'lower_item_id':str(ids['lower'])})
    assert r.status_code==200,r.text
    assert r.json()['steps_count']==1
    r=client.post(f'/p1/tryon/sessions/{sid}/accessories',headers=headers,json={
        'item_id':str(ids['bag']),'kind':'bag'})
    assert r.status_code==200,r.text
    assert r.json()['steps_count']==2
    r=client.post(f'/p1/tryon/sessions/{sid}/accessories',headers=headers,json={
        'item_id':str(ids['bag2']),'kind':'bag'})
    assert r.status_code==200,r.text
    assert r.json()['steps_count']==2
    assert len(r.json()['accessories'])==1
    r=client.post(f'/p1/tryon/sessions/{sid}/undo',headers=headers)
    assert r.status_code==200 and r.json()['steps_count']==1
    r=client.post(f'/p1/tryon/sessions/{sid}/reset',headers=headers)
    assert r.status_code==200 and r.json()['steps_count']==0
    assert client.get(f'/p1/tryon/sessions/{sid}',headers={'X-Dev-User-Id':str(uuid4())}).status_code==404
