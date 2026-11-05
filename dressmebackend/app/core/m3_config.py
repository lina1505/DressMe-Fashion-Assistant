"""Configuration de M3 (P2 — Compatibility & Evidence). Aucun secret ; valeurs par défaut locales."""
from __future__ import annotations
import json
import os
from pathlib import Path

from app.core.p1_config import BACKEND, DEVICE as P1_DEVICE, SIGLIP_REVISION, path_env

# Dossier exporté par le notebook Kaggle (m3_artifacts/, split disjoint) : poids, calibrateurs, seuils, manifeste.
ARTIFACTS = path_env('P1_M3_ARTIFACTS', BACKEND / 'artifacts' / 'm3')
# DressMe uses app/db/schema_m3.sql + PostgresPairCache; no local SQLite database.
DEVICE = os.environ.get('P1_M3_DEVICE', '').strip() or P1_DEVICE
# Calibration du générateur de tenues de P5 (M4) pour les poids M3 installés (scripts/calibrate_m4_m3.py)
M4_CALIBRATION = path_env('P1_M3_M4_CALIBRATION', ARTIFACTS / 'm4_calibration.json')

REQUIRED_FILES = ('manifest.json', 'siamese.pt', 'calibrator.json', 'outfit_calibrator.json',
                  'similarity_thresholds.json')


def check_artifacts(folder: Path | None = None) -> dict:
    """Vérifie la présence des artefacts et renvoie le manifeste. Lève FileNotFoundError avec un message utile."""
    folder = Path(folder) if folder is not None else ARTIFACTS
    missing = [f for f in REQUIRED_FILES if not (folder / f).is_file()]
    if missing:
        raise FileNotFoundError(
            f"Artefacts M3 manquants dans {folder} : {', '.join(missing)}. Copier le contenu du dossier "
            "m3_artifacts/ exporté par le notebook Kaggle (split disjoint) ou définir P1_M3_ARTIFACTS.")
    return json.loads((folder / 'manifest.json').read_text(encoding='utf8'))


def revision_warning(manifest: dict) -> str | None:
    """M3 a été entraîné sur une révision précise de Marqo-FashionSigLIP ; P1 doit encoder avec la même."""
    expected = manifest.get('backbone_revision')
    if not expected:
        return None
    if not SIGLIP_REVISION:
        return (f"P1_SIGLIP_REVISION n'est pas défini : P1 peut enregistrer des vecteurs d'une autre révision que "
                f"celle de M3 ({expected}). Ajouter P1_SIGLIP_REVISION={expected} dans .env.")
    if SIGLIP_REVISION != expected:
        return (f"P1_SIGLIP_REVISION={SIGLIP_REVISION} mais M3 a été entraîné sur {expected} : M3 refusera ces "
                "vecteurs (HTTP 409). Aligner la révision ou ré-entraîner M3.")
    return None
