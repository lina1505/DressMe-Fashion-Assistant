"""Pont P1 -> M5 : ItemRepresentation (contrat P1) -> WardrobeItem (6 catégories P3).

Les catégories de P1 sont fines (cardigan, tshirt, pants, ring...) ; M5 travaille avec 6 catégories.
Règle de cohérence : on suit le MÊME mapping que le catalogue (cardigan -> outerwear, hoodie -> top...).
Un item dont la catégorie ne peut pas être rapprochée est IGNORÉ et remonté dans GapAnalysis.ignored_item_ids.
"""
from __future__ import annotations

import re

from app.contracts.item import ItemFamily, ItemRepresentation
from app.modules.gaps.models import WardrobeItem
from app.modules.market.normalize import map_from_title

# Catégories fines de P1 (slugs de app/core/taxonomy.py + sorties usuelles) -> catégorie P3.
P1_GARMENT_TO_P3: dict[str, str] = {
    # hauts
    "shirt": "top", "top": "top", "tshirt": "top", "t_shirt": "top", "sweatshirt": "top",
    "blouse": "top", "sweater": "top", "pullover": "top", "hoodie": "top", "polo": "top",
    "tank_top": "top", "tunic": "top", "knitwear": "top", "bodysuit": "top",
    # bas
    "pants": "bottom", "trousers": "bottom", "jeans": "bottom", "skirt": "bottom",
    "shorts": "bottom", "leggings": "bottom", "bermuda": "bottom",
    # robes / combinaisons
    "dress": "dress", "jumpsuit": "dress", "romper": "dress", "abaya": "dress",
    # vestes
    "jacket": "outerwear", "coat": "outerwear", "cardigan": "outerwear", "blazer": "outerwear",
    "vest": "outerwear", "parka": "outerwear", "trench": "outerwear", "cape": "outerwear",
    "kimono": "outerwear", "poncho": "outerwear", "suit": "outerwear",
}
FAMILY_TO_P3: dict[ItemFamily, str] = {
    ItemFamily.footwear: "shoes",
    ItemFamily.bag: "accessory",
    ItemFamily.jewelry: "accessory",
    ItemFamily.watch: "accessory",
    ItemFamily.accessory: "accessory",
}
COLOR_ALIASES = {"gray": "grey", "silver": "grey", "tan": "beige", "offwhite": "white", "off_white": "white",
                 "navy_blue": "navy", "jeans": "denim"}
_SEASONS = {"winter": "winter", "hiver": "winter", "autumn": "autumn", "fall": "autumn", "automne": "autumn",
            "spring": "spring", "printemps": "spring", "summer": "summer", "ete": "summer", "été": "summer"}


def map_category(item: ItemRepresentation) -> str | None:
    """Catégorie P3 d'un item P1, ou None si impossible (jamais de devinette silencieuse)."""
    if item.family in FAMILY_TO_P3:
        return FAMILY_TO_P3[item.family]
    if item.family != ItemFamily.garment:
        return None                                   # family=unknown
    cat = re.sub(r"[^a-z0-9]+", "_", item.category.casefold()).strip("_")
    if cat in P1_GARMENT_TO_P3:
        return P1_GARMENT_TO_P3[cat]
    fallback = map_from_title(cat.replace("_", " "))  # même vocabulaire que le catalogue
    return fallback if fallback in {"top", "bottom", "dress", "outerwear"} else None


def normalize_color(c: str) -> str:
    c = re.sub(r"[^a-z]+", "_", c.casefold()).strip("_")
    return COLOR_ALIASES.get(c, c)


def parse_seasons(season: str | None) -> list[str]:
    """attributes.season est une estimation informative (texte libre) : inconnu ou ambigu -> ['all']."""
    if not season:
        return ["all"]
    low = season.casefold()
    if re.search(r"\ball\b|toute|année|annee", low):
        return ["all"]
    found = sorted({v for k, v in _SEASONS.items() if re.search(rf"\b{k}\b", low)})
    return found or ["all"]


def to_wardrobe_item(item: ItemRepresentation) -> WardrobeItem | None:
    cat = map_category(item)
    if cat is None:
        return None
    colors: list[str] = []
    for c in [item.attributes.primary_color, *item.attributes.secondary_colors]:
        if c:
            n = normalize_color(c)
            if n and n not in colors:
                colors.append(n)
    return WardrobeItem(id=str(item.item_id), category=cat, colors=colors,
                        seasons=parse_seasons(item.attributes.season))


def adapt_wardrobe(items: list[ItemRepresentation]) -> tuple[list[WardrobeItem], list[str]]:
    """Renvoie (items utilisables, ids ignorés)."""
    ok, ignored = [], []
    for it in items:
        w = to_wardrobe_item(it)
        (ok.append(w) if w else ignored.append(str(it.item_id)))
    return ok, ignored



# Les loaders mocks/HTTP x-dev-user-id de la version de groupe ne sont PAS inclus.
# La route M5 utilise uniquement app.db.wardrobe_repository avec require_user.
