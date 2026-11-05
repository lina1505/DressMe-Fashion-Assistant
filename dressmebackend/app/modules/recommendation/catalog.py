"""Catalog M4 : remplace l'état global du notebook (ITEMS, EMB, SLOT, COL, USE, SEA, GEN, ART,
CATID, IDX_OF, RAIN_OK, WARMTH, _PAIR_CACHE) par UN objet construit pour CHAQUE requête.

- Un Catalog ne contient que les pièces d'un utilisateur (et, plus tard, d'éventuels candidats) ;
  il n'est jamais partagé entre requêtes ni entre utilisateurs.
- Les tableaux portent les mêmes noms que les globales du notebook (en minuscules) : le moteur
  passe de ``COL[i]`` à ``cat.col[i]`` sans changer d'algorithme.
- Identifiants : le UUID P1 reste l'identifiant public ; ``internal_id`` en dérive un entier
  déterministe (blake2b, jamais ``hash()``), dans un espace de noms par type d'objet.
  Toute collision est une erreur explicite.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Optional, Sequence
from uuid import UUID

import numpy as np

from app.modules.recommendation import config_m4 as conf

# Espaces de noms des identifiants internes (jamais exposés dans l'API).
NS_WARDROBE = "wardrobe"
NS_PRODUCT = "product"
NAMESPACES = frozenset({NS_WARDROBE, NS_PRODUCT})
_MASK_63 = (1 << 63) - 1


class CatalogError(ValueError):
    code = "CATALOG_INVALID"


class IdCollisionError(CatalogError):
    code = "INTERNAL_ID_COLLISION"


class DuplicateItemError(CatalogError):
    code = "DUPLICATE_ITEM"


class EmbeddingIncompatibleError(CatalogError):
    code = "EMBEDDING_INCOMPATIBLE"


def _normalize_public(namespace: str, public_id: UUID | str) -> str:
    if namespace not in NAMESPACES:
        raise ValueError(f"Espace de noms inconnu : {namespace!r}")
    return str(UUID(str(public_id))) if namespace == NS_WARDROBE else str(public_id)


def internal_id(namespace: str, public_id: UUID | str) -> int:
    """Entier interne stable (63 bits) dérivé de l'identifiant public.

    Même entrée -> même sortie, sur toutes les machines et à chaque exécution
    (contrairement à ``hash()`` de Python, salé par processus)."""
    key = _normalize_public(namespace, public_id)
    digest = hashlib.blake2b(f"{namespace}:{key}".encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") & _MASK_63


@dataclass(frozen=True)
class EmbeddingSpace:
    """Espace vectoriel d'un embedding : deux vecteurs ne sont comparables que si tout est égal."""
    model_id: str
    revision: str
    dim: int

    @classmethod
    def expected(cls) -> "EmbeddingSpace":
        return cls(conf.EMBEDDING_MODEL_ID, conf.EXPECTED_EMBEDDING_REVISION, conf.EMBEDDING_DIM)


@dataclass(frozen=True, eq=False)
class Item:
    """Pièce vue par le moteur (champs du dataclass Item du notebook + identifiant public)."""
    public_id: str                     # UUID P1 (garde-robe) ou id produit public
    namespace: str                     # NS_WARDROBE | NS_PRODUCT
    slot: str
    article: str
    colour: str
    usage: str
    season: str
    gender: str
    embedding: np.ndarray
    embedding_space: EmbeddingSpace
    rain_ok: Optional[float] = None
    warmth: Optional[float] = None
    source_scope: str = "full_image"
    classification: str = "recognized"           # recognized | defaulted | low_confidence
    flags: tuple[str, ...] = field(default_factory=tuple)
    # Riches métadonnées P1 : facultatives pour le catalogue M6A et pour les tests anciens.
    # Le moteur M4 d'origine ignore ces champs ; le fournisseur de contexte peut les exploiter.
    style_tags: tuple[str, ...] = field(default_factory=tuple)
    p1_category: str = ""
    p1_subcategory: str = ""
    pattern: str = ""
    secondary_colours: tuple[str, ...] = field(default_factory=tuple)

    @property
    def id(self) -> int:
        return internal_id(self.namespace, self.public_id)


class Catalog:
    """Catalogue immuable, propre à une requête."""

    def __init__(self, items: Sequence[Item], space: EmbeddingSpace, *,
                 norm_tolerance: float = conf.NORM_TOLERANCE):
        self.space = space
        items = tuple(items)
        seen_public: dict[tuple[str, str], int] = {}
        idx_of: dict[int, int] = {}
        for k, it in enumerate(items):
            pkey = (it.namespace, _normalize_public(it.namespace, it.public_id))
            if pkey in seen_public:
                raise DuplicateItemError(f"Pièce présente deux fois dans le catalogue : {it.public_id}")
            seen_public[pkey] = k
            iid = it.id
            if iid in idx_of:
                other = items[idx_of[iid]]
                raise IdCollisionError(
                    f"Collision d'identifiant interne {iid} entre {other.namespace}:{other.public_id} "
                    f"et {it.namespace}:{it.public_id}")
            idx_of[iid] = k
            if it.embedding_space != space:
                raise EmbeddingIncompatibleError(
                    f"{it.public_id} : espace {it.embedding_space} différent de {space}")
        emb = (np.stack([np.asarray(it.embedding, dtype=float) for it in items])
               if items else np.zeros((0, space.dim), dtype=float))
        if emb.ndim != 2 or emb.shape[1] != space.dim:
            raise EmbeddingIncompatibleError(f"Dimension des embeddings {emb.shape} != {space.dim}")
        if not np.isfinite(emb).all():
            raise CatalogError("Embedding non fini (NaN ou inf)")
        if len(items):
            norms = np.linalg.norm(emb, axis=1)
            bad = np.flatnonzero(np.abs(norms - 1.0) > norm_tolerance)
            if bad.size:
                raise EmbeddingIncompatibleError(
                    f"Embeddings non normalisés L2 : {[items[i].public_id for i in bad[:5]]}")
        emb.setflags(write=False)

        self.items: tuple[Item, ...] = items
        self.emb: np.ndarray = emb
        self.col = tuple(it.colour for it in items)
        self.use = tuple(it.usage for it in items)
        self.sea = tuple(it.season for it in items)
        self.slot = tuple(it.slot for it in items)
        self.gen = tuple(it.gender for it in items)
        self.art = tuple(it.article for it in items)
        self.catid = tuple(it.id for it in items)
        self.rain_ok = tuple(it.rain_ok for it in items)
        self.warmth = tuple(it.warmth for it in items)
        self.idx_of: Mapping[int, int] = MappingProxyType(idx_of)
        self._idx_of_public: Mapping[tuple[str, str], int] = MappingProxyType(seen_public)
        # Cache des scores de paires, PROPRE à ce catalogue (clé = indices triés),
        # lié à UNE version du modèle de compatibilité.
        self.pair_cache: dict[tuple[int, int], float] = {}
        self.pair_cache_version: Optional[str] = None

    def __len__(self) -> int:
        return len(self.items)

    def index_of_public(self, namespace: str, public_id: UUID | str) -> Optional[int]:
        try:
            key = _normalize_public(namespace, public_id)
        except ValueError:
            return None
        return self._idx_of_public.get((namespace, key))

    def public_id(self, i: int) -> str:
        return self.items[i].public_id

    def bind_pair_cache(self, compat_model_version: str) -> None:
        """Le cache n'est valable que pour une version de compatibilité : un changement est refusé."""
        if self.pair_cache_version is None:
            self.pair_cache_version = compat_model_version
        elif self.pair_cache_version != compat_model_version:
            raise CatalogError(
                f"Cache de paires lié à {self.pair_cache_version!r}, utilisé avec {compat_model_version!r}")
