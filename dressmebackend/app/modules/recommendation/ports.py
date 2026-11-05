"""Ports (interfaces) entre P5 et les autres modules.

Le moteur M4 et le service M6A ne dépendent QUE de ces interfaces. Chaque port a :
- une implémentation actuelle (mock étiqueté, ou module réel pour P1) ;
- un propriétaire futur (P2, P3, P4) qui fournira l'implémentation réelle ;
- un test de contrat (tests/test_m4_ports_contract.py) que toute implémentation doit passer.

Remplacer un mock = écrire une classe qui respecte le port + changer UNE valeur de config_m4.
Le moteur, les routes et les contrats API ne changent pas.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Mapping, Optional, Protocol, Sequence, runtime_checkable
from uuid import UUID

import numpy as np

from app.modules.recommendation.catalog import Catalog, EmbeddingSpace

ProviderKind = Literal["real", "mock", "rules"]
Context = Mapping[str, Any]          # {"occasion": str, "temp_c": float, "precip_mm": float}


@dataclass(frozen=True)
class ProviderInfo:
    """Identité d'une implémentation ; alimente automatiquement ``data_sources`` des réponses."""
    name: str
    kind: ProviderKind
    version: str
    owner: str                       # P1..P6 : qui possède / remplacera cette brique
    note: str = ""


# ---------------------------------------------------------------------------
# P1 : garde-robe (déjà réel)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class P1ItemRecord:
    """Une pièce P1 telle que stockée (wardrobe_items + item_embeddings), filtrée par user_id."""
    item_id: UUID
    upload_kind: str
    family: str
    category: str
    master_category: Optional[str]
    subcategory: Optional[str]
    attributes: Mapping[str, Any]
    prediction_metadata: Mapping[str, Any]
    needs_review: bool
    review_reasons: tuple[str, ...]
    created_at: Optional[datetime]
    embedding: Optional[np.ndarray]           # None : pièce sans embedding (signalée, jamais inventée)
    embedding_model_id: Optional[str]
    embedding_revision: Optional[str]
    embedding_normalized: Optional[bool]
    embedding_scope: Optional[str]


@runtime_checkable
class WardrobeProvider(Protocol):
    info: ProviderInfo

    def load_wardrobe(self, user_id: UUID) -> list[P1ItemRecord]:
        """Pièces de CET utilisateur uniquement, ordre déterministe (created_at DESC, item_id)."""
        ...


# ---------------------------------------------------------------------------
# P2 : profil utilisateur
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class UserProfileM4:
    user_id: UUID
    taste_vector: np.ndarray          # normalisé L2, dans ``embedding_space``
    embedding_space: EmbeddingSpace
    info: ProviderInfo
    gender: Optional[str] = None


@runtime_checkable
class ProfileProvider(Protocol):
    info: ProviderInfo

    def get_profile(self, user_id: UUID, catalog: Catalog, wardrobe: Sequence[int]) -> UserProfileM4:
        """``wardrobe`` = indices du catalogue appartenant à l'utilisateur."""
        ...


# ---------------------------------------------------------------------------
# P2 : règles de contexte (occasion / météo)
# ---------------------------------------------------------------------------
@runtime_checkable
class ContextRules(Protocol):
    info: ProviderInfo

    def is_rainy(self, ctx: Context) -> bool: ...

    def item_allowed(self, catalog: Catalog, i: int, ctx: Context) -> bool:
        """Contraintes DURES (occasion + météo) pour la pièce d'indice i."""
        ...

    def item_context_score(self, catalog: Catalog, i: int, ctx: Context) -> float:
        """Score de contexte SOUPLE dans [0, 1]."""
        ...


# ---------------------------------------------------------------------------
# P2 (M3) : compatibilité — implémentation réelle : app.modules.compatibility.m4_provider.M3Compatibility
# ---------------------------------------------------------------------------
@runtime_checkable
class CompatibilityProvider(Protocol):
    info: ProviderInfo                # info.version = compat_model_version (clé de calibration, D9)

    def score_pairs(self, catalog: Catalog, pairs: Sequence[tuple[int, int]]) -> list[float]:
        """Un score dans [0, 1] par paire (i, j) ; symétrique ; déterministe."""
        ...


# ---------------------------------------------------------------------------
# P3 : index produits (M6A)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ProductRecord:
    product_id: str                   # identifiant public (ex. "mock:10035688")
    title: str
    article: str
    slot: Optional[str]
    colour: str
    usage: str
    gender: str
    season: Optional[str]
    price_tnd: float
    retailer: str
    in_stock: bool
    stale: bool
    category_source: str
    last_seen: str
    is_mock: bool
    url: Optional[str] = None         # jamais exposé comme lien d'achat si is_mock
    image_url: Optional[str] = None
    brand: Optional[str] = None
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProductIndex:
    products: tuple[ProductRecord, ...]
    embeddings: np.ndarray            # (n, dim), ligne k = products[k]
    embedding_space: EmbeddingSpace
    info: ProviderInfo
    manifest: Mapping[str, Any]


@runtime_checkable
class ProductIndexProvider(Protocol):
    info: ProviderInfo

    def load(self) -> ProductIndex: ...


# ---------------------------------------------------------------------------
# M6A : encodeur de requêtes et traduction (P1 : model_adapters)
# ---------------------------------------------------------------------------
@runtime_checkable
class QueryEncoder(Protocol):
    info: ProviderInfo

    def encode_text(self, text: str) -> tuple[np.ndarray, EmbeddingSpace]: ...


@runtime_checkable
class Translator(Protocol):
    info: ProviderInfo

    def to_english(self, text: str, lang: str) -> str: ...
