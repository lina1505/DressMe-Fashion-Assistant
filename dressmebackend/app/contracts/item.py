"""DressMe P1: contrat public v1.0 et resultat d'analyse interne.

Aucune inference, aucun acces a la base et aucun acces disque dans ce module.
Requiert Pydantic v2. Le vecteur de 768 flottants ne sort pas dans l'API publique.
"""
from __future__ import annotations

from enum import Enum
from math import isfinite, sqrt
from pathlib import PurePosixPath
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.0"
FASHIONSIGLIP_MODEL_ID = "Marqo/marqo-fashionSigLIP"
FASHIONSIGLIP_DIM = 768


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


class UploadKind(str, Enum):
    clothing = "clothing"     # Bouton Add Clothing
    accessory = "accessory"   # Bouton Add Accessory (chaussures/sacs/bijoux/...)


class ItemFamily(str, Enum):
    garment = "garment"
    footwear = "footwear"
    bag = "bag"
    jewelry = "jewelry"
    watch = "watch"
    accessory = "accessory"
    unknown = "unknown"


class ItemAttributes(ContractModel):
    """Champs selectionnes apres audit. Valeurs inconnues -> null/[]; jamais inventees."""

    primary_color: str | None = None
    secondary_colors: list[str] = Field(default_factory=list)
    style_tags: list[str] = Field(default_factory=list)

    # Native MODA labels: no hand-written two-value vocabulary in DressMe.
    # Applicability is still checked by the model adapter/pipeline.
    pattern: str | None = None
    sleeve_length: str | None = None
    collar_presence: str | None = None

    # AutoCatalogAI : estimation informative, pas une contrainte meteo dure.
    season: str | None = None

    @field_validator("secondary_colors", "style_tags")
    @classmethod
    def clean_tags(cls, tags: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for tag in tags:
            tag = tag.strip()
            if not tag:
                continue
            if tag.casefold() not in seen:
                seen.add(tag.casefold())
                result.append(tag)
        return result


class PredictionEvidence(ContractModel):
    """Source d'un champ; score non calibre = score du modele, PAS probabilite de verite."""

    source: str = Field(min_length=1)  # moda_crop / autocatalog_v2 / fashion_florence_v2 / user
    model_revision: str | None = None
    status: Literal["candidate", "user_confirmed", "unavailable"] = "candidate"
    raw_value: str | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    score_kind: Literal["uncalibrated_softmax", "uncalibrated_score"] | None = None
    note: str | None = None

    @model_validator(mode="after")
    def validate_score(self):
        if (self.score is None) != (self.score_kind is None):
            raise ValueError("score et score_kind doivent etre renseignes ensemble")
        if self.status == "user_confirmed" and self.score is not None:
            raise ValueError("Une confirmation utilisateur ne porte pas de score de modele")
        return self


class ImageReference(ContractModel):
    image_id: UUID
    # Cle relative generee cote serveur : jamais un chemin Windows ou une URL publique.
    storage_key: str = Field(min_length=1)
    role: Literal["original", "target_crop"] = "original"
    mime_type: Literal["image/jpeg", "image/png", "image/webp"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    width: int = Field(ge=1)
    height: int = Field(ge=1)

    @field_validator("storage_key")
    @classmethod
    def relative_storage_key(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (path.is_absolute() or "\\" in value or ":" in value
                or ".." in path.parts or value.startswith("./") or value.endswith("/")):
            raise ValueError("storage_key doit etre une cle relative POSIX securisee")
        return value


class EmbeddingReference(ContractModel):
    embedding_id: UUID
    source_image_id: UUID
    model_id: Literal["Marqo/marqo-fashionSigLIP"] = FASHIONSIGLIP_MODEL_ID
    # Revision exacte du depot/modeles, a figer avant persistance des vecteurs.
    model_revision: str = Field(min_length=1)
    dimension: Literal[768] = FASHIONSIGLIP_DIM
    normalized: Literal[True] = True
    source_scope: Literal["full_image", "target_crop"] = "full_image"


class ItemCore(ContractModel):
    upload_kind: UploadKind
    family: ItemFamily
    category: str = Field(min_length=1)     # Canonicalise par le routeur, ex: shirt, ring
    master_category: str | None = None      # Taxonomie native, informative
    subcategory: str | None = None          # Taxonomie native, informative
    attributes: ItemAttributes = Field(default_factory=ItemAttributes)
    prediction_metadata: dict[str, PredictionEvidence] = Field(default_factory=dict)
    needs_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_applicability(self):
        if self.family == ItemFamily.unknown:
            if not self.needs_review:
                raise ValueError("Une famille inconnue doit etre marquee needs_review")
        elif self.upload_kind == UploadKind.clothing and self.family != ItemFamily.garment:
            raise ValueError("Add Clothing doit produire family=garment; signaler un desaccord avant sauvegarde")
        elif self.upload_kind == UploadKind.accessory and self.family == ItemFamily.garment:
            raise ValueError("Add Accessory ne doit pas sauvegarder un garment sans correction")

        if self.family != ItemFamily.garment:
            for key in ("pattern", "sleeve_length", "collar_presence", "season"):
                if getattr(self.attributes, key) is not None:
                    raise ValueError(f"{key} n'est pas retenu pour family={self.family.value} en v1")
        return self


class ItemAnalysis(ItemCore):
    """Resultat interne avant stockage. Ne PAS exposer embedding_vector sur les routes API."""

    embedding_vector: list[float] = Field(min_length=768, max_length=768, repr=False)
    embedding_model_revision: str = Field(min_length=1)
    embedding_source_scope: Literal["full_image", "target_crop"] = "full_image"

    @field_validator("embedding_vector")
    @classmethod
    def check_embedding(cls, vector: list[float]) -> list[float]:
        if not all(isfinite(x) for x in vector):
            raise ValueError("Le vecteur contient NaN ou inf")
        norm = sqrt(sum(x * x for x in vector))
        if not 0.999 <= norm <= 1.001:
            raise ValueError(f"L'embedding doit etre normalise L2 (norme={norm:.6f})")
        return vector


class ItemRepresentation(ItemCore):
    """Contrat public apres sauvegarde en base, sans photo binaire ni vecteur brut."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    item_id: UUID
    user_id: UUID  # Fixe depuis l'authentification serveur, jamais depuis la requete d'upload.
    images: list[ImageReference] = Field(min_length=1)
    primary_image_id: UUID
    embedding: EmbeddingReference
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def validate_image_references(self):
        ids = {img.image_id for img in self.images}
        if len(ids) != len(self.images):
            raise ValueError("image_id dupliques")
        if self.primary_image_id not in ids:
            raise ValueError("primary_image_id absent des images")
        if self.embedding.source_image_id not in ids:
            raise ValueError("L'image source de l'embedding doit etre stockee")
        source_image = next(img for img in self.images if img.image_id == self.embedding.source_image_id)
        expected_role = "target_crop" if self.embedding.source_scope == "target_crop" else "original"
        if source_image.role != expected_role:
            raise ValueError("source_scope embedding et role image incoherents")
        if self.created_at > self.updated_at:
            raise ValueError("updated_at ne peut preceder created_at")
        return self
