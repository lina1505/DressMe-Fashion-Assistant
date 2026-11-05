"""Configuration unique du module P6 : poids, seuils, portes. Rien de codé en dur ailleurs."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from pydantic import BaseModel, model_validator

log = logging.getLogger("dressme.p6")

# dressmebackend/artifacts/purchase/
ARTIFACTS_DIR = Path(__file__).resolve().parents[3] / "artifacts" / "purchase"


class PurchaseConfig(BaseModel):
    # score de base  S = w_style*StyleFit + w_gain*OutfitGain + w_nonred*(1-Redundancy)
    w_style: float = 0.45
    w_gain: float = 0.35
    w_nonred: float = 0.20
    t_recommended: float = 0.62
    t_think_twice: float = 0.42
    near_duplicate_threshold: float = 0.93     # repli si M3 n'a pas de seuil par catégorie
    budget_gate: bool = True
    min_photo_confidence: float = 0.55
    # --- ajouts de l'intégration (signaux réels qui peuvent manquer) ---
    cap_on_missing_signal: bool = True         # style/vecteurs absents -> verdict plafonné à Think Twice
    good_outfit_score: float = 0.62            # seuil "bon look" si M4 ne fournit pas n_good
    # OutfitGain injecté = (1-w)*usabilité + w*gain marginal M4. Le gain marginal seul vaut ~0 pour une garde-robe
    # déjà riche (il mesure « bat-il mes MEILLEURES tenues actuelles ? »), d'où l'usabilité (« forme-t-il de bonnes tenues ? »).
    outfit_marginal_weight: float = 0.25
    usability_full_at: int = 3                 # nb de tenues valides au-delà duquel la couverture compte pour 1
    rank_pool_max: int = 60                    # nb max de produits notés en profondeur par /rank
    model_version: str = "purchase-baseline-0.1.0"
    # --- import par lien produit ---
    link_rate_limit: int = 20                  # nb max de liens par utilisateur et par fenêtre (anti-abus du fetch serveur)
    link_rate_window_s: int = 600
    link_max_images: int = 3                   # nb max d'images de la page analysées (la 1re qui correspond au titre est gardée)
    # Taux « 1 unité de devise = x TND » pour les pages en EUR/USD... Vide par défaut : on n'invente aucun taux ; sans
    # taux, la page demande le prix en TND. Exemple dans purchase_config.json : {"fx_to_tnd": {"EUR": 3.4}}
    fx_to_tnd: dict[str, float] = {}

    @model_validator(mode="after")
    def _check(self):
        assert abs(self.w_style + self.w_gain + self.w_nonred - 1) < 1e-9, "weights must sum to 1"
        assert 0 < self.t_think_twice < self.t_recommended < 1, "thresholds must be ordered"
        assert 0 <= self.outfit_marginal_weight <= 1 and self.usability_full_at >= 1
        return self


def load_config() -> PurchaseConfig:
    """Défauts du notebook, surchargés par artifacts/purchase/purchase_config.json si présent
    (accepte `{"weights": {...}}` tel qu'exporté par le notebook, ou le dict à plat)."""
    p = ARTIFACTS_DIR / "purchase_config.json"
    if p.exists():
        try:
            raw = json.loads(p.read_text())
            return PurchaseConfig(**raw.get("weights", raw))
        except Exception:                                   # config invalide -> on ne démarre pas en silence
            log.exception("purchase_config.json invalide")
            raise
    return PurchaseConfig()
