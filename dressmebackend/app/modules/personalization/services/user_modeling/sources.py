"""Sources de données INTERCHANGEABLES : le point qui rend le merge A possible.

P2 ne sait pas d'où viennent les embeddings. Il demande à une « source » :
- ItemSource      : donne un ItemRepresentation à partir d'un item_id
- StyleEmbedder   : donne l'embedding texte d'un style (text tower)

Les implémentations réelles sont dans p1_import.py (P1ItemSource, P1StyleEmbedder) : elles lisent les
articles et les embeddings de P1. Aucune donnée fictive dans ce paquet.
"""
from __future__ import annotations

from typing import Protocol

from app.modules.personalization.contracts import ItemRepresentation, Style


class ItemSource(Protocol):
    def get_item(self, item_id: str) -> ItemRepresentation:
        """Lève KeyError si l'item est inconnu."""
        ...


class StyleEmbedder(Protocol):
    def embed_style(self, style: Style) -> list[float]: ...
