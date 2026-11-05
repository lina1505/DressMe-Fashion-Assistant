"""Contrats publics de M3 (P2), à utiliser par P3 / P5 / P6.

Source : app/modules/compatibility/contracts.py (sorties) et app/modules/compatibility/api.py (requêtes).
Les JSON Schemas et des exemples réels sont exportés par le notebook dans m3_artifacts/contracts/.
"""
from app.modules.compatibility.api import (  # noqa: F401
    Context, CounterfactualRequest, ExplainRequest, ExplainResponse, HealthResponse, OutfitRequest, PairRequest,
    RedundancyRequest, ValidateRequest,
)
from app.modules.compatibility.contracts import (  # noqa: F401
    CompatibilityResult, CounterfactualResult, EvidenceFact, Explanation, FashionEvidence, PairCompatibility,
    RedundancyResult, SimilarityResult, ValidationReport,
)
