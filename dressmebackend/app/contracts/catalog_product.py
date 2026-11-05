"""DressMe P3 : contrat public Product (marche tunisien, M0) v1.0.

Aucune requete reseau, aucun acces disque dans ce module.
Les champs embedding_idx / tags / colors sont remplis par P1 apres ingestion (merge B).
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

PRODUCT_SCHEMA_VERSION = "1.0"

ProductCategory = Literal["top", "bottom", "dress", "outerwear", "shoes", "accessory"]
PRODUCT_CATEGORIES: tuple[str, ...] = ("top", "bottom", "dress", "outerwear", "shoes", "accessory")


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


class Product(ContractModel):
    """Un produit vendu en ligne en Tunisie, prix normalise en TND."""

    schema_version: Literal["1.0"] = PRODUCT_SCHEMA_VERSION
    id: str = Field(min_length=1)            # md5(source + url)
    title: str = Field(min_length=1)
    brand: str | None = None
    price_tnd: float = Field(gt=0)
    url: str = Field(pattern=r"^https?://")
    image_url: str = Field(pattern=r"^https?://")
    category: ProductCategory
    availability: bool | None = None
    last_seen: AwareDatetime
    source: str = Field(min_length=1)        # site d'origine (annou, guyagang, mabrouk)
    is_stale: bool = False                   # produit disparu du site depuis > delai de grace
    # Remplis par P1 (merge B) : None tant que l'enrichissement n'a pas tourne.
    embedding_idx: int | None = Field(default=None, ge=0)   # ligne dans embeddings.npy
    tags: dict[str, Any] | None = None
    colors: list[str] | None = None


class ProductPage(ContractModel):
    items: list[Product]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
