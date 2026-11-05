"""Choisir les achats qui rendent le plus de « valeur » sans dépasser le budget : sac à dos 0/1.

Exact (programmation dynamique), pas une heuristique : parmi tous les ensembles d'articles dont
le total tient dans le budget, il renvoie celui de valeur maximale. La « valeur » est fournie par
l'appelant (typiquement le StyleMatch ou le score d'une tenue) : le budget reste une CONTRAINTE,
il n'entre jamais dans le goût.

ATTENTION à la valeur : un article de valeur 0 est jugé inutile, donc ne jamais passer un StyleMatch brut
(0.44 = « un peu moins que neutre » rapporterait quand même de la valeur). Centrer d'abord : max(0, match - 0.5).

Prix en dinars entiers (unit_tnd=1.0) : on ARRONDIT LES PRIX VERS LE HAUT et le budget vers le bas,
donc le résultat ne dépasse jamais le budget réel (légèrement prudent). unit_tnd=0.1 pour plus de précision.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Candidate:
    item_id: str
    price_tnd: float
    value: float          # >= 0 : plus c'est grand, plus l'achat est utile


@dataclass(frozen=True)
class Bundle:
    item_ids: tuple[str, ...]
    total_price_tnd: float
    total_value: float


def choose_within_budget(candidates: list[Candidate], budget_tnd: float, unit_tnd: float = 1.0) -> Bundle:
    if unit_tnd <= 0:
        raise ValueError("unit_tnd doit être > 0")
    ids = [c.item_id for c in candidates]
    if len(ids) != len(set(ids)):
        raise ValueError("identifiants en double dans les candidats")
    for c in candidates:
        if c.price_tnd <= 0 or c.value < 0 or not math.isfinite(c.value):
            raise ValueError(f"candidat invalide : {c}")
    if budget_tnd <= 0 or not candidates:
        return Bundle((), 0.0, 0.0)

    cap = int(math.floor(budget_tnd / unit_tnd + 1e-9))
    weights = [max(1, int(math.ceil(c.price_tnd / unit_tnd - 1e-9))) for c in candidates]
    n = len(candidates)
    dp = np.zeros(cap + 1)
    keep = np.zeros((n, cap + 1), dtype=bool)
    for i, (c, w) in enumerate(zip(candidates, weights)):
        if w > cap:
            continue
        take = dp[:cap + 1 - w] + c.value                # valeur si on prend l'article i
        better = take > dp[w:]                           # strictement : pas de prise inutile
        keep[i, w:] = better
        dp[w:] = np.where(better, take, dp[w:])

    chosen, cap_left = [], cap
    for i in range(n - 1, -1, -1):                       # on remonte pour retrouver quels articles
        if keep[i, cap_left]:
            chosen.append(i)
            cap_left -= weights[i]
    chosen.reverse()
    return Bundle(
        item_ids=tuple(candidates[i].item_id for i in chosen),
        total_price_tnd=round(sum(candidates[i].price_tnd for i in chosen), 3),
        total_value=round(float(sum(candidates[i].value for i in chosen)), 6),
    )
