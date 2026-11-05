"""Looks volontairement sauvegardés, favorisés et déclarés portés."""
from __future__ import annotations
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.core.auth_session import require_user
from app.db import outfits_repository as repo

router = APIRouter(prefix='/p1/outfits', tags=['DressMe Saved Looks'])


class SaveLook(BaseModel):
    session_id: UUID
    name: str = Field(default='My Look', min_length=1, max_length=120)
    source: Literal['vto', 'dressme'] = 'vto'


class FavoriteChange(BaseModel):
    is_favorite: bool


@router.post('', status_code=201)
async def save_look(body: SaveLook, user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(repo.create_saved_look,user_id,body.session_id,body.name.strip(),body.source)


@router.get('')
async def history(user_id: UUID = Depends(require_user),
                  favorite_only: bool = Query(False),limit: int = Query(40,ge=1,le=100),
                  offset: int = Query(0,ge=0)):
    return await run_in_threadpool(repo.list_saved,user_id,limit,offset,favorite_only)


@router.get('/{outfit_id}')
async def details(outfit_id: UUID, user_id: UUID = Depends(require_user)):
    result = await run_in_threadpool(repo.get_saved,user_id,outfit_id)
    if result is None:
        raise HTTPException(404, detail='Outfit introuvable')
    return result


@router.get('/{outfit_id}/image')
async def image(outfit_id: UUID, user_id: UUID = Depends(require_user)):
    path = await run_in_threadpool(repo.get_saved_image,user_id,outfit_id)
    if path is None:
        raise HTTPException(404, detail='Image du look introuvable')
    return FileResponse(path, media_type='image/png',
                        headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})


@router.patch('/{outfit_id}/favorite')
async def favorite(outfit_id: UUID,body: FavoriteChange,user_id: UUID = Depends(require_user)):
    result = await run_in_threadpool(repo.set_favorite,user_id,outfit_id,body.is_favorite)
    if result is None:
        raise HTTPException(404, detail='Outfit introuvable')
    return result


@router.post('/{outfit_id}/wears', status_code=201)
async def wore(outfit_id: UUID,user_id: UUID = Depends(require_user)):
    result = await run_in_threadpool(repo.record_wear,user_id,outfit_id)
    if result is None:
        raise HTTPException(404, detail='Outfit introuvable')
    return result


@router.get('/{outfit_id}/wears')
async def wears(outfit_id: UUID,user_id: UUID = Depends(require_user)):
    rows = await run_in_threadpool(repo.list_wears,user_id,outfit_id)
    if rows is None:
        raise HTTPException(404, detail='Outfit introuvable')
    return rows


@router.delete('/{outfit_id}/wears/{wear_id}', status_code=204)
async def undo_wear(outfit_id: UUID,wear_id: UUID,user_id: UUID = Depends(require_user)):
    if not await run_in_threadpool(repo.delete_wear,user_id,outfit_id,wear_id):
        raise HTTPException(404, detail='Déclaration de port introuvable')


@router.delete('/{outfit_id}',status_code=204)
async def remove_look(outfit_id: UUID,user_id: UUID = Depends(require_user)):
    if not await run_in_threadpool(repo.delete_saved,user_id,outfit_id):
        raise HTTPException(404, detail='Outfit introuvable')
