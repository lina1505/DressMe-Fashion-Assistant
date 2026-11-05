"""Configuration centralisée de P2.

Règle du Sprint 0 : AUCUN nombre magique dans le code des services.
Tout paramètre réglable (k, poids Rocchio, seuils météo, gates budget...) vit ici.
Les valeurs de départ viennent de mon benchmark simulé : à re-valider avec les
vrais embeddings de P1.

Surcharge possible sans toucher au code : variable d'environnement
DRESSME_CONFIG=/chemin/config.json (seules les clés présentes sont remplacées).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    # --- Stockage -------------------------------------------------------
    # All personalization state is stored in PostgreSQL; no P2_DB_PATH.

    # --- Embeddings -----------------------------------------------------
    # 768 : Marqo-FashionSigLIP (backbone de P1).
    embedding_dim: int = 768
    # Si P1 change de modèle, tous les vecteurs utilisateur en cache sont invalides.
    model_version: str = "p1-unset"   # à remplacer par le `model_revision` de P1 (with_overrides)

    # --- Taste vector (M1) ----------------------------------------------
    # alpha(n) = k / (k + n) : poids du prior du quiz, n = taille de la garde-robe.
    # Benchmark simulé : k entre 3 et 5 meilleur que 10 pour les petites garde-robes.
    prior_k: float = 4.0
    # poids d'une pièce = 1 + log(1 + ports)
    wear_weight_base: float = 1.0

    # --- Quiz (M1) ------------------------------------------------------
    # Poids du style classé 1er, 2e, 3e au quiz (le 1er choix compte le plus).
    quiz_rank_weights: tuple = (1.0, 0.6, 0.35)
    # Force du rejet : p = normalize( likes_pondérés - gamma * moyenne(styles rejetés) )
    quiz_dislike_gamma: float = 0.3

    # --- Feedback Rocchio (priorité "Should") -----------------------------
    rocchio_a: float = 1.0   # poids du profil actuel
    # b et g : compromis mesuré en simulation (notebook, section 7). b/g grands = le goût s'adapte vite quand
    # le quiz est périmé, mais réagit plus aux clics erratiques. 0.6/0.3 (valeurs du document) corrigeaient
    # un quiz périmé trop lentement ; 1.5/0.5 est un compromis. À re-valider avec les vrais embeddings de P1.
    rocchio_b: float = 1.5   # attirance vers les pièces aimées
    rocchio_g: float = 0.5   # éloignement des pièces rejetées (< b : un rejet en dit moins)
    # Force d'un groupe de feedbacks : n_eff / (n_eff + k). 1 like = signal léger, 10 likes = signal fort.
    feedback_k: float = 3.0
    # Un feedback perd la moitié de son poids après ce nombre de jours (le goût évolue : le récent compte plus).
    feedback_half_life_days: float = 45.0

    # --- Profil de style (garde-robe -> distribution de styles) ---------------
    # Un style est « dominant » si sa part pondérée (par les ports) dans la garde-robe est >= ce seuil.
    # Valeur de départ non validée sur de vraies garde-robes.
    style_profile_min_share: float = 0.2

    # --- Achats ---------------------------------------------------------
    purchase_weight: float = 0.15       # contribution faible d'un achat confirmé
    purchase_half_life_days: float = 60.0

    # --- StyleMatch -----------------------------------------------------
    # "cosine01" = (cos+1)/2 ; "percentile" = rang du score parmi la garde-robe
    style_match_mode: str = "cosine01"

    # --- Contexte -------------------------------------------------------
    weather_cold_max_c: float = 12.0
    weather_mild_max_c: float = 20.0
    weather_warm_max_c: float = 28.0    # au-dessus : "hot"
    rain_mm_threshold: float = 0.5
    weather_cache_minutes: int = 60

    # --- Budget (en TND) ---------------------------------------------------
    budget_warn_ratio: float = 0.8      # prix >= 80 % du budget restant : avertissement
    budget_block_if_over_remaining: bool = True  # prix > reste : gate fermé (P6 peut bloquer)

    def with_overrides(self, **kw) -> "Settings":
        return replace(self, **kw)


def load_settings() -> Settings:
    base = Settings()
    path = os.environ.get("DRESSME_CONFIG")
    if not path:
        return base
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    allowed = {f.name for f in fields(Settings)}
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"Clés de config inconnues : {sorted(unknown)}")
    # JSON n'a pas de tuples : on convertit les listes pour les champs dont le défaut est un tuple
    data = {k: (tuple(v) if isinstance(getattr(base, k), tuple) else v) for k, v in data.items()}
    return replace(base, **data)


settings = load_settings()
