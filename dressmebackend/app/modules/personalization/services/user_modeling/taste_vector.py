"""Le TASTE VECTOR : un vecteur qui résume le goût de l'utilisateur.

Il vit dans le même espace que les embeddings de vêtements : on peut donc mesurer, avec un
simple cosinus, à quel point un vêtement lui ressemble.

    c = normalize( sum( w_i * e_i ) )        w_i = base + log(1 + ports_i)
    alpha(n) = k / (k + n)                   n = nombre de pièces dans la garde-robe
    t = normalize( alpha * p + (1 - alpha) * c )

- p : prior du quiz (ce que l'utilisateur DIT aimer)
- c : centroïde de la garde-robe pondéré par les ports (ce qu'il PORTE vraiment)
- alpha : le poids du quiz diminue quand la garde-robe grandit (démarrage à froid)

Toutes les fonctions sont PURES (pas de base de données) : faciles à tester.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

import numpy as np

from app.modules.personalization.contracts import WardrobeEntry

from .vectors import as_array, unit_or_none


def wear_weight(wears: int, base: float = 1.0) -> float:
    """Poids d'une pièce = base + log(1 + ports).

    Le `base` fait qu'une pièce jamais portée compte quand même ; le log évite qu'un t-shirt
    porté 200 fois écrase tout le reste (rendements décroissants)."""
    if wears < 0:
        raise ValueError("ports négatifs")
    return base + math.log1p(wears)


def wardrobe_centroid(entries: Sequence[WardrobeEntry], base: float = 1.0) -> Optional[np.ndarray]:
    """Centroïde pondéré (norme 1). None si la garde-robe est vide."""
    if not entries:
        return None
    dims = {len(e.item.embedding) for e in entries}
    if len(dims) != 1:
        raise ValueError(f"embeddings de dimensions différentes dans la garde-robe : {sorted(dims)}")
    weights = np.array([wear_weight(e.wears, base) for e in entries])
    E = np.array([as_array(e.item.embedding) for e in entries])
    return unit_or_none((weights[:, None] * E).sum(axis=0))


def prior_weight(n: int, k: float) -> float:
    """alpha(n) = k / (k + n). n=0 donne 1 (quiz seul), n grand tend vers 0."""
    if n < 0:
        raise ValueError("taille de garde-robe négative")
    if k <= 0:
        raise ValueError("k doit être > 0")
    return k / (k + n)


def blend(
    prior: Optional[np.ndarray],
    centroid: Optional[np.ndarray],
    n: int,
    k: float,
) -> tuple[Optional[np.ndarray], float]:
    """Mélange prior / centroïde. Renvoie (taste_vector, alpha effectif)."""
    if prior is None and centroid is None:
        return None, 1.0
    if centroid is None:                     # garde-robe vide : on n'a que le quiz
        return prior, 1.0
    if prior is None:                        # pas de quiz : seule la garde-robe parle
        return centroid, 0.0
    if prior.shape != centroid.shape:
        raise ValueError(f"dimensions différentes : prior {prior.shape} vs garde-robe {centroid.shape}")
    alpha = prior_weight(n, k)
    mixed = unit_or_none(alpha * prior + (1.0 - alpha) * centroid)
    # Cas extrême : prior et centroïde exactement opposés et de même poids -> pas de direction.
    # On se rabat sur le comportement réel (la garde-robe).
    return (mixed if mixed is not None else centroid), alpha
