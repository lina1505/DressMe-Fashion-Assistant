"""Contrat HTTP du chat avec Cher : POST /api/chat/message, DELETE /api/chat/session/{id}.

Les cartes sont construites par le CODE à partir des résultats d'outils (jamais écrites par le LLM) : ce que la carte
affiche (prix, verdict, pièces du Closet) est donc exactement ce que le backend a calculé.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field


class ChatMessageRequest(BaseModel):
    session_id: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{8,64}$")
    text: str = Field("", max_length=2000)
    image_b64: Optional[str] = Field(None, max_length=12_000_000)      # photo d'une pièce vue en magasin (jamais enregistrée)
    # pas de user_id : il vient du cookie de session (require_user)


class Piece(BaseModel):
    source: Literal["closet", "market"]
    label: str
    category: Optional[str] = None
    item_id: Optional[str] = None            # pièce du Closet -> vignette via itemImageUrl(item_id)
    product_id: Optional[str] = None
    price_tnd: Optional[float] = None
    image_url: str = ""


class OutfitCard(BaseModel):
    type: Literal["outfit"] = "outfit"
    outfit_id: str
    title: str
    score_pct: int
    pieces: list[Piece]
    uses_new_piece: bool = False
    mirror_item_ids: list[str] = []          # pièces du Closet, pour ouvrir My Mirror
    context: dict = {}
    occasion: Optional[str] = None           # occasion demandée (work, party...)
    occasion_verified: Optional[bool] = None # True : M4/P5 a filtré sur l'occasion ; False : tenue « du quotidien » non vérifiée


class ProductCard(BaseModel):
    type: Literal["product"] = "product"
    product_id: str
    title: str
    brand: str = ""
    price_tnd: float
    category: str
    image_url: str = ""
    url: str = ""
    verdict: str
    score_pct: int
    reasons: list[str] = []
    degraded_signals: list[str] = []


class VerdictCard(BaseModel):
    type: Literal["verdict"] = "verdict"
    source: Literal["catalog", "photo", "link"]
    product_id: Optional[str] = None         # seulement pour un produit du catalogue (page complète /should-i-buy?product=)
    title: str
    price_tnd: float
    image_url: str = ""
    url: str = ""
    price_note: Optional[str] = None
    verdict: str
    score_pct: int
    reasons: list[str] = []
    rules_triggered: list[str] = []
    degraded_signals: list[str] = []
    features: dict = {}


class GapsCard(BaseModel):
    type: Literal["gaps"] = "gaps"
    isolated: list[dict] = []
    coverage: list[str] = []
    suggested_categories: list[str] = []
    missing_for_occasion: Optional[dict] = None
    suggestions: list[ProductCard] = []


class BundleCard(BaseModel):
    type: Literal["bundle"] = "bundle"
    items: list[ProductCard]
    total_tnd: float
    max_budget: float


Card = Annotated[Union[OutfitCard, ProductCard, VerdictCard, GapsCard, BundleCard], Field(discriminator="type")]


class ChatMessageResponse(BaseModel):
    request_id: str
    session_id: str
    answer: str
    route: Literal["agent", "agent_ask", "agent_error"]
    cards: list[Card] = []
    suggestions: list[str] = []
    assumptions: list[str] = []
    language: Optional[Literal["en", "fr", "ar"]] = None   # langue de la réponse (sert à choisir la voix de Cher)
    debug: Optional[dict] = None             # seulement avec ASSISTANT_DEBUG_TRACE=1


class TranscribeResponse(BaseModel):
    text: str                                # "" si aucune parole n'a été reconnue
    language: Optional[Literal["en", "fr", "ar"]] = None


class FeedbackRequest(BaseModel):
    request_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]{6,64}$")
    rating: Literal["up", "down"]
    comment: str = Field("", max_length=300)


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    language: Optional[Literal["en", "fr", "ar"]] = None    # absent -> détecté à partir du texte


class ChatError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message
