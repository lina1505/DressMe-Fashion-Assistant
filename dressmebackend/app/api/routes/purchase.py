"""Routes P6 : Should I Buy + classement produits.

Chemin et formes JSON identiques au notebook (`/api/purchase/...`) pour que l'écran React existant
fonctionne sans changement. Différence de sécurité : `user_id` n'est PLUS lu dans le corps de la
requête, il vient du cookie de session (`require_user`). Un `user_id` envoyé par un vieux client est ignoré.
"""
from __future__ import annotations

import base64
import binascii
import uuid
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.contracts.purchase import PurchaseDecision, ShouldIBuyError, ShouldIBuyResponse
from app.core.auth_session import require_user
from app.modules.purchase import service

router = APIRouter(prefix="/api/purchase", tags=["M6B-M7 purchase"])


class ShouldIBuyRequest(BaseModel):
    product_id: Optional[str] = None
    image_b64: Optional[str] = None
    url: Optional[str] = Field(None, max_length=2048)          # lien d'une fiche produit web (chemin « link »)
    price_tnd: Optional[float] = Field(None, gt=0)
    # pas de user_id : voir en-tête du module (champ inconnu ignoré par Pydantic)


class RankRequest(BaseModel):
    product_ids: Optional[list[str]] = None
    top_k: int = Field(10, ge=1, le=50)


def _decode(b64: Optional[str]) -> Optional[bytes]:
    if not b64:
        return None
    if "," in b64[:64]:                                            # tolère un data URL "data:image/jpeg;base64,..."
        b64 = b64.split(",", 1)[1]
    try:
        return base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ShouldIBuyError("bad_request", "image_b64 is not valid base64")


@router.post("/should-i-buy", response_model=ShouldIBuyResponse)
async def api_should_i_buy(req: ShouldIBuyRequest, user_id: UUID = Depends(require_user)):
    img = _decode(req.image_b64)
    return await run_in_threadpool(lambda: service.should_i_buy(
        str(user_id), product_id=req.product_id, image=img, url=req.url, price_tnd=req.price_tnd))


@router.post("/rank", response_model=list[PurchaseDecision])
async def api_rank(req: RankRequest, user_id: UUID = Depends(require_user)):
    return await run_in_threadpool(lambda: service.rank(str(user_id), req.product_ids, req.top_k))


_STATUS = {"unknown_product": 404, "forbidden": 403, "backend_unavailable": 503, "rate_limited": 429}


def register_purchase_errors(app: FastAPI) -> None:
    """À appeler une fois dans main.py. Format {"detail": {code, message, request_id}} : c'est celui que
    lit `api()` du frontend (services/api.js) -> ApiError.message + ApiError.guidance.code."""
    @app.exception_handler(ShouldIBuyError)
    async def _err(request: Request, exc: ShouldIBuyError):
        return JSONResponse(status_code=_STATUS.get(exc.code, 422),
                            content={"detail": {**exc.extra, "code": exc.code, "message": exc.message, "request_id": uuid.uuid4().hex[:12]}})
