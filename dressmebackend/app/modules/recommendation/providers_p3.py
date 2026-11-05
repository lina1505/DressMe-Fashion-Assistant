"""Catalogue RÉEL du marché tunisien (P3) branché sur le port ProductIndexProvider de M6A / M4.

Lit le catalogue produit par P3 (dossier ``dressmebackend/catalog``) :
    catalog.parquet         une ligne par produit (id, titre, marque, prix TND, URL, image, catégorie P3,
                            disponibilité, last_seen, source, is_stale, embedding_idx, tags P1, couleurs)
    embeddings.npy          vecteurs FashionSigLIP (n, 768), normalisés ; ligne = embedding_idx
    embeddings_meta.json    modèle, révision, dimension

Correspondance P3 -> M4 (même logique que pour la garde-robe, pour que produits et vêtements soient comparables) :
- slot   : catégorie P3 (top, bottom, dress, outerwear, shoes ; accessory -> sac si P1 le reconnaît), car P3 a
           corrigé ses catégories (titres + corrections manuelles) ;
- article: type précis tiré du titre (FR / EN), sinon de la catégorie P1 si elle est dans le même slot,
           sinon l'article par défaut du slot ;
- usage  : « Sports » si un tag ou le titre indique du sport, sinon le premier style_tag reconnu (p1_usage) ;
- saison : saison détectée par P1 ; à défaut, la saison la plus fréquente du catalogue (signalé dans ``extra``) ;
- couleur: première couleur P3 (palette du dataset via p1_colour).
Les produits sans vecteur sont écartés (jamais de vecteur inventé).
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import EmbeddingSpace
from app.modules.recommendation.ports import ProductIndex, ProductRecord, ProviderInfo
from app.modules.recommendation.taxonomy_m4 import (
    ART2SLOT, P1_ART, P1_BAG, P1_SHOE, SEASONS, p1_colour, p1_slug, p1_usage,
)

P3_ID_PREFIX = "p3:"
P3_CATALOG_DIR = Path(os.environ.get("M6A_P3_CATALOG_DIR", str(conf.BACKEND / "catalog"))).expanduser().resolve()

SLOT_OF_P3 = {"top": "TOP", "bottom": "BOTTOM", "dress": "DRESS", "outerwear": "OUTERWEAR", "shoes": "SHOES"}
DEFAULT_ARTICLE = {"TOP": "Tops", "BOTTOM": "Trousers", "DRESS": "Dresses", "OUTERWEAR": "Jackets",
                   "SHOES": "Casual Shoes", "BAG": "Handbags"}
RETAILER_NAME = {"annou": "Annou", "guyagang": "Guyagang", "mabrouk": "Mabrouk"}
SPORT_TAGS = {"sporty", "sport", "athletic", "activewear"}
SPORT_WORDS = re.compile(r"\b(sport\w*|training|running|jogging|jogger|gym|fitness|yoga|legging)\b", re.I)

# Mots du titre -> article, PAR slot (le premier qui correspond gagne). FR + EN.
TITLE_RULES: dict[str, list[tuple[str, str]]] = {
    "TOP": [(r"t-?shirt|\btee\b", "Tshirts"), (r"sweat|hoodie|capuche", "Sweatshirts"),
            (r"\bpull\b|sweater|tricot|maille|knit", "Sweaters"), (r"chemise|\bshirt\b|blouse", "Shirts"),
            (r"tunique|tunic", "Tunics")],
    "BOTTOM": [(r"\bjeans?\b|denim", "Jeans"), (r"\bshorts?\b|bermuda", "Shorts"), (r"\bjupe|skirt", "Skirts"),
               (r"jogg|track", "Track Pants"), (r"legging", "Leggings"), (r"pantacourt|capri", "Capris")],
    "DRESS": [(r"combinaison|jumpsuit|salopette|combi\b", "Jumpsuit")],
    "OUTERWEAR": [(r"blazer", "Blazers"), (r"\bgilet\b|waist ?coat", "Waistcoat"), (r"imperm|pluie|rain", "Rain Jacket"),
                  (r"cardigan|bol[ée]ro|shrug|kimono", "Shrug")],
    "SHOES": [(r"sandal|nu-?pieds|mule", "Sandals"), (r"talon|heel|escarpin|stiletto", "Heels"),
              (r"ballerine|mocassin|flat|slipper", "Flats"), (r"tong|flip", "Flip Flops"),
              (r"basket|sneaker|running|training", "Sports Shoes")],
}


def _tags(row: Any) -> dict:
    return dict(row) if isinstance(row, dict) else {}


def _style_tags(tags: dict) -> list[str]:
    st = tags.get("style_tags")
    return [str(s) for s in st] if st is not None else []


def map_product(title: str, p3_category: str, tags: dict) -> tuple[Optional[str], str]:
    """(slot, article) M4 d'un produit P3. slot None = pas une pièce de tenue (ceinture, portefeuille, chapeau…)."""
    cat = p1_slug(tags.get("p1_category"))
    slot = SLOT_OF_P3.get((p3_category or "").lower())
    if slot is None:                                             # accessoire : seuls les sacs ont un slot M4
        bag = P1_BAG.get(cat) or (P1_BAG.get(p1_slug(tags.get("subcategory"))))
        return ("BAG", bag) if bag else (None, tags.get("p1_category") or p3_category or "accessory")
    for pattern, art in TITLE_RULES.get(slot, []):
        if re.search(pattern, title or "", re.I):
            if art == "Sports Shoes" and not SPORT_WORDS.search(title or "") and \
                    not (SPORT_TAGS & {s.lower() for s in _style_tags(tags)}):
                art = "Casual Shoes"                             # basket de ville
            return slot, art
    p1_art = P1_SHOE.get(cat) if slot == "SHOES" else P1_ART.get(cat)
    if p1_art and ART2SLOT.get(p1_art) == slot:
        return slot, p1_art
    return slot, DEFAULT_ARTICLE[slot]


def map_usage(title: str, tags: dict) -> str:
    st = _style_tags(tags)
    if SPORT_TAGS & {s.lower() for s in st} or SPORT_WORDS.search(title or ""):
        return "Sports"
    return p1_usage(st)


class P3CatalogIndex:
    """Catalogue réel P3 : 3 boutiques tunisiennes (Annou, Guyagang, Mabrouk), prix en TND, vrais liens."""

    info = ProviderInfo(name="p3_tunisian_market", kind="real", version="p3-catalog-v1", owner="P3",
                        note="catalog.parquet + embeddings.npy (FashionSigLIP) ; correspondance P3 -> M4 par P5")

    def __init__(self, directory: Optional[Path] = None, expected: Optional[EmbeddingSpace] = None):
        self.dir = Path(directory or P3_CATALOG_DIR)
        self.expected = expected or EmbeddingSpace.expected()

    def load(self) -> ProductIndex:
        from app.modules.recommendation.product_catalog import CatalogUnavailableError, validate_arrays
        need = ("catalog.parquet", "embeddings.npy", "embeddings_meta.json")
        missing = [f for f in need if not (self.dir / f).is_file()]
        if missing:
            raise CatalogUnavailableError(f"Catalogue P3 incomplet dans {self.dir}",
                                          [f"fichier absent : {f}" for f in missing])
        try:
            import pandas as pd
        except ImportError as exc:                               # pandas/pyarrow sont dans requirements.txt (P3)
            raise CatalogUnavailableError("pandas / pyarrow requis pour lire catalog.parquet", [str(exc)]) from exc
        meta = json.loads((self.dir / "embeddings_meta.json").read_text(encoding="utf-8"))
        space = EmbeddingSpace(meta["model_id"], meta["model_revision"], int(meta["dimension"]))
        if space != self.expected:
            raise CatalogUnavailableError("Catalogue P3 hors de l'espace d'embeddings de P1",
                                          [f"catalogue {space} ≠ attendu {self.expected}"])
        df = pd.read_parquet(self.dir / "catalog.parquet")
        emb_all = np.load(self.dir / "embeddings.npy", allow_pickle=False)

        df = df[df["embedding_idx"].notna()].copy()             # produits sans vecteur : écartés
        idx = df["embedding_idx"].astype(int).to_numpy()
        if len(idx) and (idx.min() < 0 or idx.max() >= len(emb_all)):
            raise CatalogUnavailableError("embedding_idx hors limites", [f"max {idx.max()} / {len(emb_all)} vecteurs"])
        seasons = [_tags(t).get("season") for t in df["tags"]]
        known = [s for s in seasons if s in SEASONS]
        season_default = Counter(known).most_common(1)[0][0] if known else "Summer"

        rows, records = [], []
        for (_, r), season in zip(df.iterrows(), seasons):
            tags = _tags(r["tags"])
            title = str(r["title"] or "")
            slot, article = map_product(title, r["category"], tags)
            season_ok = season in SEASONS
            colours = list(r["colors"]) if r["colors"] is not None else []
            pid = f"{P3_ID_PREFIX}{r['id']}"
            rows.append(dict(product_id=pid, slot=slot if slot else None, article=article if slot else None,
                             season=season if season_ok else season_default, price_tnd=float(r["price_tnd"])))
            last_seen = r["last_seen"]
            records.append(ProductRecord(
                product_id=pid, title=title, article=article, slot=slot, colour=p1_colour(colours[0] if colours else ""),
                usage=map_usage(title, tags), gender=conf.DEFAULT_ITEM_GENDER,
                season=(season if season_ok else season_default) if slot else None,
                price_tnd=float(r["price_tnd"]), retailer=RETAILER_NAME.get(r["source"], str(r["source"]).title()),
                in_stock=bool(r["availability"]), stale=bool(r["is_stale"]), category_source=str(r["category"]),
                last_seen=last_seen.isoformat() if hasattr(last_seen, "isoformat") else str(last_seen),
                is_mock=False, url=_http(r["url"]), image_url=_http(r["image_url"]),
                brand=None if r["brand"] is None or (isinstance(r["brand"], float) and math.isnan(r["brand"]))
                else str(r["brand"]),
                extra={"p3_id": r["id"], "season_defaulted": not season_ok, "colors": colours}))

        emb = np.ascontiguousarray(emb_all[idx], dtype=np.float32)
        check = [{**d, "article": d["article"] or None} for d in rows]
        errors = validate_arrays(check, [d["product_id"] for d in check], emb, space.dim, conf.NORM_TOLERANCE)
        if errors:
            raise CatalogUnavailableError("Catalogue P3 invalide", errors)
        emb.setflags(write=False)
        manifest = {
            "source": {"dataset": "P3 — catalogue du marché tunisien (Annou, Guyagang, Mabrouk)"},
            "embedding": {"model_id": space.model_id, "revision": space.revision, "dim": space.dim, "dtype": "float32",
                          "revision_verified": True, "revision_evidence": "embeddings_meta.json de P3"},
            "limitations": [
                "Genre non fourni par les boutiques : produits marqués « Unisex ».",
                f"{sum(not s in SEASONS for s in seasons)} produit(s) sans saison détectée : saison la plus "
                f"fréquente du catalogue ({season_default}).",
                "Type d'article déduit du titre et des tags P1 (correspondance P5).",
            ],
            "updated_at": meta.get("updated_at"),
        }
        return ProductIndex(products=tuple(records), embeddings=emb, embedding_space=space, info=self.info,
                            manifest=manifest)


def _http(value: Any) -> Optional[str]:
    v = str(value).strip() if value is not None else ""
    return v if v.startswith(("http://", "https://")) and " " not in v else None
