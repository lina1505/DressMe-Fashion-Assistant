"""Routes FastAPI de M3. Le backend fournit la fabrique du service (dépendance) ; aucune logique métier ici."""
from __future__ import annotations
from typing import Callable, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .contracts import (CompatibilityResult, CounterfactualResult, Explanation, FashionEvidence, PairCompatibility,
                        RedundancyResult, SimilarityResult, SimilarityEvidence, ValidationReport, WardrobeCleanupResult)
from .service import M3Service, ModelVersionMismatch


class Context(BaseModel):
    temperature_c: Optional[float] = None
    occasion: Optional[str] = None
    season: Optional[Literal["summer", "winter", "spring", "autumn"]] = None

    def as_dict(self) -> Optional[dict]:
        d = self.model_dump(exclude_none=True)
        return d or None


class PairRequest(BaseModel):
    item_a: UUID
    item_b: UUID


class SimilarityExplainRequest(PairRequest):
    lang: Literal["fr", "en"] = "fr"


class SimilarityExplainResponse(BaseModel):
    evidence: SimilarityEvidence
    explanation: Explanation


class SimilarityValidateRequest(PairRequest):
    text: str = Field(min_length=1)


class OutfitRequest(BaseModel):
    item_ids: list[UUID] = Field(min_length=2)


class RedundancyRequest(BaseModel):
    candidate_id: UUID
    wardrobe_ids: list[UUID]


class CleanupRequest(BaseModel):
    item_ids: list[UUID] = Field(min_length=1, max_length=300)
    min_redundancy: float = Field(default=0.5, ge=0.0, le=1.0)


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_ids: list[UUID] = Field(min_length=2)
    context: Optional[Context] = None
    lang: Literal["fr", "en"] = "fr"
    # No client-provided taste vector. Real profile is read on the server from P2.


class ExplainResponse(BaseModel):
    evidence: FashionEvidence
    explanation: Explanation


class ValidateRequest(BaseModel):
    text: str = Field(min_length=1)
    item_ids: list[UUID] = Field(min_length=2)
    context: Optional[Context] = None


class CounterfactualRequest(BaseModel):
    item_ids: list[UUID] = Field(min_length=2)
    replacement_id: UUID
    replaced_id: Optional[UUID] = None
    context: Optional[Context] = None


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    backbone_version: str
    model_version: str
    calibrator_version: str
    outfit_calibrator_version: str
    bands: tuple[float, float]
    duplicate_threshold_source: str
    registered_items: int


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ModelVersionMismatch as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


def create_router(get_service: Callable[[], M3Service], prefix: str = "/m3") -> APIRouter:
    r = APIRouter(prefix=prefix, tags=["M3 compatibility & evidence"])
    dep = Depends(get_service)

    @r.get("/health", response_model=HealthResponse)
    def health(svc: M3Service = dep):
        return HealthResponse(backbone_version=svc.scorer.backbone_version, model_version=svc.model_version,
                              calibrator_version=svc.calibrator_version,
                              outfit_calibrator_version=svc.outfit_calibrator_version, bands=svc.bands,
                              duplicate_threshold_source=svc.thresholds.source, registered_items=len(svc.registry))

    @r.post("/compatibility/pair", response_model=PairCompatibility)
    def pair(req: PairRequest, svc: M3Service = dep):
        return _call(svc.predict_pair_compatibility, req.item_a, req.item_b)

    @r.post("/compatibility/outfit", response_model=CompatibilityResult)
    def outfit(req: OutfitRequest, svc: M3Service = dep):
        return _call(svc.predict_outfit_compatibility, req.item_ids)

    @r.post("/similarity", response_model=SimilarityResult)
    def similarity(req: PairRequest, svc: M3Service = dep):
        return _call(svc.compute_similarity, req.item_a, req.item_b)

    @r.post("/similarity/explain", response_model=SimilarityExplainResponse)
    def similarity_explain(req: SimilarityExplainRequest, svc: M3Service = dep):
        ev, ex = _call(svc.explain_similarity, req.item_a, req.item_b, lang=req.lang)
        return SimilarityExplainResponse(evidence=ev, explanation=ex)

    @r.post("/similarity/explain/validate", response_model=ValidationReport)
    def similarity_validate(req: SimilarityValidateRequest, svc: M3Service = dep):
        ev = _call(svc.build_similarity_evidence, req.item_a, req.item_b)
        return svc.validate_similarity_claims(req.text, ev)

    @r.post("/redundancy", response_model=RedundancyResult)
    def redundancy(req: RedundancyRequest, svc: M3Service = dep):
        return _call(svc.compute_redundancy, req.candidate_id, req.wardrobe_ids)

    @r.post("/wardrobe/cleanup", response_model=WardrobeCleanupResult)
    def wardrobe_cleanup(req: CleanupRequest, svc: M3Service = dep):
        return _call(svc.wardrobe_cleanup, req.item_ids, min_redundancy=req.min_redundancy)

    @r.post("/explain", response_model=ExplainResponse)
    def explain(req: ExplainRequest, svc: M3Service = dep):
        ctx = req.context.as_dict() if req.context else None
        ev, ex = _call(svc.explain, req.item_ids, lang=req.lang, context=ctx,
                       wardrobe_taste=False)
        return ExplainResponse(evidence=ev, explanation=ex)

    @r.post("/explain/validate", response_model=ValidationReport)
    def validate(req: ValidateRequest, svc: M3Service = dep):
        ev = _call(svc.build_fashion_evidence, req.item_ids, req.context.as_dict() if req.context else None,
                   wardrobe_taste=False)
        return svc.validate_explanation_claims(req.text, ev)

    @r.post("/counterfactual", response_model=CounterfactualResult)
    def counterfactual(req: CounterfactualRequest, svc: M3Service = dep):
        return _call(svc.compare_counterfactual, req.item_ids, req.replacement_id, replaced=req.replaced_id,
                     context=req.context.as_dict() if req.context else None)

    @r.post("/items/{item_id}/invalidate", status_code=204)
    def invalidate(item_id: UUID, svc: M3Service = dep):
        _call(svc.forget, item_id)
        return Response(status_code=204)

    return r


def create_app(service: M3Service) -> FastAPI:
    """Application autonome (démo / tests). En production, monter create_router() dans l'app du backend."""
    app = FastAPI(title="DressMe M3", version="1.0")
    app.include_router(create_router(lambda: service))
    return app
