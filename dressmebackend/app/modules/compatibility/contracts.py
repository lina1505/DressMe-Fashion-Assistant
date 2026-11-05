"""Contrats de sortie de M3 (à figer au Sprint 0 et partager avec P3 / P5 / P6)."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator

from . import M3_SCHEMA_VERSION

Status = Literal["positive", "neutral", "negative", "unknown"]


class PairCompatibility(BaseModel):
    item_a: str
    item_b: str
    category_a: str
    category_b: str
    logit: float
    probability: float = Field(ge=0.0, le=1.0)      # probabilité calibrée
    model_version: str
    calibrator_version: str
    cached: bool = False


class CompatibilityResult(BaseModel):
    schema_version: str = M3_SCHEMA_VERSION
    item_ids: list[str]
    score: float = Field(ge=0.0, le=1.0)            # P(tenue compatible), calibrée AU NIVEAU TENUE (validation)
    mean: float                                     # moyenne des probabilités (calibrées) des paires
    std: float
    min_pair: float
    robust_score: float                             # mean - λ·std (pénalise la dispersion) — pour le ranking P3
    lambda_std: float
    band: Literal["high", "medium", "low"]          # seuils appris sur validation (cf. bands_info du manifeste)
    bands: tuple[float, float]                      # (seuil high, seuil low) appliqués à `score`
    pairs: list[PairCompatibility]
    weakest_pair: Optional[PairCompatibility] = None
    model_version: str
    calibrator_version: str
    outfit_calibrator_version: str


class SimilarityResult(BaseModel):
    item_a: str
    item_b: str
    category_a: str
    category_b: str
    cosine: float
    threshold: Optional[float]
    is_near_duplicate: bool
    threshold_reliable: Optional[bool] = None       # None si catégories différentes (pas de notion de doublon)
    # Porte de couleur : False = couleurs principales nettement différentes → jamais un doublon, même au-dessus du
    # seuil ; None = porte désactivée ou couleur inconnue.
    color_compatible: Optional[bool] = None
    model_version: str


class RedundancyResult(BaseModel):
    candidate_id: str
    category: str
    redundancy: float = Field(ge=0.0, le=1.0)       # 0 = apporte de la nouveauté, 1 = quasi-doublon
    max_similarity: Optional[float]
    most_similar_item_id: Optional[str]
    near_duplicates: list[str]
    threshold: float
    threshold_source: str
    # False = le seuil de cette catégorie n'atteint pas la précision visée sur les paires annotées :
    # la redondance n'y est qu'un signal souple, ne JAMAIS l'utiliser comme règle dure (ex. plafonner à « Think Twice »).
    threshold_reliable: bool
    threshold_precision: Optional[float] = None     # précision mesurée du seuil sur les paires annotées
    threshold_recall: Optional[float] = None        # part des vrais doublons détectés
    n_compared: int
    # Porte de couleur (ΔE76 max, None = désactivée) et pièces au-dessus du seuil écartées car d'une autre couleur.
    # redundancy et near_duplicates sont calculés APRÈS la porte ; max_similarity / most_similar_item_id avant
    # (pièce visuellement la plus proche, quelle que soit sa couleur).
    color_gate: Optional[float] = None
    excluded_by_color: list[str] = Field(default_factory=list)


class CleanupPair(BaseModel):
    """Deux pièces de même catégorie qui se ressemblent dans la garde-robe (nettoyage)."""
    item_a: str
    item_b: str
    category: str
    cosine: float
    redundancy: float = Field(ge=0.0, le=1.0)       # même échelle que RedundancyResult.redundancy
    status: Literal["duplicate", "similar"]         # duplicate = au-dessus du seuil de doublon (porte de couleur passée)
    threshold: float
    threshold_reliable: bool                        # False : signal souple, à vérifier par l'utilisateur
    color_compatible: Optional[bool] = None


class CleanupCategory(BaseModel):
    category: str
    n_items: int
    threshold: float
    threshold_reliable: bool


class WardrobeCleanupResult(BaseModel):
    n_items: int
    n_compared_pairs: int
    pairs: list[CleanupPair]                        # doublons d'abord, puis pièces très proches, par similarité
    duplicate_groups: list[list[str]]               # groupes de pièces reliées par des doublons
    categories: list[CleanupCategory]
    min_redundancy: float                           # seuil d'affichage des pièces « très proches »
    color_gate: Optional[float] = None
    threshold_source: str
    model_version: str


class EvidenceFact(BaseModel):
    facet: Literal["model_compatibility", "color_harmony", "style_coherence", "season", "context", "personal_style",
                   "visual_similarity", "color_match", "category_match", "attribute_match", "style_overlap",
                   "season_overlap"]
    status: Status
    label: str
    value: Optional[float] = None
    details: dict[str, Any] = Field(default_factory=dict)
    source: str                                      # "model:siamese" ou "rule:..." ou "m1:taste_vector"
    derived_from_model: bool                         # True seulement pour le score du modèle appris


class FashionEvidence(BaseModel):
    schema_version: str = M3_SCHEMA_VERSION
    item_ids: list[str]
    categories: dict[str, str]
    compatibility: CompatibilityResult
    facts: list[EvidenceFact]
    context: dict[str, Any] = Field(default_factory=dict)
    evidence_version: str = "evidence-1.0"

    def fact(self, facet: str) -> Optional[EvidenceFact]:
        return next((f for f in self.facts if f.facet == facet), None)


class Explanation(BaseModel):
    language: Literal["fr", "en"]
    text: str
    generator: str                                    # "template_v1" | "llm" | "template_v1(fallback)"
    validated: bool
    violations: list[str] = Field(default_factory=list)


class SimilarityEvidence(BaseModel):
    """Faits expliquant la similarité de deux pièces. Le verdict est EXACTEMENT la décision de M3 :
    doublon = même catégorie, cosinus >= seuil de doublon de la catégorie, couleurs principales non nettement
    différentes (porte de couleur). `decision` liste les règles qui ont fixé le verdict ; les autres faits
    (motif, styles, saisons…) sont complémentaires et n'interviennent pas dans la décision."""
    schema_version: str = M3_SCHEMA_VERSION
    item_ids: list[str]
    categories: dict[str, str]
    similarity: SimilarityResult
    redundancy: Optional[float] = None               # 0 = paires différentes typiques, 1 = au seuil de doublon
    verdict: Literal["duplicate", "similar", "different"]
    decision: list[str]
    facts: list[EvidenceFact]
    evidence_version: str = "similarity-evidence-1.0"

    def fact(self, facet: str) -> Optional[EvidenceFact]:
        return next((f for f in self.facts if f.facet == facet), None)


class ValidationReport(BaseModel):
    valid: bool
    violations: list[str]
    checked_sentences: int


class CounterfactualResult(BaseModel):
    original_ids: list[str]
    new_ids: list[str]
    replaced_id: str
    replacement_id: str
    score_before: float
    score_after: float
    delta: float
    verdict: Literal["improves", "worsens", "neutral"]
    facts_before: dict[str, str]
    facts_after: dict[str, str]
    model_version: str
