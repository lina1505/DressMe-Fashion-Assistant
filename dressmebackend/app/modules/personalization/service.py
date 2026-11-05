"""PersonalizationService : quiz, goût et StyleMatch d'un utilisateur, à partir des pièces et embeddings de P1.

Ce que P2 stocke lui-même (`store.py`) : quiz, ports, avis. Ce qu'il lit chez P1 (`p1_source.py`) : les pièces et leurs
embeddings. Seules les pièces dont l'embedding vient de la MÊME révision du modèle que les vecteurs de styles sont utilisées
(mélanger deux révisions rendrait les cosinus faux) ; les autres sont comptées dans `ignored_other_revision`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from typing import Callable, Optional, Sequence
from uuid import UUID

import numpy as np

from . import p1_source
from .config import Settings, settings as default_settings
from .contracts import QuizAnswers, WardrobeEntry
from .services.user_modeling.p1_import import P1ItemSource, P1StyleEmbedder, parse_p1_record
from .services.user_modeling.quiz import build_preferences
from .services.user_modeling.quiz_definition import QuizDefinition, load_quiz_definition
from .services.user_modeling.style_match import cosine01, percentile_score
from .services.user_modeling.style_profile import compute_style_profile, style_vectors as style_vector_arrays
from .store import P2Store
from .style_vectors import StyleVectorStore
from .taste import Taste, compute_taste


class NotInWardrobe(KeyError):
    """La pièce n'existe pas ou n'appartient pas à cet utilisateur (même message dans les deux cas)."""


@dataclass
class _State:
    items: list                        # ItemRepresentation exploitables (catégorie vestimentaire + embedding)
    owned_ids: set[str]
    ignored_other_revision: int
    ignored_unusable: int
    wears: dict[str, int]
    taste: Taste
    revision: str
    vectors: dict


class PersonalizationService:
    def __init__(self, store: P2Store, style_vectors: StyleVectorStore, loader: Callable = p1_source.load_rows,
                 cfg: Settings = default_settings, clock: Optional[Callable[[], datetime]] = None):
        self.store, self.style_vectors, self.loader, self.cfg = store, style_vectors, loader, cfg
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------------ quiz
    def quiz_definition(self) -> QuizDefinition:
        return load_quiz_definition()

    def submit_quiz(self, user_id: UUID, quiz: QuizAnswers) -> dict:
        vectors, revision = self.style_vectors.get()
        self.store.save_quiz(str(user_id), quiz, P1StyleEmbedder(vectors))
        return {"saved": True, "quiz": quiz.model_dump(mode="json"),
                "preferences": build_preferences(str(user_id), quiz).model_dump(mode="json"),
                "model_revision": revision}

    # ------------------------------------------------------------------ lecture
    def taste_vector(self, user_id: UUID) -> Optional[np.ndarray]:
        return self._state(user_id).taste.vector

    def profile(self, user_id: UUID) -> dict:
        st, uid = self._state(user_id), str(user_id)
        quiz = self.store.quiz(uid)
        entries = [WardrobeEntry(item=i, wears=st.wears.get(i.item_id, 0)) for i in st.items]
        sp = compute_style_profile(entries, style_vector_arrays(P1StyleEmbedder(st.vectors)), cfg=self.cfg)
        fb = self.store.latest_item_feedback(uid)
        return {
            "user_id": uid,
            "has_quiz": quiz is not None,
            "quiz": None if quiz is None else quiz.model_dump(mode="json"),
            "preferences": build_preferences(uid, quiz).model_dump(mode="json"),
            "wardrobe_size": len(st.items),
            "prior_weight": st.taste.prior_weight,
            "taste_ready": st.taste.vector is not None,
            "style_profile": None if sp is None else {
                "shares": {s.value: round(v, 4) for s, v in sp.shares.items()},
                "dominant": [s.value for s in sp.dominant], "ambiguity": round(sp.ambiguity, 4)},
            "feedback": {"likes": sum(1 for _, l, _ in fb if l), "dislikes": sum(1 for _, l, _ in fb if not l)},
            "ignored_other_revision": st.ignored_other_revision,
            "ignored_unusable": st.ignored_unusable,
            "quiz_prior_ignored": st.taste.prior_ignored,
            "model_revision": st.revision,
        }

    def style_match(self, user_id: UUID, top_k: Optional[int] = None) -> dict:
        """StyleMatch de chaque pièce de l'utilisateur : cosine01 (0.5 = neutre) et rang en percentile dans sa garde-robe."""
        st = self._state(user_id)
        t = st.taste.vector
        if t is None:
            return {"items": [], "message": "Aucun goût calculable : fais le quiz ou ajoute des pièces."}
        refs = [np.asarray(i.embedding, dtype=float) for i in st.items]
        rows = [{"item_id": i.item_id, "category": i.category.value,
                 "style_match": round(cosine01(t, e), 4), "percentile": round(percentile_score(t, e, refs), 4)}
                for i, e in zip(st.items, refs)]
        rows.sort(key=lambda r: (-r["style_match"], r["item_id"]))
        return {"items": rows[:top_k] if top_k else rows, "message": None}

    # ------------------------------------------------------------------ usage
    def record_wear(self, user_id: UUID, item_id: UUID, times: int = 1) -> dict:
        self._require_owned(user_id, [str(item_id)])
        self.store.add_wear(str(user_id), str(item_id), times)
        return {"item_id": str(item_id), "wears": self.store.wears(str(user_id), [str(item_id)])[str(item_id)]}

    def record_outfit_wear(self, user_id: UUID, item_ids: Sequence[UUID]) -> dict:
        ids = [str(i) for i in item_ids]
        self._require_owned(user_id, ids)
        self.store.record_outfit_wear(str(user_id), ids)
        return {"wears": self.store.wears(str(user_id), ids)}

    def record_item_feedback(self, user_id: UUID, item_id: UUID, liked: bool) -> dict:
        self._require_owned(user_id, [str(item_id)])
        self.store.record_item_feedback(str(user_id), str(item_id), liked)
        return {"item_id": str(item_id), "liked": liked}

    def record_outfit_feedback(self, user_id: UUID, item_ids: Sequence[UUID], liked: bool) -> dict:
        ids = [str(i) for i in item_ids]
        self._require_owned(user_id, ids)
        self.store.record_outfit_feedback(str(user_id), ids, liked)
        return {"item_ids": ids, "liked": liked, "affects_taste": False}

    # ------------------------------------------------------------------ interne
    def _require_owned(self, user_id: UUID, ids: Sequence[str]) -> None:
        owned = {r.item_id for r in self.loader(user_id, None)}
        if any(i not in owned for i in ids):
            raise NotInWardrobe("Article introuvable")

    def _state(self, user_id: UUID) -> _State:
        uid = str(user_id)
        vectors, revision = self.style_vectors.get()
        rows = self.loader(user_id, revision)
        same = [r for r in rows if r.model_revision == revision]
        records = [parse_p1_record({"item_id": r.item_id, "category": r.category, "attributes": r.attributes,
                                    "needs_review": r.needs_review, "review_reasons": r.review_reasons,
                                    "model_revision": r.model_revision}) for r in same]
        items = P1ItemSource(records, {r.item_id: r.embedding for r in same}, model_version=revision).all_items()
        wears = self.store.wears(uid, [i.item_id for i in items])
        taste = compute_taste([(i.item_id, np.asarray(i.embedding, dtype=float)) for i in items], wears,
                              self.store.prior(uid), self.store.latest_item_feedback(uid), self.clock(), self.cfg)
        return _State(items, {r.item_id for r in rows}, len(rows) - len(same), len(same) - len(items), wears,
                      taste, revision, vectors)


@lru_cache(maxsize=1)
def default_service() -> PersonalizationService:
    """Service du backend : base P2 (`P2_DB_PATH`), vecteurs de styles du modèle de P1, pièces lues dans PostgreSQL."""
    return PersonalizationService(P2Store(), StyleVectorStore())
