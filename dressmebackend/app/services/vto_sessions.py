"""Private on-disk VTO sessions: one worker, atomic JSON, render history and undo.

Prototype-only session persistence: not suitable for multi-worker deployments.
"""
from __future__ import annotations
import json
import os
import shutil
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import UUID,uuid4
from PIL import Image,UnidentifiedImageError
from app.core import p1_config as conf

_LOCKS_GUARD=threading.Lock()
_SESSION_LOCKS:dict[str,threading.Lock]={}

class SessionNotFound(Exception): pass


def session_dir(user_id:UUID,sid:UUID)->Path:
    return conf.VTO_ROOT/'users'/str(user_id)/str(sid)


def _lock(sid:UUID):
    with _LOCKS_GUARD:
        return _SESSION_LOCKS.setdefault(str(sid),threading.Lock())


def _write(state:dict, folder:Path):
    folder.mkdir(parents=True,exist_ok=True)
    dest=folder/'state.json'
    temp=folder/f'.state-{uuid4().hex}.json'
    try:
        temp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(temp,dest)
    finally:
        temp.unlink(missing_ok=True)


def create(user_id:UUID,image:Image.Image,original_is_dress:bool):
    sid=uuid4()
    folder=session_dir(user_id,sid)
    folder.mkdir(parents=True,exist_ok=False)
    try:
        (folder/'renders').mkdir()
        image.convert('RGB').save(folder/'person.png','PNG')
        now=datetime.now(timezone.utc).isoformat()
        state={'session_id':str(sid),'user_id':str(user_id),'created_at':now,
               'original_is_dress':bool(original_is_dress),'core':None,'steps':[],
               'updated_at':now}
        _write(state,folder)
        return state
    except Exception:
        shutil.rmtree(folder,ignore_errors=True)
        raise


def create_from_latest_photo(user_id:UUID):
    """Reuse this account's most recent unexpired original person photo.

    Make a NEW temporary session, so a generated outfit cannot overwrite another
    VTO session. Uses only server-resolved user_id, never a client user identifier.
    """
    root=conf.VTO_ROOT/'users'/str(user_id)
    if not root.is_dir():
        raise SessionNotFound('Aucune photo personnelle VTO disponible pour ce compte')
    candidates=sorted(root.glob('*/state.json'),
                      key=lambda p:p.stat().st_mtime,reverse=True)
    for state_path in candidates:
        try:
            sid=UUID(state_path.parent.name)
            old=load(user_id,sid)  # user isolation + TTL
            original=state_path.parent/'person.png'
            if not original.is_file():
                continue
            with Image.open(original) as im:
                return create(user_id,im,old['original_is_dress'])
        except (SessionNotFound,ValueError,OSError,UnidentifiedImageError):
            continue
    raise SessionNotFound('Aucune photo personnelle VTO valide pour ce compte')


def load(user_id:UUID,sid:UUID):
    folder=session_dir(user_id,sid)
    if not (folder/'state.json').is_file():
        raise SessionNotFound('Session VTO introuvable')
    try:
        state=json.loads((folder/'state.json').read_text(encoding='utf-8'))
        created=datetime.fromisoformat(state['created_at'])
        if datetime.now(timezone.utc)>created+timedelta(hours=conf.VTO_TTL_HOURS):
            raise SessionNotFound('Session VTO expirée')
        if state['session_id'] != str(sid) or state['user_id'] != str(user_id):
            raise SessionNotFound('Session VTO non autorisée')
        return state
    except (KeyError,ValueError,json.JSONDecodeError) as e:
        raise SessionNotFound('État de session VTO corrompu') from e


def last_image(user_id:UUID,sid:UUID,state:dict):
    folder=session_dir(user_id,sid)
    if state['steps']:
        # Render filenames come from uuid4 generated server-side, never from requests.
        image_name=state['steps'][-1]['image_id']
        try: UUID(image_name)
        except ValueError: raise SessionNotFound('Image rendue invalide')
        return folder/'renders'/(image_name+'.png')
    return folder/'person.png'


def public(state:dict):
    return {'session_id':state['session_id'],'created_at':state['created_at'],
            'updated_at':state['updated_at'],'original_is_dress':state['original_is_dress'],
            'core':state['core'],
            'accessories':[{'kind':x['kind'],'item_id':x['item_id']} for x in state['steps'] if x['stage']=='accessory'],
            'can_undo':bool(state['steps']),
            'image_url':f"/p1/tryon/sessions/{state['session_id']}/image",
            'steps_count':len(state['steps'])}


def commit_render(user_id:UUID,sid:UUID,state:dict,im:Image.Image,step:dict,
                  *,retain_steps:int,core:dict|None):
    """Commit only after remote inference succeeds; prior render survives failures."""
    folder=session_dir(user_id,sid)
    render_id=str(uuid4())
    step={'image_id':render_id,**step}
    target=folder/'renders'/(render_id+'.png')
    temp=folder/'renders'/('.'+render_id+'.tmp.png')
    try:
        im.save(temp,'PNG')
        os.replace(temp,target)
        new_state={**state,'core':core,'steps':state['steps'][:retain_steps]+[step],
                   'updated_at':datetime.now(timezone.utc).isoformat()}
        _write(new_state,folder)
    except Exception:
        temp.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise
    for old in state['steps'][retain_steps:]:
        (folder/'renders'/(old['image_id']+'.png')).unlink(missing_ok=True)
    return new_state


def undo(user_id:UUID,sid:UUID,state:dict):
    if not state['steps']:
        return state
    folder=session_dir(user_id,sid)
    old=state['steps'][-1]
    new={**state,'steps':state['steps'][:-1],
         'core':state['core'] if old['stage']!='core' else None,
         'updated_at':datetime.now(timezone.utc).isoformat()}
    _write(new,folder)
    (folder/'renders'/(old['image_id']+'.png')).unlink(missing_ok=True)
    return new


def reset(user_id:UUID,sid:UUID,state:dict):
    folder=session_dir(user_id,sid)
    new={**state,'steps':[],'core':None,'updated_at':datetime.now(timezone.utc).isoformat()}
    _write(new,folder)
    for old in state['steps']:
        (folder/'renders'/(old['image_id']+'.png')).unlink(missing_ok=True)
    return new


def delete(user_id:UUID,sid:UUID):
    load(user_id,sid)  # User authorization and existence.
    shutil.rmtree(session_dir(user_id,sid))
