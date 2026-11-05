"""Similarité / redondance : cosinus + seuils par catégorie (précision ≥ cible, rappel maximal) + porte de couleur."""
from __future__ import annotations
import json
from typing import TYPE_CHECKING, Optional
import numpy as np

if TYPE_CHECKING:            # pandas n'est utilisé que pour régler les seuils (notebook), pas au runtime du backend
    import pandas as pd


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, np.float64); b = np.asarray(b, np.float64)
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def _best_f1_threshold(cos: np.ndarray, y: np.ndarray, grid: np.ndarray):
    best = (0.0, float(grid[-1]), 0.0, 0.0)
    for t in grid:
        pred = cos >= t
        tp = int((pred & (y == 1)).sum()); fp = int((pred & (y == 0)).sum()); fn = int((~pred & (y == 1)).sum())
        if tp == 0:
            continue
        p, r = tp / (tp + fp), tp / (tp + fn)
        f1 = 2 * p * r / (p + r)
        if f1 > best[0] + 1e-12 or (abs(f1 - best[0]) <= 1e-12 and t > best[1]):
            best = (f1, float(t), p, r)
    return best


def _prf(cos, y, t):
    pred = cos >= t
    tp = int((pred & (y == 1)).sum()); fp = int((pred & (y == 0)).sum()); fn = int((~pred & (y == 1)).sum())
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def _min_precision_threshold(cos: np.ndarray, y: np.ndarray, grid: np.ndarray, min_precision: float):
    """Plus petit seuil (= rappel maximal) dont la précision atteint min_precision.
    Si la cible est inatteignable : seuil de précision maximale (on préfère rater un doublon qu'en inventer un)."""
    best_p = (-1.0, float(grid[-1]))
    for t in grid:
        p, r, _ = _prf(cos, y, t)
        if r == 0:
            continue
        if p >= min_precision:
            return float(t), True
        if p > best_p[0]:
            best_p = (p, float(t))
    return best_p[1], False


class SimilarityThresholds:
    """Seuils de quasi-doublon par catégorie.
    criterion="precision" (défaut) : rappel maximal sous contrainte précision ≥ min_precision. Une fausse alerte de
    doublon peut faire passer un bon achat en « Think Twice » (P5/P6) : elle coûte plus cher qu'un doublon raté.
    criterion="f1" : compromis F1 (ancien comportement), conservé pour comparaison."""

    def __init__(self, per_category: dict, global_info: dict, source: str, criterion: str = "f1",
                 min_precision: Optional[float] = None, color_gate: Optional[float] = None):
        self.per_category, self.global_info, self.source = per_category, global_info, source
        self.criterion, self.min_precision = criterion, min_precision
        # ΔE76 max entre couleurs principales pour qu'une paire puisse être un doublon (None = porte désactivée).
        # Réglé et justifié en Partie 9b (vraies paires tunisiennes) ; voir evidence.colors_compatible.
        self.color_gate = color_gate

    def get(self, category: str) -> dict:
        return self.per_category.get(category, self.global_info)

    def reliable(self, category: str) -> bool:
        """Le seuil de la catégorie atteint-il la précision visée ? (toujours vrai pour le critère F1, sans cible)."""
        return bool(self.get(category).get("target_met", True))

    def unreliable_categories(self) -> list[str]:
        return sorted(c for c in self.per_category if not self.reliable(c))

    @classmethod
    def tune(cls, df: "pd.DataFrame", source: str, min_support: int = 20, criterion: str = "precision",
             min_precision: float = 0.8, grid: Optional[np.ndarray] = None) -> "SimilarityThresholds":
        """df : colonnes category, cosine, label (1 = doublon / même pièce, 0 = pièces différentes)."""
        assert criterion in {"precision", "f1"}
        grid = np.linspace(0.30, 0.999, 700) if grid is None else grid
        def info(sub):
            cos, y = sub["cosine"].to_numpy(), sub["label"].to_numpy()
            f1_best, t_f1, _, _ = _best_f1_threshold(cos, y, grid)
            if criterion == "precision":
                t, met = _min_precision_threshold(cos, y, grid, min_precision)
            else:
                t, met = t_f1, True
            p, r, f1 = _prf(cos, y, t)
            neg = sub.loc[sub["label"] == 0, "cosine"]
            return {"threshold": t, "precision": p, "recall": r, "f1": f1, "target_met": bool(met),
                    "threshold_f1_opt": t_f1, "f1_opt": f1_best,
                    "neg_median": float(neg.median()) if len(neg) else t - 0.2,
                    "n_pos": int((y == 1).sum()), "n_neg": int((y == 0).sum())}
        g = info(df)
        per = {}
        for cat, sub in df.groupby("category"):
            if (sub["label"] == 1).sum() >= min_support and (sub["label"] == 0).sum() >= min_support:
                per[str(cat)] = info(sub)
        return cls(per, g, source, criterion, min_precision if criterion == "precision" else None)

    def to_dict(self) -> dict:
        return {"source": self.source, "criterion": self.criterion, "min_precision": self.min_precision,
                "color_gate": self.color_gate, "global": self.global_info, "per_category": self.per_category}

    @classmethod
    def from_dict(cls, d: dict) -> "SimilarityThresholds":
        return cls(d["per_category"], d["global"], d["source"], d.get("criterion", "f1"), d.get("min_precision"),
                   d.get("color_gate"))


def redundancy_from_cos(max_cos: float, info: dict) -> float:
    """0 si la pièce n'est pas plus proche que la médiane des non-doublons, 1 au-delà du seuil."""
    lo, hi = info["neg_median"], info["threshold"]
    if max_cos >= hi:
        return 1.0
    if max_cos <= lo or hi <= lo:
        return 0.0
    return float((max_cos - lo) / (hi - lo))
