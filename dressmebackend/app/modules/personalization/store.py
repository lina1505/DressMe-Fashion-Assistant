"""Stockage P2 pour le backend : SQLite (fichier `P2_DB_PATH`), séparé de la base PostgreSQL de P1.

P2 stocke seulement ce qu'il est seul à connaître : le quiz (donc le prior), les ports, les avis
j'aime / je n'aime pas. Les VÊTEMENTS et leurs embeddings restent chez P1 : ici, une pièce n'est
qu'un identifiant (l'UUID de P1, sous forme de texte).

Les tables sont celles de `db.py` (les mêmes que `UserModelingService`) : les deux classes peuvent
lire la même base. Une connexion est ouverte à chaque appel (SQLite est léger) : aucun problème de
threads avec FastAPI.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Callable, Iterator, Optional, Sequence

import numpy as np

from .config import Settings, settings as default_settings
from .contracts import QuizAnswers
from .db import connect, init_db
from .services.user_modeling.prior import compute_prior_from_quiz
from .services.user_modeling.sources import StyleEmbedder
from .services.user_modeling.vectors import as_array


def _require_aware(at: datetime) -> datetime:
    if at.tzinfo is None:
        raise ValueError("date sans fuseau horaire : utilise un datetime « aware » (ex. datetime.now(timezone.utc))")
    return at


class P2Store:
    def __init__(self, path: Optional[str] = None, cfg: Settings = default_settings,
                 clock: Optional[Callable[[], datetime]] = None):
        self.path = path or cfg.db_path
        self.cfg = cfg
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        with self._open() as conn:
            init_db(conn)

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.path)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_user(self, conn: sqlite3.Connection, user_id: str) -> None:
        conn.execute("INSERT OR IGNORE INTO users(user_id, created_at) VALUES (?, ?)",
                     (user_id, self.clock().isoformat()))

    # ------------------------------------------------------------------ quiz
    def save_quiz(self, user_id: str, quiz: QuizAnswers, embedder: StyleEmbedder) -> np.ndarray:
        """Enregistre le quiz et son prior (créé la première fois, remplacé si le quiz est refait).
        `embedder` doit donner les vecteurs texte des styles DANS L'ESPACE de P1 (même modèle que les vêtements)."""
        prior = compute_prior_from_quiz(quiz, embedder, self.cfg)
        with self._open() as conn:
            self._ensure_user(conn, user_id)
            conn.execute("UPDATE users SET quiz_json=?, prior_vector=? WHERE user_id=?",
                         (quiz.model_dump_json(), json.dumps(prior.tolist()), user_id))
        return prior

    def prior(self, user_id: str) -> Optional[np.ndarray]:
        with self._open() as conn:
            row = conn.execute("SELECT prior_vector FROM users WHERE user_id=?", (user_id,)).fetchone()
        return None if row is None or row["prior_vector"] is None else as_array(json.loads(row["prior_vector"]))

    def quiz(self, user_id: str) -> Optional[QuizAnswers]:
        with self._open() as conn:
            row = conn.execute("SELECT quiz_json FROM users WHERE user_id=?", (user_id,)).fetchone()
        return None if row is None or row["quiz_json"] is None else QuizAnswers.model_validate_json(row["quiz_json"])

    # ------------------------------------------------------------------ ports
    def wears(self, user_id: str, item_ids: Sequence[str]) -> dict[str, int]:
        """Ports par pièce (0 si aucune ligne). Une seule requête, quelle que soit la taille de la garde-robe."""
        ids = list(dict.fromkeys(item_ids))
        out = {i: 0 for i in ids}
        if not ids:
            return out
        with self._open() as conn:
            marks = ",".join("?" * len(ids))
            for r in conn.execute(
                f"SELECT item_id, wears FROM wardrobe_items WHERE user_id=? AND item_id IN ({marks})", (user_id, *ids)
            ):
                out[r["item_id"]] = r["wears"]
        return out

    def add_wear(self, user_id: str, item_id: str, times: int = 1) -> None:
        """+times ports pour une pièce. L'appartenance à la garde-robe est vérifiée par P1, pas ici."""
        if times < 1:
            raise ValueError("times doit être >= 1")
        with self._open() as conn:
            self._ensure_user(conn, user_id)
            self._bump(conn, user_id, item_id, times)

    def record_outfit_wear(self, user_id: str, item_ids: Sequence[str], at: Optional[datetime] = None) -> None:
        """Une tenue portée une fois = +1 port pour CHAQUE pièce (tout ou rien : une seule transaction)."""
        ids = list(item_ids)
        if len(set(ids)) != len(ids) or len(ids) < 2:
            raise ValueError("une tenue = au moins 2 pièces, sans doublon")
        when = _require_aware(at or self.clock()).isoformat()
        with self._open() as conn:
            self._ensure_user(conn, user_id)
            for i in ids:
                self._bump(conn, user_id, i, 1)
            conn.execute("INSERT INTO outfit_wears(user_id, item_ids, worn_at) VALUES (?,?,?)",
                         (user_id, json.dumps(ids), when))

    def _bump(self, conn: sqlite3.Connection, user_id: str, item_id: str, times: int) -> None:
        conn.execute(
            "INSERT INTO wardrobe_items(user_id, item_id, wears, added_at) VALUES (?,?,?,?) "
            "ON CONFLICT(user_id, item_id) DO UPDATE SET wears = wears + excluded.wears",
            (user_id, item_id, times, self.clock().isoformat()))

    # ------------------------------------------------------------------ j'aime / je n'aime pas
    def record_item_feedback(self, user_id: str, item_id: str, liked: bool, at: Optional[datetime] = None) -> None:
        when = _require_aware(at or self.clock()).isoformat()
        with self._open() as conn:
            self._ensure_user(conn, user_id)
            conn.execute("INSERT INTO feedback_item(user_id, item_id, liked, created_at) VALUES (?,?,?,?)",
                         (user_id, item_id, int(liked), when))

    def record_outfit_feedback(self, user_id: str, item_ids: Sequence[str], liked: bool,
                               at: Optional[datetime] = None) -> None:
        """Stocké pour P6 ; sans effet sur le goût (on ne sait pas quelle pièce a plu)."""
        ids = list(item_ids)
        if len(set(ids)) < 2:
            raise ValueError("une tenue contient au moins 2 pièces différentes")
        when = _require_aware(at or self.clock()).isoformat()
        with self._open() as conn:
            self._ensure_user(conn, user_id)
            conn.execute("INSERT INTO feedback_outfit(user_id, item_ids, liked, created_at) VALUES (?,?,?,?)",
                         (user_id, json.dumps(ids), int(liked), when))

    def latest_item_feedback(self, user_id: str) -> list[tuple[str, bool, datetime]]:
        """(item_id, liked, date) avec UN SEUL avis par pièce : le plus récent (même règle que UserModelingService)."""
        with self._open() as conn:
            rows = conn.execute("SELECT id, item_id, liked, created_at FROM feedback_item WHERE user_id=?",
                                (user_id,)).fetchall()
        best: dict[str, tuple[datetime, int, bool]] = {}
        for r in rows:
            when = datetime.fromisoformat(r["created_at"])
            if r["item_id"] not in best or (when, r["id"]) > best[r["item_id"]][:2]:
                best[r["item_id"]] = (when, r["id"], bool(r["liked"]))
        return sorted(((i, liked, when) for i, (when, _, liked) in best.items()), key=lambda x: x[0])
