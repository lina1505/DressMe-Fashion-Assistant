"""Couleur demandée dans une recherche M6A (FR / EN / AR) -> couleurs de la palette du catalogue.

Exemples : « white sneakers », « baskets blanches », « فستان أسود ». Les couleurs des produits sont celles de la
palette du dataset (taxonomy_m4.COLOUR_MAP), donc une famille de couleur regroupe ses nuances proches
(« blanc » -> White, Off White ; « bleu » -> Blue, Navy Blue…). Fonctions pures, sans état.
"""
from __future__ import annotations

import re
from types import MappingProxyType
from typing import Mapping, Optional

# Famille -> couleurs de la palette acceptées
FAMILIES: Mapping[str, frozenset[str]] = MappingProxyType({
    "white": frozenset({"White", "Off White"}),
    "black": frozenset({"Black"}),
    "grey": frozenset({"Grey", "Charcoal", "Silver", "Grey Melange"}),
    "blue": frozenset({"Blue", "Navy Blue", "Turquoise Blue", "Teal"}),
    "navy": frozenset({"Navy Blue"}),
    "red": frozenset({"Red", "Burgundy", "Maroon"}),
    "burgundy": frozenset({"Burgundy", "Maroon"}),
    "green": frozenset({"Green", "Olive", "Sea Green", "Lime Green", "Fluorescent Green"}),
    "olive": frozenset({"Olive"}),
    "pink": frozenset({"Pink", "Rose", "Magenta"}),
    "purple": frozenset({"Purple", "Lavender", "Mauve"}),
    "brown": frozenset({"Brown", "Tan", "Coffee Brown", "Bronze", "Copper"}),
    "beige": frozenset({"Beige", "Cream", "Nude", "Khaki", "Skin", "Off White"}),
    "khaki": frozenset({"Khaki", "Olive"}),
    "yellow": frozenset({"Yellow", "Mustard", "Gold"}),
    "orange": frozenset({"Orange", "Coral", "Peach", "Rust"}),
    "gold": frozenset({"Gold"}),
    "silver": frozenset({"Silver", "Metallic"}),
    "multi": frozenset({"Multi"}),
})

# Mot (minuscules, sans article arabe « ال ») -> famille
WORDS: Mapping[str, str] = MappingProxyType({
    # EN
    "white": "white", "black": "black", "grey": "grey", "gray": "grey", "blue": "blue", "navy": "navy",
    "red": "red", "burgundy": "burgundy", "maroon": "burgundy", "green": "green", "olive": "olive",
    "pink": "pink", "purple": "purple", "violet": "purple", "brown": "brown", "beige": "beige", "cream": "beige",
    "khaki": "khaki", "yellow": "yellow", "orange": "orange", "gold": "gold", "golden": "gold", "silver": "silver",
    "multicolor": "multi", "multicolour": "multi", "multicolored": "multi", "multicoloured": "multi",
    # FR
    "blanc": "white", "blanche": "white", "blancs": "white", "blanches": "white",
    "noir": "black", "noire": "black", "noirs": "black", "noires": "black",
    "gris": "grey", "grise": "grey", "grises": "grey",
    "bleu": "blue", "bleue": "blue", "bleus": "blue", "bleues": "blue", "marine": "navy",
    "rouge": "red", "rouges": "red", "bordeaux": "burgundy",
    "vert": "green", "verte": "green", "verts": "green", "vertes": "green", "kaki": "khaki",
    "rose": "pink", "roses": "pink", "violette": "purple", "violets": "purple", "violettes": "purple",
    "marron": "brown", "marrons": "brown", "brun": "brown", "brune": "brown", "bruns": "brown", "brunes": "brown",
    "camel": "brown", "crème": "beige", "creme": "beige",
    "jaune": "yellow", "jaunes": "yellow", "doré": "gold", "dorée": "gold", "dorés": "gold", "dorées": "gold",
    "argent": "silver", "argenté": "silver", "argentée": "silver", "multicolore": "multi", "multicolores": "multi",
    # AR (arabe standard)
    "أبيض": "white", "ابيض": "white", "بيضاء": "white", "أسود": "black", "اسود": "black", "سوداء": "black",
    "رمادي": "grey", "رمادية": "grey", "أزرق": "blue", "ازرق": "blue", "زرقاء": "blue", "كحلي": "navy",
    "أحمر": "red", "احمر": "red", "حمراء": "red", "أخضر": "green", "اخضر": "green", "خضراء": "green",
    "وردي": "pink", "وردية": "pink", "بنفسجي": "purple", "بني": "brown", "بنية": "brown", "بيج": "beige",
    "أصفر": "yellow", "اصفر": "yellow", "صفراء": "yellow", "برتقالي": "orange", "ذهبي": "gold", "فضي": "silver",
})

_TOKEN = re.compile(r"[^\W\d_]+", re.UNICODE)


def colour_families(*texts: str) -> list[str]:
    """Familles de couleur citées dans les textes (ordre d'apparition, sans doublon)."""
    out: list[str] = []
    for text in texts:
        for tok in _TOKEN.findall((text or "").lower()):
            fam = WORDS.get(tok) or (WORDS.get(tok[2:]) if tok.startswith("ال") else None)
            if fam and fam not in out:
                out.append(fam)
    return out


def palette_for(families: list[str]) -> frozenset[str]:
    return frozenset().union(*(FAMILIES[f] for f in families)) if families else frozenset()


def family_of(value: Optional[str]) -> Optional[str]:
    """Famille d'une couleur donnée explicitement (« white », « blanc », « White »…), None si inconnue."""
    fams = colour_families(value or "")
    if fams:
        return fams[0]
    v = (value or "").strip().lower()
    return v if v in FAMILIES else None
