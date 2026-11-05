"""P1 (catégories fines) / M6A (BOTTOM, top...) -> les 5 emplacements du module P6.

VERIFY : confronter ce dictionnaire à l'enum réelle de `app/contracts/item.py` (ItemFamily / category)
et à `app/modules/recommendation/taxonomy_m4.py`. Si taxonomy_m4 expose déjà une fonction de
projection, la réutiliser ici (une seule taxonomie dans le projet) et supprimer ce dictionnaire.
Les catégories inconnues (accessoires, etc.) retournent None : elles ne sont ni notées ni comptées.
"""
from __future__ import annotations

from typing import Optional

_SLOT = {
    "TOP": {"top", "tops", "t-shirt", "tshirt", "tee", "shirt", "blouse", "polo", "tank", "tank_top", "sweater",
            "sweatshirt", "hoodie", "cardigan", "knitwear", "jumper", "topwear"},
    "BOTTOM": {"bottom", "bottoms", "pants", "trousers", "jeans", "shorts", "skirt", "leggings", "joggers", "bottomwear"},
    "DRESS": {"dress", "dresses", "jumpsuit", "romper", "onepiece", "one_piece"},
    "OUTERWEAR": {"outerwear", "jacket", "coat", "blazer", "parka", "windbreaker", "vest", "trench"},
    "SHOES": {"shoes", "shoe", "sneakers", "boots", "sandals", "heels", "loafers", "footwear", "flats", "casual_shoes", "sports_shoes", "formal_shoes", "flip_flops", "sandal", "boot"},
}
_LOOKUP = {name: slot for slot, names in _SLOT.items() for name in names}


def to_slot(category: Optional[str]) -> Optional[str]:
    if not category:
        return None
    key = str(category).strip().lower().replace(" ", "_")
    return _LOOKUP.get(key) or (key.upper() if key.upper() in _SLOT else None)
