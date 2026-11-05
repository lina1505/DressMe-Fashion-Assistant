"""Cache of M3 Siamese pair scores. PostgreSQL is injected in real user sessions.

Offline use (not user-facing) uses an in-process, non-persistent cache, never SQLite.
Cache keys include normalized input vector fingerprints, so replacing an image re-scores it.
"""
from __future__ import annotations
from hashlib import sha256
from threading import RLock


def signature(item) -> str:
    return sha256(item.embedding.astype('<f4', copy=False).tobytes()).hexdigest()


def canonical(a, b):
    return (a, b) if a.item_id < b.item_id else (b, a)


class MemoryPairCache:
    def __init__(self):
        self._lock = RLock()
        self._rows = {}

    def get(self, a, b, model, calibrator):
        x, y = canonical(a, b)
        key = (x.item_id, y.item_id, model, calibrator)
        with self._lock:
            saved = self._rows.get(key)
        if saved is None or saved[:2] != (signature(x), signature(y)):
            return None
        return saved[2:]

    def put_many(self, rows):
        with self._lock:
            for a, b, model, cal, logit, probability in rows:
                x, y = canonical(a, b)
                key = (x.item_id, y.item_id, model, cal)
                self._rows[key] = (signature(x), signature(y), float(logit), float(probability))

    def forget(self, item_id):
        iid = str(item_id)
        with self._lock:
            for key in [k for k in self._rows if iid in k[:2]]:
                del self._rows[key]
