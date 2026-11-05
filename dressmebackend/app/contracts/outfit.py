"""Contrats publics M4 (P5) : recommandation de tenues, rapport de garde-robe, OutfitGain.

- Les identifiants exposés sont les UUID P1 (pièces) ; les entiers internes du moteur ne sortent jamais.
- L'identité de l'utilisateur ne fait PAS partie des requêtes : elle vient de l'en-tête serveur.
- ``data_sources`` dit, pour chaque brique, si la valeur vient d'un module réel ou d'un mock.
- Champs et noms alignés sur le contrat Sprint 0 du notebook (OutfitResult, OutfitScores,
  OutfitEvidence, Diagnosis, Gap), enrichis des UUID et des statuts de classification.
"""
from __future__ import annotations

from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "m4-contract-1.0"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Occasion = Literal["work", "casual", "sport", "party"]
ClassificationStatus = Literal["recognized", "defaulted", "low_confidence"]
ReportStatus = Literal["recognized", "defaulted", "low_confidence", "excluded", "embedding_incompatible"]


# ---------------------------------------------------------------------------
# Entrées
# ---------------------------------------------------------------------------
class OutfitContext(_Strict):
    occasion: Occasion
    temp_c: float = Field(ge=-40, le=55)
    precip_mm: float = Field(default=0.0, ge=0, le=500)


class RecommendRequest(_Strict):
    context: Optional[OutfitContext] = None          # None = variante « +personalization » du notebook
    top_k: int = Field(default=5, ge=1, le=10)
    required_item_id: Optional[UUID] = None          # phase 1 : pièce de la garde-robe de l'utilisateur
    include_accessories: bool = True


# ---------------------------------------------------------------------------
# Sorties
# ---------------------------------------------------------------------------
class OutfitItem(_Strict):
    """Pièce d'une tenue : pièce de la garde-robe (UUID P1) ou produit candidat (OutfitGain, identifiant M6A)."""
    source: Literal["wardrobe", "product"] = "wardrobe"
    item_id: Optional[UUID] = None             # UUID P1 si source = wardrobe
    product_id: Optional[str] = None           # identifiant produit (ex. "mock:10035688") si source = product
    slot: str
    article: str
    colour: str
    classification: ClassificationStatus
    flags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_identifier(self):
        if self.source == "wardrobe" and (self.item_id is None or self.product_id is not None):
            raise ValueError("une pièce de garde-robe a un item_id (UUID) et pas de product_id")
        if self.source == "product" and (self.product_id is None or self.item_id is not None):
            raise ValueError("un produit candidat a un product_id et pas d'item_id")
        return self

    @property
    def ref(self) -> str:
        return str(self.item_id) if self.item_id is not None else str(self.product_id)


class AccessoryItem(OutfitItem):
    score: float
    compat_min: float


class OutfitScores(_Strict):
    total: float
    compat_mean: float
    compat_std: float
    compat_min: float
    compat_agg: float
    personalization: float
    context: float


class PairEvidence(_Strict):
    a: str                       # slot
    b: str
    a_item_id: Optional[UUID] = None           # pièce de garde-robe
    b_item_id: Optional[UUID] = None
    a_product_id: Optional[str] = None         # produit candidat (OutfitGain)
    b_product_id: Optional[str] = None
    score: float
    colours: list[str]


class OutfitEvidence(_Strict):
    pairs: list[PairEvidence]
    weakest_pair: PairEvidence


class Outfit(_Strict):
    rank: int = Field(ge=1)
    template: str
    items: list[OutfitItem] = Field(min_length=2)
    accessories: list[AccessoryItem] = Field(default_factory=list)
    scores: OutfitScores
    evidence: OutfitEvidence
    variant: Literal["compat_only", "+personalization", "+context"]
    diversity: Literal["strict", "relaxed", "off"] = "strict"
    uses_defaulted_items: bool = False
    uses_low_confidence_items: bool = False

    @model_validator(mode="after")
    def _flags_consistent(self):
        cls = {it.classification for it in self.items}
        if self.uses_defaulted_items != ("defaulted" in cls):
            raise ValueError("uses_defaulted_items incohérent avec les pièces")
        if self.uses_low_confidence_items != ("low_confidence" in cls):
            raise ValueError("uses_low_confidence_items incohérent avec les pièces")
        if len({it.ref for it in self.items}) != len(self.items):
            raise ValueError("pièce dupliquée dans une tenue")
        return self


class Gap(_Strict):
    """Écart de garde-robe : signal pour P3 (gaps)."""
    slot: str
    reason: Literal["none_owned", "none_valid_for_context"]
    owned: int = Field(ge=0)
    context: Optional[OutfitContext] = None


class SlotCount(_Strict):
    owned: int = Field(ge=0)
    valid: int = Field(ge=0)


class Diagnosis(_Strict):
    status: Literal["ok", "no_template", "missing_slots", "weak_pairs"]
    reason: Optional[str] = None
    closest_template: Optional[str] = None
    gaps: list[Gap] = Field(default_factory=list)
    allowed_templates: list[str] = Field(default_factory=list)
    slot_counts: dict[str, SlotCount] = Field(default_factory=dict)
    n_outfits: int = Field(default=0, ge=0)
    message: Optional[str] = None


class WardrobeReportEntry(_Strict):
    item_id: UUID
    status: ReportStatus
    p1_family: str
    p1_category: str
    p1_master_category: Optional[str] = None
    p1_subcategory: Optional[str] = None
    article: Optional[str] = None              # article M4 retenu (None si exclue)
    slot: Optional[str] = None
    reason: Optional[str] = None               # obligatoire sauf si recognized
    category_confidence: Optional[float] = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _consistent(self):
        usable = self.status in ("recognized", "defaulted", "low_confidence")
        if usable and (self.article is None or self.slot is None):
            raise ValueError("une pièce utilisable doit avoir article et slot")
        if not usable and (self.article is not None or self.slot is not None):
            raise ValueError("une pièce exclue n'a ni article ni slot")
        if self.status != "recognized" and not self.reason:
            raise ValueError("la raison est obligatoire pour un statut autre que recognized")
        return self


class WardrobeReport(_Strict):
    n_total: int = Field(ge=0)
    counts: dict[ReportStatus, int]
    items: list[WardrobeReportEntry]
    policy: Literal["strict", "notebook_v6"]
    confidence_threshold: float

    @model_validator(mode="after")
    def _counts_match(self):
        if self.n_total != len(self.items) or sum(self.counts.values()) != self.n_total:
            raise ValueError("comptes du rapport incohérents")
        return self


class DataSource(_Strict):
    kind: Literal["real", "mock", "rules"]
    name: str
    version: str
    owner: str
    note: str = ""


class Notice(_Strict):
    code: str
    message: str


class EmbeddingSpaceInfo(_Strict):
    model_id: str
    revision: str
    dim: int


class RecommendResponse(_Strict):
    contract_version: str = CONTRACT_VERSION
    engine_version: str
    compat_model_version: str
    embedding_space: EmbeddingSpaceInfo
    context: Optional[OutfitContext] = None
    outfits: list[Outfit]
    diagnosis: Diagnosis
    wardrobe_report: WardrobeReport
    warnings: list[Notice] = Field(default_factory=list)
    data_sources: dict[str, DataSource]

    @model_validator(mode="after")
    def _ranks(self):
        if [o.rank for o in self.outfits] != list(range(1, len(self.outfits) + 1)):
            raise ValueError("rangs non consécutifs")
        return self


class WardrobeReportResponse(_Strict):
    contract_version: str = CONTRACT_VERSION
    engine_version: str
    embedding_space: EmbeddingSpaceInfo
    wardrobe_report: WardrobeReport
    warnings: list[Notice] = Field(default_factory=list)
    data_sources: dict[str, DataSource]


class ErrorBody(_Strict):
    code: str
    message: str


# ---------------------------------------------------------------------------
# OutfitGain / OutfitPotential (fourni par P5 à P6) — implémenté : M4Service.outfit_gain, POST /m4/outfit-gain.
# Reprend evaluate_candidate() / outfit_gain() du notebook. PAS de verdict d'achat (P6).
# ---------------------------------------------------------------------------
class OutfitGainRequest(_Strict):
    candidate_product_id: str = Field(min_length=1, max_length=80)   # identifiant M6A (ex. "mock:10035688")
    contexts: Optional[list[OutfitContext]] = Field(default=None, min_length=1, max_length=10)
    # None = les 7 contextes de référence du notebook (config_m4.REFERENCE_CONTEXTS)
    top_k: int = Field(default=5, ge=1, le=10)


class ContextGain(_Strict):
    context: OutfitContext
    n_before: int = Field(ge=0)               # tenues valides sans le candidat (après pruning)
    n_new: int = Field(ge=0)                  # tenues valides CONTENANT le candidat (elles n'existaient pas avant)
    blocked: bool                             # le candidat viole une contrainte dure de ce contexte
    best_score: Optional[float] = None        # meilleure tenue avec le candidat
    mean_top: float = 0.0
    base_scores: list[float] = Field(default_factory=list)
    ref_scores: list[float] = Field(default_factory=list)
    outfits: list[Outfit] = Field(default_factory=list)


class OutfitGainResult(_Strict):
    contract_version: str = CONTRACT_VERSION
    candidate_product_id: str
    gain: float = Field(ge=0, le=1)           # moyenne sur les contextes de 0.5*part + 0.5*qualité
    unlocks_new_context: bool                 # un contexte sans aucune tenue en a au moins une grâce au candidat
    per_context: list[ContextGain]
    engine_version: str
    compat_model_version: str
    warnings: list[Notice] = Field(default_factory=list)
    data_sources: dict[str, DataSource]
