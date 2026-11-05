"""Configuration M4 / M6A : un seul endroit pour les seuils, poids, chemins, versions attendues
et le choix des fournisseurs (mocks ou modules réels des collègues).

Règles :
- aucune valeur n'est codée en dur ailleurs ;
- ``engine_cfg()`` renvoie une COPIE : une requête ne peut pas modifier la configuration d'une autre ;
- les seuils qui dépendent de la distribution des scores de compatibilité (NORM, min_pair...)
  sont rangés PAR VERSION du modèle de compatibilité (décision D9 = A : version inconnue -> erreur).
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from app.core.p1_config import BACKEND

ENGINE_VERSION = "m4-engine-1.0.0"
M6A_VERSION = "m6a-retrieval-1.0.0"

# ---------------------------------------------------------------------------
# Espace d'embeddings attendu (doit être celui de P1)
# ---------------------------------------------------------------------------
EMBEDDING_MODEL_ID = "Marqo/marqo-fashionSigLIP"
EMBEDDING_DIM = 768
# Révision des embeddings P1 constatée en base (25/25 pièces) et dans p1_items.json.
EXPECTED_EMBEDDING_REVISION = os.environ.get(
    "M4_EMBEDDING_REVISION", "c56244cc94f92419e8369fa71efdaf403b124ce8").strip()
NORM_TOLERANCE = 1e-3          # |norme L2 - 1| toléré (float32 / pgvector)
NORM_TOLERANCE_FP16 = 2e-3     # catalogue M6A stocké en float16

# ---------------------------------------------------------------------------
# Paramètres du moteur (m4_config.json exporté de Kaggle, valeurs effectives)
# ---------------------------------------------------------------------------
_TEMPLATES = {
    "top_bottom_shoes": ["TOP", "BOTTOM", "SHOES"],
    "top_bottom_outer_shoes": ["TOP", "BOTTOM", "OUTERWEAR", "SHOES"],
    "dress_shoes": ["DRESS", "SHOES"],
    "dress_outer_shoes": ["DRESS", "OUTERWEAR", "SHOES"],
}
_ENGINE_CFG: Mapping[str, Any] = MappingProxyType({
    "w_compat": 0.5, "w_pers": 0.3, "w_ctx": 0.2,
    "lam": 0.5,
    "pool_cap": 15,
    "max_full_combos": 50_000,
    "beam_width": 500,
    "max_exhaustive": 150_000,
    "templates": _TEMPLATES,
    "hot_c": 26, "force_outer_c": 14, "cold_c": 12, "rain_mm": 0.5,
    "max_shared": 1,
    "ctx_w": {"occasion": 0.6, "season": 0.4, "weather": 0.3},
    "accessories": {
        "by_template": {name: ["BAG", "WATCH", "JEWELRY", "EYEWEAR"] for name in _TEMPLATES},
        "max_per_outfit": 2,
        "reuse_penalty": 0.3,          # D2 : valeur effective du notebook (cellule 39)
    },
    "hard_min_affinity": 0.3,
    # Diversité du Top-K : "notebook" = règle d'origine (parité, valeur par défaut du moteur) ;
    # "closet" = une pièce seule de sa catégorie (ex. l'unique paire de chaussures) n'est pas comptée comme
    # pièce partagée, puisque ce partage est inévitable, et les tenues retenues sont rendues triées par score.
    "diversity_mode": "notebook",
})
DIVERSITY_MODES = ("notebook", "closet")
# Mode utilisé par l'API /m4/outfits/recommend (le moteur seul et OutfitGain restent en "notebook").
DIVERSITY_MODE = os.environ.get("M4_DIVERSITY", "closet").strip()
DEFAULT_TOP_K = 5
# Contextes de référence (SCENARIOS du notebook) : OutfitGain s'en sert quand un contexte n'avait aucune tenue
# (qualité = part des meilleures tenues de l'utilisateur dans ces contextes que la nouvelle tenue dépasse).
REFERENCE_CONTEXTS = (
    {"occasion": "work", "temp_c": 18}, {"occasion": "casual", "temp_c": 22}, {"occasion": "sport", "temp_c": 20},
    {"occasion": "party", "temp_c": 15}, {"occasion": "casual", "temp_c": 30}, {"occasion": "work", "temp_c": 8},
    {"occasion": "casual", "temp_c": 16, "precip_mm": 4.0},
)
MAX_TOP_K = 10


def engine_cfg() -> dict[str, Any]:
    """Copie profonde et modifiable des paramètres du moteur (jamais l'original)."""
    return copy.deepcopy(dict(_ENGINE_CFG))


# ---------------------------------------------------------------------------
# Calibration PAR VERSION du modèle de compatibilité (D9 = A)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CompatCalibration:
    compat_model_version: str
    norm: Mapping[str, tuple[float, float]]   # composante -> (moyenne, écart-type)
    min_pair: float                           # pruning pendant l'énumération
    min_pair_final: float                     # seuil final
    min_pair_acc: float                       # accessoires
    provenance: str

    def as_cfg(self) -> dict[str, Any]:
        return {"min_pair": self.min_pair, "min_pair_final": self.min_pair_final}


STANDIN_COMPAT_VERSION = "m4-compat-standin-v1"

_CALIBRATIONS: Mapping[str, CompatCalibration] = MappingProxyType({
    STANDIN_COMPAT_VERSION: CompatCalibration(
        compat_model_version=STANDIN_COMPAT_VERSION,
        norm=MappingProxyType({
            "compat_agg": (0.8438035343877439, 0.06967519505497737),
            "personalization": (0.49789427275855547, 0.1733636979347754),
            "context": (0.7269543721018757, 0.11750488741765185),
        }),
        min_pair=0.45, min_pair_final=0.40, min_pair_acc=0.45,
        provenance=("calibrate_norm() du notebook v6 sur 15 utilisateurs simulés (dataset "
                    "ashraq/fashion-product-images-small, 7 scénarios, graine 42) ; m4_config.json Kaggle. "
                    "NON calibré sur de vrais utilisateurs."),
    ),
})


def _load_m3_calibration() -> dict[str, CompatCalibration]:
    """Calibration de M4 pour le modèle de compatibilité M3 (P2), écrite par scripts/calibrate_m4_m3.py dans
    artifacts/m3/m4_calibration.json (chemin : P1_M3_M4_CALIBRATION). Même règle D9 : elle ne vaut que pour la version
    EXACTE des poids M3 qu'elle décrit."""
    import json
    try:
        from app.core.m3_config import M4_CALIBRATION
    except ImportError:
        return {}
    if not M4_CALIBRATION.is_file():
        return {}
    d = json.loads(M4_CALIBRATION.read_text(encoding="utf-8"))
    cal = CompatCalibration(compat_model_version=d["compat_model_version"],
                            norm=MappingProxyType({k: tuple(v) for k, v in d["norm"].items()}),
                            min_pair=float(d["min_pair"]), min_pair_final=float(d["min_pair_final"]),
                            min_pair_acc=float(d["min_pair_acc"]), provenance=str(d["provenance"]))
    return {cal.compat_model_version: cal}


_CALIBRATIONS = MappingProxyType({**_CALIBRATIONS, **_load_m3_calibration()})


class CompatNotCalibratedError(LookupError):
    """Le modèle de compatibilité branché n'a pas de seuils calibrés (D9 = A)."""

    code = "COMPAT_NOT_CALIBRATED"


def calibration_for(compat_model_version: str) -> CompatCalibration:
    try:
        return _CALIBRATIONS[compat_model_version]
    except KeyError:
        raise CompatNotCalibratedError(
            f"Aucune calibration pour le modèle de compatibilité {compat_model_version!r}. "
            f"Versions calibrées : {sorted(_CALIBRATIONS)}. Ajouter NORM et seuils dans config_m4._CALIBRATIONS "
            "après calibration ; les seuils du mock ne sont jamais réutilisés silencieusement.") from None


def known_compat_versions() -> list[str]:
    return sorted(_CALIBRATIONS)


# ---------------------------------------------------------------------------
# Classification des pièces P1 (adaptateur, décision D3)
# ---------------------------------------------------------------------------
CLASSIFICATION_POLICY = os.environ.get("M4_CLASSIFICATION_POLICY", "strict").strip()   # strict | notebook_v6
CATEGORY_CONFIDENCE_THRESHOLD = float(os.environ.get("M4_CATEGORY_CONFIDENCE", "0.60"))  # non calibré statistiquement
DEFAULT_GARMENT_ARTICLE = os.environ.get("M4_DEFAULT_GARMENT_ARTICLE", "Tops")
DEFAULT_FOOTWEAR_ARTICLE = os.environ.get("M4_DEFAULT_FOOTWEAR_ARTICLE", "Casual Shoes")
# Politique strict : article par défaut selon le master MODA (catégorie précise inconnue mais vêtement certain).
DEFAULT_ARTICLE_BY_MASTER: Mapping[str, str] = MappingProxyType({
    "topwear": os.environ.get("M4_DEFAULT_TOPWEAR_ARTICLE", "Tops"),
    "bottomwear": os.environ.get("M4_DEFAULT_BOTTOMWEAR_ARTICLE", "Trousers"),
    "outerwear": os.environ.get("M4_DEFAULT_OUTERWEAR_ARTICLE", "Jackets"),
    "dress": os.environ.get("M4_DEFAULT_DRESS_ARTICLE", "Dresses"),
})
DEFAULT_ITEM_GENDER = "Unisex"            # P1 ne fournit pas de genre par pièce
USE_P1_SLEEVE_WARMTH = True

# ---------------------------------------------------------------------------
# Choix des fournisseurs (un seul endroit ; remplacer un mock = changer cette valeur)
# ---------------------------------------------------------------------------
PROFILE_PROVIDER = os.environ.get("M4_PROFILE_PROVIDER", "p2").strip()        # P2
# Compatibilité : M3 (P2, Siamese entraîné) par défaut ; "mock" (règles du notebook) reste disponible pour les tests.
COMPAT_PROVIDER = os.environ.get("M4_COMPAT_PROVIDER", "m3").strip()            # P2 (M3)
CONTEXT_PROVIDER = os.environ.get("M4_CONTEXT_PROVIDER", "rules").strip()        # P2 (contexte)
PRODUCT_INDEX_PROVIDER = os.environ.get("M6A_PRODUCT_INDEX_PROVIDER", "mock").strip()  # P3

# ---------------------------------------------------------------------------
# M6A
# ---------------------------------------------------------------------------
MARKET_MOCK_DIR = Path(os.environ.get(
    "M6A_MARKET_MOCK_DIR", str(BACKEND / "artifacts" / "market_mock"))).expanduser().resolve()
M6A_DEFAULT_TOP_K = 20
M6A_MAX_TOP_K = 50
M6A_TRANSLATION = os.environ.get("M6A_TRANSLATION", "1").strip() == "1"     # D5 : FR/AR -> EN (opus-mt)
