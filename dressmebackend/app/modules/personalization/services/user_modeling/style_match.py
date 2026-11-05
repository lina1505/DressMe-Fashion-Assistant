"""STYLE MATCH : à quel point un vêtement correspond au goût de l'utilisateur, entre 0 et 1.

C'est la variable « StyleFit » que P6 utilise dans purchase_score. Elle doit être bien étalée
sur [0, 1] : P6 combine plusieurs variables, et un StyleFit qui reste toujours entre 0.45 et 0.55
n'aiderait pas à départager les produits.

Deux modes (config `style_match_mode`) :
- "cosine01"   : (cos + 1) / 2. Simple, mais les cosinus d'embeddings se concentrent souvent
                 dans une plage étroite.
- "percentile" : rang du produit parmi les pièces de la garde-robe de l'utilisateur
                 (0.9 = mieux noté que 90 % de ce qu'il possède déjà). Parlant, mais il
                 COMPRESSE : tout candidat moins bon que toute la garde-robe tombe à 0, et de
                 petits écarts entre pièces proches deviennent de grands écarts de rang.
                 Le défaut reste "cosine01" ; à ne changer qu'après validation sur de vraies
                 données (embeddings de P1, avis de testeurs).
"""
from __future__ import annotations

from typing import Optional, Sequence

import numpy as np

MODES = ("cosine01", "percentile")


def cosine(t: np.ndarray, e: np.ndarray) -> float:
    """Cosinus de deux vecteurs normalisés (produit scalaire, borné à [-1, 1])."""
    return float(np.clip(np.dot(t, e), -1.0, 1.0))


def cosine01(t: np.ndarray, e: np.ndarray) -> float:
    return (cosine(t, e) + 1.0) / 2.0


def percentile_score(t: np.ndarray, e: np.ndarray, reference: Sequence[np.ndarray]) -> float:
    """Part des pièces de référence dont le cosinus est <= à celui du candidat."""
    if len(reference) == 0:
        raise ValueError("référence vide")
    s = cosine(t, e)
    refs = np.array([cosine(t, r) for r in reference])
    return float((refs <= s).mean())


def style_match(
    t: np.ndarray,
    e: np.ndarray,
    mode: str = "cosine01",
    reference: Optional[Sequence[np.ndarray]] = None,
) -> float:
    if mode not in MODES:
        raise ValueError(f"mode inconnu {mode!r}, attendu l'un de {MODES}")
    if t.shape != e.shape:
        raise ValueError(f"dimensions différentes : {t.shape} vs {e.shape}")
    if mode == "percentile" and reference is not None and len(reference) > 0:
        return percentile_score(t, e, reference)
    # percentile sans référence (garde-robe vide) : repli sur le cosinus
    return cosine01(t, e)
