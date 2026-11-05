"""Modèle INTERNE de M5 (pas un contrat public) : la garde-robe réduite à ce dont M5 a besoin."""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.contracts.catalog_product import ProductCategory


class WardrobeItem(BaseModel):
    id: str
    category: ProductCategory
    colors: list[str] = Field(default_factory=list)
    seasons: list[str] = Field(default_factory=lambda: ["all"])
    wear_count: int = 0
