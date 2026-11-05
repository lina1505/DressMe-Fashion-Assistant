"""M4 authentifié : nouvelle route séparée des looks enregistrés /p1/outfits.

L'UUID utilisateur provient uniquement du cookie DressMe et n'est jamais accepté
dans le JSON. Les calculs coûteux tournent dans un threadpool.
"""
from __future__ import annotations

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from app.core.auth_session import require_user
from app.contracts.outfit import ErrorBody, OutfitGainRequest, OutfitGainResult, RecommendRequest, RecommendResponse, WardrobeReportResponse
from app.modules.recommendation.m4_service import M4Error, M4Service, default_service

router = APIRouter(prefix='/m4', tags=['M4 Generate Outfit - DressMe'])
_ERRORS = {s: {'model': ErrorBody} for s in (404, 409, 422, 502, 503)}


def get_m4_service() -> M4Service:
    try:
        return default_service()
    except M4Error as exc:
        raise HTTPException(exc.status, detail={'code': exc.code, 'message': exc.message}) from exc


async def _run(method, *args):
    try:
        return await run_in_threadpool(method, *args)
    except M4Error as exc:
        raise HTTPException(exc.status, detail={'code': exc.code, 'message': exc.message}) from exc


@router.post('/outfits/recommend', response_model=RecommendResponse, responses=_ERRORS)
async def recommend_outfits(body: RecommendRequest,
                            user_id: UUID = Depends(require_user),
                            svc: M4Service = Depends(get_m4_service)):
    return await _run(svc.recommend, user_id, body)


@router.get('/wardrobe/report', response_model=WardrobeReportResponse, responses=_ERRORS)
async def wardrobe_report(user_id: UUID = Depends(require_user),
                          svc: M4Service = Depends(get_m4_service)):
    return await _run(svc.wardrobe_report, user_id)


@router.post('/outfit-gain', response_model=OutfitGainResult, responses=_ERRORS)
async def outfit_gain(body: OutfitGainRequest,
                      user_id: UUID = Depends(require_user),
                      svc: M4Service = Depends(get_m4_service)):
    """Original P5 OutfitGain: potential of a catalog candidate, never a purchase verdict."""
    return await _run(svc.outfit_gain, user_id, body)
