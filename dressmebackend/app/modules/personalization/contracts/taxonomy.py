"""Taxonomies partagées (PROPOSITION à valider avec l'équipe au Sprint 0).

Le document exige des taxonomies communes pour éviter que chacun invente ses labels.
Celles-ci couvrent ce dont P2 a besoin (styles du quiz, occasions, saisons, météo) ;
les catégories de vêtements sont celles de P1/P5 : à aligner avec eux.
"""
from enum import Enum


class Category(str, Enum):
    TOP = "TOP"
    BOTTOM = "BOTTOM"
    DRESS = "DRESS"
    SHOES = "SHOES"
    OUTERWEAR = "OUTERWEAR"
    ACCESSORY = "ACCESSORY"


class Style(str, Enum):
    CASUAL = "casual"
    STREETWEAR = "streetwear"
    CLASSIC = "classic"
    SPORTY = "sporty"
    ELEGANT = "elegant"
    BOHEMIAN = "bohemian"
    MINIMALIST = "minimalist"


class Color(str, Enum):
    """Palette canonique du quiz (clés en anglais, libellés français dans quiz_definition.json).
    Les couleurs des vêtements (ItemRepresentation.colors) restent des chaînes libres : à aligner avec P1."""

    BLACK = "black"
    WHITE = "white"
    GREY = "grey"
    BEIGE = "beige"
    BROWN = "brown"
    CAMEL = "camel"
    NAVY = "navy"
    BLUE = "blue"
    GREEN = "green"
    RED = "red"
    PINK = "pink"
    YELLOW = "yellow"
    ORANGE = "orange"
    PURPLE = "purple"
    SILVER = "silver"


class Occasion(str, Enum):
    CASUAL = "casual"
    WORK = "work"
    FORMAL = "formal"
    PARTY = "party"
    SPORT = "sport"


class Season(str, Enum):
    WINTER = "winter"
    SPRING = "spring"
    SUMMER = "summer"
    AUTUMN = "autumn"


class WeatherClass(str, Enum):
    COLD = "cold"
    MILD = "mild"
    WARM = "warm"
    HOT = "hot"


class ContextSource(str, Enum):
    API = "api"            # Open-Meteo
    FALLBACK = "fallback"  # saison déduite de la date (API en panne)
    MANUAL = "manual"      # saisie par l'utilisateur


class AffordStatus(str, Enum):
    OK = "ok"                # le prix tient largement dans le budget restant
    WARN = "warn"            # le prix consomme l'essentiel du reste (>= budget_warn_ratio)
    BLOCK = "block"          # le prix dépasse le reste du mois
    NO_BUDGET = "no_budget"  # aucun budget défini : on ne peut pas juger, on ne bloque pas
