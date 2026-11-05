"""M3 mounted on DressMe's existing signed-cookie auth and current PostgreSQL wardrobe.

The Siamese model weights are loaded once, but each request obtains a separate
user-scoped item resolver and pair cache. Style is ALWAYS read from P2 on server.
"""
from __future__ import annotations
import logging
from functools import lru_cache
from uuid import UUID

import numpy as np
from fastapi import Depends, HTTPException

from app.core.auth_session import require_user
from app.core import m3_config
from app.db import compatibility_repository as m3_repo
from app.db import wardrobe_repository as items_repo
from app.db.compatibility_cache_pg import PostgresPairCache
from app.modules.compatibility.api import create_router
from app.modules.compatibility.service import M3Service
from app.services import personalization_service as p2

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_base_service() -> M3Service:
    manifest = m3_config.check_artifacts()
    warning = m3_config.revision_warning(manifest)
    if warning:
        log.warning("M3: %s", warning)
    # Explicitly no SQLite; only an ephemeral in-memory cache for standalone use.
    return M3Service.from_artifacts(m3_config.ARTIFACTS, device=m3_config.DEVICE)


def _real_p2_taste(user_id: UUID, backbone_version: str):
    """Server-side P2 taste vector, normalized and in EXACTLY the M3 embedding space."""
    profile = p2.get_profile(user_id)   # quiz + wears + current favorite outfits
    if profile.get("vector_status") != "ready":
        return None
    rev = profile.get("model_revision")
    if f"Marqo/marqo-fashionSigLIP@{rev}" != backbone_version:
        log.warning("M3/P2: incompatible taste revision for user %s; omitting style fact", user_id)
        return None
    if profile.get("taste_vector") is None:
        return None
    vec = np.asarray(profile["taste_vector"], dtype=np.float32).reshape(-1)
    if vec.shape != (768,) or not np.isfinite(vec).all():
        return None
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 1e-8 else None


def get_m3_service(user_id: UUID = Depends(require_user)) -> M3Service:
    try:
        base = get_base_service()
    except FileNotFoundError as exc:
        raise HTTPException(503, detail=str(exc)) from exc
    return base.scoped(
        item_resolver=lambda item_id: items_repo.get_item(user_id, UUID(str(item_id))),
        vector_store=lambda eid: m3_repo.get_vector_by_embedding(user_id, UUID(str(eid))),
        taste_vector_provider=lambda: _real_p2_taste(user_id, base.scorer.backbone_version),
        pair_cache=PostgresPairCache(user_id),
    )


router = create_router(get_m3_service, prefix="/m3")
