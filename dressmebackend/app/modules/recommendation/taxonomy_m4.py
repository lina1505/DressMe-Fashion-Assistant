"""Taxonomie M4 et correspondances P1 -> M4.

Origine : notebook ``v6version-finale.ipynb`` (identique à ``nb2-assemblage-P1-v6``),
cellules §1 (SLOT_OF / ACCESSORY_OF), §1 couche Item (WARMTH_MOCK / RAIN_MOCK) et
§11b (tables P1_*, COLOUR_MAP, sleeve_adj). Les valeurs sont reprises À L'IDENTIQUE ;
le test de parité (lot 2) les compare au source du notebook.

Vocabulaire des articles = celui du dataset ``ashraq/fashion-product-images-small``,
qui est aussi exactement celui d'AutoCatalog (label_maps.json, articleType) utilisé par P1.

Ce module ne contient que des données et des fonctions pures : aucun accès base,
aucun modèle, aucun état mutable.
"""
from __future__ import annotations

import re
from types import MappingProxyType
from typing import Mapping

# ---------------------------------------------------------------------------
# Slots et articles (notebook §1)
# ---------------------------------------------------------------------------
SLOT_OF: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "TOP": ("Tshirts", "Shirts", "Tops", "Sweatshirts", "Sweaters", "Kurtas", "Kurtis", "Tunics"),
    "BOTTOM": ("Jeans", "Trousers", "Shorts", "Skirts", "Track Pants", "Capris", "Leggings", "Jeggings", "Churidar", "Salwar"),
    "OUTERWEAR": ("Jackets", "Blazers", "Waistcoat", "Shrug", "Rain Jacket", "Nehru Jackets"),
    "DRESS": ("Dresses", "Jumpsuit"),
    "SHOES": ("Casual Shoes", "Formal Shoes", "Sports Shoes", "Heels", "Flats", "Sandals", "Sports Sandals", "Flip Flops"),
})

# Accessoires : slots OPTIONNELS, hors templates de base.
ACCESSORY_OF: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "BAG": ("Handbags", "Backpacks", "Clutches"),
    "WATCH": ("Watches",),
    "JEWELRY": ("Earrings", "Necklace and Chains", "Bracelet", "Ring", "Pendant"),
    "EYEWEAR": ("Sunglasses",),
})

ART2SLOT: Mapping[str, str] = MappingProxyType(
    {a: s for s, arts in SLOT_OF.items() for a in arts}
    | {a: s for s, arts in ACCESSORY_OF.items() for a in arts}
)

CORE_SLOTS: tuple[str, ...] = tuple(SLOT_OF)            # ordre = SLOT_ORDER du notebook
ACCESSORY_SLOTS: tuple[str, ...] = tuple(ACCESSORY_OF)
SEASONS: tuple[str, ...] = ("Winter", "Spring", "Summer", "Fall")

# ---------------------------------------------------------------------------
# Tags météo par type d'article (notebook §1, « MOCK[M2] »).
# P1 ne fournit pas encore de tags chaleur / pluie par pièce : table grossière par article.
# ---------------------------------------------------------------------------
WARMTH_MOCK: Mapping[str, float] = MappingProxyType({
    "Tshirts": .2, "Tops": .15, "Shirts": .35, "Kurtas": .3, "Kurtis": .3, "Tunics": .3, "Sweatshirts": .7, "Sweaters": .8,
    "Jeans": .55, "Trousers": .5, "Shorts": .1, "Skirts": .3, "Track Pants": .5, "Capris": .25, "Leggings": .4, "Jeggings": .4,
    "Churidar": .4, "Salwar": .4, "Jackets": .8, "Blazers": .5, "Waistcoat": .4, "Shrug": .3, "Rain Jacket": .6, "Nehru Jackets": .5,
    "Dresses": .3, "Jumpsuit": .35, "Casual Shoes": .5, "Formal Shoes": .5, "Sports Shoes": .5, "Heels": .3, "Flats": .3,
    "Sandals": .1, "Sports Sandals": .15, "Flip Flops": .05,
})
RAIN_MOCK: Mapping[str, float] = MappingProxyType({
    "Rain Jacket": 1.0, "Jackets": .7, "Blazers": .3, "Waistcoat": .2, "Shrug": .1, "Nehru Jackets": .2,
    "Sports Shoes": .8, "Casual Shoes": .7, "Formal Shoes": .5, "Heels": .2, "Flats": .2, "Sandals": 0.0, "Sports Sandals": .1, "Flip Flops": 0.0,
    "Jeans": .7, "Trousers": .7, "Track Pants": .7, "Leggings": .6, "Shorts": .2, "Skirts": .2, "Capris": .3,
})


# ---------------------------------------------------------------------------
# Correspondances P1 -> M4 (notebook §11b)
# ---------------------------------------------------------------------------
def p1_slug(value: str | None) -> str:
    """Même slug que ``app/core/taxonomy.py::slug`` de P1, SANS le repli 'unknown'
    (identique à ``_k`` du notebook : une valeur vide donne '')."""
    return re.sub(r"[^a-z0-9]+", "_", (value or "").strip().casefold()).strip("_")


def _keyed(table: dict[str, str]) -> Mapping[str, str]:
    return MappingProxyType({p1_slug(k): v for k, v in table.items()})


# Vêtements : clé = slug de la catégorie P1 (MODA via clothing_category).
P1_ART: Mapping[str, str] = _keyed({
    "shirt": "Shirts", "tshirt": "Tshirts", "t-shirt": "Tshirts", "top": "Tops", "blouse": "Tops",
    "sweatshirt": "Sweatshirts", "hoodie": "Sweatshirts", "sweater": "Sweaters", "cardigan": "Sweaters",
    "pants": "Trousers", "trousers": "Trousers", "jeans": "Jeans", "skirt": "Skirts", "shorts": "Shorts",
    "dress": "Dresses", "jumpsuit": "Jumpsuit", "jacket": "Jackets", "coat": "Jackets", "blazer": "Blazers",
    "vest": "Waistcoat",
})
# Bijoux / lunettes / accessoires : clé = slug de l'articleType AutoCatalog (ou de la subCategory).
P1_ACC: Mapping[str, str] = _keyed({
    "ring": "Ring", "earring": "Earrings", "earrings": "Earrings", "bracelet": "Bracelet", "bangle": "Bracelet",
    "necklace": "Necklace and Chains", "necklace_and_chains": "Necklace and Chains", "chain": "Necklace and Chains",
    "pendant": "Pendant", "watch": "Watches", "sunglasses": "Sunglasses", "glasses": "Sunglasses",
    "backpack": "Backpacks", "clutch": "Clutches",
})
# Chaussures : articleType AutoCatalog conservé quand P1 le donne.
P1_SHOE: Mapping[str, str] = MappingProxyType({
    "casual_shoes": "Casual Shoes", "formal_shoes": "Formal Shoes", "sports_shoes": "Sports Shoes", "heels": "Heels",
    "flats": "Flats", "sandals": "Sandals", "sandal": "Sandals", "sports_sandals": "Sports Sandals", "flip_flops": "Flip Flops",
})
# Sacs portés avec une tenue (wallets exclus).
P1_BAG: Mapping[str, str] = MappingProxyType({
    "handbags": "Handbags", "handbag": "Handbags", "bags": "Handbags", "backpacks": "Backpacks", "backpack": "Backpacks",
    "clutches": "Clutches", "clutch": "Clutches",
})
# P1 ne fournit pas `usage` : déduit du premier style_tag reconnu (hypothèse du notebook, à valider).
P1_USAGE: Mapping[str, str] = MappingProxyType({
    "formal": "Formal", "elegant": "Formal", "business": "Formal", "professional": "Formal",
    "chic": "Smart Casual", "classic": "Smart Casual", "preppy": "Smart Casual",
    "casual": "Casual", "trendy": "Casual", "streetwear": "Casual", "bohemian": "Casual", "edgy": "Casual",
    "sporty": "Sports", "sport": "Sports", "athletic": "Sports",
    "party": "Party", "glamorous": "Party",
})
DEFAULT_USAGE = "Casual"

# Couleurs Florence (texte libre) -> vocabulaire du dataset.
COLOUR_MAP: Mapping[str, str] = MappingProxyType({
    "black": "Black", "white": "White", "gray": "Grey", "grey": "Grey", "silver": "Silver", "charcoal": "Charcoal",
    "navy": "Navy Blue", "navy blue": "Navy Blue", "blue": "Blue", "light blue": "Blue", "dark blue": "Navy Blue",
    "teal": "Teal", "turquoise": "Turquoise Blue", "green": "Green", "olive": "Olive", "dark green": "Green",
    "red": "Red", "burgundy": "Burgundy", "maroon": "Maroon", "wine": "Burgundy", "orange": "Orange", "coral": "Coral",
    "peach": "Peach", "yellow": "Yellow", "mustard": "Mustard", "gold": "Gold", "pink": "Pink", "rose": "Rose",
    "magenta": "Magenta", "purple": "Purple", "violet": "Purple", "lavender": "Lavender", "brown": "Brown", "tan": "Tan",
    "beige": "Beige", "cream": "Cream", "off white": "Off White", "ivory": "Off White", "khaki": "Khaki", "nude": "Nude",
    "multi": "Multi", "multicolor": "Multi", "multicolour": "Multi", "multicolored": "Multi",
})

# ---------------------------------------------------------------------------
# Ajouts de la politique « strict » (décision D3) — absents du notebook.
# ---------------------------------------------------------------------------
# Masters MODA qui sont réellement des vêtements : seuls eux peuvent recevoir un article par défaut.
GARMENT_MASTERS: frozenset[str] = frozenset({"topwear", "bottomwear", "outerwear", "dress"})
# Labels MODA « category » (artifacts/models/moda-ner-v-crop/vocabulary.json) qui ne sont PAS des vêtements
# de tenue : jamais transformés en haut / bas par défaut (slug P1 et label brut).
NON_GARMENT_MODA: frozenset[str] = frozenset({
    "bag_wallet", "belt", "glasses", "glove", "hat", "headband_head_covering_hair_accessory", "leg_warmer",
    "scarf", "shoe", "sock", "tie", "tights_stockings", "umbrella", "watch",
})
# articleType AutoCatalog synonymes exacts d'un article M4 (label_maps.json) : 'Rucksacks' == 'Backpacks'.
STRICT_EXTRA_BAG: Mapping[str, str] = MappingProxyType({"rucksacks": "Backpacks"})


def p1_colour(value: str | None) -> str:
    """Couleur P1 -> palette du dataset ; inconnue : gardée telle quelle (title case), comme le notebook."""
    c = (value or "").strip().lower()
    return COLOUR_MAP.get(c, c.title())


def sleeve_adj(value: str | None) -> float:
    """Correction de chaleur selon la longueur de manche détectée par P1 (notebook §11b)."""
    v = (value or "").lower()
    if "sleeveless" in v or v in ("none", "no sleeves", "strapless"):
        return -0.20
    if "short" in v or "cap" in v:
        return -0.10
    if "elbow" in v or "three" in v or "3/4" in v:
        return -0.05
    return 0.0


def p1_usage(style_tags: list[str] | None) -> str:
    """Usage = premier style_tag reconnu (ordre des tags conservé), sinon 'Casual'."""
    return next((P1_USAGE[t.lower()] for t in (style_tags or []) if t.lower() in P1_USAGE), DEFAULT_USAGE)
