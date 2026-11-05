"""Contrats Pydantic du module P6 (M6B Purchase Score + M7 Should I Buy).

Les noms et les formes JSON sont ceux du notebook `shouldibuy.ipynb` : l'écran React construit
sur les mocks continue donc de fonctionner. Différences volontaires (toutes additives) :
  * `embedding` n'est JAMAIS sérialisé vers le client (champ `exclude=True`) ;
  * `remaining_budget` peut être `None` (aucun budget déclaré -> pas de porte budgétaire) ;
  * `degraded_signals` : signaux réels indisponibles (quiz non fait, pas de vecteur...) ;
  * `Redundancy.nearest_item_label` : libellé lisible pour les raisons (pas d'UUID brut).
"""
from __future__ import annotations

from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

# --- taxonomie simplifiée du module (le P1 est plus fin : voir modules/purchase/taxonomy.py) ---
CATEGORIES = ["TOP", "BOTTOM", "DRESS", "OUTERWEAR", "SHOES"]
VERDICTS = ["Not Recommended", "Think Twice", "Recommended"]          # ordre ordinal, index 0..2
VERDICT_RANK = {v: i for i, v in enumerate(VERDICTS)}
Category = Literal["TOP", "BOTTOM", "DRESS", "OUTERWEAR", "SHOES"]
Verdict = Literal["Recommended", "Think Twice", "Not Recommended"]


class Product(BaseModel):
    """Produit du catalogue externe (M6A). `product_id` n'est PAS un `item_id` du Closet."""
    product_id: str
    title: str
    brand: str = ""
    price_tnd: float = Field(gt=0)
    url: str = ""
    image_url: str = ""
    category: Category
    availability: bool = True
    last_seen: str = ""
    colors: list[str] = []
    embedding: list[float] = Field(default_factory=list, exclude=True, repr=False)   # 768D, interne


class TemporaryCandidate(BaseModel):
    """Pièce photographiée en magasin : analysée par P1, jamais enregistrée dans le Closet."""
    candidate_id: str
    category: Category
    colors: list[str] = []
    price_tnd: float = Field(gt=0)
    confidence: float = Field(1.0, ge=0, le=1)
    source: Literal["photo", "link"] = "photo"
    # --- renseignés pour un lien produit (additifs ; vides pour une photo) ---
    title: str = ""
    brand: str = ""
    url: str = ""                    # page d'origine (http/https uniquement, validée côté serveur)
    image_url: str = ""              # image d'affichage : miniature inline (data URL) ou, à défaut, l'URL distante
    availability: bool = True
    price_note: Optional[str] = None  # ex. « converti depuis EUR », « devise supposée TND »
    embedding: list[float] = Field(default_factory=list, exclude=True, repr=False)   # 768D, interne
    analysis: Any = Field(default=None, exclude=True, repr=False)   # ItemAnalysis P1 brut (interne : sert à construire l'Item M4)


Candidate = Union[Product, TemporaryCandidate]


def cand_id(c: Candidate) -> str:
    return c.product_id if isinstance(c, Product) else c.candidate_id


class OutfitResult(BaseModel):
    outfit_id: str
    item_ids: list[str]                      # UUID du Closet (+ id du candidat)
    score: float = Field(ge=0, le=1)
    evidence: list[str] = []


class OutfitPotential(BaseModel):
    gain: float = Field(ge=0, le=1)                 # signal injecté dans le score : usabilité (+ part du gain marginal)
    n_outfits: int
    n_good_outfits: int
    outfits: list[OutfitResult]
    marginal_gain: Optional[float] = Field(None, ge=0, le=1)   # gain M4 brut (amélioration vs tenues actuelles)
    unlocked_contexts: int = 0                      # occasions/météos sans AUCUNE tenue aujourd'hui, débloquées par le produit
    context_need: float = Field(0.0, ge=0, le=1)    # unlocked_contexts / nb de contextes évalués


class Redundancy(BaseModel):
    score: float = Field(ge=0, le=1)
    near_duplicate: bool
    nearest_item_id: Optional[str] = None
    nearest_item_label: Optional[str] = None


class PurchaseFeatures(BaseModel):
    style_fit: float = Field(ge=0, le=1)       # P2
    outfit_gain: float = Field(ge=0, le=1)     # M4 : usabilité des tenues (voir provider.potential_from_gain_result)
    marginal_gain: Optional[float] = Field(None, ge=0, le=1)   # gain M4 brut, pour transparence (non utilisé seul)
    redundancy: float = Field(ge=0, le=1)      # M3 (le modèle utilise 1 - redundancy)
    gap_need: float = Field(ge=0, le=1)        # M5 : explication / priorisation UNIQUEMENT
    remaining_budget: Optional[float] = None   # P2, TND : porte, pas un terme de goût
    price: float = Field(ge=0)
    near_duplicate: bool


class PurchaseDecision(BaseModel):
    score: float = Field(ge=0, le=1)
    verdict: Verdict
    reasons: list[str]
    compatible_outfits: list[OutfitResult]
    features: PurchaseFeatures
    model_version: str
    candidate_id: Optional[str] = None
    rules_triggered: list[str] = []
    degraded_signals: list[str] = []           # additif


class ShouldIBuyResponse(BaseModel):
    request_id: str
    path: Literal["catalog", "photo", "link"]
    decision: PurchaseDecision
    candidate: Union[Product, TemporaryCandidate]
    latency_ms: float


class ShouldIBuyError(Exception):
    def __init__(self, code: str, message: str, extra: Optional[dict] = None):
        super().__init__(message)
        self.code, self.message = code, message
        self.extra = extra or {}                  # ajouté tel quel dans detail{} (ex. extracted pour un lien sans prix)
