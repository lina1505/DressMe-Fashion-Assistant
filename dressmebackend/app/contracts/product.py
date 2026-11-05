"""Contrats publics M6A (P5) : recherche de produits candidats.

- M6A renvoie des CANDIDATS classés par pertinence ; jamais de verdict d'achat (P6).
- Un produit mock (``is_mock=True``) n'a jamais de lien d'achat : ``purchase_url`` vaut None.
- Champs alignés sur le Product du notebook (§12) et sur la normalisation M0 de l'architecture
  (id, title, brand, price_tnd, url, image_url, category, availability, last_seen).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from app.contracts.outfit import DataSource, Notice, OutfitContext   # mêmes structures pour M4 et M6A

CONTRACT_VERSION = "m6a-contract-1.0"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Gender = Literal["Men", "Women"]
Lang = Literal["fr", "ar", "en"]


class CandidatesRequest(_Strict):
    query: str = Field(min_length=1, max_length=300)
    category: Optional[str] = Field(default=None, max_length=60)   # slot (ex. SHOES) ou article (ex. Jackets)
    budget_tnd: Optional[float] = Field(default=None, gt=0, le=100_000)
    gender: Optional[Gender] = None                                 # 'Unisex' toujours conservé
    top_k: int = Field(default=20, ge=1, le=50)
    lang: Optional[Lang] = None                                     # None = détection automatique
    only_usable_by_m4: bool = False                                 # slot + saison connus
    context: Optional[OutfitContext] = None                         # garde seulement les produits autorisés par
                                                                    # les règles d'occasion / météo de M4
    colour: Optional[str] = Field(default=None, max_length=40)      # ex. "white", "blanc" ; sinon couleur lue
    colour_from_query: bool = True                                  # dans la requête (« white sneakers »)


class ProductCandidate(_Strict):
    product_id: str = Field(min_length=1)
    title: str
    brand: Optional[str] = None
    article: str
    category_source: str
    slot: Optional[str] = None            # None : hors taxonomie de slots M4
    colour: str
    usage: str
    gender: str
    season: Optional[str] = None
    price_tnd: float = Field(ge=0)
    currency: Literal["TND"] = "TND"
    retailer: str
    in_stock: bool
    stale: bool
    last_seen: str
    retrieval_score: float = Field(ge=-1.0, le=1.0)   # cosinus requête / produit
    usable_by_m4: bool
    is_mock: bool
    purchase_url: Optional[HttpUrl] = None
    image_url: Optional[HttpUrl] = None

    @model_validator(mode="after")
    def _no_fake_purchase_link(self):
        if self.is_mock and (self.purchase_url is not None or self.image_url is not None):
            raise ValueError("un produit mock ne doit exposer ni lien d'achat ni image externe")
        return self


class EmbeddingInfo(_Strict):
    model_id: str
    revision: str
    dim: int
    dtype: str


class CatalogValidation(_Strict):
    ok: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CatalogStatus(_Strict):
    contract_version: str = CONTRACT_VERSION
    loaded: bool
    is_mock: Optional[bool] = None
    source: Optional[str] = None
    provider: Optional[str] = None
    n_products: int = Field(default=0, ge=0)
    n_available: int = Field(default=0, ge=0)
    n_usable_by_m4: int = Field(default=0, ge=0)
    slot_counts: dict[str, int] = Field(default_factory=dict)
    embedding: Optional[EmbeddingInfo] = None
    validation: CatalogValidation
    limitations: list[str] = Field(default_factory=list)
    loaded_at: Optional[datetime] = None


class CandidatesResponse(_Strict):
    contract_version: str = CONTRACT_VERSION
    retrieval_version: str
    query_original: str
    query_used: str
    lang_detected: Lang
    translation_applied: bool
    filters: dict[str, object]
    candidates: list[ProductCandidate]
    n_after_filters: int = Field(ge=0)
    warnings: list[Notice] = Field(default_factory=list)
    data_sources: dict[str, DataSource]

    @model_validator(mode="after")
    def _sorted(self):
        s = [c.retrieval_score for c in self.candidates]
        if s != sorted(s, reverse=True):
            raise ValueError("candidats non triés par score décroissant")
        return self
