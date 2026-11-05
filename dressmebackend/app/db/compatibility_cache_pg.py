"""User-scoped PostgreSQL cache for M3 pair probabilities. No SQLite.

All queries are bound to an authenticated account UUID; vector fingerprints prevent
reuse after replacing the image or changing a model's embedding representation.
"""
from __future__ import annotations
from uuid import UUID
from app.db.database import get_connection
from app.modules.compatibility.pair_cache import canonical, signature


class PostgresPairCache:
    def __init__(self, user_id: UUID):
        self.user_id = user_id

    @staticmethod
    def _uuid(item_id: str):
        try:
            return UUID(str(item_id))
        except (ValueError, TypeError, AttributeError):
            # E.g. catalog-only product identifiers p3:123, not a user-owned item.
            return None

    def get(self, a, b, model: str, calibrator: str):
        x, y = canonical(a, b)
        xa, yb = self._uuid(x.item_id), self._uuid(y.item_id)
        if xa is None or yb is None:
            return None
        with get_connection() as conn:
            row = conn.execute("""SELECT logit,probability,vector_hash_a,vector_hash_b
                FROM m3_pair_compat_cache
                WHERE user_id=%s AND item_a=%s AND item_b=%s
                AND model_version=%s AND calibrator_version=%s""",
                (self.user_id, xa, yb, model, calibrator)).fetchone()
        if not row or (row[2], row[3]) != (signature(x), signature(y)):
            return None
        return (float(row[0]), float(row[1]))

    def put_many(self, rows):
        with get_connection() as conn:
            for a, b, model, cal, logit, probability in rows:
                x, y = canonical(a, b)
                xa, yb = self._uuid(x.item_id), self._uuid(y.item_id)
                if xa is None or yb is None:
                    continue
                # The user must own BOTH pieces, even if another module erroneously
                # passed an item from another account. No cross-user cache records.
                conn.execute("""INSERT INTO m3_pair_compat_cache
                    (user_id,item_a,item_b,model_version,calibrator_version,
                     vector_hash_a,vector_hash_b,logit,probability)
                    SELECT %s,%s,%s,%s,%s,%s,%s,%s,%s
                    WHERE EXISTS(SELECT 1 FROM wardrobe_items WHERE item_id=%s AND user_id=%s)
                      AND EXISTS(SELECT 1 FROM wardrobe_items WHERE item_id=%s AND user_id=%s)
                    ON CONFLICT (user_id,item_a,item_b,model_version,calibrator_version)
                    DO UPDATE SET vector_hash_a=EXCLUDED.vector_hash_a,
                    vector_hash_b=EXCLUDED.vector_hash_b,logit=EXCLUDED.logit,
                    probability=EXCLUDED.probability,updated_at=now()""",
                    (self.user_id,xa,yb,model,cal,signature(x),signature(y),
                     float(logit),float(probability), xa,self.user_id,yb,self.user_id))

    def forget(self, item_id):
        uid = self._uuid(item_id)
        if uid is None:
            return
        with get_connection() as conn:
            conn.execute("""DELETE FROM m3_pair_compat_cache
                WHERE user_id=%s AND (item_a=%s OR item_b=%s)
                  AND EXISTS(SELECT 1 FROM wardrobe_items WHERE item_id=%s AND user_id=%s)""",
                (self.user_id,uid,uid,uid,self.user_id))
