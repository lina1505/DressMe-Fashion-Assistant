"""Seul point de contact avec le contrat de P1 (dressme_m3/item.py, ItemRepresentation v1.0).

- ItemRepresentation (public) : pas de vecteur -> on le récupère par embedding.embedding_id
  via un vector store (Mapping[str, list[float]] ou callable(embedding_id) -> vecteur).
- ItemAnalysis (interne P1)   : porte embedding_vector ; l'item_id doit être fourni.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional, Union
from uuid import UUID
import numpy as np

from .item import FASHIONSIGLIP_DIM, ItemAnalysis, ItemFamily, ItemRepresentation

VectorStore = Union[Mapping[str, Any], Callable[[str], Any]]

# Vocabulaire de style connu de M3 (tags inconnus conservés tels quels mais sans formalité)
STYLE_SYNONYMS = {"sports": "sporty", "sport": "sporty", "sportswear": "sporty", "ethnic": "traditional",
                  "smart casual": "smart_casual", "smart-casual": "smart_casual", "classique": "classic",
                  "decontracte": "casual", "décontracté": "casual", "habille": "formal", "habillé": "formal",
                  "elegante": "elegant", "élégant": "elegant", "soiree": "party", "soirée": "party"}
FORMALITY_BY_STYLE = {"sporty": 0, "streetwear": 0, "casual": 0, "bohemian": 0, "travel": 0, "home": 0,
                      "vintage": 0.5, "minimalist": 1, "smart_casual": 1, "classic": 1, "romantic": 1,
                      "chic": 1.5, "party": 1.5, "business": 1.5, "elegant": 2, "formal": 2}
SEASON_SYNONYMS = {"fall": "autumn", "automne": "autumn", "ete": "summer", "été": "summer", "hiver": "winter",
                   "printemps": "spring", "all season": "all_season", "all-season": "all_season",
                   "toutes saisons": "all_season", "mi-saison": "mid_season"}

# category canonique de P1 (ex. shirt, ring) -> catégorie M3
CATEGORY_MAP = {
    # haut
    "top": "top", "tops": "top", "topwear": "top", "shirt": "top", "t-shirt": "top", "tshirt": "top", "tee": "top",
    "blouse": "top", "sweater": "top", "sweatshirt": "top", "pull": "top", "hoodie": "top", "pullover": "top",
    "tank": "top", "tank top": "top", "polo": "top", "tunic": "top", "crop top": "top", "haut": "top", "chemise": "top",
    # bas
    "bottom": "bottom", "bottoms": "bottom", "bottomwear": "bottom", "pants": "bottom", "trousers": "bottom",
    "jeans": "bottom", "jean": "bottom", "skirt": "bottom", "shorts": "bottom", "leggings": "bottom",
    "pantalon": "bottom", "jupe": "bottom",
    # dessus
    "outerwear": "outerwear", "jacket": "outerwear", "coat": "outerwear", "blazer": "outerwear",
    "cardigan": "outerwear", "vest": "outerwear", "parka": "outerwear", "veste": "outerwear",
    "manteau": "outerwear", "sefsari": "outerwear",
    # une pièce
    "dress": "dress", "all-body": "dress", "jumpsuit": "dress", "playsuit": "dress", "robe": "dress",
    "jebba": "dress", "kaftan": "dress", "caftan": "dress", "blouza": "dress", "abaya": "dress",
    # chaussures
    "shoes": "shoes", "shoe": "shoes", "footwear": "shoes", "sneakers": "shoes", "boots": "shoes",
    "sandals": "shoes", "heels": "shoes", "flats": "shoes", "loafers": "shoes", "slippers": "shoes",
    "flip flops": "shoes", "balgha": "shoes",
    # accessoires
    "bag": "bag", "bags": "bag", "handbag": "bag", "backpack": "bag", "clutch": "bag", "wallet": "bag",
    "jewellery": "jewellery", "jewelry": "jewellery", "ring": "jewellery", "necklace": "jewellery",
    "earrings": "jewellery", "bracelet": "jewellery", "watch": "jewellery", "watches": "jewellery",
    "hat": "hat", "hats": "hat", "cap": "hat", "beanie": "hat",
    "scarf": "scarf", "scarves": "scarf", "foulard": "scarf",
    "sunglasses": "sunglasses", "belt": "accessory", "accessory": "accessory", "accessories": "accessory",
    # vocabulaire de P1 — MODA Crop (catégories Fashionpedia, après app/core/taxonomy.clothing_category)
    "sweatshirt": "top", "cape": "outerwear", "tie": "accessory", "glove": "accessory", "umbrella": "accessory",
    "sock": "accessory", "socks": "accessory", "tights stockings": "accessory", "leg warmer": "accessory",
    "headband head covering hair accessory": "hat", "suit": "outerwear",
    # catégories larges de la nouvelle version de P1 (repli sur la famille MODA / AutoCatalog)
    "headwear": "hat", "eyewear": "sunglasses",
    # super-catégories MODA (master_category des vêtements)
    "upperbody": "top", "upper body": "top", "lowerbody": "bottom", "lower body": "bottom",
    "wholebody": "dress", "whole body": "dress", "head": "hat", "neck": "scarf", "legs and feet": "shoes",
    # vocabulaire de P1 — AutoCatalog (articleType de Fashion Product Images, après slug())
    "casual shoes": "shoes", "sports shoes": "shoes", "formal shoes": "shoes", "flip flops": "shoes", "flats": "shoes",
    "sports sandals": "shoes", "clutches": "bag", "duffel bag": "bag", "messenger bag": "bag", "laptop bag": "bag",
    "tote bag": "bag", "caps": "hat", "mufflers": "scarf", "stoles": "scarf", "ties": "accessory",
    "earrings": "jewellery", "pendant": "jewellery", "necklace and chains": "jewellery", "bangle": "jewellery",
    "jewellery set": "jewellery", "cufflinks": "jewellery", "kurtas": "top", "kurtis": "top", "tunics": "top",
    "tshirts": "top", "shirts": "top", "sweaters": "top", "track pants": "bottom", "capris": "bottom",
    "dresses": "dress", "sarees": "dress",
    # pièces tunisiennes (jeu tunisien de M3, catégories éventuellement ajoutées par P1)
    "chechia": "hat", "chachia": "hat", "chéchia": "hat", "barnous": "outerwear", "burnous": "outerwear",
    "burnus": "outerwear", "safsari": "outerwear", "fouta": "bottom", "jebba": "dress",
}
FAMILY_DEFAULT = {"footwear": "shoes", "bag": "bag", "jewelry": "jewellery", "watch": "jewellery",
                  "accessory": "accessory", "garment": "other", "unknown": "other"}
M3_CATEGORIES = sorted(set(CATEGORY_MAP.values())) + ["other"]


def normalize_category(raw: Optional[str], family: Optional[str] = None) -> str:
    """category canonique P1 (ou catégorie Polyvore) -> catégorie M3 ; repli sur la famille."""
    if raw:
        k = " ".join(str(raw).strip().lower().replace("_", " ").replace(",", " ").split())
        for cand in (k, k.replace(" ", "-"), k.rstrip("s")):
            if cand in CATEGORY_MAP:
                return CATEGORY_MAP[cand]
    return FAMILY_DEFAULT.get(family or "unknown", "other")


@dataclass
class M3Item:
    """Vue interne minimale dont M3 a besoin."""
    item_id: str
    category: str                       # catégorie M3 normalisée
    raw_category: str
    family: str
    embedding: np.ndarray               # float32, L2-normalisé
    model_version: str                  # "Marqo/marqo-fashionSigLIP@<revision>"
    colors: list = field(default_factory=list)       # [{"name", "lab": None, "hex": None, "proportion"}]
    style_tags: set = field(default_factory=set)
    season_tags: set = field(default_factory=set)
    formality: Optional[float] = None
    needs_review: bool = False
    # Attributs P1 : uniquement pour la justification XAI, jamais pour la decision de similarite.
    pattern: Optional[str] = None
    sleeve_length: Optional[str] = None
    collar: Optional[str] = None


def _norm_style(tags) -> set:
    out = set()
    for t in tags or []:
        k = str(t).strip().lower()
        k = STYLE_SYNONYMS.get(k, k).replace(" ", "_").replace("-", "_")
        if k:
            out.add(k)
    return out


def _norm_season(season: Optional[str]) -> set:
    if not season:
        return set()
    out = set()
    for part in str(season).replace("/", ",").split(","):
        k = part.strip().lower()
        k = SEASON_SYNONYMS.get(k, k).replace(" ", "_")
        if k:
            out.add(k)
    return out


def _vector(v, item_id: str) -> np.ndarray:
    if v is None:
        raise ValueError(f"{item_id}: vecteur d'embedding introuvable")
    emb = np.asarray(v, dtype=np.float32).reshape(-1)
    if emb.shape[0] != FASHIONSIGLIP_DIM:
        raise ValueError(f"{item_id}: dimension d'embedding {emb.shape[0]} ≠ {FASHIONSIGLIP_DIM}")
    n = float(np.linalg.norm(emb))
    if not np.isfinite(n) or n == 0:
        raise ValueError(f"{item_id}: embedding nul ou non fini")
    return emb / n                       # P1 garantit la norme L2 ≈ 1 ; on renormalise par sécurité


def _lookup(store: Optional[VectorStore], embedding_id: str):
    if store is None:
        return None
    if callable(store):
        return store(embedding_id)
    return store.get(embedding_id)


def _attr(v) -> Optional[str]:
    """Attribut texte P1 normalisé (minuscules, « _ » et « - » remplacés par un espace) ; None si inconnu."""
    if v is None:
        return None
    s = " ".join(str(v).strip().lower().replace("_", " ").replace("-", " ").split())
    return s or None


def _core_fields(core) -> dict:
    a = core.attributes
    colors = []
    if a.primary_color:
        colors.append({"name": a.primary_color.lower(), "lab": None, "hex": None, "proportion": 0.7})
    for c in a.secondary_colors:
        colors.append({"name": c.lower(), "lab": None, "hex": None,
                       "proportion": 0.3 / max(1, len(a.secondary_colors))})
    style = _norm_style(a.style_tags)
    vals = [FORMALITY_BY_STYLE[s] for s in style if s in FORMALITY_BY_STYLE]
    family = core.family.value if isinstance(core.family, ItemFamily) else str(core.family)
    cat = normalize_category(core.category, family)
    if cat == "other":
        cat = normalize_category(core.subcategory, family)
    if cat == "other":
        cat = normalize_category(core.master_category, family)
    return dict(category=cat, raw_category=core.category, family=family, colors=colors, style_tags=style,
                season_tags=_norm_season(a.season), formality=float(np.mean(vals)) if vals else None,
                needs_review=core.needs_review, pattern=_attr(a.pattern), sleeve_length=_attr(a.sleeve_length),
                collar=_attr(a.collar_presence))


def to_m3_item(rep: Union[ItemRepresentation, ItemAnalysis, dict], vector_store: Optional[VectorStore] = None,
               item_id: Optional[Union[str, UUID]] = None, embedding: Optional[Any] = None) -> M3Item:
    """ItemRepresentation (+ vector store ou vecteur explicite) ou ItemAnalysis (+ item_id) -> M3Item."""
    if isinstance(rep, dict):            # JSON reçu d'une autre brique : on valide le contrat P1
        rep = ItemAnalysis.model_validate(rep) if "embedding_vector" in rep else ItemRepresentation.model_validate(rep)
    if isinstance(rep, ItemAnalysis):
        if item_id is None:
            raise ValueError("ItemAnalysis n'a pas d'item_id : le passer explicitement")
        iid = str(item_id)
        vec = rep.embedding_vector
        version = f"Marqo/marqo-fashionSigLIP@{rep.embedding_model_revision}"
    elif isinstance(rep, ItemRepresentation):
        iid = str(rep.item_id)
        ref = rep.embedding
        vec = embedding if embedding is not None else _lookup(vector_store, str(ref.embedding_id))
        if vec is None:
            raise ValueError(f"{iid}: vecteur absent pour embedding_id={ref.embedding_id} "
                             "(fournir un vector store ou le vecteur)")
        version = f"{ref.model_id}@{ref.model_revision}"
    else:
        raise TypeError(f"type non supporté : {type(rep).__name__}")
    return M3Item(item_id=iid, embedding=_vector(vec, iid), model_version=version, **_core_fields(rep))
