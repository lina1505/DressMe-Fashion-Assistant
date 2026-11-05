"""Routes M6A (P5) : recherche de produits candidats et statut du catalogue.

Identité : dépendance ``_dev_user`` de P1 (D7 : exigée aussi pour M6A, par cohérence).
M6A ne renvoie aucun verdict d'achat (P6). Erreurs : HTTP {"detail": {"code", "message"}}.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from app.core.auth_session import require_user
from app.contracts.outfit import ErrorBody
from app.contracts.product import CandidatesRequest, CandidatesResponse, CatalogStatus
from app.modules.recommendation.m6a_service import M6AError, M6AService, default_service
from app.modules.recommendation.product_catalog import catalog_status

router = APIRouter(prefix="/m6a", tags=["P5 - M6A produits"])
_ERRORS = {s: {"model": ErrorBody} for s in (409, 422, 503)}


def get_m6a_service() -> M6AService:
    return default_service()


@router.post("/candidates", response_model=CandidatesResponse, responses=_ERRORS)
async def candidates(body: CandidatesRequest, user_id: UUID = Depends(require_user),
                     svc: M6AService = Depends(get_m6a_service)):
    """Produits candidats classés par pertinence (filtres déterministes puis similarité). Pas de verdict d'achat."""
    try:
        return await run_in_threadpool(svc.candidates, body)
    except M6AError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/catalog/status", response_model=CatalogStatus)
async def status(user_id: UUID = Depends(require_user)):
    """État du catalogue : chargé ou non, mock ou réel, comptes, espace d'embeddings, limites, erreurs de validation."""
    return await run_in_threadpool(catalog_status)
