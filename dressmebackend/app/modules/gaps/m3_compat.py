"""Pont M5 (P3, gaps) <-> M3 (P2) : compatibilité et similarité entre la garde-robe et le catalogue tunisien.

Toutes les compatibilités utiles sont calculées par lots une seule fois :
- garde-robe x garde-robe : une pièce a-t-elle au moins un partenaire compatible ?  (détection du gap)
- garde-robe x catalogue  : quels produits vont avec cette pièce ?                  (élimination du gap)

Règles :
- Seules les catégories partenaires comptent (PARTNERS) : deux hauts ne se « complètent » pas.
- Similarité M3 : un produit quasi identique à une pièce déjà possédée (cosinus >= seuil de doublon M3 de la
  catégorie) n'est jamais proposé.
- Même espace de vecteurs : le catalogue est encodé avec Marqo-FashionSigLIP à la même révision que P1 et M3
  (`catalog/embeddings_meta.json`), vérifié au chargement (`check_same_space`).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from app.modules.gaps.config import GAP_CONFIG, PARTNERS
from app.modules.gaps.models import WardrobeItem

# Catégorie P3 -> catégorie M3 (seuils de doublon). accessory : trop hétérogène (sac, bijou...) -> pas de filtre.
P3_TO_M3 = {"top": "top", "bottom": "bottom", "dress": "dress", "outerwear": "outerwear", "shoes": "shoes"}


class CatalogSpaceMismatch(ValueError):
    """Les vecteurs du catalogue ne sont pas dans l'espace de M3 (autre modèle ou autre révision)."""


def load_catalog_embeddings(directory: str | Path) -> tuple[np.ndarray, dict]:
    """embeddings.npy (L2-normalisés ici) + embeddings_meta.json du catalogue de P3."""
    directory = Path(directory)
    emb = np.load(directory / "embeddings.npy").astype(np.float32)
    meta = json.loads((directory / "embeddings_meta.json").read_text(encoding="utf-8"))
    if emb.ndim != 2 or emb.shape[1] != 768 or not np.isfinite(emb).all():
        raise ValueError("Embeddings catalogue mal formés / non finis")
    emb = emb / np.clip(np.linalg.norm(emb, axis=1, keepdims=True), 1e-12, None)
    return emb, meta


def check_same_space(meta: dict, backbone_version: str) -> None:
    """backbone_version de M3 : 'Marqo/marqo-fashionSigLIP@<revision>'."""
    expected = f"{meta.get('model_id')}@{meta.get('model_revision')}"
    if expected != backbone_version:
        raise CatalogSpaceMismatch(f"catalogue encodé avec {expected}, M3 attend {backbone_version}")


@dataclass
class M3CompatIndex:
    scorer: object                                   # PairScorer de M3
    thresholds: object                               # SimilarityThresholds de M3
    wardrobe: list[WardrobeItem]
    wardrobe_vectors: dict[str, np.ndarray]          # item_id -> vecteur 768-d (P1)
    catalog: pd.DataFrame                            # produits actifs (disponibles, non périmés)
    catalog_embeddings: np.ndarray                   # lignes indexées par catalog["embedding_idx"]
    m3_category: dict[str, str] = field(default_factory=dict)   # item_id -> catégorie M3 (seuils de doublon)
    threshold: float = GAP_CONFIG["compat_threshold"]
    # Vecteur personnel calculé par Eya P2 depuis quiz, tenues favorites et wears.
    # Optional : sans profil valide, le classement original M3 est conservé.
    taste_vector: Optional[np.ndarray] = None
    style_weight: float = 0.25

    def __post_init__(self):
        self.items = [w for w in self.wardrobe if w.id in self.wardrobe_vectors]
        self.idx = {w.id: k for k, w in enumerate(self.items)}
        if self.catalog_embeddings.ndim != 2 or self.catalog_embeddings.shape[1] != 768:
            raise ValueError("Les vecteurs du catalogue doivent être de dimension 768")
        dim = self.catalog_embeddings.shape[1]
        if self.taste_vector is not None:
            v = np.asarray(self.taste_vector, dtype=np.float32).reshape(-1)
            n = float(np.linalg.norm(v))
            if v.shape != (dim,) or not np.isfinite(v).all() or n <= 1e-8:
                raise ValueError("Profil de style P2 invalide (768 dimensions)")
            self.taste_vector = v / n
        if not 0.0 <= self.style_weight <= 1.0:
            raise ValueError("Poids du style invalide")
        if len(self.catalog_embeddings) == 0:
            raise ValueError("Vecteurs du catalogue vides")
        bad_idx = self.catalog["embedding_idx"].dropna().to_numpy(dtype=float)
        if (not np.isfinite(bad_idx).all() or (bad_idx < 0).any() or
                (bad_idx >= len(self.catalog_embeddings)).any() or (bad_idx % 1 != 0).any()):
            raise ValueError("Index de vecteurs du catalogue invalide")
        self.W = (np.stack([self._unit(self.wardrobe_vectors[w.id]) for w in self.items])
                  if self.items else np.zeros((0, dim), np.float32))
        prods = self.catalog[self.catalog["embedding_idx"].notna()].copy()     # produits avec vecteur seulement
        prods["embedding_idx"] = prods["embedding_idx"].astype(int)
        self.products = prods.reset_index(drop=True)
        self.P = (self.catalog_embeddings[self.products["embedding_idx"].to_numpy()]
                  if len(self.products) else np.zeros((0, dim), np.float32))
        zw = self.scorer.encode(self.W) if len(self.W) else None
        zp = self.scorer.encode(self.P) if len(self.P) else None
        self.WW = self._matrix(zw, zw)                # garde-robe x garde-robe
        self.WP = self._matrix(zw, zp)                # garde-robe x catalogue
        self.cos_WP = self.W @ self.P.T
        # Cosine01 = score de StyleMatch d'Eya avant sa calibration en percentile.
        # S'applique au choix entre produits, JAMAIS au diagnostic M3 des gaps.
        self.style_P = (np.clip((self.P @ self.taste_vector + 1.0) / 2.0, 0.0, 1.0)
                        if self.taste_vector is not None else None)
        self._pcat = self.products["category"].to_numpy()
        self._wcat = np.array([w.category for w in self.items])

    @staticmethod
    def _unit(v) -> np.ndarray:
        v = np.asarray(v, dtype=np.float32)
        return v / max(float(np.linalg.norm(v)), 1e-12)

    def _matrix(self, za, zb) -> np.ndarray:
        na, nb = (0 if za is None else len(za)), (0 if zb is None else len(zb))
        if not na or not nb:
            return np.zeros((na, nb), np.float32)
        ia, ib = np.meshgrid(np.arange(na), np.arange(nb), indexing="ij")
        logits = self.scorer.logits_from_z(za[ia.ravel()], zb[ib.ravel()])
        return self.scorer.calibrator.transform(logits).reshape(na, nb).astype(np.float32)

    @property
    def items_without_vector(self) -> list[str]:
        return [w.id for w in self.wardrobe if w.id not in self.wardrobe_vectors]

    # ------------------------------------------------------------------ détection du gap
    def wardrobe_partners(self, item_id: str) -> tuple[int, Optional[float], Optional[str]]:
        """(nb de pièces compatibles dans la garde-robe, meilleure compatibilité, pièce correspondante),
        parmi les pièces des catégories partenaires."""
        k = self.idx[item_id]
        mask = np.isin(self._wcat, list(PARTNERS[self.items[k].category]))
        mask[k] = False
        cols = np.flatnonzero(mask)
        if not len(cols):
            return 0, None, None
        vals = self.WW[k, cols]
        best = int(np.argmax(vals))
        return int((vals >= self.threshold).sum()), round(float(vals[best]), 3), self.items[cols[best]].id

    # ------------------------------------------------------------------ élimination du gap
    def duplicate_mask(self, cols: np.ndarray) -> np.ndarray:
        """True pour les produits quasi identiques à une pièce possédée de la même catégorie (similarité M3)."""
        out = np.zeros(len(cols), bool)
        pcat = np.array([P3_TO_M3.get(c) for c in self._pcat[cols]], dtype=object)
        for w in self.items:
            m3cat = self.m3_category.get(w.id)
            if not m3cat:
                continue
            thr = self.thresholds.get(m3cat)["threshold"]
            out |= (pcat == m3cat) & (self.cos_WP[self.idx[w.id], cols] >= thr)
        return out

    def complete_item(self, item_id: str, top_k: int = GAP_CONFIG["top_k"], max_price: float | None = None,
                      categories: Optional[set[str]] = None, min_compat: float | None = None,
                      max_per_category: int = GAP_CONFIG["max_per_category"],
                      avoid: Optional[set[str]] = None) -> list[dict]:
        """Produits du catalogue des catégories partenaires compatibles avec la pièce, doublons exclus.

        Sélection pour COMPLÉTER une tenue, pas seulement les meilleurs scores :
        1. d'abord le meilleur produit de CHAQUE catégorie partenaire (ex. un bas, une veste, des chaussures) ;
        2. puis les places restantes par compatibilité, au plus `max_per_category` par catégorie.
        `avoid` : produits déjà proposés ailleurs (autre gap) : à l'étape 1, un autre produit compatible de la même
        catégorie passe avant eux (ils ne restent que s'il n'y a pas d'alternative) ; à l'étape 2, ils sont exclus.
        `min_compat` : ne garder que les produits au-dessus du seuil. Résultat trié par compatibilité."""
        k = self.idx[item_id]
        allowed = PARTNERS[self.items[k].category] & (categories or PARTNERS[self.items[k].category])
        cols = np.flatnonzero(np.isin(self._pcat, list(allowed)))
        if max_price is not None:
            cols = cols[self.products["price_tnd"].to_numpy()[cols] <= max_price]
        cols = cols[~self.duplicate_mask(cols)]
        scores = self.WP[k, cols]  # Compatibilité Siamese calibrée, inchangée.
        # Le style choisit les suggestions APRÈS la condition de compatibilité M3.
        style = self.style_P[cols] if self.style_P is not None else None
        ranking = ((1.0 - self.style_weight) * scores + self.style_weight * style
                   if style is not None else scores)
        order = [int(j) for j in np.argsort(-ranking, kind="stable")
                 if min_compat is None or scores[j] >= min_compat]
        avoid = avoid or set()
        ids = self.products["id"].to_numpy()
        pcat = self._pcat
        # produits non déjà proposés d'abord, à score égal de rang (stable)
        ranked = [j for j in order if ids[cols[j]] not in avoid] + [j for j in order if ids[cols[j]] in avoid]
        chosen, per_cat = [], {}
        for j in ranked:                                     # 1. le meilleur de chaque catégorie
            c = pcat[cols[j]]
            if c not in per_cat:
                per_cat[c] = 1
                chosen.append(j)
        chosen = sorted(chosen, key=lambda j: -ranking[j])[:top_k]
        per_cat = {}
        for j in chosen:
            per_cat[pcat[cols[j]]] = per_cat.get(pcat[cols[j]], 0) + 1
        fresh = [j for j in order if ids[cols[j]] not in avoid]
        for j in fresh:                                      # 2. compléter par compatibilité (jamais un produit
            if len(chosen) >= top_k:                         #    déjà proposé ailleurs : pas de répétition)
                break
            c = pcat[cols[j]]
            if j in chosen or per_cat.get(c, 0) >= max_per_category:
                continue
            per_cat[c] = per_cat.get(c, 0) + 1
            chosen.append(j)
        out = []
        for j in sorted(chosen, key=lambda j: -ranking[j]):
            row = self.products.loc[cols[j]]
            brand = row.get("brand")
            out.append({"product_id": str(row["id"]), "title": str(row["title"]),
                        "brand": None if brand is None or pd.isna(brand) else str(brand),
                        "category": str(row["category"]), "price_tnd": float(row["price_tnd"]),
                        "url": str(row["url"]), "image_url": str(row["image_url"]),
                        "compatibility": round(float(scores[j]), 3),
                        "style_match": round(float(style[j]), 3) if style is not None else None,
                        "ranking_score": round(float(ranking[j]), 3)})
        return out
