"""Adaptateur P1 -> M4 : lecture de la garde-robe (PostgreSQL de P1) et conversion en ``Item`` du moteur.

1. ``P1PostgresWardrobe`` : implémentation RÉELLE du port WardrobeProvider. Une seule requête SQL, filtrée
   par ``user_id`` (pièces + embeddings) ; aucune écriture ; aucune autre table.
2. ``classify_record`` : traduit les catégories P1 (MODA / AutoCatalog) en article et slot M4.
   - politique ``notebook_v6`` : règles exactes du notebook §11b (parité) ;
   - politique ``strict`` (production, décision D3) : article par défaut seulement pour un VRAI vêtement,
     selon son master MODA ; écharpes, cravates, montres « vêtement », etc. sont exclues et listées.
   Statuts : recognized | low_confidence | defaulted | excluded | embedding_incompatible.
3. ``adapt_wardrobe`` : construit les Item (attributs comme le notebook) + le rapport de garde-robe.

Aucune catégorie n'est inventée silencieusement : chaque défaut ou exclusion porte une raison.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Optional, Sequence
from uuid import UUID

import numpy as np

from app.contracts.outfit import WardrobeReport, WardrobeReportEntry, Notice
from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import NS_WARDROBE, EmbeddingSpace, Item
from app.modules.recommendation.ports import P1ItemRecord, ProviderInfo
from app.modules.recommendation.taxonomy_m4 import (
    ACCESSORY_SLOTS, ART2SLOT, CORE_SLOTS, COLOUR_MAP, GARMENT_MASTERS, NON_GARMENT_MODA, P1_ACC, P1_ART, P1_BAG,
    P1_SHOE, RAIN_MOCK, SEASONS, STRICT_EXTRA_BAG, WARMTH_MOCK, p1_colour, p1_slug, p1_usage, sleeve_adj,
)

Policy = Literal["strict", "notebook_v6"]
POLICIES = ("strict", "notebook_v6")


# ===========================================================================
# 1. Lecture P1 (réel)
# ===========================================================================
_SQL = """
SELECT wi.item_id, wi.upload_kind, wi.family, wi.category, wi.master_category, wi.subcategory,
       wi.attributes, wi.prediction_metadata, wi.needs_review, wi.review_reasons, wi.created_at,
       ie.embedding, ie.model_id, ie.model_revision, ie.normalized, ie.source_scope
FROM wardrobe_items AS wi
LEFT JOIN item_embeddings AS ie ON ie.item_id = wi.item_id
WHERE wi.user_id = %s
ORDER BY wi.created_at DESC, wi.item_id, ie.created_at, ie.embedding_id
"""


class P1PostgresWardrobe:
    """Port WardrobeProvider : garde-robe P1 réelle (lecture seule, filtrée par utilisateur)."""

    info = ProviderInfo(name="p1_postgres_wardrobe", kind="real", version="p1-schema-1.0", owner="P1",
                        note="wardrobe_items + item_embeddings, filtré par user_id")

    def __init__(self, expected_space: Optional[EmbeddingSpace] = None):
        self.expected_space = expected_space or EmbeddingSpace.expected()

    def load_wardrobe(self, user_id: UUID) -> list[P1ItemRecord]:
        from psycopg.rows import dict_row
        from app.db.database import get_connection
        with get_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(_SQL, (user_id,))
                rows = cur.fetchall()
        return records_from_rows(rows, self.expected_space)


def records_from_rows(rows: Sequence[Mapping[str, Any]], expected: EmbeddingSpace) -> list[P1ItemRecord]:
    """Regroupe les lignes par pièce (ordre conservé). S'il existe plusieurs embeddings pour une pièce, celui de
    l'espace attendu (modèle + révision) est retenu ; sinon le premier, qui sera signalé incompatible."""
    grouped: dict[UUID, list[Mapping[str, Any]]] = {}
    for r in rows:
        grouped.setdefault(UUID(str(r["item_id"])), []).append(r)
    out = []
    for item_id, group in grouped.items():
        with_emb = [r for r in group if r.get("embedding") is not None]
        match = [r for r in with_emb if r["model_id"] == expected.model_id and r["model_revision"] == expected.revision]
        e = (match or with_emb or [None])[0]
        base = group[0]
        out.append(P1ItemRecord(
            item_id=item_id, upload_kind=base["upload_kind"], family=base["family"], category=base["category"],
            master_category=base.get("master_category"), subcategory=base.get("subcategory"),
            attributes=dict(base.get("attributes") or {}), prediction_metadata=dict(base.get("prediction_metadata") or {}),
            needs_review=bool(base.get("needs_review")), review_reasons=tuple(base.get("review_reasons") or ()),
            created_at=base.get("created_at"),
            embedding=None if e is None else np.asarray(e["embedding"], dtype=np.float32),
            embedding_model_id=None if e is None else e["model_id"],
            embedding_revision=None if e is None else e["model_revision"],
            embedding_normalized=None if e is None else bool(e["normalized"]),
            embedding_scope=None if e is None else e["source_scope"]))
    return out


# ===========================================================================
# 2. Classification
# ===========================================================================
@dataclass(frozen=True)
class Classification:
    status: Literal["recognized", "low_confidence", "defaulted", "excluded"]
    article: Optional[str] = None
    reason: Optional[str] = None
    category_confidence: Optional[float] = None

    @property
    def slot(self) -> Optional[str]:
        return ART2SLOT.get(self.article) if self.article else None


def category_confidence(rec: P1ItemRecord) -> Optional[float]:
    meta = rec.prediction_metadata.get("category") or {}
    s = meta.get("score") if isinstance(meta, Mapping) else None
    return float(s) if isinstance(s, (int, float)) else None


def _raw_category(rec: P1ItemRecord) -> str:
    meta = rec.prediction_metadata.get("category") or {}
    return p1_slug(meta.get("raw_value")) if isinstance(meta, Mapping) else ""


def _article_notebook(rec: P1ItemRecord) -> Optional[str]:
    """p1_article() du notebook §11b, à l'identique."""
    cat, sub, fam = p1_slug(rec.category), p1_slug(rec.subcategory), rec.family
    if fam == "footwear":
        return P1_SHOE.get(cat) or P1_SHOE.get(sub) or "Casual Shoes"
    if fam == "bag":
        return P1_BAG.get(cat) or P1_BAG.get(sub)
    if fam == "watch":
        return "Watches"
    if fam in ("jewelry", "accessory"):
        return P1_ACC.get(cat) or P1_ACC.get(sub)
    return P1_ART.get(cat)


def classify_record(rec: P1ItemRecord, policy: Policy = "strict",
                    threshold: float = conf.CATEGORY_CONFIDENCE_THRESHOLD) -> Classification:
    conf_score = category_confidence(rec)
    cat, sub, fam = p1_slug(rec.category), p1_slug(rec.subcategory), rec.family

    if policy == "notebook_v6":
        art = _article_notebook(rec)
        if art in ART2SLOT:
            if fam == "footwear" and not (P1_SHOE.get(cat) or P1_SHOE.get(sub)):
                return Classification("defaulted", art, f"type de chaussure non précisé par P1 ({rec.category!r}) : "
                                                        f"« {art} » par défaut", conf_score)
            return Classification("recognized", art, None, conf_score)
        if fam == "garment":
            return Classification("defaulted", conf.DEFAULT_GARMENT_ARTICLE,
                                  f"catégorie P1 {rec.category!r} sans équivalent M4 : article par défaut "
                                  f"« {conf.DEFAULT_GARMENT_ARTICLE} » (règle du notebook)", conf_score)
        return Classification("excluded", None, f"famille {fam!r} / catégorie {rec.category!r} : aucun slot M4",
                              conf_score)

    if policy != "strict":
        raise ValueError(f"politique inconnue : {policy!r}")

    def known(article: str) -> Classification:
        if conf_score is not None and conf_score < threshold:
            return Classification("low_confidence", article,
                                  f"confiance de catégorie P1 {conf_score:.2f} < {threshold:.2f} (non calibrée)", conf_score)
        return Classification("recognized", article, None, conf_score)

    if fam == "garment":
        master = p1_slug(rec.master_category)
        raw = _raw_category(rec)
        if master not in GARMENT_MASTERS:
            return Classification("excluded", None, f"P1 classe la pièce en vêtement mais MODA estime le master "
                                                    f"{rec.master_category!r} (non vestimentaire)", conf_score)
        if cat in NON_GARMENT_MODA or raw in NON_GARMENT_MODA:
            return Classification("excluded", None, f"catégorie MODA {raw or cat!r} : pas un vêtement de tenue",
                                  conf_score)
        art = P1_ART.get(cat)
        if art:
            return known(art)
        default = conf.DEFAULT_ARTICLE_BY_MASTER[master]
        return Classification("defaulted", default, f"catégorie P1 {rec.category!r} sans équivalent M4 ; master "
                                                    f"{master!r} -> « {default} » par défaut", conf_score)
    if fam == "footwear":
        art = P1_SHOE.get(cat) or P1_SHOE.get(sub)
        if art:
            return known(art)
        return Classification("defaulted", conf.DEFAULT_FOOTWEAR_ARTICLE,
                              f"type de chaussure non précisé par P1 ({rec.category!r}) : "
                              f"« {conf.DEFAULT_FOOTWEAR_ARTICLE} » par défaut", conf_score)
    if fam == "bag":
        art = P1_BAG.get(cat) or P1_BAG.get(sub) or STRICT_EXTRA_BAG.get(cat)
        return known(art) if art else Classification("excluded", None, f"sac {rec.category!r} : pas un sac de tenue",
                                                    conf_score)
    if fam == "watch":
        return known("Watches")
    if fam in ("jewelry", "accessory"):
        art = P1_ACC.get(cat) or P1_ACC.get(sub)
        return known(art) if art else Classification("excluded", None, f"accessoire {rec.category!r} : aucun slot M4",
                                                    conf_score)
    return Classification("excluded", None, f"famille {fam!r} : pièce non identifiée par P1", conf_score)


# ===========================================================================
# 3. Construction des Item + rapport
# ===========================================================================
def default_season(records: Sequence[P1ItemRecord]) -> str:
    """Notebook : saison la plus fréquente des vêtements (pandas mode : égalité -> ordre alphabétique) ; sinon Summer."""
    seasons = [r.attributes.get("season") for r in records
               if r.family == "garment" and r.attributes.get("season") in SEASONS]
    if not seasons:
        return "Summer"
    counts = Counter(seasons)
    best = max(counts.values())
    return sorted(s for s, n in counts.items() if n == best)[0]


def embedding_problem(rec: P1ItemRecord, space: EmbeddingSpace) -> Optional[str]:
    if rec.embedding is None:
        return "aucun embedding enregistré pour cette pièce"
    if rec.embedding_model_id != space.model_id:
        return f"modèle d'embedding {rec.embedding_model_id!r} != {space.model_id!r}"
    if rec.embedding_revision != space.revision:
        return f"révision d'embedding {rec.embedding_revision!r} != {space.revision!r}"
    v = np.asarray(rec.embedding, dtype=float)
    if v.shape != (space.dim,):
        return f"dimension {v.shape} != ({space.dim},)"
    if not np.isfinite(v).all():
        return "embedding non fini (NaN ou inf)"
    if rec.embedding_normalized is False or abs(float(np.linalg.norm(v)) - 1.0) > conf.NORM_TOLERANCE:
        return "embedding non normalisé L2"
    return None


@dataclass
class AdaptedWardrobe:
    items: list[Item]
    core: list[int]                      # indices (dans items) des vêtements et chaussures
    accessories: list[int]
    report: WardrobeReport
    warnings: list[Notice] = field(default_factory=list)


def adapt_wardrobe(records: Sequence[P1ItemRecord], space: Optional[EmbeddingSpace] = None,
                   policy: Policy = conf.CLASSIFICATION_POLICY,
                   threshold: float = conf.CATEGORY_CONFIDENCE_THRESHOLD) -> AdaptedWardrobe:
    space = space or EmbeddingSpace.expected()
    season_default = default_season(records)
    items: list[Item] = []
    entries: list[WardrobeReportEntry] = []
    for rec in records:
        cls = classify_record(rec, policy, threshold)
        problem = embedding_problem(rec, space)
        common = dict(item_id=rec.item_id, p1_family=rec.family, p1_category=rec.category,
                      p1_master_category=rec.master_category, p1_subcategory=rec.subcategory,
                      category_confidence=cls.category_confidence)
        if cls.status == "excluded":
            entries.append(WardrobeReportEntry(status="excluded", reason=cls.reason, **common))
            continue
        if problem:
            entries.append(WardrobeReportEntry(status="embedding_incompatible", reason=problem, **common))
            continue
        a = rec.attributes
        art = cls.article
        warm = WARMTH_MOCK.get(art)
        if conf.USE_P1_SLEEVE_WARMTH and warm is not None:
            warm = min(1.0, max(0.0, warm + sleeve_adj(a.get("sleeve_length"))))
        flags = []
        season = a.get("season") if a.get("season") in SEASONS else season_default
        if a.get("season") not in SEASONS:
            flags.append("season_defaulted")
        colour_raw = (a.get("primary_color") or "").strip().lower()
        if colour_raw not in COLOUR_MAP:
            flags.append("colour_unmapped")
        if rec.needs_review:
            flags.append("p1_needs_review")
        # Conserver les signaux P1 sans modifier le « premier tag » du moteur de référence.
        # Les champs peuvent être absents ou mal typés dans les anciennes pièces.
        raw_tags = a.get("style_tags")
        tags = tuple(p1_slug(t) for t in raw_tags if isinstance(t, str) and p1_slug(t)) \
            if isinstance(raw_tags, (tuple, list)) else ()
        raw_secondary = a.get("secondary_colors")
        secondary = tuple(p1_colour(c) for c in raw_secondary if isinstance(c, str) and c.strip()) \
            if isinstance(raw_secondary, (tuple, list)) else ()
        items.append(Item(public_id=str(rec.item_id), namespace=NS_WARDROBE, slot=ART2SLOT[art], article=art,
                          colour=p1_colour(a.get("primary_color")), usage=p1_usage(list(tags)),
                          season=season, gender=conf.DEFAULT_ITEM_GENDER,
                          embedding=np.asarray(rec.embedding, dtype=float), embedding_space=space,
                          rain_ok=RAIN_MOCK.get(art), warmth=warm, source_scope=rec.embedding_scope or "full_image",
                          classification=cls.status, flags=tuple(flags), style_tags=tags,
                          p1_category=p1_slug(rec.category), p1_subcategory=p1_slug(rec.subcategory),
                          pattern=str(a.get("pattern") or ""), secondary_colours=secondary))
        reason = cls.reason
        entries.append(WardrobeReportEntry(status=cls.status, article=art, slot=ART2SLOT[art], reason=reason, **common))

    counts = Counter(e.status for e in entries)
    report = WardrobeReport(n_total=len(entries), counts=dict(counts), items=entries, policy=policy,
                            confidence_threshold=threshold)
    warnings = []
    if counts.get("defaulted"):
        warnings.append(Notice(code="ITEMS_DEFAULTED", message=f"{counts['defaulted']} pièce(s) avec un article par "
                                                                "défaut : les tenues concernées sont marquées"))
    if counts.get("excluded"):
        warnings.append(Notice(code="ITEMS_EXCLUDED", message=f"{counts['excluded']} pièce(s) sans slot M4, exclues "
                                                               "(voir wardrobe_report)"))
    if counts.get("embedding_incompatible"):
        warnings.append(Notice(code="EMBEDDING_INCOMPATIBLE", message=f"{counts['embedding_incompatible']} pièce(s) "
                               f"exclue(s) : embedding absent ou hors espace {space.model_id}@{space.revision[:12]}"))
    core = [k for k, it in enumerate(items) if it.slot in CORE_SLOTS]
    acc = [k for k, it in enumerate(items) if it.slot in ACCESSORY_SLOTS]
    return AdaptedWardrobe(items=items, core=core, accessories=acc, report=report, warnings=warnings)
