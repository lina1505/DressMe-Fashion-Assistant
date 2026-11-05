"""DressMe VTO — original person + private Wardrobe UUIDs -> authenticated Kaggle.

MVP: cookie de session DressMe; fallback header uniquement en mode local explicitement activé.
Le worker VTO reste limité à un processus et au laboratoire/local.
"""
from __future__ import annotations
from pathlib import Path
from uuid import UUID
from fastapi import APIRouter,Depends,File,Form,HTTPException,UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from app.core import p1_config as conf
from app.core.taxonomy import slug
from app.api.routes.wardrobe import _dev_user,_load_upload
from app.contracts.tryon import CoreRequest,AccessoryRequest
from app.db import wardrobe_repository as repo
from app.services import vto_kaggle_bridge as bridge
from app.services import vto_sessions as sessions

router=APIRouter(prefix='/p1/tryon',tags=['DressMe VTO'])

# Explicit category-to-slot mapping. Unknown or unconfirmed categories fail closed.
UPPER={'top','shirt','tshirt','t_shirt','blouse','sweatshirt','hoodie','sweater','cardigan','jacket','coat','blazer','vest','tank_top','polo','shirt_blouse','top_t_shirt_sweatshirt'}
LOWER={'bottom','pants','trousers','trouser','jeans','shorts','skirt','leggings','joggers','cargo_pants','culottes'}
ONEPIECE={'dress','jumpsuit','romper','overalls','onepiece'}
ACCESSORIES={
    'bag': {'bag','handbag','handbags','tote_bag','backpack','rucksack','clutch','clutches','wallet'},
    'hat': {'hat','hats','cap','caps','beanie','beanies','headwear','sun_hat','fedora','beret','bucket_hat'},
    'glasses': {'glasses','sunglasses','eyeglasses','spectacles'},
    'necklace': {'necklace','necklaces','pendant','pendants','chain','chains'},
    'earrings': {'earrings','earring'},
    'bracelet': {'bracelet','bracelets','bangle','bangles'},
    'ring': {'ring','rings'},
    'watch': {'watch','watches','wrist_watch'},
    'scarf': {'scarf','scarves','muffler'},
    'belt': {'belt','belts'},
}


def _item_file(user_id:UUID,item_id:UUID,slot:str)->Path:
    item=repo.get_item(user_id,item_id)
    if item is None:
        raise HTTPException(404,detail='Article Wardrobe introuvable')
    cat, family=slug(item.category),item.family.value
    if slot=='upper':
        good=family=='garment' and cat in UPPER
    elif slot=='lower':
        good=family=='garment' and cat in LOWER
    elif slot=='onepiece':
        good=family=='garment' and cat in ONEPIECE
    elif slot=='shoes':
        good=family=='footwear'
    elif slot=='bag':
        good=family=='bag' or (family=='accessory' and cat in ACCESSORIES['bag'])
    elif slot=='watch':
        good=family=='watch' or (family=='accessory' and cat in ACCESSORIES['watch'])
    elif slot in ('necklace','earrings','bracelet','ring'):
        good=family=='jewelry' and cat in ACCESSORIES[slot]
    else:
        good=family=='accessory' and cat in ACCESSORIES.get(slot,set())
    if not good:
        raise HTTPException(422,detail=f'Article incompatible avec le slot {slot} (category={cat}, family={family}); corriger la classification avant VTO')
    source=repo.get_image(user_id,item_id)  # ORIGINAL, never segmentation/display.png.
    if source is None:
        raise HTTPException(404,detail='Image originale de cet article introuvable')
    return source[0]


def _translate(exc:Exception):
    if isinstance(exc,sessions.SessionNotFound):
        raise HTTPException(404,detail=str(exc)) from None
    if isinstance(exc,bridge.WorkerBusy):
        raise HTTPException(429,detail=str(exc)) from None
    if isinstance(exc,bridge.WorkerUnavailable):
        raise HTTPException(503,detail=str(exc)) from None
    raise exc


@router.get('/health')
def health(user_id:UUID=Depends(_dev_user)):
    return {'status':'ready_if_kaggle_connected','configured':bridge.configured(),
            'backend':'ok','auth':'cookie_or_explicit_local_dev'}


@router.get('/connection-test')
async def connection_test(user_id:UUID=Depends(_dev_user)):
    return await run_in_threadpool(bridge.connection_test)


@router.post('/sessions',status_code=201)
async def create_session(file:UploadFile=File(...),original_is_dress:bool=Form(False),
                         user_id:UUID=Depends(_dev_user)):
    image=_load_upload(await file.read(conf.MAX_UPLOAD_BYTES+1))
    state=await run_in_threadpool(sessions.create,user_id,image,original_is_dress)
    return sessions.public(state)


@router.post('/sessions/from-latest-photo',status_code=201)
async def create_session_from_latest_photo(user_id:UUID=Depends(_dev_user)):
    """New isolated session from this user's unexpired original VTO photo."""
    try:
        state=await run_in_threadpool(sessions.create_from_latest_photo,user_id)
        return sessions.public(state)
    except Exception as e:
        _translate(e)


@router.get('/sessions/{session_id}')
async def get_session(session_id:UUID,user_id:UUID=Depends(_dev_user)):
    try:
        state=await run_in_threadpool(sessions.load,user_id,session_id)
        return sessions.public(state)
    except Exception as e:
        _translate(e)


@router.get('/sessions/{session_id}/image')
async def get_render_image(session_id:UUID,user_id:UUID=Depends(_dev_user)):
    try:
        state=await run_in_threadpool(sessions.load,user_id,session_id)
        path=sessions.last_image(user_id,session_id,state)
        if not path.is_file():
            raise HTTPException(404,detail='Rendu VTO introuvable')
        return FileResponse(path,media_type='image/png',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
    except Exception as e:
        _translate(e)


def _render_core(user_id:UUID,sid:UUID,body:CoreRequest):
    with sessions._lock(sid):
        state=sessions.load(user_id,sid)
        paths={key:(_item_file(user_id,uid,key) if uid else None)
               for key,uid in [('upper',body.upper_item_id),('lower',body.lower_item_id),('onepiece',body.onepiece_item_id)]}
        person=sessions.session_dir(user_id,sid)/'person.png'
        out,meta=bridge.render_core(person,paths['upper'],paths['lower'],paths['onepiece'],
                                    state['original_is_dress'],body.seed,body.long_edge)
        core={k:(str(getattr(body,k+'_item_id')) if getattr(body,k+'_item_id') else None)
              for k in ('upper','lower','onepiece')}
        new=sessions.commit_render(user_id,sid,state,out,
            {'stage':'core','core':core,'meta':meta},retain_steps=0,core=core)
        return sessions.public(new)


@router.post('/sessions/{session_id}/core')
async def render_core(session_id:UUID,body:CoreRequest,user_id:UUID=Depends(_dev_user)):
    try:
        return await run_in_threadpool(_render_core,user_id,session_id,body)
    except Exception as e:
        _translate(e)


def _add_accessory(user_id:UUID,sid:UUID,body:AccessoryRequest):
    with sessions._lock(sid):
        state=sessions.load(user_id,sid)
        # Accessories can start from the original person image without a core outfit.
        # A later /core call still starts from person.png and discards accessory edits.
        source=_item_file(user_id,body.item_id,body.kind)
        # One active accessory per slot. When replacing an earlier one, discard it
        # and all subsequent edits rather than stacking two of the same kind.
        steps=state['steps']
        existing=next((i for i,s in enumerate(steps) if s['stage']=='accessory' and s['kind']==body.kind),None)
        keep=len(steps) if existing is None else existing
        source_image = (sessions.session_dir(user_id,sid)/'person.png') if keep == 0 else (
            sessions.session_dir(user_id,sid)/'renders'/(steps[keep-1]['image_id']+'.png'))
        if not source_image.is_file():
            raise HTTPException(404,detail='Historique VTO incomplet')
        out,meta=bridge.add_accessory(source_image,source,body.kind,body.seed,body.long_edge)
        new=sessions.commit_render(user_id,sid,state,out,
            {'stage':'accessory','kind':body.kind,'item_id':str(body.item_id),'meta':meta},
            retain_steps=keep,core=state['core'])
        return sessions.public(new)


@router.post('/sessions/{session_id}/accessories')
async def add_accessory(session_id:UUID,body:AccessoryRequest,user_id:UUID=Depends(_dev_user)):
    try:
        return await run_in_threadpool(_add_accessory,user_id,session_id,body)
    except Exception as e:
        _translate(e)


def _change_session(user_id:UUID,sid:UUID,op):
    with sessions._lock(sid):
        state=sessions.load(user_id,sid)
        return sessions.public(op(user_id,sid,state))


@router.post('/sessions/{session_id}/undo')
async def undo(session_id:UUID,user_id:UUID=Depends(_dev_user)):
    try:
        return await run_in_threadpool(_change_session,user_id,session_id,sessions.undo)
    except Exception as e:
        _translate(e)


@router.post('/sessions/{session_id}/reset')
async def reset(session_id:UUID,user_id:UUID=Depends(_dev_user)):
    try:
        return await run_in_threadpool(_change_session,user_id,session_id,sessions.reset)
    except Exception as e:
        _translate(e)


@router.delete('/sessions/{session_id}',status_code=204)
async def delete(session_id:UUID,user_id:UUID=Depends(_dev_user)):
    try:
        with sessions._lock(session_id):
            await run_in_threadpool(sessions.delete,user_id,session_id)
    except Exception as e:
        _translate(e)
