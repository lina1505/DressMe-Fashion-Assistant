"""Outils vectoriels de base (numpy)."""
from __future__ import annotations

from typing import Optional, Sequence

import numpy as np

EPS = 1e-9


def as_array(v: Sequence[float]) -> np.ndarray:
    return np.asarray(v, dtype=float)


def unit_or_none(v: np.ndarray) -> Optional[np.ndarray]:
    """Normalise en norme 1. Renvoie None si le vecteur est (quasi) nul : pas de direction."""
    n = float(np.linalg.norm(v))
    return None if n < EPS else v / n
