"""M5 Find My Gaps: vrai M3, Closet de session, goûts Eya P2, boutique EXTERNE.
Conserve la détection originale, le seuil, la diversité et l'exclusion des doublons.
Aucun panier, paiement, VTO ou modification de la garde-robe.
"""
from __future__ import annotations
import logging
from uuid import UUID
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from app.core.auth_session import require_user
from app.contracts.gap import CompletionSuggestions, GapAnalysis, ProductSuggestion
from app.contracts.catalog_product import ProductCategory
from app.contracts.item import ItemRepresentation
from app.modules.gaps.config import GAP_CONFIG
from app.modules.gaps.engine import detect_gaps
from app.modules.gaps.m3_compat import M3CompatIndex
from app.modules.gaps.wardrobe_adapter import adapt_wardrobe
from app.modules.gaps.coverage import inspect_wardrobe_coverage
from app.modules.gaps.catalog_access import active_catalog_and_vectors

router = APIRouter(prefix="/gaps", tags=["M5 Find My Gaps"])
log = logging.getLogger(__name__)


def get_wardrobe_loader():
    from app.db import wardrobe_repository
    def load(uid: UUID) -> list[ItemRepresentation]:
        out, offset = [], 0
        while True:
            page = wardrobe_repository.list_items(uid, limit=100, offset=offset)
            out.extend(page)
            if len(page) < 100:
                return out
            offset += len(page)
    return load


def get_vectors_loader():
    from app.db.compatibility_repository import get_user_vectors
    return get_user_vectors


def get_m3_base():
    from app.api.routes.compatibility import get_base_service
    try:
        return get_base_service()
    except FileNotFoundError as exc:
        raise HTTPException(503, detail=f"M3 indisponible : {exc}") from exc


def get_p2_profile_provider():
    from app.services.personalization_service import get_profile
    return get_profile


def _style_from_profile(user_id: UUID, p2_provider, scorer):
    profile = p2_provider(user_id)  # Jamais fourni par le frontend
    if profile.get("vector_status") != "ready":
        return None, "unavailable"
    revision = profile.get("model_revision")
    if f"Marqo/marqo-fashionSigLIP@{revision}" != scorer.backbone_version:
        log.warning("M5: profil P2 et M3 révisions différentes (uid=%s)", user_id)
        return None, "revision_mismatch"
    raw = profile.get("taste_vector")
    if raw is None:
        return None, "unavailable"
    try:
        vec = np.asarray(raw, dtype=np.float32).reshape(-1)
    except (ValueError, TypeError):
        return None, "unavailable"
    if vec.shape != (768,) or not np.isfinite(vec).all():
        return None, "unavailable"
    norm = float(np.linalg.norm(vec))
    return (vec / norm, "ready") if norm > 1e-8 else (None, "unavailable")


def _build_index(user_id, loader, vectors_loader, base, p2_provider):
    reps = loader(user_id)
    if any(str(r.user_id) != str(user_id) for r in reps):
        raise HTTPException(500, detail="M5 : article d'un autre compte dans le résultat P1")
    wardrobe, ignored = adapt_wardrobe(reps)
    vectors = vectors_loader(user_id)  # JOIN PostgreSQL sur le user_id
    expected = base.scorer.backbone_version
    allowed = {str(r.item_id) for r in reps
               if f"{r.embedding.model_id}@{r.embedding.model_revision}" == expected}
    vectors = {str(k): v for k, v in vectors.items() if str(k) in allowed}
    try:
        cat, embeddings = active_catalog_and_vectors(expected)
    except (FileNotFoundError, ValueError, ImportError, OSError) as exc:
        raise HTTPException(503, detail=f"Catalogue M5 inutilisable : {exc}") from exc
    taste, status = _style_from_profile(user_id, p2_provider, base.scorer)
    from app.modules.compatibility.adapter import normalize_category
    m3_cat = {str(r.item_id): normalize_category(r.category, getattr(r.family, "value", r.family)) for r in reps}
    try:
        index = M3CompatIndex(base.scorer, base.thresholds, wardrobe, vectors, cat, embeddings,
                              m3_category=m3_cat, taste_vector=taste, style_weight=0.25)
    except (ValueError, IndexError, KeyError) as exc:
        raise HTTPException(503, detail=f"M5 : vecteurs incompatibles : {exc}") from exc
    return reps, index, ignored, status


@router.get("", response_model=GapAnalysis)
def gap_analysis(
    budget_tnd: float | None = Query(None, gt=0, description="Plafond facultatif par produit TND"),
    user_id: UUID = Depends(require_user),
    loader=Depends(get_wardrobe_loader),
    vectors_loader=Depends(get_vectors_loader),
    m3_base=Depends(get_m3_base),
    p2_provider=Depends(get_p2_profile_provider),
):
    """Analyse le VRAI Closet entier du compte connecté ; seules URLs de boutique en sortie."""
    reps, index, ignored, status = _build_index(user_id, loader, vectors_loader, m3_base, p2_provider)
    result = detect_gaps(str(user_id), index, budget_tnd=budget_tnd, ignored_item_ids=ignored)
    result.wardrobe_coverage = inspect_wardrobe_coverage(reps)  # Categories fines P1, pas les 6 slots M5
    if status != "ready":
        result.style_status = status
    return result


@router.get("/complete/{item_id}", response_model=CompletionSuggestions)
def complete_item(
    item_id: UUID,
    top_k: int = Query(5, ge=1, le=20),
    budget_tnd: float | None = Query(None, gt=0),
    category: list[ProductCategory] | None = Query(None),
    user_id: UUID = Depends(require_user),
    loader=Depends(get_wardrobe_loader),
    vectors_loader=Depends(get_vectors_loader),
    m3_base=Depends(get_m3_base),
    p2_provider=Depends(get_p2_profile_provider),
):
    """Recherche des partenaires pour une pièce appartenant au compte connecté."""
    reps, index, _, status = _build_index(user_id, loader, vectors_loader, m3_base, p2_provider)
    target = next((it for it in index.wardrobe if it.id == str(item_id)), None)
    if target is None:
        known = any(str(r.item_id) == str(item_id) for r in reps)
        raise HTTPException(422 if known else 404,
                            detail="Catégorie non reconnue par M5" if known else "Pièce introuvable")
    if str(item_id) not in index.idx:
        raise HTTPException(409, detail="Vecteur absent ou de mauvaise révision")
    n, best, _ = index.wardrobe_partners(str(item_id))
    suggestions = index.complete_item(str(item_id), top_k=top_k, max_price=budget_tnd,
                                      categories=set(category) if category else None,
                                      min_compat=GAP_CONFIG["compat_threshold"])
    return CompletionSuggestions(item_id=str(item_id), category=target.category, n_wardrobe_partners=n,
                                 best_wardrobe_compat=best,
                                 suggestions=[ProductSuggestion(**x) for x in suggestions],
                                 compat_model_version=index.scorer.model_version,
                                 style_status=status,
                                 style_weight=index.style_weight if status == "ready" else 0)
