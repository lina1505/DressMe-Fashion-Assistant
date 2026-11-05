"""Le vecteur de goût à partir de TABLEAUX (embeddings lus chez P1) : mêmes formules que `UserModelingService`.

    base = normalize( alpha*prior + (1-alpha)*centroïde )    centroïde pondéré par w = 1 + log(1 + ports)
    t    = base, puis ajustement j'aime / je n'aime pas (récence)
Fonction pure : pas de base de données ; `service.py` lui fournit les données.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Optional, Sequence

import numpy as np

from .config import Settings, settings as default_settings
from .services.user_modeling.feedback import FeedbackEvent, apply_feedback
from .services.user_modeling.taste_vector import blend, wear_weight
from .services.user_modeling.vectors import unit_or_none


@dataclass(frozen=True)
class Taste:
    vector: Optional[np.ndarray]      # None : ni quiz ni pièces
    prior_weight: float               # alpha effectif (1 = quiz seul, 0 = garde-robe seule)
    prior_ignored: bool               # quiz fait dans un autre espace (dimension différente) : ignoré


def compute_taste(
    items: Sequence[tuple[str, np.ndarray]],
    wears: Mapping[str, int],
    prior: Optional[np.ndarray],
    feedback: Sequence[tuple[str, bool, datetime]],
    now: datetime,
    cfg: Settings = default_settings,
) -> Taste:
    """items : (item_id, embedding) des pièces de l'utilisateur ; feedback : (item_id, aimé, date), un avis par pièce."""
    ordered = sorted(items, key=lambda x: x[0])                 # résultat indépendant de l'ordre reçu
    emb = {i: np.asarray(e, dtype=float) for i, e in ordered}
    dim = next(iter(emb.values())).shape[0] if emb else None

    prior_ignored = False
    if prior is not None and dim is not None and prior.shape != (dim,):
        prior, prior_ignored = None, True

    centroid = None
    if ordered:
        w = np.array([wear_weight(int(wears.get(i, 0)), cfg.wear_weight_base) for i, _ in ordered])
        centroid = unit_or_none((w[:, None] * np.array([emb[i] for i, _ in ordered])).sum(axis=0))

    base, alpha = blend(prior, centroid, len(ordered), cfg.prior_k)
    events = [FeedbackEvent(emb[i], liked, (now - when).total_seconds() / 86400.0)
              for i, liked, when in sorted(feedback, key=lambda x: x[0]) if i in emb]
    t = apply_feedback(base, events, cfg.rocchio_a, cfg.rocchio_b, cfg.rocchio_g, cfg.feedback_k,
                       cfg.feedback_half_life_days)
    return Taste(t, alpha, prior_ignored)
