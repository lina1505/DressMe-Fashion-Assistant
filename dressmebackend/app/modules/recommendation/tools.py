"""Interfaces Python de P5 avec les signatures figées au Sprint 0 (« contrats minimaux »).

Ces fonctions sont ce que P6 (agent Goal Solver, Should I Buy, Product Ranking) appelle directement,
sans passer par HTTP. Elles ne contiennent AUCUNE logique de calcul : elles délèguent aux services testés
(M4Service, M6AService) et renvoient les mêmes objets Pydantic que les routes.

    recommend_outfits(user_id, context=None, required_item=None, top_k=5)            -> list[Outfit]
    retrieve_market_candidates(query, category=None, budget=None, top_k=20)          -> list[ProductCandidate]
    compute_outfit_potential(user_id, candidate_product_id, contexts=None, top_k=5)  -> OutfitGainResult

Règles :
- ``user_id`` est fourni par le code serveur de P6 (utilisateur authentifié), jamais par le texte de l'utilisateur
  final ni par le LLM.
- Aucune de ces fonctions ne renvoie de verdict d'achat : ``purchase_score`` appartient à P6.
- Erreurs : une seule exception, ``P5ToolError(code, message, status)``, avec les mêmes codes que l'API HTTP.
- ``service=`` permet d'injecter un service (tests, ou P6 avec ses propres fournisseurs) ; sinon le service par
  défaut configuré par config_m4 est utilisé.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence, Union
from uuid import UUID

from pydantic import ValidationError

from app.contracts.outfit import (
    OutfitContext, OutfitGainRequest, OutfitGainResult, Outfit, RecommendRequest, RecommendResponse,
)
from app.contracts.product import CandidatesRequest, CandidatesResponse, ProductCandidate
from app.modules.recommendation import m4_service, m6a_service
from app.modules.recommendation.m4_service import M4Error, M4Service
from app.modules.recommendation.m6a_service import M6AError, M6AService

ContextArg = Union[OutfitContext, Mapping[str, Any], None]
UserArg = Union[UUID, str]


class P5ToolError(Exception):
    """Erreur d'un outil P5 : ``code`` stable (ex. PRODUCT_NOT_FOUND), ``status`` = code HTTP équivalent."""

    def __init__(self, code: str, message: str, status: int):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.status = code, message, status


def _invalid(exc: Exception) -> P5ToolError:
    msg = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()) \
        if isinstance(exc, ValidationError) else str(exc)
    return P5ToolError("INVALID_ARGUMENT", msg, 422)


def _uuid(value: UserArg, name: str) -> UUID:
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise P5ToolError("INVALID_ARGUMENT", f"{name} doit être un UUID : {value!r}", 422) from None


def _m4(service: Optional[M4Service]) -> M4Service:
    if service is not None:
        return service
    try:
        return m4_service.default_service()
    except M4Error as exc:
        raise P5ToolError(exc.code, exc.message, exc.status) from exc


def _m6a(service: Optional[M6AService]) -> M6AService:
    return service if service is not None else m6a_service.default_service()


# ---------------------------------------------------------------------------
# M4
# ---------------------------------------------------------------------------
def recommend(user_id: UserArg, context: ContextArg = None, required_item: Optional[UserArg] = None,
              top_k: int = 5, *, include_accessories: bool = True,
              service: Optional[M4Service] = None) -> RecommendResponse:
    """Réponse complète de M4 : tenues + diagnostic (écarts de garde-robe) + avertissements + sources."""
    uid = _uuid(user_id, "user_id")
    req_id = _uuid(required_item, "required_item") if required_item is not None else None
    try:
        req = RecommendRequest(context=context, top_k=top_k, required_item_id=req_id,
                               include_accessories=include_accessories)
    except ValidationError as exc:
        raise _invalid(exc) from None
    try:
        return _m4(service).recommend(uid, req)
    except M4Error as exc:
        raise P5ToolError(exc.code, exc.message, exc.status) from exc


def recommend_outfits(user_id: UserArg, context: ContextArg = None, required_item: Optional[UserArg] = None,
                      top_k: int = 5, *, include_accessories: bool = True,
                      service: Optional[M4Service] = None) -> list[Outfit]:
    """Contrat Sprint 0 : Top-K tenues (liste vide si aucune tenue n'est possible ; le pourquoi est dans
    ``recommend(...).diagnosis``). ``context`` = {"occasion", "temp_c", "precip_mm"} ou None ;
    ``required_item`` = UUID P1 d'une pièce de la garde-robe de cet utilisateur."""
    return recommend(user_id, context, required_item, top_k, include_accessories=include_accessories,
                     service=service).outfits


def compute_outfit_potential(user_id: UserArg, candidate_product_id: str,
                             contexts: Optional[Sequence[ContextArg]] = None, top_k: int = 5, *,
                             service: Optional[M4Service] = None) -> OutfitGainResult:
    """OutfitGain / OutfitPotential d'un produit du catalogue pour cet utilisateur (signal pour purchase_score
    de P6, pas un verdict). ``contexts=None`` = les 7 contextes de référence."""
    uid = _uuid(user_id, "user_id")
    try:
        req = OutfitGainRequest(candidate_product_id=candidate_product_id,
                                contexts=list(contexts) if contexts is not None else None, top_k=top_k)
    except ValidationError as exc:
        raise _invalid(exc) from None
    try:
        return _m4(service).outfit_gain(uid, req)
    except M4Error as exc:
        raise P5ToolError(exc.code, exc.message, exc.status) from exc


outfit_gain = compute_outfit_potential      # même fonction, nom du contrat P6 (feature « OutfitGain »)


# ---------------------------------------------------------------------------
# M6A
# ---------------------------------------------------------------------------
def search_products(query: str, category: Optional[str] = None, budget: Optional[float] = None, top_k: int = 20, *,
                    gender: Optional[str] = None, lang: Optional[str] = None, only_usable_by_m4: bool = False,
                    service: Optional[M6AService] = None) -> CandidatesResponse:
    """Réponse complète de M6A : candidats + requête traduite + filtres appliqués + avertissements + sources."""
    try:
        req = CandidatesRequest(query=query, category=category, budget_tnd=budget, top_k=top_k, gender=gender,
                                lang=lang, only_usable_by_m4=only_usable_by_m4)
    except ValidationError as exc:
        raise _invalid(exc) from None
    try:
        return _m6a(service).candidates(req)
    except M6AError as exc:
        raise P5ToolError(exc.code, exc.message, exc.status) from exc


def retrieve_market_candidates(query: str, category: Optional[str] = None, budget: Optional[float] = None,
                               top_k: int = 20, *, gender: Optional[str] = None, lang: Optional[str] = None,
                               only_usable_by_m4: bool = False,
                               service: Optional[M6AService] = None) -> list[ProductCandidate]:
    """Contrat Sprint 0 : produits candidats triés par pertinence (pas de verdict d'achat).
    ``category`` = slot (ex. "SHOES") ou article (ex. "Jackets") ; ``budget`` = plafond en TND."""
    return search_products(query, category, budget, top_k, gender=gender, lang=lang,
                           only_usable_by_m4=only_usable_by_m4, service=service).candidates


__all__ = ["P5ToolError", "recommend_outfits", "recommend", "retrieve_market_candidates", "search_products",
           "compute_outfit_potential", "outfit_gain"]
