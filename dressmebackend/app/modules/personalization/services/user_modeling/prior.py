"""Le PRIOR du quiz : le goût déclaré, avant que la garde-robe existe.

Idée : chaque style (« streetwear ») est transformé en vecteur par la TEXT TOWER du backbone
(FashionSigLIP / FashionCLIP), qui place le texte dans le MÊME espace que les images de
vêtements. On combine ensuite les réponses :

    like = sum( w_rang * e(style aimé) ) / sum( w_rang )      le 1er choix pèse plus que le 3e
    dis  = moyenne( e(styles rejetés) )
    p    = normalize( like - gamma * dis )                      on s'éloigne de ce qu'il rejette

Le rejet suit le même principe que Rocchio, appliqué dès le quiz.
Le « StyleEmbedder » est une interface : implémentation réelle : P1StyleEmbedder (text tower de P1).
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import QuizAnswers, Style

from .sources import StyleEmbedder
from .vectors import as_array, unit_or_none


def _embed_unit(style: Style, embedder: StyleEmbedder) -> np.ndarray:
    v = unit_or_none(as_array(embedder.embed_style(style)))
    if v is None:
        raise ValueError(f"embedding nul pour le style {style.value!r}")
    return v


def compute_prior(styles: Sequence[Style], embedder: StyleEmbedder) -> np.ndarray:
    """Version simple : moyenne non pondérée des styles. Gardée comme base de comparaison."""
    if not styles:
        raise ValueError("le quiz doit contenir au moins un style")
    p = unit_or_none(np.mean([_embed_unit(s, embedder) for s in styles], axis=0))
    if p is None:
        raise ValueError("les styles choisis s'annulent (prior de norme nulle)")
    return p


def compute_prior_from_quiz(
    quiz: QuizAnswers, embedder: StyleEmbedder, cfg: Settings = default_settings
) -> np.ndarray:
    """Prior complet : styles classés (poids décroissants) moins les styles rejetés."""
    weights = cfg.quiz_rank_weights
    favorites = quiz.favorite_styles
    if len(favorites) > len(weights):
        raise ValueError(f"{len(favorites)} styles classés mais seulement {len(weights)} poids de rang en config")

    w = np.array(weights[: len(favorites)], dtype=float)
    like = sum(wi * _embed_unit(s, embedder) for wi, s in zip(w, favorites)) / w.sum()

    v = like
    if quiz.disliked_styles:
        dislike = np.mean([_embed_unit(s, embedder) for s in quiz.disliked_styles], axis=0)
        v = like - cfg.quiz_dislike_gamma * dislike

    p = unit_or_none(v)
    if p is None:
        raise ValueError("les réponses du quiz s'annulent : aucun profil de goût possible")
    return p
