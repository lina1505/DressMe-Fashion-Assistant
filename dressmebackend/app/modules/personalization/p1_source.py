"""Lecture des pièces d'un utilisateur chez P1 (PostgreSQL) : identifiants, catégorie, attributs, embedding 768.

Même schéma que `app/db/wardrobe_repository.py` (tables wardrobe_items + item_embeddings), lecture seule, filtrée par user_id.
`get_connection` est injectable : les tests n'ont pas besoin de base.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional
from uuid import UUID

import numpy as np

MODEL_ID = "Marqo/marqo-fashionSigLIP"


@dataclass(frozen=True)
class P1Row:
    item_id: str
    category: str
    attributes: dict
    needs_review: bool
    review_reasons: list
    model_revision: str
    embedding: np.ndarray


def load_rows(user_id: UUID, prefer_revision: Optional[str] = None,
              get_connection: Optional[Callable] = None) -> list[P1Row]:
    """Toutes les pièces de l'utilisateur ayant un embedding FashionSigLIP, de la plus ancienne à la plus récente.
    Si une pièce a plusieurs embeddings, celui de `prefer_revision` est choisi en priorité."""
    if get_connection is None:
        from app.db.database import get_connection                  # backend de P1
    from psycopg.rows import dict_row
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """SELECT * FROM (
                     SELECT DISTINCT ON (wi.item_id) wi.item_id, wi.category, wi.attributes, wi.needs_review,
                            wi.review_reasons, wi.created_at, ie.model_revision, ie.embedding
                     FROM wardrobe_items wi JOIN item_embeddings ie ON ie.item_id = wi.item_id
                     WHERE wi.user_id = %s AND ie.model_id = %s
                     ORDER BY wi.item_id, (ie.model_revision = %s) DESC, ie.created_at DESC
                   ) t ORDER BY created_at, item_id""",
                (user_id, MODEL_ID, prefer_revision or ""))
            rows = cur.fetchall()
    return [P1Row(str(r["item_id"]), str(r["category"]), dict(r["attributes"] or {}), bool(r["needs_review"]),
                  list(r["review_reasons"] or []), str(r["model_revision"]),
                  np.asarray(r["embedding"], dtype=float)) for r in rows]
