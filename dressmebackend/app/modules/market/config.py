"""Configuration P3 / M0 + Maps : tout ce qui est parametrable est ici, rien n'est code en dur ailleurs."""
from __future__ import annotations

import os
from pathlib import Path

HEADERS = {"User-Agent": "DressMeBot/0.1 (projet académique)"}

SOURCES = {
    "annou":    {"base_url": "https://annou.tn",     "platform": "shopify"},
    "guyagang": {"base_url": "https://guyagang.com", "platform": "woocommerce"},
    "mabrouk":  {"base_url": "https://mabrouk.tn",   "platform": "woocommerce"},
}

STALE_AFTER_DAYS = 7
UPDATE_COLS = ["title", "brand", "price_tnd", "url", "image_url", "category", "availability"]

# Ordre important : le premier groupe qui correspond gagne.
KEYWORDS: list[tuple[str, set[str]]] = [
    ("exclude",   {"pantie", "lingerie", "culotte", "soutien", "pyjama", "maillot",
                   "underwear", "slip", "shorty", "brassiere", "collant",
                   "candle", "bougie", "gift", "cadeau", "incense", "smudge", "palo"}),
    ("bundle",    {"ensemble", "set", "pack", "lot"}),
    ("dress",     {"combinaison", "jumpsuit"}),           # avant outerwear : "combinaison à cape"
    ("outerwear", {"gilet", "cardigan", "veste", "manteau", "blazer", "kimono",
                   "parka", "doudoune", "trench", "cape", "jacket", "coat",
                   "overshirt", "poncho"}),
    ("dress",     {"robe", "dress", "abaya", "jebba", "caftan", "kaftan"}),
    ("bottom",    {"pantalon", "pants", "pant", "trouser", "trousers", "jean",
                   "jupe", "skirt", "short", "legging", "bermuda", "jogging",
                   "pantacheville", "pantacourt", "corsaire"}),
    ("top",       {"top", "tee", "tshirt", "shirt", "chemise", "blouse", "pull",
                   "pullover", "sweat", "knitwear", "tricot", "tunique",
                   "debardeur", "polo", "hoodie", "body"}),
    ("shoes",     {"shoe", "basket", "sandale", "chaussure", "escarpin", "boots",
                   "botte", "mocassin", "ballerine", "sneaker", "mule", "bottine"}),
    ("accessory", {"sac", "ceinture", "foulard", "hijab", "echarpe", "bonnet",
                   "casquette", "lunettes", "bijou", "collier", "accessoire"}),
]
STOP = {"the", "la", "le", "les", "de", "du"}

# Affinage des vestes (appliqué APRES KEYWORDS, seulement si le résultat est "outerwear") :
# - une pièce sans manches portée comme un haut (« Waist Coat », « Veste sans manches ») -> top,
#   sauf les doudounes sans manches (vraies vestes) ;
# - une jupe dont le titre contient un mot de veste (« Baloon Skirt Parka ») -> bottom.
# Les mots composés sont aussi cherchés collés (« waist coat » -> "waistcoat", « sans manches » -> "sansmanches").
SLEEVELESS_TOP = {"waistcoat", "sansmanche", "sansmanches", "sleeveless", "debardeur"}
PADDED_OUTERWEAR = {"puffer", "doudoune", "matelasse", "padded"}
SKIRT_WORDS = {"jupe", "skirt"}

STORE_CONFIG = {
    "shop_types": {"clothes", "shoes", "boutique", "fashion_accessories", "bag", "second_hand"},
    "retailers": ["annou", "guyagang", "mabrouk"],
    "fripe_words": ("fripe", "friperie", "فريب", "second hand", "secondhand", "seconde main"),
    # attention : "rent" est cherché comme morceau de mot (peut attraper "Parent", "Different"...)
    "exclude_words": {
        "location (location / rental)": ["location", "louer", "rent", "كراء"],
        "mariage (wedding)":            ["mariage", "marriage", "mariée", "wedding", "bridal", "أفراح", "عرائس"],
        "dépôt-vente":                  ["dépôt-vente", "depot-vente", "dépôt vente", "depot vente", "dépot vente"],
    },
    "rename_arabic": {"زارا": "Zara"},
    "dedupe_max_m": 50,
    # boite englobante de la Tunisie : filtre les coordonnees aberrantes
    "bbox": {"lat": (30, 38), "lon": (7, 12)},
}

NEARBY_MAX_RADIUS_KM = 50
EMBEDDING_DIM = 768


def catalog_dir() -> Path:
    """Dossier du catalogue. Surchargeable avec la variable d'environnement P3_CATALOG_DIR."""
    env = os.getenv("P3_CATALOG_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[3] / "catalog"
