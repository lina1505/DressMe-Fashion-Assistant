"""PROFIL DE STYLE : quels styles contient la garde-robe, et en quelle proportion ?

Le vecteur de goût `t` est UN seul vecteur : pour quelqu'un qui aime le classique ET le sportif, il
tombe entre les deux groupes et un « style dominant » (argmax) serait faux. Ici on raisonne pièce par pièce :

    1. chaque pièce est rattachée au style dont le vecteur texte est le plus proche (cosinus) ;
    2. chaque pièce pèse w = base + log(1 + ports), comme dans le centroïde ;
    3. part d'un style = somme des poids de ses pièces / somme totale.

Résultat : une DISTRIBUTION (ex. classic 62 %, elegant 31 %, casual 7 %) et la liste des styles
dominants (part >= min_share). `ambiguity` = écart moyen entre le meilleur et le 2e style le plus proche :
proche de 0, les pièces tombent entre deux styles et la distribution est peu fiable.

Fonctions PURES (pas de base de données). Les vecteurs de styles viennent de la text tower (StyleEmbedder).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

import numpy as np

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import Style, WardrobeEntry

from .sources import StyleEmbedder
from .taste_vector import wear_weight
from .vectors import as_array, unit_or_none


@dataclass(frozen=True)
class StyleProfile:
    shares: dict[Style, float]        # part de chaque style (somme = 1), triée de la plus grande à la plus petite
    dominant: tuple[Style, ...]       # styles dont la part >= min_share
    ambiguity: float                  # écart moyen cos(meilleur) - cos(2e) ; proche de 0 = pièces entre deux styles
    assignment: dict[str, Style]      # item_id -> style le plus proche

    @property
    def top(self) -> Optional[Style]:
        return next(iter(self.shares), None)


def style_vectors(embedder: StyleEmbedder, styles: Sequence[Style] = tuple(Style)) -> dict[Style, np.ndarray]:
    out = {}
    for s in styles:
        v = unit_or_none(as_array(embedder.embed_style(s)))
        if v is None:
            raise ValueError(f"embedding nul pour le style {s.value!r}")
        out[s] = v
    return out


def compute_style_profile(
    entries: Sequence[WardrobeEntry],
    vectors: Mapping[Style, np.ndarray],
    min_share: Optional[float] = None,
    base: float = 1.0,
    cfg: Settings = default_settings,
) -> Optional[StyleProfile]:
    """Profil de style d'une garde-robe. None si elle est vide."""
    if len(vectors) < 2:
        raise ValueError("il faut au moins 2 styles de référence")
    threshold = cfg.style_profile_min_share if min_share is None else min_share
    if not 0.0 < threshold <= 1.0:
        raise ValueError("min_share doit être dans ]0, 1]")
    if not entries:
        return None

    styles = list(vectors)
    S = np.array([as_array(vectors[s]) for s in styles])
    dims = {len(e.item.embedding) for e in entries} | {S.shape[1]}
    if len(dims) != 1:
        raise ValueError(f"dimensions différentes entre garde-robe et styles : {sorted(dims)}")

    E = np.array([as_array(e.item.embedding) for e in entries])
    cos = E @ S.T                                         # (pièces, styles)
    order = np.argsort(-cos, axis=1)
    best = order[:, 0]
    margin = cos[np.arange(len(E)), best] - cos[np.arange(len(E)), order[:, 1]]

    w = np.array([wear_weight(e.wears, base) for e in entries])
    totals = np.array([w[best == k].sum() for k in range(len(styles))])
    shares = totals / totals.sum()
    ranked = sorted(range(len(styles)), key=lambda k: -shares[k])
    shares_sorted = {styles[k]: float(shares[k]) for k in ranked if shares[k] > 0}
    dominant = tuple(styles[k] for k in ranked if shares[k] >= threshold)
    return StyleProfile(
        shares=shares_sorted,
        dominant=dominant,
        ambiguity=float(margin.mean()),
        assignment={e.item.item_id: styles[int(b)] for e, b in zip(entries, best)},
    )
