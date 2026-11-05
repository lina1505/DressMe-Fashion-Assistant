"""Diagnostic M4 sur la configuration réelle; aucune lecture des comptes, aucune écriture."""
from __future__ import annotations

from app.modules.recommendation import config_m4 as config
from app.modules.recommendation.m4_service import default_service


def main() -> None:
    service = default_service()
    compat = service.compat_factory()
    cal = config.calibration_for(compat.info.version)
    print('M4 engine:',config.ENGINE_VERSION)
    print('M4 profile:',service.profile.info.name,service.profile.info.kind)
    print('M4 compatibility:',compat.info.name,compat.info.version)
    print('M4 calibration:',cal.compat_model_version)
    print('M4 context:',service.rules_factory().info.name)
    print('FashionSigLIP:',service.space.model_id+'@'+service.space.revision)
    assert service.profile.info.kind == 'real'
    assert compat.info.kind == 'real'
    assert cal.compat_model_version == compat.info.version
    print('OK: Eya P2 + M3 et calibration compatibles; aucune donnée utilisateur lue.')

if __name__ == '__main__':
    main()
