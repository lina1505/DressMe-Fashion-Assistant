"""No Kaggle or PostgreSQL required: verifies that accessories may precede outfit generation."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest

pytest.importorskip('psycopg')
pytest.importorskip('pgvector')
from PIL import Image
from fastapi.testclient import TestClient
from app.main import app
from app.core import p1_config as conf
from app.api.routes import tryon


def test_accessory_first_replacement_undo_and_later_core(monkeypatch, tmp_path):
    monkeypatch.setattr(conf, 'VTO_ROOT', tmp_path / 'vto')
    monkeypatch.setattr(conf, 'DEV_AUTH', True)
    user = str(uuid4())
    ids = {name: uuid4() for name in ('bag1', 'bag2', 'hat', 'upper')}
    images = {name: tmp_path / f'{name}.png' for name in ids}
    for path in images.values():
        Image.new('RGB', (80, 120), 'white').save(path)

    def get_item(_user, uid):
        name = next((name for name, value in ids.items() if value == uid), None)
        if name is None: return None
        category, family = ('shirt', 'garment') if name == 'upper' else ('hat', 'accessory') if name == 'hat' else ('handbag', 'bag')
        return SimpleNamespace(category=category, family=SimpleNamespace(value=family))

    def get_image(_user, uid):
        name = next((name for name, value in ids.items() if value == uid), None)
        return (images[name], 'image/png') if name is not None else None

    sources = []
    def fake_accessory(source_image, product_image, kind, *args):
        sources.append((Path(source_image).name, kind))
        return Image.new('RGB', (80, 120), 'gold'), {'mocked': True}

    monkeypatch.setattr(tryon.repo, 'get_item', get_item)
    monkeypatch.setattr(tryon.repo, 'get_image', get_image)
    monkeypatch.setattr(tryon.bridge, 'add_accessory', fake_accessory)
    monkeypatch.setattr(tryon.bridge, 'render_core', lambda *args: (Image.new('RGB', (80, 120), 'blue'), {'mocked': True}))

    photo = BytesIO()
    Image.new('RGB', (100, 180), 'red').save(photo, 'PNG')
    client = TestClient(app)
    headers = {'X-Dev-User-Id': user}
    created = client.post('/p1/tryon/sessions', headers=headers,
        files={'file': ('photo.png', photo.getvalue(), 'image/png')})
    assert created.status_code == 201, created.text
    sid = created.json()['session_id']
    base = f'/p1/tryon/sessions/{sid}'

    def add(name, kind):
        return client.post(base + '/accessories', headers=headers,
            json={'item_id': str(ids[name]), 'kind': kind})

    r = add('bag1', 'bag')
    assert r.status_code == 200, r.text
    assert r.json()['core'] is None and r.json()['steps_count'] == 1
    assert sources[-1] == ('person.png', 'bag')

    r = add('hat', 'hat')
    assert r.status_code == 200 and r.json()['steps_count'] == 2
    assert sources[-1][0] != 'person.png'

    r = add('bag2', 'bag')
    assert r.status_code == 200 and r.json()['steps_count'] == 1, r.text
    assert sources[-1] == ('person.png', 'bag')  # earlier bag replaced, later hat discarded
    assert len(r.json()['accessories']) == 1

    r = client.post(base + '/undo', headers=headers)
    assert r.status_code == 200 and r.json()['steps_count'] == 0
    assert r.json()['core'] is None

    assert add('bag1', 'bag').status_code == 200
    r = client.post(base + '/core', headers=headers,
        json={'upper_item_id': str(ids['upper'])})
    assert r.status_code == 200, r.text
    assert r.json()['steps_count'] == 1 and r.json()['accessories'] == []
    assert r.json()['core']['upper'] == str(ids['upper'])
