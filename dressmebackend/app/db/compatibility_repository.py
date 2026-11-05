"""Accès en lecture aux vecteurs pour M3. Toujours filtré par l'utilisateur authentifié."""
from __future__ import annotations
from uuid import UUID

import numpy as np

from psycopg.rows import dict_row

from app.db.database import get_connection


def get_vector_by_embedding(user_id: UUID, embedding_id: UUID) -> list[float] | None:
    """Vecteur 768-d référencé par ItemRepresentation.embedding.embedding_id, seulement s'il appartient à user_id."""
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT ie.embedding FROM item_embeddings ie
                           JOIN wardrobe_items wi USING(item_id)
                           WHERE wi.user_id=%s AND ie.embedding_id=%s''', (user_id, embedding_id))
            row = cur.fetchone()
    return None if row is None else row['embedding'].tolist()


def get_user_vectors(user_id: UUID) -> dict[str, np.ndarray]:
    """item_id -> vecteur de chaque pièce de user_id (style personnel provisoire de M3 : centroïde de la garde-robe)."""
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute('''SELECT wi.item_id, ie.embedding FROM wardrobe_items wi
                           JOIN item_embeddings ie ON ie.item_id = wi.item_id
                           WHERE wi.user_id=%s''', (user_id,))
            rows = cur.fetchall()
    return {str(r['item_id']): np.asarray(r['embedding'], dtype=np.float32) for r in rows}
