"""M5 Wardrobe Coverage: constats de categories absentes, independants de M3.

Utilise les categories P1 du compte connecte. Ce n'est ni un modele de style,
ni un diagnostic d'achat: aucune categorie n'est declaree obligatoire pour tous.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from app.contracts.item import ItemFamily, ItemRepresentation

# Explicitement distinguer shorts / pantalons longs AVANT le mapping M5 bottom.
SHORTS = {"short", "shorts", "bermuda", "bermudas"}
LONG_PANTS = {"pants", "pant", "trousers", "trouser", "jeans", "jean", "chino", "chinos",
              "slacks", "joggers", "jogger", "sweatpants", "leggings", "legging"}
OTHER_BOTTOMS = {"skirt", "skirts", "miniskirt", "maxiskirt", "midi_skirt", "culottes"}
TOPS = {"top", "tops", "shirt", "shirts", "tshirt", "t_shirt", "tee", "sweater",
        "sweatshirt", "hoodie", "blouse", "polo", "pullover", "tank_top", "tunic",
        "bodysuit", "knitwear"}
DRESSES = {"dress", "dresses", "jumpsuit", "romper", "abaya"}
OUTERWEAR = {"jacket", "coat", "cardigan", "blazer", "vest", "parka", "trench",
             "cape", "kimono", "poncho", "suit"}
SHOES = {"shoes", "shoe", "sneakers", "sneaker", "boots", "boot", "heels", "sandals", "loafers"}


def _slug(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (value or "").casefold()).strip("_")


def inspect_wardrobe_coverage(items: Iterable[ItemRepresentation]) -> list[dict[str, str]]:
    """Signale des absences *observees* dans P1; pas de produits ni de faux 'besoins'.

    La detection M3 de pieces isolees, les seuils et le ranking sont intacts.
    On ne prescrit pas automatiquement tops/bottoms a une garde-robe de robes.
    """
    counts = {"tops": 0, "bottoms": 0, "shorts": 0, "long_pants": 0,
              "dresses": 0, "outerwear": 0, "shoes": 0}
    for item in items:
        family = getattr(item.family, "value", item.family)
        cat = _slug(item.category)
        subcat = _slug(getattr(item, "subcategory", None))
        if family == ItemFamily.footwear.value:
            counts["shoes"] += 1
        elif family == ItemFamily.garment.value:
            # Une sous-categorie explicite (ex: shorts) prevaut sur 'pants'.
            if cat in SHORTS or subcat in SHORTS:
                counts["bottoms"] += 1
                counts["shorts"] += 1
            elif cat in LONG_PANTS or subcat in LONG_PANTS:
                counts["bottoms"] += 1
                counts["long_pants"] += 1
            elif cat in OTHER_BOTTOMS or subcat in OTHER_BOTTOMS:
                counts["bottoms"] += 1
            elif cat in TOPS or subcat in TOPS:
                counts["tops"] += 1
            elif cat in DRESSES or subcat in DRESSES:
                counts["dresses"] += 1
            elif cat in OUTERWEAR or subcat in OUTERWEAR:
                counts["outerwear"] += 1
        elif cat in SHOES and family == ItemFamily.accessory.value:
            # Cas defensif: chaussures rangees dans 'accessory'.
            counts["shoes"] += 1

    if not any(counts.values()):
        return []
    missing = []
    if not counts["tops"] and (counts["bottoms"] or counts["outerwear"]) and not counts["dresses"]:
        missing.append({"code": "no_top", "shop_category": "TOP", "title": "Aucun haut detecte",
                        "description": "Aucun haut n'est classe dans ton Closet. Cette categorie peut aider a completer des tenues."})
    if not counts["bottoms"] and counts["tops"] and not counts["dresses"]:
        missing.append({"code": "no_bottom", "shop_category": "BOTTOM", "title": "Aucun bas detecte",
                        "description": "Tes hauts n'ont pas de bas repertorie dans le Closet. Cela peut limiter les tenues completes."})
    if counts["shorts"] and not counts["long_pants"]:
        missing.append({"code": "no_long_pants", "shop_category": "BOTTOM", "title": "Aucun pantalon long detecte",
                        "description": "Tu possedes des shorts, mais aucun pantalon long identifie par P1. Cela peut limiter certains contextes (Work, temps frais)."})
    if not counts["shoes"] and (counts["tops"] or counts["bottoms"] or counts["dresses"]):
        missing.append({"code": "no_shoes", "shop_category": "SHOES", "title": "Aucune paire de chaussures detectee",
                        "description": "Aucune chaussure n'est repertoriee dans ton Closet. Tu peux ajouter celles que tu possedes deja."})
    return missing
