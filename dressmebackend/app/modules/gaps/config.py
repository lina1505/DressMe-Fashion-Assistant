"""Configuration de la détection des gaps par compatibilité (M5 + M3). Tous les paramètres au même endroit."""
from __future__ import annotations

GAP_CONFIG = {
    # Deux pièces « vont ensemble » si la probabilité calibrée de M3 atteint ce seuil (0.5 = plus probable que non).
    "compat_threshold": 0.5,
    # Une pièce est un GAP si elle a moins de `min_partners` pièce(s) compatible(s) dans la garde-robe.
    "min_partners": 1,
    # Produits du catalogue proposés par gap, et au plus `max_per_category` par catégorie (propositions variées).
    "top_k": 3,
    "max_per_category": 2,
}

PARTNERS = {   # catégories avec lesquelles une pièce peut former une tenue (deux hauts ne se « complètent » pas)
    "top": {"bottom", "shoes", "outerwear"},
    "bottom": {"top", "shoes", "outerwear"},
    "dress": {"shoes", "outerwear"},
    "outerwear": {"top", "bottom", "dress"},
    "shoes": {"top", "bottom", "dress"},
    "accessory": {"top", "bottom", "dress"},
}
