"""Catalogue produits M6A : chargement UNIQUE, validation stricte, statut.

- ``MockProductIndex`` implémente le port ProductIndexProvider avec le catalogue de démonstration exporté du
  notebook (artifacts/market_mock). P3 fournira une autre classe respectant le même port.
- Le catalogue est IMMUABLE et partagé entre requêtes (contrairement au Catalog M4, propre à chaque requête) :
  il ne contient aucune donnée utilisateur.
- Il n'est chargé qu'à la première demande (pas au démarrage de l'API) puis gardé en mémoire ; un catalogue
  invalide n'est jamais servi : le statut liste les erreurs.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from app.contracts.product import CatalogStatus, CatalogValidation, EmbeddingInfo
from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import EmbeddingSpace
from app.modules.recommendation.ports import ProductIndex, ProductIndexProvider, ProductRecord, ProviderInfo
from app.modules.recommendation.taxonomy_m4 import ART2SLOT, SEASONS

MOCK_ID_PREFIX = "mock:"


class CatalogUnavailableError(RuntimeError):
    code = "CATALOG_UNAVAILABLE"

    def __init__(self, message: str, errors: list[str]):
        super().__init__(message)
        self.errors = errors


def _canonical_sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class MockProductIndex:
    """MOCK de P3 : catalogue de démonstration (prix, boutiques, stock, URL fictifs)."""

    info = ProviderInfo(name="market_mock_ashraq_v1", kind="mock", version="market-mock-v1", owner="P3",
                        note="dataset ashraq/fashion-product-images-small ; commerce fictif")

    def __init__(self, directory: Optional[Path] = None, expected: Optional[EmbeddingSpace] = None):
        self.dir = Path(directory or conf.MARKET_MOCK_DIR)
        self.expected = expected or EmbeddingSpace.expected()

    def load(self) -> ProductIndex:
        errors: list[str] = []
        need = ("manifest.json", "market_products.json", "market_embeddings.npy", "market_product_ids.json")
        missing = [f for f in need if not (self.dir / f).is_file()]
        if missing:
            raise CatalogUnavailableError(f"Catalogue mock incomplet dans {self.dir}", [f"fichier absent : {f}" for f in missing])
        manifest = json.loads((self.dir / "manifest.json").read_text(encoding="utf-8"))
        raw = json.loads((self.dir / "market_products.json").read_text(encoding="utf-8"))
        products_raw = raw["products"] if isinstance(raw, dict) else raw
        ids = json.loads((self.dir / "market_product_ids.json").read_text(encoding="utf-8"))
        emb = np.load(self.dir / "market_embeddings.npy", allow_pickle=False)

        # --- intégrité (fichiers attendus = ceux du manifeste)
        if _file_sha(self.dir / "market_embeddings.npy") != manifest["files"]["market_embeddings.npy"]:
            errors.append("market_embeddings.npy ne correspond pas au manifeste (empreinte SHA-256)")
        if _canonical_sha(products_raw) != manifest["content_sha256"]["products"]:
            errors.append("market_products.json ne correspond pas au manifeste")
        if _canonical_sha(ids) != manifest["content_sha256"]["product_ids"]:
            errors.append("market_product_ids.json ne correspond pas au manifeste")
        # --- espace d'embeddings
        m = manifest["embedding"]
        space = EmbeddingSpace(m["model_id"], m["revision"], int(m["dim"]))
        if space != self.expected:
            errors.append(f"espace d'embeddings du catalogue {space} différent de celui de P1 {self.expected}")
        errors += validate_arrays(products_raw, ids, emb, space.dim, conf.NORM_TOLERANCE_FP16)
        if errors:
            raise CatalogUnavailableError("Catalogue mock invalide", errors)

        products = tuple(ProductRecord(
            product_id=f"{MOCK_ID_PREFIX}{p['product_id']}", title=p["title"], article=p["article"], slot=p.get("slot"),
            colour=p["colour"], usage=p["usage"], gender=p["gender"], season=p.get("season"),
            price_tnd=float(p["price_tnd"]), retailer=p["retailer"], in_stock=bool(p["in_stock"]),
            stale=bool(p.get("stale", False)), category_source=p["category_source"], last_seen=p["last_seen"],
            is_mock=True, url=p.get("url"), image_url=None, brand=None,
            extra={"dataset_row": p.get("image_ref")}) for p in products_raw)
        matrix = np.ascontiguousarray(emb, dtype=np.float32)
        matrix.setflags(write=False)
        return ProductIndex(products=products, embeddings=matrix, embedding_space=space, info=self.info,
                            manifest=manifest)


def validate_arrays(products: list[dict], ids: list, emb: np.ndarray, dim: int, tol: float) -> list[str]:
    errors = []
    pid = [p.get("product_id") for p in products]
    if len(set(pid)) != len(pid):
        errors.append("identifiants produits dupliqués")
    if pid != ids:
        errors.append("ordre des produits différent de market_product_ids.json (ligne k = produit k)")
    if emb.ndim != 2 or emb.shape != (len(products), dim):
        errors.append(f"embeddings {emb.shape} au lieu de ({len(products)}, {dim})")
        return errors
    if emb.dtype not in (np.float16, np.float32):
        errors.append(f"type d'embedding inattendu : {emb.dtype}")
    e32 = emb.astype(np.float32)
    if not np.isfinite(e32).all():
        errors.append("embeddings non finis (NaN ou inf)")
    else:
        norms = np.linalg.norm(e32, axis=1)
        bad = int((np.abs(norms - 1.0) > tol).sum())
        if bad:
            errors.append(f"{bad} embedding(s) non normalisé(s) L2")
    for p in products:
        if p.get("slot") != ART2SLOT.get(p.get("article")):
            errors.append(f"slot incohérent pour {p.get('product_id')} : {p.get('slot')} / {p.get('article')}")
            break
        if p.get("season") not in (None, *SEASONS):
            errors.append(f"saison inconnue pour {p.get('product_id')} : {p.get('season')!r}")
            break
        if not (isinstance(p.get("price_tnd"), (int, float)) and p["price_tnd"] >= 0):
            errors.append(f"prix invalide pour {p.get('product_id')}")
            break
    return errors


@dataclass(frozen=True)
class LoadedCatalog:
    """Index + tableaux pour les filtres déterministes (comme P_SLOT, P_ART... du notebook)."""
    index: ProductIndex
    slot: np.ndarray
    art: np.ndarray
    price: np.ndarray
    ok: np.ndarray            # en stock et non périmé
    usable: np.ndarray        # utilisable par M4 : slot + saison connus
    gender: np.ndarray
    loaded_at: datetime

    @classmethod
    def build(cls, index: ProductIndex) -> "LoadedCatalog":
        P = index.products
        arr = lambda xs, dt=object: np.array(xs, dtype=dt)
        out = cls(index=index, slot=arr([p.slot or "" for p in P]), art=arr([p.article for p in P]),
                  price=arr([p.price_tnd for p in P], float), ok=arr([p.in_stock and not p.stale for p in P], bool),
                  usable=arr([p.slot is not None and p.season is not None for p in P], bool),
                  gender=arr([p.gender for p in P]), loaded_at=datetime.now(timezone.utc))
        for a in (out.slot, out.art, out.price, out.ok, out.usable, out.gender):
            a.setflags(write=False)
        return out

    def status(self) -> CatalogStatus:
        idx = self.index
        slots: dict[str, int] = {}
        for p in idx.products:
            k = p.slot or "NONE"
            slots[k] = slots.get(k, 0) + 1
        m = idx.manifest
        return CatalogStatus(
            loaded=True, is_mock=all(p.is_mock for p in idx.products), source=m.get("source", {}).get("dataset"),
            provider=idx.info.name, n_products=len(idx.products), n_available=int(self.ok.sum()),
            n_usable_by_m4=int(self.usable.sum()), slot_counts=slots,
            embedding=EmbeddingInfo(model_id=idx.embedding_space.model_id, revision=idx.embedding_space.revision,
                                    dim=idx.embedding_space.dim, dtype=m.get("embedding", {}).get("dtype", "float32")),
            validation=CatalogValidation(ok=True, warnings=[] if m.get("embedding", {}).get("revision_verified")
                                         else [m.get("embedding", {}).get("revision_evidence",
                                                                        "révision des embeddings produits non vérifiée")]),
            limitations=list(m.get("limitations", [])), loaded_at=self.loaded_at)


# ---------------------------------------------------------------------------
# Chargement unique, thread-safe
# ---------------------------------------------------------------------------
def _p3_catalog() -> ProductIndexProvider:
    from app.modules.recommendation.providers_p3 import P3CatalogIndex      # import tardif (pandas)
    return P3CatalogIndex()


# M6A_PRODUCT_INDEX_PROVIDER=p3 dans .env : catalogue réel de P3 ; "mock" : catalogue de démonstration.
PRODUCT_INDEX_PROVIDERS: dict[str, Callable[[], ProductIndexProvider]] = {"mock": MockProductIndex, "p3": _p3_catalog}

_lock = threading.Lock()
_loaded: Optional[LoadedCatalog] = None
_failure: Optional[CatalogUnavailableError] = None


def get_catalog(provider_factory: Optional[Callable[[], ProductIndexProvider]] = None) -> LoadedCatalog:
    """Renvoie le catalogue chargé (une seule fois par processus). Lève CatalogUnavailableError s'il est invalide."""
    global _loaded, _failure
    if _loaded is not None:
        return _loaded
    with _lock:
        if _loaded is None:
            factory = provider_factory or PRODUCT_INDEX_PROVIDERS.get(conf.PRODUCT_INDEX_PROVIDER)
            if factory is None:
                _failure = CatalogUnavailableError("Fournisseur de catalogue inconnu",
                                                   [f"M6A_PRODUCT_INDEX_PROVIDER={conf.PRODUCT_INDEX_PROVIDER!r}"])
                raise _failure
            try:
                _loaded = LoadedCatalog.build(factory().load())
                _failure = None
            except CatalogUnavailableError as exc:
                _failure = exc
                raise
    return _loaded


def catalog_status() -> CatalogStatus:
    """Statut sans jamais lever : tente le chargement et rapporte les erreurs éventuelles."""
    try:
        return get_catalog().status()
    except CatalogUnavailableError as exc:
        return CatalogStatus(loaded=False, provider=conf.PRODUCT_INDEX_PROVIDER,
                             validation=CatalogValidation(ok=False, errors=exc.errors or [str(exc)]))


def reset_catalog_cache() -> None:
    """Pour les tests et après remplacement des fichiers (le catalogue est sinon gardé en mémoire)."""
    global _loaded, _failure
    with _lock:
        _loaded, _failure = None, None
