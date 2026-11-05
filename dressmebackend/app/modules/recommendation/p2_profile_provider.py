"""Adaptation du port ProfileProvider M4 au véritable profil P2 d'Eya.

La session utilisateur est validée dans la route FastAPI. Le vecteur est récupéré
côté serveur et n'est jamais transmis par le navigateur. Aucun centroïde mock.
"""
from __future__ import annotations

from uuid import UUID
import numpy as np

from .catalog import Catalog
from .ports import ProviderInfo, UserProfileM4


class EyaP2ProfileProvider:
    info = ProviderInfo(
        name='eya_p2_pg_taste_vector', kind='real', version='p2-dressme-postgres-v2',
        owner='P2', note='Quiz Eya, garde-robe P1, outfits favoris et portés; vecteur serveur',
    )

    def get_profile(self, user_id: UUID, catalog: Catalog, wardrobe) -> UserProfileM4:
        # Import tardif : l'API M4 reste importable sans déclencher le modèle P2.
        from app.services.personalization_service import get_profile
        from .m4_service import M4Error

        profile = get_profile(user_id)
        if str(profile.get('user_id', user_id)) != str(user_id):
            raise M4Error(500, 'P2_USER_MISMATCH', 'Le profil reçu ne correspond pas à la session.')

        if profile.get('vector_status') != 'ready' or profile.get('taste_vector') is None:
            raise M4Error(409, 'P2_STYLE_UNAVAILABLE',
                          'Profil de style indisponible : complète ton quiz ou ajoute des vêtements reconnus.')

        revision = profile.get('model_revision')
        if revision != catalog.space.revision or catalog.space.model_id != 'Marqo/marqo-fashionSigLIP':
            raise M4Error(409, 'P2_EMBEDDING_MISMATCH',
                          'Le profil Eya et la garde-robe n’utilisent pas la même version FashionSigLIP.')

        try:
            vector = np.asarray(profile['taste_vector'], dtype=np.float32).reshape(-1)
        except (TypeError, ValueError) as exc:
            raise M4Error(503, 'P2_STYLE_INVALID', 'Le vecteur de style Eya est illisible.') from exc

        if vector.shape != (catalog.space.dim,) or not np.isfinite(vector).all():
            raise M4Error(503, 'P2_STYLE_INVALID', 'Le vecteur de style Eya a une dimension incorrecte.')
        norm = float(np.linalg.norm(vector))
        if norm <= 1e-8:
            raise M4Error(503, 'P2_STYLE_INVALID', 'Le vecteur de style Eya est nul.')

        return UserProfileM4(user_id=user_id, taste_vector=vector / norm,
                             embedding_space=catalog.space, info=self.info)
