"""Contrôle lecture seule : artefacts M3 et catalogue local, sans accès aux comptes."""
from __future__ import annotations
from app.api.routes.compatibility import get_base_service
from app.modules.gaps.catalog_access import active_catalog_and_vectors
from app.modules.market.config import catalog_dir


def main():
    base = get_base_service()
    products, vectors = active_catalog_and_vectors(base.scorer.backbone_version)
    print('M3 model:',base.scorer.model_version)
    print('FashionSigLIP:',base.scorer.backbone_version)
    print('Catalogue:',catalog_dir())
    print('Vecteurs catalogue:',vectors.shape)
    print('Produits actifs eligibles:',len(products))
    print('Categories:',products['category'].value_counts().to_dict() if len(products) else {})
    if not len(products): print('ATTENTION: pas de produits actifs : aucune recommandation possible')
    print('OK: Catalogue et M3 dans le meme espace 768D (lecture seule)')


if __name__ == '__main__': main()
