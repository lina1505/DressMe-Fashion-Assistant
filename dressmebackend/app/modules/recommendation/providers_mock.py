"""Implémentations de REMPLACEMENT (mocks) des ports, en attendant les modules des collègues.

Chaque classe reprend À L'IDENTIQUE une cellule du notebook v6 et déclare dans ``info`` :
- ``kind="mock"`` : ses résultats ne sont jamais présentés comme ceux d'un modèle réel ;
- ``owner`` : le membre qui fournira l'implémentation réelle.

| Classe                 | Notebook                         | Remplacée par            |
|------------------------|----------------------------------|--------------------------|
| StandinCompatibility   | §2  compat_standin (MOCK[M3])    | remplacé par M3 (P2) en production ; gardé pour les tests de parité |
| NotebookContextRules   | §3  règles occasion/météo (MOCK[M1]) | P2 : moteur de contexte |
| CentroidTasteProfile   | §11b taste vector de U_REAL      | P2 : get_user_profile     |
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence
from uuid import UUID

import numpy as np

from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import Catalog
from app.modules.recommendation.ports import Context, ProviderInfo, UserProfileM4
from app.modules.recommendation.taxonomy_m4 import SEASONS


def season_consistency(s1: str, s2: str) -> float:
    """Notebook §2 (utilisée par la compatibilité ET par le contexte)."""
    d = abs(SEASONS.index(s1) - SEASONS.index(s2))
    d = min(d, 4 - d)
    return [1.0, 0.8, 0.5][d]


# ===========================================================================
# MOCK de la compatibilité (couleur / usage / saison) — remplacé par M3 (P2) en production, gardé pour la parité notebook
# ===========================================================================
NEUTRAL = frozenset({"Black", "White", "Grey", "Navy Blue", "Beige", "Cream", "Off White", "Brown", "Khaki", "Charcoal",
                     "Silver", "Tan", "Grey Melange", "Taupe", "Nude", "Steel", "Skin", "Coffee Brown", "Mushroom Brown",
                     "Metallic"})
HUE: Mapping[str, int] = {
    "Red": 0, "Maroon": 355, "Burgundy": 350, "Rust": 15, "Orange": 30, "Peach": 25, "Coral": 10, "Mustard": 48,
    "Yellow": 55, "Gold": 50, "Lime Green": 75, "Olive": 80, "Green": 120, "Sea Green": 150, "Teal": 175,
    "Turquoise Blue": 180, "Blue": 220, "Lavender": 260, "Purple": 280, "Magenta": 310, "Pink": 335, "Rose": 345,
    "Fluorescent Green": 100, "Mauve": 290}
FORMALITY: Mapping[str, int] = {"Formal": 3, "Smart Casual": 2, "Party": 2, "Casual": 1, "Travel": 1, "Sports": 0, "Home": 0}


def colour_harmony(c1: str, c2: str) -> float:
    n1, n2 = c1 in NEUTRAL, c2 in NEUTRAL
    if n1 and n2:
        return 0.95
    if n1 or n2:
        return 0.85
    if c1 not in HUE or c2 not in HUE:
        return 0.7
    d = abs(HUE[c1] - HUE[c2])
    d = min(d, 360 - d)
    if d <= 30:
        return 0.9
    if d <= 60:
        return 0.7
    if d >= 150:
        return 0.85
    if d >= 90:
        return 0.55
    return 0.45


def usage_consistency(u1: str, u2: str) -> float:
    if u1 == "Ethnic" or u2 == "Ethnic":
        return 1.0 if u1 == u2 else 0.4
    return max(0.0, 1 - 0.3 * abs(FORMALITY.get(u1, 1) - FORMALITY.get(u2, 1)))


class StandinCompatibility:
    """MOCK de la compatibilité. Règles explicites, PAS un modèle appris. Production : M3 (M4_COMPAT_PROVIDER=m3)."""

    info = ProviderInfo(name="compat_standin_rules", kind="mock", version=conf.STANDIN_COMPAT_VERSION, owner="P2",
                        note="0.45 harmonie couleur + 0.35 cohérence d'usage + 0.20 saison (notebook §2)")

    def score_pairs(self, catalog: Catalog, pairs: Sequence[tuple[int, int]]) -> list[float]:
        col, use, sea = catalog.col, catalog.use, catalog.sea
        return [0.45 * colour_harmony(col[i], col[j]) + 0.35 * usage_consistency(use[i], use[j])
                + 0.20 * season_consistency(sea[i], sea[j]) for i, j in pairs]


# ===========================================================================
# MOCK P2 — règles de contexte (occasion / météo) par type d'article
# ===========================================================================
OCC_AFFINITY: Mapping[str, Mapping[str, float]] = {
    "work": {"Formal": 1.0, "Smart Casual": 0.9, "Casual": 0.4},
    "casual": {"Casual": 1.0, "Smart Casual": 0.8, "Travel": 0.8, "Sports": 0.4},
    "sport": {"Sports": 1.0},
    "party": {"Party": 1.0, "Smart Casual": 0.8, "Formal": 0.6, "Ethnic": 0.6, "Casual": 0.4},
}
BLOCKED_ARTICLES: Mapping[str, frozenset[str]] = {
    "sport": frozenset({"Heels", "Formal Shoes", "Flats", "Sandals", "Blazers", "Waistcoat", "Nehru Jackets", "Dresses",
                        "Jumpsuit", "Skirts", "Kurtas", "Kurtis", "Tunics", "Churidar", "Salwar", "Jeans", "Trousers"}),
    "work": frozenset({"Flip Flops", "Sports Sandals", "Sports Shoes", "Shorts", "Track Pants"}),
    "party": frozenset({"Flip Flops", "Sports Sandals", "Sports Shoes", "Track Pants"}),
    "casual": frozenset(),
}
OPEN_SHOES = frozenset({"Sandals", "Flip Flops", "Sports Sandals"})
HOT_BLOCKED = frozenset({"Sweaters", "Sweatshirts"})
COLD_BLOCKED = frozenset({"Shorts", "Capris"})
RAIN_OUTERWEAR = frozenset({"Rain Jacket", "Jackets"})
RAIN_BOTTOMS_BLOCKED = frozenset({"Shorts", "Capris", "Skirts"})
RAIN_SHOES_BLOCKED = OPEN_SHOES | {"Flats", "Heels"}


def target_season(t: float) -> str:
    return "Winter" if t < 12 else "Fall" if t < 18 else "Spring" if t <= 25 else "Summer"


class NotebookContextRules:
    """MOCK de P2 (contexte). Contraintes dures et score souple du notebook §3."""

    info = ProviderInfo(name="context_rules_notebook_v6", kind="mock", version="ctx-rules-v6", owner="P2",
                        note="occasion / météo par type d'article ; tags chaleur et pluie = table par article")

    def __init__(self, cfg: Mapping[str, Any] | None = None):
        cfg = cfg or conf.engine_cfg()
        self.hot_c, self.cold_c, self.rain_mm = cfg["hot_c"], cfg["cold_c"], cfg["rain_mm"]
        self.ctx_w = dict(cfg["ctx_w"])
        self.hard_min_affinity = cfg["hard_min_affinity"]

    def is_rainy(self, ctx: Context) -> bool:
        return ctx.get("precip_mm", 0) >= self.rain_mm

    @staticmethod
    def occasion_affinity(occ: str, use: str) -> float:
        return OCC_AFFINITY[occ].get(use, 0.2)

    def item_ok_for_occasion(self, cat: Catalog, i: int, occ: str) -> bool:
        return (self.occasion_affinity(occ, cat.use[i]) >= self.hard_min_affinity
                and cat.art[i] not in BLOCKED_ARTICLES.get(occ, ()))

    def item_ok_for_weather(self, cat: Catalog, i: int, ctx: Context) -> bool:
        t, a, rainy = ctx["temp_c"], cat.art[i], self.is_rainy(ctx)
        if t > self.hot_c and ((cat.slot[i] == "OUTERWEAR" and not (rainy and a == "Rain Jacket")) or a in HOT_BLOCKED):
            return False
        if t < self.cold_c and (a in OPEN_SHOES or a in COLD_BLOCKED):
            return False
        if rainy:
            if a in RAIN_SHOES_BLOCKED or a in RAIN_BOTTOMS_BLOCKED:
                return False
            if cat.slot[i] == "OUTERWEAR" and a not in RAIN_OUTERWEAR:
                return False
        return True

    def item_allowed(self, cat: Catalog, i: int, ctx: Context) -> bool:
        return self.item_ok_for_occasion(cat, i, ctx["occasion"]) and self.item_ok_for_weather(cat, i, ctx)

    def target_warmth(self, t: float) -> float:
        return min(1.0, max(0.0, (self.hot_c - t) / self.hot_c))

    def weather_fit(self, cat: Catalog, i: int, ctx: Context):
        parts = []
        if cat.warmth[i] is not None:
            parts.append(1.0 - abs(float(cat.warmth[i]) - self.target_warmth(ctx["temp_c"])))
        if self.is_rainy(ctx) and cat.rain_ok[i] is not None:
            parts.append(float(cat.rain_ok[i]))
        return sum(parts) / len(parts) if parts else None

    def item_context_score(self, cat: Catalog, i: int, ctx: Context) -> float:
        cw = self.ctx_w
        terms = [(cw["occasion"], self.occasion_affinity(ctx["occasion"], cat.use[i])),
                 (cw["season"], season_consistency(cat.sea[i], target_season(ctx["temp_c"])))]
        wf = self.weather_fit(cat, i, ctx)
        if wf is not None:
            terms.append((cw["weather"], wf))
        return sum(w * v for w, v in terms) / sum(w for w, _ in terms)


# ===========================================================================
# MOCK P2 — profil : taste vector = centroïde des pièces portées (portés égaux)
# ===========================================================================
class CentroidTasteProfile:
    """MOCK de P2 : pas d'historique de port ni de quiz ; centroïde des vêtements (U_REAL du notebook)."""

    info = ProviderInfo(name="taste_centroid_equal_wears", kind="mock", version="profile-centroid-v1", owner="P2",
                        note="wear-weighted centroid avec portés = 1 (aucun historique réel)")

    def get_profile(self, user_id: UUID, catalog: Catalog, wardrobe: Sequence[int]) -> UserProfileM4:
        w = np.array(sorted(set(int(i) for i in wardrobe)), dtype=int)
        if w.size == 0:
            tv = np.zeros(catalog.space.dim, dtype=float)
        else:
            wears = np.ones(len(w), dtype=int)
            tv = (catalog.emb[w] * wears[:, None]).sum(0)
            tv /= np.linalg.norm(tv)
        return UserProfileM4(user_id=user_id, taste_vector=tv, embedding_space=catalog.space, info=self.info)
