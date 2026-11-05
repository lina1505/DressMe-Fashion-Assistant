"""UserModelingService : assemble les calculs purs et la base SQLite.

Fonctions du document (section M1) : create_user_profile, compute_taste_vector,
compute_style_match. Plus de quoi gérer la garde-robe (ajouter une pièce, enregistrer un port).

Le taste vector est un CACHE recalculable (table user_vectors) :
- invalidé quand la garde-robe change (ajout, port) ;
- invalidé quand model_version change (si P1 change de backbone, les vieux vecteurs sont faux).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Callable, Optional, Sequence

import numpy as np

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import ItemRepresentation, QuizAnswers, UserPreferences, UserProfile, WardrobeEntry

from .feedback import FeedbackEvent, apply_feedback
from .prior import compute_prior_from_quiz
from .quiz import build_preferences
from .sources import ItemSource, StyleEmbedder
from .style_match import style_match
from .taste_vector import blend, wardrobe_centroid
from .vectors import as_array


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class UserModelingService:
    def __init__(
        self,
        conn: sqlite3.Connection,
        item_source: ItemSource,
        style_embedder: StyleEmbedder,
        cfg: Settings = default_settings,
        clock: Optional[Callable[[], datetime]] = None,
    ):
        self.clock = clock or (lambda: datetime.now(timezone.utc))   # injectable : tests et simulations déterministes
        self.conn = conn
        self.items = item_source
        self.embedder = style_embedder
        self.cfg = cfg

    # ------------------------------------------------------------------ profil
    def create_user_profile(self, user_id: str, quiz: QuizAnswers) -> UserProfile:
        """Crée l'utilisateur à partir du quiz : le prior p devient son premier taste vector."""
        if self._user_row(user_id) is not None:
            raise ValueError(f"l'utilisateur {user_id!r} existe déjà")
        prior = compute_prior_from_quiz(quiz, self.embedder, self.cfg)
        with self.conn:
            self.conn.execute(
                "INSERT INTO users(user_id, quiz_json, prior_vector, created_at) VALUES (?,?,?,?)",
                (user_id, quiz.model_dump_json(), json.dumps(prior.tolist()), self._ts()),
            )
        return self.compute_taste_vector(user_id)

    def retake_quiz(self, user_id: str, quiz: QuizAnswers) -> UserProfile:
        """L'utilisateur refait le quiz : nouveau prior, taste vector recalculé.
        La garde-robe et l'historique ne changent pas."""
        self._require_user(user_id)
        prior = compute_prior_from_quiz(quiz, self.embedder, self.cfg)
        with self.conn:
            self.conn.execute(
                "UPDATE users SET quiz_json=?, prior_vector=? WHERE user_id=?",
                (quiz.model_dump_json(), json.dumps(prior.tolist()), user_id),
            )
        return self.compute_taste_vector(user_id)

    def get_user_preferences(self, user_id: str) -> UserPreferences:
        """Couleurs, pièces exclues, poids des occasions, budget : tout ce que le quiz donne hors du vecteur."""
        row = self._require_user(user_id)
        quiz = None if row["quiz_json"] is None else QuizAnswers.model_validate_json(row["quiz_json"])
        return build_preferences(user_id, quiz)

    def compute_taste_vector(self, user_id: str) -> UserProfile:
        """Recalcule t = norm(alpha*p + (1-alpha)*c) à partir de l'état actuel et met le cache à jour."""
        row = self._require_user(user_id)
        prior = None if row["prior_vector"] is None else as_array(json.loads(row["prior_vector"]))
        entries = self.get_wardrobe(user_id)
        self._check_model_versions(entries)

        centroid = wardrobe_centroid(entries, self.cfg.wear_weight_base)
        taste, alpha = blend(prior, centroid, len(entries), self.cfg.prior_k)
        taste = apply_feedback(
            taste, self._feedback_events(user_id), self.cfg.rocchio_a, self.cfg.rocchio_b, self.cfg.rocchio_g,
            self.cfg.feedback_k, self.cfg.feedback_half_life_days,
        )

        updated = self._ts()
        with self.conn:
            if taste is None:
                self.conn.execute("DELETE FROM user_vectors WHERE user_id=?", (user_id,))
            else:
                self.conn.execute(
                    "INSERT INTO user_vectors(user_id, model_version, wardrobe_size, prior_weight, taste_vector, updated_at)"
                    " VALUES (?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET model_version=excluded.model_version,"
                    " wardrobe_size=excluded.wardrobe_size, prior_weight=excluded.prior_weight,"
                    " taste_vector=excluded.taste_vector, updated_at=excluded.updated_at",
                    (user_id, self.cfg.model_version, len(entries), alpha, json.dumps(taste.tolist()), updated),
                )
        return self._build_profile(row, taste, alpha, len(entries), updated)

    def get_user_profile(self, user_id: str) -> UserProfile:
        """Profil depuis le cache s'il est valide, sinon recalcul."""
        row = self._require_user(user_id)
        cached = self.conn.execute("SELECT * FROM user_vectors WHERE user_id=?", (user_id,)).fetchone()
        n = self._wardrobe_count(user_id)
        has_feedback = self.conn.execute("SELECT 1 FROM feedback_item WHERE user_id=? LIMIT 1", (user_id,)).fetchone()
        # Le poids d'un feedback dépend de la date du jour : avec du feedback, on recalcule (c'est peu coûteux).
        if cached and not has_feedback and cached["model_version"] == self.cfg.model_version and cached["wardrobe_size"] == n:
            return self._build_profile(
                row, as_array(json.loads(cached["taste_vector"])), cached["prior_weight"], n, cached["updated_at"]
            )
        return self.compute_taste_vector(user_id)

    # --------------------------------------------------------------- garde-robe
    def add_wardrobe_item(self, user_id: str, item_id: str, wears: int = 0) -> UserProfile:
        self._require_user(user_id)
        self.items.get_item(item_id)             # lève KeyError si inconnu
        if wears < 0:
            raise ValueError("ports négatifs")
        if self.conn.execute(
            "SELECT 1 FROM wardrobe_items WHERE user_id=? AND item_id=?", (user_id, item_id)
        ).fetchone():
            raise ValueError(f"{item_id!r} est déjà dans la garde-robe de {user_id!r} : utilise record_wear pour ajouter des ports")
        with self.conn:
            self.conn.execute(
                "INSERT INTO wardrobe_items(user_id, item_id, wears, added_at) VALUES (?,?,?,?)",
                (user_id, item_id, wears, self._ts()),
            )
        return self.compute_taste_vector(user_id)

    def record_wear(self, user_id: str, item_id: str, times: int = 1) -> UserProfile:
        """Un port de plus : change le poids de la pièce, donc le centroïde, donc le profil."""
        if times < 1:
            raise ValueError("times doit être >= 1")
        with self.conn:
            cur = self.conn.execute(
                "UPDATE wardrobe_items SET wears = wears + ? WHERE user_id=? AND item_id=?",
                (times, user_id, item_id),
            )
        if cur.rowcount == 0:
            raise KeyError(f"{item_id!r} n'est pas dans la garde-robe de {user_id!r}")
        return self.compute_taste_vector(user_id)

    def get_wardrobe(self, user_id: str) -> list[WardrobeEntry]:
        rows = self.conn.execute(
            "SELECT item_id, wears FROM wardrobe_items WHERE user_id=? ORDER BY added_at, item_id", (user_id,)
        ).fetchall()
        return [WardrobeEntry(item=self.items.get_item(r["item_id"]), wears=r["wears"]) for r in rows]

    # ---------------------------------------------------- feedback sur les PIÈCES
    def record_item_feedback(
        self, user_id: str, item_id: str, liked: bool, at: Optional[datetime] = None
    ) -> UserProfile:
        """J'aime / je n'aime pas une pièce (de la garde-robe OU du catalogue) : le goût bouge doucement.
        Pour une même pièce, seul le dernier avis compte."""
        self._require_user(user_id)
        self.items.get_item(item_id)                       # KeyError si inconnu
        when = (at or self.clock()).isoformat()
        with self.conn:
            self.conn.execute(
                "INSERT INTO feedback_item(user_id, item_id, liked, created_at) VALUES (?,?,?,?)",
                (user_id, item_id, int(liked), when),
            )
        return self.compute_taste_vector(user_id)

    def record_outfit_feedback(
        self, user_id: str, item_ids: Sequence[str], liked: bool, at: Optional[datetime] = None
    ) -> None:
        """J'aime / je n'aime pas une TENUE. Stocké pour P6 (qui classe des tenues) mais volontairement
        SANS effet sur le goût des pièces : on ne sait pas quelle pièce a plu ou déplu."""
        self._require_user(user_id)
        ids = list(item_ids)
        if len(set(ids)) < 2:
            raise ValueError("une tenue contient au moins 2 pièces différentes")
        for i in ids:
            self.items.get_item(i)
        with self.conn:
            self.conn.execute(
                "INSERT INTO feedback_outfit(user_id, item_ids, liked, created_at) VALUES (?,?,?,?)",
                (user_id, json.dumps(ids), int(liked), (at or self.clock()).isoformat()),
            )

    def record_outfit_wear(self, user_id: str, item_ids: Sequence[str], at: Optional[datetime] = None) -> UserProfile:
        """Une tenue portée une fois = +1 port pour CHAQUE pièce de la tenue (tout ou rien).
        Donc ports(pièce) = nombre de tenues portées qui la contiennent (+ éventuels ports isolés)."""
        self._require_user(user_id)
        ids = list(item_ids)
        if len(set(ids)) != len(ids) or len(ids) < 2:
            raise ValueError("une tenue = au moins 2 pièces, sans doublon")
        owned = {r["item_id"] for r in self.conn.execute("SELECT item_id FROM wardrobe_items WHERE user_id=?", (user_id,))}
        missing = [i for i in ids if i not in owned]
        if missing:
            raise KeyError(f"pièces absentes de la garde-robe de {user_id!r} : {missing}")
        with self.conn:
            for i in ids:
                self.conn.execute(
                    "UPDATE wardrobe_items SET wears = wears + 1 WHERE user_id=? AND item_id=?", (user_id, i)
                )
            self.conn.execute(
                "INSERT INTO outfit_wears(user_id, item_ids, worn_at) VALUES (?,?,?)",
                (user_id, json.dumps(ids), (at or self.clock()).isoformat()),
            )
        return self.compute_taste_vector(user_id)

    def outfit_wear_count(self, user_id: str) -> int:
        """Nombre de tenues portées enregistrées."""
        return self.conn.execute("SELECT COUNT(*) c FROM outfit_wears WHERE user_id=?", (user_id,)).fetchone()["c"]

    def feedback_counts(self, user_id: str) -> dict:
        """Avis actuels par pièce (dernier avis seulement) : {'likes': n, 'dislikes': m}."""
        latest = self._latest_item_feedback(user_id)
        return {"likes": sum(1 for _, liked, _ in latest if liked), "dislikes": sum(1 for _, liked, _ in latest if not liked)}

    # -------------------------------------------------------------- style match
    def compute_style_match(self, user_id: str, item: ItemRepresentation) -> float:
        """Score de 0 à 1 : à quel point `item` correspond au goût de l'utilisateur (-> StyleFit de P6)."""
        profile = self.get_user_profile(user_id)
        if profile.taste_vector is None:
            raise ValueError(f"l'utilisateur {user_id!r} n'a pas encore de profil de goût")
        if item.model_version != profile.model_version:
            raise ValueError(
                f"embedding de version {item.model_version!r}, profil en {profile.model_version!r} : à recalculer"
            )
        t, e = as_array(profile.taste_vector), as_array(item.embedding)
        reference = None
        if self.cfg.style_match_mode == "percentile":
            reference = [as_array(w.item.embedding) for w in self.get_wardrobe(user_id)]
        return style_match(t, e, self.cfg.style_match_mode, reference)

    # ------------------------------------------------------------------ interne
    def _latest_item_feedback(self, user_id: str) -> list[tuple[str, bool, datetime]]:
        """(item_id, liked, date) en gardant UN SEUL avis par pièce : le plus récent."""
        rows = self.conn.execute(
            "SELECT id, item_id, liked, created_at FROM feedback_item WHERE user_id=?", (user_id,)
        ).fetchall()
        best: dict[str, tuple[datetime, int, bool]] = {}
        for r in rows:
            when = datetime.fromisoformat(r["created_at"])
            if r["item_id"] not in best or (when, r["id"]) > best[r["item_id"]][:2]:
                best[r["item_id"]] = (when, r["id"], bool(r["liked"]))
        return [(i, liked, when) for i, (when, _, liked) in best.items()]

    def _feedback_events(self, user_id: str) -> list[FeedbackEvent]:
        now = self.clock()
        return [
            FeedbackEvent(as_array(self.items.get_item(i).embedding), liked, (now - when).total_seconds() / 86400.0)
            for i, liked, when in self._latest_item_feedback(user_id)
        ]

    def _ts(self) -> str:
        return self.clock().isoformat()

    def _user_row(self, user_id: str) -> Optional[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()

    def _require_user(self, user_id: str) -> sqlite3.Row:
        row = self._user_row(user_id)
        if row is None:
            raise KeyError(f"utilisateur {user_id!r} inconnu")
        return row

    def _wardrobe_count(self, user_id: str) -> int:
        return self.conn.execute("SELECT COUNT(*) c FROM wardrobe_items WHERE user_id=?", (user_id,)).fetchone()["c"]

    def _check_model_versions(self, entries: list[WardrobeEntry]) -> None:
        bad = sorted({e.item.model_version for e in entries if e.item.model_version != self.cfg.model_version})
        if bad:
            raise ValueError(
                f"garde-robe avec des embeddings de version {bad}, config en {self.cfg.model_version!r} : "
                "mélanger deux backbones rendrait les cosinus faux"
            )

    def _build_profile(
        self, row: sqlite3.Row, taste: Optional[np.ndarray], alpha: float, n: int, updated_at: str
    ) -> UserProfile:
        return UserProfile(
            user_id=row["user_id"],
            quiz=None if row["quiz_json"] is None else QuizAnswers.model_validate_json(row["quiz_json"]),
            prior_vector=None if row["prior_vector"] is None else json.loads(row["prior_vector"]),
            taste_vector=None if taste is None else taste.tolist(),
            prior_weight=alpha,
            wardrobe_size=n,
            model_version=self.cfg.model_version,
            updated_at=datetime.fromisoformat(updated_at),
        )
