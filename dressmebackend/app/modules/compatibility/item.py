"""Contrat de P1 : la source unique est app/contracts/item.py (ItemRepresentation v1.0).

Dans le notebook Kaggle, ce fichier contient une copie de item.py ; dans le backend, M3 importe directement
le contrat de P1 pour ne jamais diverger.
"""
from app.contracts.item import (  # noqa: F401
    FASHIONSIGLIP_DIM, FASHIONSIGLIP_MODEL_ID, SCHEMA_VERSION, EmbeddingReference, ImageReference, ItemAnalysis,
    ItemAttributes, ItemCore, ItemFamily, ItemRepresentation, PredictionEvidence, UploadKind,
)
