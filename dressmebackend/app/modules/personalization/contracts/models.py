"""Contrats Pydantic de P2.

Les contrats sont la clé de l'indépendance (Sprint 0) : P5 et P6 codent contre
ces formats ; les sorties réelles de P1 les alimentent.

Choix de conception :
- les embeddings sont normalisés L2 à la construction : cosinus = produit scalaire ;
- ItemRepresentation est le contrat de P1 (je n'en suis pas propriétaire) : je définis ici
  la version minimale dont P2 a besoin, à fusionner avec celle de P1 ;
- les ports ne font pas partie de ItemRepresentation (ce n'est pas une propriété du vêtement
  mais de son usage par un utilisateur) : voir WardrobeEntry ;
- les feedbacks d'item et d'outfit sont deux contrats distincts (règle du document).
"""
from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from .taxonomy import AffordStatus, Category, Color, ContextSource, Occasion, Season, Style, WeatherClass

# Limites du quiz : SOURCE UNIQUE. quiz_definition.json doit les respecter (vérifié par un test).
QUIZ_VERSION = "quiz-v1"
MAX_FAVORITE_STYLES = 3
MAX_DISLIKED_STYLES = 2
MAX_LIKED_COLORS = 5
MAX_AVOIDED_COLORS = 3
OCCASION_FREQ_MIN, OCCASION_FREQ_MAX = 0, 3   # 0 = jamais ... 3 = très souvent


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _unit_vector(v: list[float]) -> list[float]:
    if not v:
        raise ValueError("vecteur vide")
    if any(not math.isfinite(x) for x in v):
        raise ValueError("le vecteur contient NaN ou inf")
    norm = math.sqrt(sum(x * x for x in v))
    if norm == 0:
        raise ValueError("vecteur de norme nulle")
    return [x / norm for x in v]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# Vêtements (contrat P1, version minimale côté P2)                             #
# --------------------------------------------------------------------------- #
class ItemRepresentation(_Base):
    item_id: str = Field(min_length=1)
    category: Category
    colors: list[str] = Field(default_factory=list)
    pattern: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    seasons: list[Season] = Field(default_factory=list)
    embedding: list[float]
    model_version: str

    @field_validator("embedding")
    @classmethod
    def _norm_embedding(cls, v: list[float]) -> list[float]:
        return _unit_vector(v)


class WardrobeEntry(_Base):
    """Un vêtement dans la garde-robe d'un utilisateur, avec son usage."""

    item: ItemRepresentation
    wears: int = Field(default=0, ge=0)


# --------------------------------------------------------------------------- #
# Profil utilisateur                                                           #
# --------------------------------------------------------------------------- #
class QuizAnswers(_Base):
    """Réponses du quiz d'onboarding. Un seul champ obligatoire : au moins un style aimé.

    Ce que chaque réponse devient :
    - favorite_styles (classés) / disliked_styles -> le prior p du taste vector
    - liked_colors / avoided_colors / never_worn   -> préférences et filtres durs (P5, P6)
    - occasion_frequency                           -> poids des occasions (P5)
    - monthly_budget_tnd                           -> module Budget
    """

    quiz_version: str = QUIZ_VERSION
    favorite_styles: list[Style] = Field(min_length=1, max_length=MAX_FAVORITE_STYLES)   # l'ORDRE compte : 1er = préféré
    disliked_styles: list[Style] = Field(default_factory=list, max_length=MAX_DISLIKED_STYLES)
    liked_colors: list[Color] = Field(default_factory=list, max_length=MAX_LIKED_COLORS)
    avoided_colors: list[Color] = Field(default_factory=list, max_length=MAX_AVOIDED_COLORS)   # filtre dur
    never_worn: list[Category] = Field(default_factory=list)                                   # filtre dur
    occasion_frequency: dict[Occasion, int] = Field(default_factory=dict)
    monthly_budget_tnd: Optional[float] = Field(default=None, ge=0)

    @field_validator("favorite_styles", "disliked_styles", "liked_colors", "avoided_colors", "never_worn")
    @classmethod
    def _no_duplicates(cls, v):
        if len(set(v)) != len(v):
            raise ValueError("doublons dans la réponse")
        return v

    @field_validator("occasion_frequency")
    @classmethod
    def _frequency_range(cls, v):
        bad = {k.value: x for k, x in v.items() if not OCCASION_FREQ_MIN <= x <= OCCASION_FREQ_MAX}
        if bad:
            raise ValueError(f"fréquences hors de [{OCCASION_FREQ_MIN}, {OCCASION_FREQ_MAX}] : {bad}")
        return v

    @model_validator(mode="after")
    def _no_contradictions(self):
        both_styles = set(self.favorite_styles) & set(self.disliked_styles)
        if both_styles:
            raise ValueError(f"style à la fois aimé et rejeté : {sorted(s.value for s in both_styles)}")
        both_colors = set(self.liked_colors) & set(self.avoided_colors)
        if both_colors:
            raise ValueError(f"couleur à la fois aimée et évitée : {sorted(c.value for c in both_colors)}")
        if set(self.never_worn) == set(Category):
            raise ValueError("impossible de ne porter aucune catégorie")
        return self


class UserPreferences(_Base):
    """Ce que le quiz fournit à P5/P6 en plus du taste vector (dérivé des réponses, jamais stocké à part)."""

    user_id: str
    liked_colors: list[Color] = Field(default_factory=list)
    avoided_colors: list[Color] = Field(default_factory=list)   # filtre dur
    never_worn: list[Category] = Field(default_factory=list)    # filtre dur
    occasion_weights: dict[Occasion, float]                     # somme = 1
    monthly_budget_tnd: Optional[float] = None


class UserProfile(_Base):
    user_id: str = Field(min_length=1)
    quiz: Optional[QuizAnswers] = None
    prior_vector: Optional[list[float]] = None   # p : issu du quiz
    taste_vector: Optional[list[float]] = None   # t : mélange prior + garde-robe + feedback
    prior_weight: float = Field(default=1.0, ge=0.0, le=1.0)   # alpha(n)
    wardrobe_size: int = Field(default=0, ge=0)
    model_version: str
    updated_at: datetime = Field(default_factory=_utcnow)

    @field_validator("prior_vector", "taste_vector")
    @classmethod
    def _norm_optional(cls, v):
        return None if v is None else _unit_vector(v)

    @model_validator(mode="after")
    def _same_dim(self):
        if self.prior_vector and self.taste_vector and len(self.prior_vector) != len(self.taste_vector):
            raise ValueError("prior_vector et taste_vector n'ont pas la même dimension")
        return self


# --------------------------------------------------------------------------- #
# Feedback (outfits seulement dans l'intégration DressMe)                                            #
# --------------------------------------------------------------------------- #
class OutfitFeedback(_Base):
    """Signal d'outfit. L'intégration DressMe n'utilise que les favoris positifs
    et combine les embeddings de la tenue, sans stocker de likes de pièces."""

    user_id: str
    item_ids: list[str] = Field(min_length=1)
    liked: bool
    created_at: datetime = Field(default_factory=_utcnow)


# --------------------------------------------------------------------------- #
# Achats et budget (TND)                                                       #
# --------------------------------------------------------------------------- #
class PurchaseRecord(_Base):
    user_id: str
    title: str = Field(min_length=1)
    price_tnd: float = Field(gt=0)
    item_id: Optional[str] = None     # renseigné quand l'achat entre dans la garde-robe
    confirmed: bool = False           # seul un achat confirmé compte dans les dépenses
    purchased_on: date = Field(default_factory=lambda: _utcnow().date())


class BudgetState(_Base):
    user_id: str
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")   # "2026-10"
    monthly_budget_tnd: float = Field(ge=0)
    spent_tnd: float = Field(default=0.0, ge=0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def remaining_tnd(self) -> float:
        """remaining_budget = budget - dépenses confirmées (peut être négatif si dépassé)."""
        return round(self.monthly_budget_tnd - self.spent_tnd, 3)


class AffordabilityDecision(_Base):
    """Réponse du gate budget à « puis-je acheter ceci ? » (consommée par P6 / l'écran Budget).
    Le budget est une CONTRAINTE : il ne modifie jamais le goût (StyleMatch)."""
    user_id: str
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    price_tnd: float = Field(ge=0)
    status: AffordStatus
    allowed: bool                          # False seulement si status == BLOCK
    remaining_tnd: Optional[float] = None  # None si aucun budget défini
    remaining_after_tnd: Optional[float] = None
    message_fr: str


# --------------------------------------------------------------------------- #
# Contexte                                                                     #
# --------------------------------------------------------------------------- #
class ContextState(_Base):
    temp_c: Optional[float] = None
    weather_class: Optional[WeatherClass] = None
    rain: bool = False
    season: Season
    occasion: Occasion
    source: ContextSource
