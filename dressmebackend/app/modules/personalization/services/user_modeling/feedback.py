"""Feedback sur des TENUES favorites : le goût évolue (Rocchio simplifié).

    L = direction moyenne des pièces aimées      D = direction moyenne des pièces rejetées
    t = normalize( a * base + b * force(L) * L  -  g * force(D) * D )

- base : le goût actuel avant feedback = mélange quiz + garde-robe (taste_vector.blend)
- force(n_eff) = n_eff / (n_eff + k) : 1 like déplace peu, 10 likes déplacent beaucoup, jamais « tout »
- n_eff = somme des poids de récence 0.5 ** (âge / demi-vie) : un vieux feedback compte moins

Deux règles de bon sens :
1. Les événements sont construits à partir des outfits actuellement favoris uniquement.
2. Chaque tenue reçoit un embedding moyen normalisé de ses pièces disponibles.
3. Les avis sur les vêtements sont supprimés ; le service d’intégration gère les doublons.

Fonctions PURES (pas de base de données).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from .vectors import unit_or_none


@dataclass(frozen=True)
class FeedbackEvent:
    embedding: np.ndarray
    liked: bool
    age_days: float


def recency_weight(age_days: float, half_life_days: float) -> float:
    """1 pour un feedback d'aujourd'hui, 0.5 après une demi-vie, 0.25 après deux..."""
    if half_life_days <= 0:
        raise ValueError("la demi-vie doit être > 0")
    return 0.5 ** (max(age_days, 0.0) / half_life_days)


def feedback_strength(n_eff: float, k: float) -> float:
    """n_eff / (n_eff + k) : de 0 (aucun feedback) vers 1 (beaucoup)."""
    if k <= 0:
        raise ValueError("k doit être > 0")
    return n_eff / (n_eff + k)


def feedback_term(events: Sequence[FeedbackEvent], liked: bool, k: float, half_life_days: float) -> Optional[np.ndarray]:
    """Vecteur (norme = force, entre 0 et 1) pour les likes OU pour les dislikes. None s'il n'y en a pas."""
    chosen = [e for e in events if e.liked == liked]
    if not chosen:
        return None
    w = np.array([recency_weight(e.age_days, half_life_days) for e in chosen])
    direction = unit_or_none((w[:, None] * np.array([e.embedding for e in chosen])).sum(axis=0))
    if direction is None:
        return None
    return feedback_strength(float(w.sum()), k) * direction


def apply_feedback(
    base: Optional[np.ndarray],
    events: Sequence[FeedbackEvent],
    a: float,
    b: float,
    g: float,
    k: float,
    half_life_days: float,
) -> Optional[np.ndarray]:
    """Applique likes/dislikes au goût `base`. Sans événement, renvoie `base` inchangé."""
    if not events:
        return base
    like = feedback_term(events, True, k, half_life_days)
    dis = feedback_term(events, False, k, half_life_days)
    total = None if base is None else a * base
    for term, coef in ((like, b), (dis, -g)):
        if term is not None:
            total = coef * term if total is None else total + coef * term
    if total is None:
        return base
    out = unit_or_none(total)
    return out if out is not None else base
