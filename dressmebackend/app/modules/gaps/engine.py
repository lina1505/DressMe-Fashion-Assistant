"""M5 — détection des gaps PAR COMPATIBILITÉ (version d'équipe, remplace l'ancien calcul capsule/saison/tenues).

1. Gap : une pièce de la garde-robe qui a moins de `min_partners` pièce(s) compatible(s) (compatibilité M3 >=
   `compat_threshold`) parmi les pièces des catégories partenaires. Ex. : un pull qui ne va avec aucun bas,
   aucune chaussure, aucune veste de la garde-robe.
2. Élimination du gap : on propose les produits du catalogue tunisien des catégories partenaires qui sont
   compatibles avec cette pièce (même seuil), sans doublon d'une pièce déjà possédée : d'abord le meilleur produit
   de chaque catégorie partenaire (pour compléter une tenue), en évitant de reproposer un produit déjà proposé
   pour un autre gap quand une alternative compatible existe.
   Si aucun produit n'atteint le seuil, le gap est signalé comme non résolu (`resolved=False`).
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.contracts.gap import GapAnalysis, ItemGap, ProductSuggestion
from app.modules.gaps.config import GAP_CONFIG, PARTNERS
from app.modules.gaps.m3_compat import M3CompatIndex

CAT_FR = {"top": "haut", "bottom": "bas", "dress": "robe", "outerwear": "veste", "shoes": "chaussures",
          "accessory": "accessoire"}
NONE_FR = {"top": "aucun haut", "bottom": "aucun bas", "dress": "aucune robe", "outerwear": "aucune veste",
           "shoes": "aucune paire de chaussures", "accessory": "aucun accessoire"}
ORDER = ["top", "bottom", "dress", "outerwear", "shoes", "accessory"]


def _join(words: list[str], last: str) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" {last} " + words[-1]


def _fr(cats) -> str:
    """« bas, veste ou chaussures »"""
    return _join([CAT_FR[c] for c in sorted(cats, key=ORDER.index)], "ou")


def _none_fr(cats) -> str:
    """« aucun bas, aucune veste ni aucune paire de chaussures »"""
    return _join([NONE_FR[c] for c in sorted(cats, key=ORDER.index)], "ni")


def _reason(cat: str, n: int, best: float | None, partners_present: bool, n_sugg: int) -> str:
    what = f"Ta pièce ({CAT_FR[cat]})"
    if not partners_present:
        why = f"{what} n'a encore rien avec quoi se porter : {_none_fr(PARTNERS[cat])} dans ta garde-robe."
    elif n == 0:
        why = (f"{what} ne va avec aucune de tes pièces ({_fr(PARTNERS[cat])}) : "
               f"meilleure compatibilité {best:.0%}.")
    else:
        why = f"{what} ne va qu'avec {n} de tes pièces."
    fix = ((" 1 produit du catalogue tunisien va avec elle." if n_sugg == 1
            else f" {n_sugg} produits du catalogue tunisien vont avec elle.") if n_sugg
           else " Aucun produit du catalogue n'est assez compatible pour l'instant (budget ou catalogue).")
    return why + fix


def detect_gaps(user_id: str, index: M3CompatIndex, budget_tnd: float | None = None,
                ignored_item_ids: list[str] | None = None, cfg: dict = GAP_CONFIG) -> GapAnalysis:
    index.threshold = cfg["compat_threshold"]          # même seuil pour la détection et pour les produits proposés
    found, matched = [], []
    for it in index.items:
        n, best, best_id = index.wardrobe_partners(it.id)
        if n >= cfg["min_partners"]:
            matched.append(it.id)
        else:
            found.append((it, n, best, best_id))
    # les pièces les moins compatibles d'abord (sans partenaire du tout = -1) : elles choisissent leurs produits
    # en premier ; les gaps suivants évitent les produits déjà proposés quand une alternative existe
    found.sort(key=lambda f: (f[1], -1 if f[2] is None else f[2]))
    gaps, used = [], set()
    for it, n, best, best_id in found:
        sugg = index.complete_item(it.id, top_k=cfg["top_k"], max_price=budget_tnd,
                                   min_compat=cfg["compat_threshold"], max_per_category=cfg["max_per_category"],
                                   avoid=used)
        used |= {s["product_id"] for s in sugg}
        gaps.append(ItemGap(
            item_id=it.id, category=it.category, n_wardrobe_partners=n, best_wardrobe_compat=best,
            best_wardrobe_item_id=best_id, partner_categories=sorted(PARTNERS[it.category]),
            suggestions=[ProductSuggestion(**s) for s in sugg], resolved=bool(sugg),
            reason=_reason(it.category, n, best, best is not None, len(sugg))))
    return GapAnalysis(user_id=user_id, generated_at=datetime.now(timezone.utc),
                       compat_threshold=cfg["compat_threshold"], min_partners=cfg["min_partners"],
                       budget_tnd=budget_tnd, compat_model_version=index.scorer.model_version,
                       n_items_checked=len(index.items), gaps=gaps, matched_item_ids=matched,
                       style_status="ready" if index.taste_vector is not None else "unavailable",
                       style_weight=index.style_weight if index.taste_vector is not None else 0.0,
                       ranking_method="m3_compatibility_plus_p2_style" if index.taste_vector is not None
                                      else "m3_compatibility_only",
                       items_without_vector=index.items_without_vector, ignored_item_ids=ignored_item_ids or [])
