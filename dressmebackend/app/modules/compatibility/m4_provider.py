"""M3 branché dans M4 (P5) : implémentation du port ``CompatibilityProvider``.

M4 (générateur de tenues) note chaque paire de pièces avec ``score_pairs`` ; jusqu'ici c'était un mock à règles
(couleur + usage + saison). Ce fournisseur renvoie la **probabilité calibrée** du Siamese de M3 pour chaque paire,
calculée directement sur les vecteurs du catalogue M4 (pièces de la garde-robe ET produit candidat d'OutfitGain).

- Symétrique et déterministe (le Siamese est symétrique, mode eval) ; scores dans [0, 1].
- Les vecteurs sont projetés une seule fois par catalogue (le catalogue M4 est propre à une requête).
- Refuse un catalogue dont l'espace d'embeddings n'est pas celui sur lequel M3 a été entraîné.
- ``info.version`` identifie poids + calibrateur : c'est la clé de calibration M4, produite par
  ``scripts/calibrate_m4_m3.py``. Nouveaux poids → nouvelle version → M4 exige une nouvelle calibration.

Branchement : ``m4_service.COMPAT_PROVIDERS["m3"]`` (fournisseur par défaut de M4) appelle ``m3_compat_factory`` ;
``config_m4`` charge ``artifacts/m3/m4_calibration.json``. ``M4_COMPAT_PROVIDER=mock`` revient aux règles du notebook.
"""
from __future__ import annotations

import weakref
from typing import Sequence

import numpy as np

from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import Catalog
from app.modules.recommendation.m4_engine import CompatContractError
from app.modules.recommendation.ports import ProviderInfo

from .scoring import PairScorer


class M3SpaceMismatchError(CompatContractError):
    """Le catalogue M4 n'est pas dans l'espace d'embeddings de M3 (révision du backbone différente)."""

    code = "COMPAT_EMBEDDING_SPACE_MISMATCH"



def m3_compat_version(scorer: PairScorer) -> str:
    """Ex. 'm3-siamese-1a2b3c4d5e+platt-9f8e7d6c' (empreinte des poids + version du calibrateur de paires)."""
    return f"m3-{scorer.model_version.split('|')[-1]}+{scorer.calibrator.version}"


def _default_scorer() -> PairScorer:
    from app.api.routes.compatibility import get_base_service   # modèle chargé une seule fois (lru_cache)
    return get_base_service().scorer                             # FileNotFoundError si artefacts absents


class M3Compatibility:
    """Port CompatibilityProvider (``app.modules.recommendation.ports``) implémenté par le Siamese de M3."""

    def __init__(self, scorer: PairScorer | None = None):
        self.scorer = scorer if scorer is not None else _default_scorer()
        self.info = ProviderInfo(
            name="m3_siamese", kind="real", version=m3_compat_version(self.scorer), owner="P2",
            note=("Siamese MLP sur Marqo-FashionSigLIP gelé, entraîné sur Polyvore Outfits ; probabilité de paire "
                  "calibrée (Platt). Calibré sur des photos produit : moins fiable sur des photos portées."))
        self._z: "weakref.WeakKeyDictionary[Catalog, np.ndarray]" = weakref.WeakKeyDictionary()

    def _check_space(self, catalog: Catalog) -> None:
        space = f"{catalog.space.model_id}@{catalog.space.revision}"
        if space != self.scorer.backbone_version:
            raise M3SpaceMismatchError(
                f"Catalogue M4 dans l'espace {space}, mais M3 a été entraîné sur {self.scorer.backbone_version}")

    def _projected(self, catalog: Catalog) -> np.ndarray:
        z = self._z.get(catalog)
        if z is None:
            self._check_space(catalog)
            z = self.scorer.encode(catalog.emb)
            self._z[catalog] = z
        return z

    def score_pairs(self, catalog: Catalog, pairs: Sequence[tuple[int, int]]) -> list[float]:
        if not pairs:
            return []
        z = self._projected(catalog)
        a = np.array([min(i, j) for i, j in pairs]); b = np.array([max(i, j) for i, j in pairs])   # ordre canonique
        probs = self.scorer.calibrator.transform(self.scorer.logits_from_z(z[a], z[b]))
        return [float(np.clip(p, 0.0, 1.0)) for p in probs]


class _M3Unavailable:
    """Remplaçant quand les artefacts M3 manquent. Sa version n'a jamais de calibration : M4 la refuse alors dans son
    propre bloc d'erreurs (HTTP 503 COMPAT_NOT_CALIBRATED), et le message nomme la cause."""

    def __init__(self, reason: str):
        self.info = ProviderInfo(name="m3_siamese", kind="real", owner="P2", note=reason,
                                 version=f"m3-indisponible ({reason[:160]})")

    def score_pairs(self, catalog, pairs):
        raise CompatContractError(self.info.note)


def m3_compat_factory():
    """Fabrique enregistrée dans le registre de M4 (appelée à chaque requête ; le modèle, lui, est chargé une fois)."""
    try:
        return M3Compatibility()
    except FileNotFoundError as exc:
        return _M3Unavailable(str(exc))
