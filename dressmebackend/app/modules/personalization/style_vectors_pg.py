"""Seven Eya/P2 style text vectors, but cached ONLY in DressMe PostgreSQL.

Prompts and normalization deliberately match Eya's original style_vectors.py.
Never match an image vector against a text vector from a different model revision.
"""
from __future__ import annotations

import logging
import os
from typing import Callable

import numpy as np
from psycopg.rows import dict_row

from app.modules.personalization.contracts import Style
from app.modules.personalization.services.user_modeling.vectors import unit_or_none

log = logging.getLogger(__name__)
MODEL_ID = 'Marqo/marqo-fashionSigLIP'
PROMPT = 'a photo of {} clothing'
STYLE_WORDS = {
    Style.CASUAL: 'casual everyday',
    Style.STREETWEAR: 'streetwear',
    Style.CLASSIC: 'classic timeless',
    Style.SPORTY: 'sporty athletic',
    Style.ELEGANT: 'elegant dressy',
    Style.BOHEMIAN: 'bohemian boho',
    Style.MINIMALIST: 'minimalist plain neutral',
}


def make_style_vectors(embed_text: Callable[[str], tuple], expected_dim: int = 768):
    """Eya's original algorithm: same prompts, same revision, unit vectors."""
    vectors, revisions = {}, set()
    for style in Style:
        vector, revision = embed_text(PROMPT.format(STYLE_WORDS[style]))
        vector = np.asarray(vector, dtype=float)
        if vector.shape != (expected_dim,) or not np.isfinite(vector).all():
            raise ValueError(f'Invalid vector for {style.value}: {vector.shape}')
        norm = float(np.linalg.norm(vector))
        if norm < 1e-9:
            raise ValueError(f'Zero vector for {style.value}')
        vectors[style] = vector / norm
        revisions.add(str(revision))
    if len(revisions) != 1:
        raise ValueError(f'FashionSigLIP text tower returned mixed revisions: {sorted(revisions)}')
    return vectors, revisions.pop()


def load_style_vectors(conn, expected_revision: str | None, *, embed_text=None):
    """Return (vectors, actual_revision, status).

    1) Prefer complete seven-vector sets already stored in PostgreSQL.
    2) Otherwise generate from P1 text tower, with EXACT revision checking.
    3) Never use disk JSON, SQLite, or guess a revision.

    For a new user with no items, an existing reference revision or a generated
    text-tower revision can bootstrap the quiz taste vector (cold start).
    """
    with conn.cursor(row_factory=dict_row) as cur:
        if expected_revision:
            cur.execute('''SELECT style_key, embedding, model_revision FROM style_reference_vectors
                           WHERE model_id=%s AND model_revision=%s''',
                        (MODEL_ID, expected_revision))
        else:
            cur.execute('''SELECT style_key, embedding, model_revision FROM style_reference_vectors
                           WHERE model_id=%s ORDER BY created_at DESC''', (MODEL_ID,))
        rows = cur.fetchall()
    by_revision = {}
    for row in rows:
        revision = str(row['model_revision'])
        v = np.asarray(row['embedding'], dtype=float)
        if v.shape == (768,) and np.isfinite(v).all():
            unit = unit_or_none(v)
            if unit is not None:
                by_revision.setdefault(revision, {})[row['style_key']] = unit
    for revision, vectors in by_revision.items():
        if all(s.value in vectors for s in Style):
            return {s: vectors[s.value] for s in Style}, revision, 'cached'

    if os.environ.get('DRESSME_STYLE_AUTO_EMBED', '1') == '0':
        return {}, expected_revision, 'disabled'
    try:
        if embed_text is None:
            from app.modules.perception import model_adapters
            embed_text = model_adapters.embed_text
        vectors, actual_revision = make_style_vectors(embed_text)
        if expected_revision and actual_revision != str(expected_revision):
            log.warning('P2 revision mismatch: items=%s, text=%s', expected_revision, actual_revision)
            return {}, expected_revision, 'revision_mismatch'
        for style, vector in vectors.items():
            # pgvector adapter (registered in get_connection) accepts numpy arrays.
            conn.execute('''INSERT INTO style_reference_vectors(model_id,model_revision,style_key,embedding)
                            VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
                         (MODEL_ID, actual_revision, style.value, vector.astype(np.float32)))
        return vectors, actual_revision, 'generated'
    except (ImportError, OSError, ValueError, RuntimeError, TypeError) as exc:
        log.warning('Style reference vectors unavailable: %s', exc)
        return {}, expected_revision, 'unavailable'
