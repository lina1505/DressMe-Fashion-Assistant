"""Regression tests for authenticated reuse of an original VTO photo.

These tests do not call Kaggle. They verify privacy and separate sessions.
"""
import json
from datetime import datetime, timezone, timedelta
from uuid import uuid4

import pytest
from PIL import Image

from app.services import vto_sessions as vto


def test_reuse_original_photo_creates_new_session_for_same_user(tmp_path, monkeypatch):
    monkeypatch.setattr(vto.conf, 'VTO_ROOT', tmp_path)
    user = uuid4()
    original = vto.create(user, Image.new('RGB', (25, 30), (10, 20, 30)), False)
    reused = vto.create_from_latest_photo(user)
    assert reused['session_id'] != original['session_id']
    assert reused['user_id'] == str(user)
    assert reused['steps'] == []
    assert reused['core'] is None
    assert (vto.session_dir(user, __import__('uuid').UUID(reused['session_id'])) / 'person.png').is_file()
    assert vto.load(user, __import__('uuid').UUID(original['session_id'])) == original


def test_last_person_photo_never_crosses_user_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr(vto.conf, 'VTO_ROOT', tmp_path)
    a, b = uuid4(), uuid4()
    vto.create(a, Image.new('RGB', (16, 16), 'red'), False)
    with pytest.raises(vto.SessionNotFound):
        vto.create_from_latest_photo(b)
    other = vto.create(b, Image.new('RGB', (16, 16), 'blue'), False)
    reused = vto.create_from_latest_photo(a)
    from uuid import UUID
    with Image.open(vto.session_dir(a, UUID(reused['session_id'])) / 'person.png') as im:
        assert im.getpixel((0, 0)) == (255, 0, 0)
    assert other['user_id'] == str(b)


def test_expired_photo_cannot_be_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(vto.conf, 'VTO_ROOT', tmp_path)
    user = uuid4()
    old = vto.create(user, Image.new('RGB', (16, 16), 'red'), False)
    from uuid import UUID
    f = vto.session_dir(user, UUID(old['session_id'])) / 'state.json'
    state = json.loads(f.read_text(encoding='utf8'))
    state['created_at'] = (datetime.now(timezone.utc) - timedelta(hours=vto.conf.VTO_TTL_HOURS + 1)).isoformat()
    f.write_text(json.dumps(state), encoding='utf8')
    with pytest.raises(vto.SessionNotFound):
        vto.create_from_latest_photo(user)
