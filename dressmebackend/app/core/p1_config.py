"""P1-only configuration. No secrets committed; localhost development defaults."""
from __future__ import annotations
import os
from pathlib import Path
from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parents[2]
PROJECT = BACKEND.parent
load_dotenv(BACKEND / ".env", override=False)


def path_env(key: str, default: Path) -> Path:
    return Path(os.environ.get(key, str(default))).expanduser().resolve()


MODA_REPO = path_env('P1_MODA_REPO', BACKEND / 'vendor' / 'moda_src')
MODA_WEIGHTS = path_env('P1_MODA_WEIGHTS', BACKEND / 'artifacts' / 'models' / 'moda-ner-v-crop')
AUTOCATALOG_SOURCE = path_env('P1_AUTOCATALOG_SOURCE', BACKEND / 'vendor')
IMAGE_ROOT = path_env('P1_IMAGE_ROOT', BACKEND / '.private_wardrobe')
DATABASE_URL = os.environ.get('P1_DATABASE_URL', 'postgresql://dressme:dressme_local_only@127.0.0.1:5433/dressme')
DEVICE = os.environ.get('P1_DEVICE', 'cpu')
THREADS = max(1, int(os.environ.get('P1_THREADS', '4')))
DEV_AUTH = os.environ.get('P1_DEV_AUTH', '0') == '1'
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 30_000_000
FLORENCE_MAX_NEW_TOKENS = int(os.environ.get('P1_FLORENCE_MAX_TOKENS', '512'))
# Optionally set a 40-char HF commit to prohibit silent weight changes.
SIGLIP_REVISION = os.environ.get('P1_SIGLIP_REVISION', '').strip()

MODA_HF_REPO = 'HopitAI/moda-ner-v-crop'
MODA_HF_REVISION = os.environ.get('P1_MODA_REVISION','').strip() or None
AUTOCATALOG_HF_REVISION = os.environ.get('P1_AUTOCATALOG_REVISION','').strip() or None

# Optional local CPU segmentation; files are best-effort derived assets.
SEG_ENABLED = os.environ.get('P1_SEG_ENABLED','1') == '1'
# Gradio worker: untrusted public URLs are NEVER accepted from HTTP request bodies.
KAGGLE_URL = os.environ.get('DRESSME_KAGGLE_URL','').strip().rstrip('/')
GRADIO_USER = os.environ.get('DRESSME_GRADIO_USER','').strip()
GRADIO_PASSWORD = os.environ.get('DRESSME_GRADIO_PASSWORD','')
VTO_ROOT = path_env('P1_VTO_ROOT',IMAGE_ROOT/'_tryon')
VTO_TTL_HOURS = max(1,min(168,int(os.environ.get('P1_VTO_TTL_HOURS','24'))))
