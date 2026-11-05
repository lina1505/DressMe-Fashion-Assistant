"""Lecture STRICTEMENT seule du catalogue P3 (parquet + vecteurs FashionSigLIP).

Aucune connexion SQLite, aucun achat, aucune modification du catalogue / du Closet.
Le catalogue est global ; seul le profil et la garde-robe sont privés par session.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import numpy as np
import pandas as pd
from app.modules.market.config import catalog_dir
from app.modules.gaps.m3_compat import load_catalog_embeddings, check_same_space


@lru_cache(maxsize=3)
def _read_parquet(path: str, mtime_ns: int) -> pd.DataFrame:
    return pd.read_parquet(path)


@lru_cache(maxsize=3)
def _read_vectors(directory: str, mtime_ns: int, meta_mtime_ns: int):
    return load_catalog_embeddings(directory)


def active_catalog_and_vectors(backbone_version: str) -> tuple[pd.DataFrame, np.ndarray]:
    directory: Path = catalog_dir()
    path = directory / "catalog.parquet"
    vector_path = directory / "embeddings.npy"
    meta_path = directory / "embeddings_meta.json"
    for p in (path, vector_path, meta_path):
        if not p.is_file():
            raise FileNotFoundError(f"Catalogue réel P3 incomplet : {p}")
    full = _read_parquet(str(path), path.stat().st_mtime_ns)
    vectors, meta = _read_vectors(str(directory), vector_path.stat().st_mtime_ns, meta_path.stat().st_mtime_ns)
    check_same_space(meta, backbone_version)
    if vectors.ndim != 2 or vectors.shape[1] != 768 or meta.get("dimension") != 768:
        raise ValueError("Les vecteurs P3 doivent être de dimension 768")
    if int(meta.get("count", -1)) != len(vectors):
        raise ValueError("Embeddings P3 et métadonnées désynchronisés")
    required = {"id", "title", "category", "price_tnd", "url", "image_url", "is_stale",
                "availability", "embedding_idx"}
    if not required.issubset(full.columns):
        raise ValueError(f"Colonnes du catalogue manquantes : {sorted(required - set(full.columns))}")
    # Ne jamais inventer de lien, produit ou disponibilité.
    valid = (full["is_stale"].eq(False) & full["availability"].eq(True) &
             full["embedding_idx"].notna() &
             pd.to_numeric(full["price_tnd"], errors="coerce").gt(0) &
             full["url"].fillna("").astype(str).str.match(r"^https?://", case=False) &
             full["image_url"].fillna("").astype(str).str.match(r"^https?://", case=False))
    active = full.loc[valid].copy()
    if len(active):
        indices = pd.to_numeric(active["embedding_idx"], errors="coerce")
        values = indices.to_numpy(dtype=np.float64)
        valid_indices = (np.isfinite(values) & (values >= 0) & (values < len(vectors)) &
                         (values % 1 == 0))
        active = active.loc[valid_indices].copy()
        active["embedding_idx"] = pd.to_numeric(active["embedding_idx"]).astype(int)
        active["price_tnd"] = pd.to_numeric(active["price_tnd"]).astype(float)
    return active, vectors
