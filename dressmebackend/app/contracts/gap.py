"""DressMe P3 : contrats GapAnalysis (M5, v2.0 : gaps par compatibilité M3) et PhysicalStore (Maps).

Aucune inference, aucun acces disque dans ce module.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.contracts.catalog_product import ProductCategory

GAP_SCHEMA_VERSION = "2.0"


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


class ProductSuggestion(ContractModel):
    """Produit du catalogue tunisien compatible avec une pièce (compatibilité M3 = probabilité calibrée)."""

    product_id: str
    title: str
    brand: str | None = None
    category: ProductCategory
    price_tnd: float = Field(gt=0)
    url: str
    image_url: str
    compatibility: float = Field(ge=0, le=1)
    style_match: float | None = Field(default=None, ge=0, le=1)  # Eya cosine01; None si indisponible
    ranking_score: float | None = Field(default=None, ge=0, le=1)  # combinaison compat+style


class ItemGap(ContractModel):
    """Une pièce de la garde-robe qui ne va avec (presque) aucune autre pièce : c'est un gap.

    Pour l'éliminer, on propose des produits du catalogue compatibles avec elle (`suggestions`)."""

    item_id: str
    category: ProductCategory
    n_wardrobe_partners: int = Field(ge=0)          # pièces de la garde-robe compatibles (>= compat_threshold)
    best_wardrobe_compat: float | None = None       # meilleure compatibilité trouvée dans la garde-robe
    best_wardrobe_item_id: str | None = None
    partner_categories: list[ProductCategory]       # catégories qui peuvent la compléter
    suggestions: list[ProductSuggestion] = Field(default_factory=list)
    resolved: bool                                   # au moins un produit compatible trouvé dans le catalogue
    reason: str


class WardrobeCoverageNotice(ContractModel):
    """Constat descriptif dans le Closet P1; pas un besoin d'achat."""

    code: Literal["no_top", "no_bottom", "no_long_pants", "no_shoes"]
    shop_category: Literal["TOP", "BOTTOM", "SHOES"]
    title: str
    description: str


class GapAnalysis(ContractModel):
    schema_version: Literal["2.0"] = GAP_SCHEMA_VERSION
    user_id: str
    generated_at: AwareDatetime
    compat_threshold: float = Field(ge=0, le=1)
    min_partners: int = Field(ge=1)
    budget_tnd: float | None = None
    compat_model_version: str
    n_items_checked: int = Field(ge=0)
    style_status: Literal["ready", "unavailable", "revision_mismatch"] = "unavailable"
    style_weight: float = Field(default=0.0, ge=0, le=1)
    ranking_method: str = "m3_compatibility_only"
    gaps: list[ItemGap]                              # triés : pièces les moins compatibles en premier
    wardrobe_coverage: list[WardrobeCoverageNotice] = Field(default_factory=list)  # independant de M3
    matched_item_ids: list[str] = Field(default_factory=list)       # pièces qui ont assez de partenaires
    items_without_vector: list[str] = Field(default_factory=list)   # pas de vecteur P1 : non évaluées
    # pièces dont la catégorie n'a pas pu être rapprochée des 6 catégories du catalogue
    ignored_item_ids: list[str] = Field(default_factory=list)


class CompletionSuggestions(ContractModel):
    """Réponse de GET /gaps/complete/{item_id} : produits du catalogue compatibles avec une pièce quelconque."""

    item_id: str
    category: ProductCategory
    n_wardrobe_partners: int = Field(ge=0)
    best_wardrobe_compat: float | None = None
    suggestions: list[ProductSuggestion]
    compat_model_version: str
    style_status: Literal["ready", "unavailable", "revision_mismatch"] = "unavailable"
    style_weight: float = Field(default=0.0, ge=0, le=1)

class PhysicalStore(ContractModel):
    """Boutique physique OSM. DressMe ne sait JAMAIS si un produit est en stock dans une boutique."""

    id: str
    name: str
    shop_type: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    has_name: bool = True
    is_fripe: bool = False
    retailer: str | None = None
    brand: str | None = None
    address: str | None = None
    city: str | None = None
    phone: str | None = None
    website: str | None = None
    opening_hours: str | None = None
    last_seen: datetime


class NearbyStore(PhysicalStore):
    distance_km: float = Field(ge=0)
