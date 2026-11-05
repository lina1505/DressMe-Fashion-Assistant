"""IMPORT des articles de P1 (fichier `p1_items.json`) vers les contrats de P2.

Ce que P1 fournit aujourd'hui dans ce fichier : catégorie, attributs (couleurs, style_tags, saison…),
scores de confiance, drapeau `needs_review`. Ce qu'il ne fournit PAS : le vecteur d'embedding (768D),
le prix, les ports. Sans embedding, P2 ne peut pas calculer StyleMatch ni le vecteur de goût :
`P1ItemSource` ne sert donc un article que si son embedding est fourni à part (`embeddings`).

Les `style_tags` de P1 (casual, chic, trendy…) ne sont PAS la taxonomie de style de P2 (7 styles du quiz).
`STYLE_TAG_MAP` est une correspondance PROPOSÉE, à valider avec P1 : elle sert à un profil indicatif
(`tag_style_profile`) en attendant les embeddings, jamais au goût réel.

Fonctions PURES, sans base de données.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Sequence

import numpy as np

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import Category, ItemRepresentation, Season, Style

# Catégorie P1 -> catégorie P2. « unknown » (article non vestimentaire, d'après MODA) est exclu.
CATEGORY_MAP: dict[str, Optional[Category]] = {
    "top": Category.TOP, "shirt": Category.TOP, "sweater": Category.TOP,
    "pants": Category.BOTTOM, "shorts": Category.BOTTOM,
    "dress": Category.DRESS,
    "jacket": Category.OUTERWEAR, "coat": Category.OUTERWEAR, "cardigan": Category.OUTERWEAR,
    "shoes": Category.SHOES,
    "ring": Category.ACCESSORY,
    "unknown": None,
}

# Étiquette de style P1 -> style P2 (None = pas de correspondance claire). PROPOSITION non validée.
STYLE_TAG_MAP: dict[str, Optional[Style]] = {
    "casual": Style.CASUAL, "sporty": Style.SPORTY, "bohemian": Style.BOHEMIAN,
    "elegant": Style.ELEGANT, "glamorous": Style.ELEGANT, "romantic": Style.ELEGANT,
    "classic": Style.CLASSIC, "preppy": Style.CLASSIC,
    "trendy": Style.STREETWEAR,
    "chic": None, "vintage": None,       # ambigus : ni classique ni élégant de façon fiable
}

SEASON_MAP = {"summer": Season.SUMMER, "fall": Season.AUTUMN, "autumn": Season.AUTUMN,
              "winter": Season.WINTER, "spring": Season.SPRING}
COLOR_ALIASES = {"gray": "grey"}
NON_COLORS = {"multi"}


@dataclass(frozen=True)
class P1Record:
    item_id: str
    category: Optional[Category]            # None = non vestimentaire / catégorie inconnue de P2
    colors: tuple[str, ...]
    style_tags: tuple[str, ...]             # dans l'ordre donné par P1 (le 1er est le plus fort)
    seasons: tuple[Season, ...]
    pattern: Optional[str]
    needs_review: bool
    review_reasons: tuple[str, ...]
    category_score: Optional[float]
    model_revision: str
    file: str = ""

    @property
    def usable(self) -> bool:
        return self.category is not None


def _colors(attrs: Mapping) -> tuple[str, ...]:
    raw = [attrs.get("primary_color")] + list(attrs.get("secondary_colors") or [])
    out: list[str] = []
    for c in raw:
        if not c:
            continue
        c = COLOR_ALIASES.get(c.lower(), c.lower())
        if c not in NON_COLORS and c not in out:
            out.append(c)
    return tuple(out)


def parse_p1_record(d: Mapping) -> P1Record:
    attrs = d.get("attributes") or {}
    season = SEASON_MAP.get(str(attrs.get("season") or "").lower())
    return P1Record(
        item_id=d["item_id"],
        category=CATEGORY_MAP.get(str(d.get("category", "")).lower()),
        colors=_colors(attrs),
        style_tags=tuple(attrs.get("style_tags") or ()),
        seasons=(season,) if season else (),
        pattern=attrs.get("pattern"),
        needs_review=bool(d.get("needs_review", False)),
        review_reasons=tuple(d.get("review_reasons") or ()),
        category_score=(d.get("scores") or {}).get("category"),
        model_revision=str(d.get("model_revision", "")),
        file=str(d.get("file", "")),
    )


def load_p1_records(path: str | Path) -> list[P1Record]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("p1_items.json doit contenir une liste d'articles")
    return [parse_p1_record(d) for d in raw]


class P1ItemSource:
    """ItemSource (interface de sources.py) alimentée par les articles P1 + leurs embeddings.

    Un article sans embedding ou sans catégorie exploitable n'est pas servi (KeyError) : mieux vaut
    l'écarter que de calculer un goût sur un vecteur inventé. `skipped()` dit pourquoi, pour le rapport.
    """

    def __init__(self, records: Sequence[P1Record], embeddings: Mapping[str, Sequence[float]],
                 model_version: Optional[str] = None):
        self._records = {r.item_id: r for r in records}
        self._emb = dict(embeddings)
        revisions = {r.model_revision for r in records if r.model_revision}
        self._version = model_version or (revisions.pop() if len(revisions) == 1 else None)
        if self._version is None:
            raise ValueError("model_version introuvable : passe-la explicitement (révisions P1 multiples ou absentes)")

    def get_item(self, item_id: str) -> ItemRepresentation:
        rec = self._records.get(item_id)
        if rec is None:
            raise KeyError(f"item {item_id!r} inconnu de P1")
        if not rec.usable:
            raise KeyError(f"item {item_id!r} exclu : catégorie non vestimentaire ou inconnue")
        if item_id not in self._emb:
            raise KeyError(f"item {item_id!r} sans embedding")
        return ItemRepresentation(
            item_id=item_id, category=rec.category, colors=list(rec.colors), pattern=rec.pattern,
            tags=[f"p1:{t}" for t in rec.style_tags], seasons=list(rec.seasons),
            embedding=list(self._emb[item_id]), model_version=self._version,
        )

    def all_items(self) -> list[ItemRepresentation]:
        out = []
        for i in self._records:
            try:
                out.append(self.get_item(i))
            except KeyError:
                continue
        return out

    def skipped(self) -> dict[str, str]:
        why = {}
        for i, r in self._records.items():
            if not r.usable:
                why[i] = "catégorie non vestimentaire ou inconnue"
            elif i not in self._emb:
                why[i] = "embedding manquant"
        return why


def tag_style_profile(records: Sequence[P1Record], cfg: Settings = default_settings) -> dict[Style, float]:
    """Profil INDICATIF à partir des style_tags de P1 (sans embedding). Parts des styles P2, somme = 1.

    Le 1er tag pèse 1.0, le 2e 0.6, le 3e 0.35 (mêmes poids de rang que le quiz). Les tags sans
    correspondance (`STYLE_TAG_MAP` = None) sont ignorés. Les pièces non vestimentaires sont exclues.
    Ne remplace PAS le vecteur de goût : « casual » est présent sur la majorité des articles de P1,
    donc ce profil est dominé par un tag peu informatif."""
    totals: dict[Style, float] = {}
    for r in records:
        if not r.usable:
            continue
        for rank, tag in enumerate(r.style_tags[: len(cfg.quiz_rank_weights)]):
            style = STYLE_TAG_MAP.get(tag.lower())
            if style is not None:
                totals[style] = totals.get(style, 0.0) + cfg.quiz_rank_weights[rank]
    s = sum(totals.values())
    return {k: v / s for k, v in sorted(totals.items(), key=lambda kv: -kv[1])} if s else {}


def load_p1_embeddings(path: str | Path, records: Sequence[P1Record]) -> dict[str, list[float]]:
    """Lit `p1_embeddings.npy` (une ligne par article, DANS L'ORDRE de p1_items.json) -> {item_id: vecteur}.

    Hypothèse à confirmer avec P1 : ligne i = article i du JSON (le fichier ne contient pas les identifiants).
    Vérifie la forme, l'absence de NaN/inf et de vecteur nul ; `allow_pickle=False` (fichier non fiable)."""
    arr = np.load(Path(path), allow_pickle=False)
    if arr.ndim != 2:
        raise ValueError(f"p1_embeddings.npy doit être 2D (articles x dimension), reçu {arr.shape}")
    if arr.shape[0] != len(records):
        raise ValueError(f"{arr.shape[0]} embeddings pour {len(records)} articles : fichiers non alignés")
    if not np.isfinite(arr).all():
        raise ValueError("embeddings avec NaN ou inf")
    norms = np.linalg.norm(arr, axis=1)
    if (norms < 1e-9).any():
        raise ValueError("au moins un embedding est nul")
    return {r.item_id: (arr[i] / norms[i]).astype(float).tolist() for i, r in enumerate(records)}


def load_style_vectors(path: str | Path) -> dict[Style, list[float]]:
    """Lit un JSON {"casual": [...], "classic": [...], ...} : vecteurs texte des 7 styles (text tower de P1)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for s in Style:
        if s.value not in raw:
            raise ValueError(f"vecteur manquant pour le style {s.value!r}")
        v = [float(x) for x in raw[s.value]]
        if not v or any(not math.isfinite(x) for x in v) or math.sqrt(sum(x * x for x in v)) < 1e-9:
            raise ValueError(f"vecteur invalide pour le style {s.value!r}")
        out[s] = v
    return out


class P1StyleEmbedder:
    """StyleEmbedder (interface de sources.py) alimenté par les vecteurs texte des styles fournis par P1."""

    def __init__(self, vectors: Mapping[Style, Sequence[float]]):
        self._v = {Style(k): list(v) for k, v in vectors.items()}

    def embed_style(self, style: Style) -> list[float]:
        try:
            return self._v[style]
        except KeyError:
            raise KeyError(f"pas de vecteur texte pour le style {style.value!r}") from None
