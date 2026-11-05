"""Photo uploadée -> OutfitGain de M4, SANS modifier M4 et SANS id catalogue.

Idée : la photo reçoit un identifiant temporaire (`tmp-xxxxxxxx`, `TemporaryCandidate.candidate_id`). M4 résout
un `candidate_product_id` via `M4Service._product_item`. On crée, pour la durée de UNE requête, une sous-classe de
`M4Service` qui ne surcharge que cette méthode : pour l'id temporaire elle renvoie l'`Item` construit ici, pour tout
autre id elle délègue à M4 (catalogue). Rien n'est écrit en base, aucun poids M3 ni formule OutfitGain n'est touché.

L'`Item` est fabriqué par le MÊME chemin que les pièces du Closet (`m4_adapter.adapt_wardrobe`) : même
classification P1 -> article/slot, même couleur, usage, saison, chaleur, mêmes contrôles d'embedding. Il est ensuite
ré-étiqueté en candidat (`NS_PRODUCT`, id temporaire, drapeau `market_product` comme les produits du catalogue).
Les imports du dépôt sont paresseux : ce module se charge sans M4 (tests, outils).
"""
from __future__ import annotations

import dataclasses
import logging
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import numpy as np

from app.modules.purchase.provider import OutfitSignalUnavailable

log = logging.getLogger("dressme.p6")


def _dump(x: Any) -> dict:
    if x is None:
        return {}
    if isinstance(x, dict):
        return dict(x)
    if hasattr(x, "model_dump"):
        return x.model_dump(mode="json")
    return {}


def build_m4_candidate_item(cand: Any, space: Any) -> Any:
    """`TemporaryCandidate` (avec son ItemAnalysis P1) -> `Item` M4 prêt pour `outfit_gain`.
    Lève OutfitSignalUnavailable (signal dégradé, jamais inventé) si M4 ne peut pas utiliser cette pièce :
    pas d'analyse, embedding hors espace/révision, pièce exclue, ou accessoire (hors tenues de base)."""
    a = getattr(cand, "analysis", None)
    if a is None:                                                  # contrôle bon marché AVANT tout import du dépôt
        raise OutfitSignalUnavailable("no P1 analysis attached to the photo")
    from app.modules.recommendation.catalog import NS_PRODUCT
    from app.modules.recommendation.m4_adapter import adapt_wardrobe
    from app.modules.recommendation.ports import P1ItemRecord
    from app.modules.recommendation.taxonomy_m4 import CORE_SLOTS

    vec = np.asarray(a.embedding_vector, dtype=float)
    norm = float(np.linalg.norm(vec))
    if vec.ndim != 1 or norm == 0 or not np.isfinite(norm):
        raise OutfitSignalUnavailable("photo embedding is unusable")
    # Même forme qu'une ligne du Closet (cf. m4_adapter.records_from_rows). `ItemAnalysis` n'expose pas le
    # model_id : il vient de la même chaîne P1 que le Closet, on reprend celui de l'espace attendu ;
    # la RÉVISION, elle, est celle de l'analyse et sera contrôlée par `embedding_problem`.
    rec = P1ItemRecord(
        item_id=uuid4(), upload_kind=str(getattr(a.upload_kind, "value", a.upload_kind)), family=a.family,
        category=a.category, master_category=getattr(a, "master_category", None), subcategory=getattr(a, "subcategory", None),
        attributes=_dump(a.attributes), prediction_metadata={k: _dump(v) for k, v in (a.prediction_metadata or {}).items()},
        needs_review=bool(a.needs_review), review_reasons=tuple(a.review_reasons or ()), created_at=None,
        embedding=(vec / norm).astype(np.float32), embedding_model_id=space.model_id,
        embedding_revision=a.embedding_model_revision, embedding_normalized=True,
        embedding_scope=getattr(a, "embedding_source_scope", None) or "full_image")
    adapted = adapt_wardrobe([rec], space)
    if not adapted.items:
        e = adapted.report.items[0]
        raise OutfitSignalUnavailable(f"M4 cannot use this photo ({e.status}): {e.reason}")
    item = adapted.items[0]
    if item.slot not in CORE_SLOTS:
        raise OutfitSignalUnavailable(f"M4 only combines outfit pieces; this photo is an accessory ({item.slot})")
    return dataclasses.replace(item, namespace=NS_PRODUCT, public_id=cand.candidate_id,
                               flags=("market_product", "uploaded_candidate") + tuple(item.flags))


def photo_gain_service(base: Any, item: Any) -> Any:
    """Copie de `base` (M4Service partagé) dont `_product_item` résout l'id temporaire de la photo. Instance propre à
    la requête : aucun état partagé modifié. `base` n'est pas touché."""
    from app.contracts.outfit import Notice
    from app.modules.recommendation.m4_service import M4Service
    from app.modules.recommendation.ports import ProviderInfo

    info = ProviderInfo(name="p1_independent_upload", kind="real", version="1", owner="P1",
                        note="Candidat temporaire non sauvegardé (photo uploadée)")

    class _PhotoGainService(M4Service):
        def _product_item(self, product_id):
            if product_id == item.public_id:
                # `outfit_gain` n'utilise du « catalogue » que `lc.index.products` (avertissement CATALOG_MOCK) et
                # `lc.index.info` (data_sources) : un descripteur minimal suffit, sans dépendre du catalogue M6A.
                lc = SimpleNamespace(index=SimpleNamespace(products=[SimpleNamespace(is_mock=False)], info=info))
                return item, lc, [Notice(code="UPLOADED_CANDIDATE",
                                         message="Pièce uploadée : analysée par P1, non sauvegardée.")]
            return super()._product_item(product_id)

    return _PhotoGainService(
        wardrobe=base.wardrobe, profile=base.profile, compat_factory=base.compat_factory, rules_factory=base.rules_factory,
        space=base.space, policy=base.policy, threshold=base.threshold, catalog_loader=base.catalog_loader,
        diversity=base.diversity)
