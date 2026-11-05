"""Read only the authenticated user's P1 wardrobe, P1 embeddings and REAL wear history.

P2 never owns a second wardrobe/like/wear table. Deleted pieces cannot affect taste.
One common image/text model revision is used per computation; no mixed spaces.
"""
from __future__ import annotations

import os
from collections import Counter
from psycopg.rows import dict_row

from app.modules.personalization.style_vectors_pg import MODEL_ID


def rows(conn, statement, args=()):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(statement, args)
        return cur.fetchall()


def wardrobe_snapshot(conn, user_id):
    raw = rows(conn, '''SELECT wi.item_id, wi.category, wi.master_category, wi.family,
                        wi.attributes, wi.created_at, ie.model_revision, ie.embedding,
                        ie.created_at AS embedding_created_at
                        FROM wardrobe_items wi
                        LEFT JOIN item_embeddings ie ON ie.item_id=wi.item_id AND ie.model_id=%s
                        WHERE wi.user_id=%s ORDER BY wi.created_at, ie.created_at DESC''',
               (MODEL_ID, user_id))
    # The most represented revision is the largest consistent slice of the user wardrobe;
    # when explicitly pinned by P1, prefer that revision only if it exists for this user.
    counts = Counter((str(r['item_id']), str(r['model_revision']))
                     for r in raw if r['embedding'] is not None)
    coverage = Counter()
    for _, rev in counts:
        coverage[rev] += 1
    preferred = os.environ.get('P1_SIGLIP_REVISION', '').strip()
    revision = preferred if preferred and coverage[preferred] else (
        sorted(coverage, key=lambda rev: (-coverage[rev], rev))[0] if coverage else None)
    chosen = {}
    for r in raw:
        item_id = str(r['item_id'])
        if item_id not in chosen:
            chosen[item_id] = {**r, 'embedding': None, 'model_revision': None}
        if revision and r['model_revision'] == revision and r['embedding'] is not None and chosen[item_id]['embedding'] is None:
            chosen[item_id] = r
    # Even 1 item in a saved outfit (onepiece) counts exactly once per wear event.
    wear_rows = rows(conn, '''SELECT oi.original_item_id AS item_id, count(*)::int AS wears
                           FROM outfit_wear_events w
                           JOIN outfits o ON o.outfit_id=w.outfit_id
                           JOIN outfit_items oi ON oi.outfit_id=o.outfit_id
                           WHERE o.user_id=%s GROUP BY oi.original_item_id''', (user_id,))
    wears = {str(r['item_id']): int(r['wears']) for r in wear_rows}
    return list(chosen.values()), wears, revision


def favorite_outfits(conn, user_id):
    return rows(conn, '''SELECT o.outfit_id, o.name, o.favorited_at, o.created_at,
                       array_agg(oi.original_item_id ORDER BY oi.slot) AS item_ids
                       FROM outfits o JOIN outfit_items oi ON oi.outfit_id=o.outfit_id
                       WHERE o.user_id=%s AND o.is_favorite=true
                       GROUP BY o.outfit_id ORDER BY o.created_at DESC''', (user_id,))


def count_outfit_wears(conn, user_id):
    return rows(conn, '''SELECT count(*)::int AS n FROM outfit_wear_events w
                         JOIN outfits o ON o.outfit_id=w.outfit_id WHERE o.user_id=%s''', (user_id,))[0]['n']
