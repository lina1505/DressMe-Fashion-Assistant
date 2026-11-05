"""Authenticated Gradio client for the V3 notebook; no local FLUX weights.

Never passes Gradio URL or passwords through HTTP request bodies / frontend.
The Kaggle session/model stay in memory while the notebook is running.
"""
from __future__ import annotations

import logging
import os
import threading
import urllib.request
import urllib.error
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse
from PIL import Image,ImageOps
from app.core import p1_config as conf

log=logging.getLogger(__name__)
GPU_LOCK = threading.Lock()  # Single uvicorn worker only; cross-process locks are NOT provided.

class WorkerUnavailable(Exception):
    pass

class WorkerBusy(Exception):
    pass


# Operator-controlled backup URL. No changes to FastAPI routes or p1_config.py.
# Deliberately not accepted in any user request.
def _backup_url() -> str:
    return os.environ.get('DRESSME_KAGGLE_BACKUP_URL', '').strip().rstrip('/')


def configured() -> bool:
    return bool((conf.KAGGLE_URL or _backup_url()) and conf.GRADIO_USER and conf.GRADIO_PASSWORD)


def _validate_url(url: str) -> str:
    u = urlparse(url)
    host = (u.hostname or '').lower()
    # SSRF protection: exact trusted tunnel domains, https only, no custom ports or paths.
    allowed = (host.endswith('.gradio.live') or host == 'gradio.live'
               or host.endswith('.trycloudflare.com'))
    if not (u.scheme == 'https' and allowed and u.port in (None, 443)
            and not u.username and not u.password and not u.path.strip('/')
            and not u.query and not u.fragment):
        raise WorkerUnavailable('Adresse du worker non autorisée (Gradio/Cloudflare HTTPS uniquement)')
    return url.rstrip('/')


def _urls() -> list[tuple[str, str]]:
    result = []
    for label, url in (('gradio', conf.KAGGLE_URL), ('cloudflare', _backup_url())):
        if url:
            url = _validate_url(url)
            if url not in [v for _, v in result]:
                result.append((label, url))
    return result


def _reachable(url: str) -> bool:
    # This lightweight health probe does NOT launch GPU inference or send credentials.
    # Cached gradio_client metadata alone would not detect a dead tunnel.
    try:
        req = urllib.request.Request(url + '/', headers={'User-Agent': 'DressMe-VTO-Health/1.0'})
        with urllib.request.urlopen(req, timeout=5) as response:
            return 200 <= response.status < 400
    except Exception:
        return False


@lru_cache(maxsize=2)
def _client_for(url: str):
    from gradio_client import Client
    cache = conf.VTO_ROOT / '_gradio_cache'
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    return Client(url, auth=(conf.GRADIO_USER, conf.GRADIO_PASSWORD),
                  verbose=False, download_files=str(cache))


def _select_client():
    if not configured():
        raise WorkerUnavailable('Worker Kaggle non configuré')
    candidates = _urls()  # validates operator-configured URLs
    for label, url in candidates:
        if not _reachable(url):
            log.warning('VTO %s tunnel unreachable before inference', label)
            _client_for.cache_clear()
            continue
        try:
            client = _client_for(url)
            # Ensure Gradio API is visible before submitting a real job.
            client.view_api(print_info=False)
            return client, label
        except Exception as exc:
            log.warning('VTO %s handshake failed (%s)', label, type(exc).__name__)
            _client_for.cache_clear()
    raise WorkerUnavailable('Aucun tunnel Kaggle accessible (Gradio/Cloudflare)')


def connection_test() -> dict:
    if not configured():
        return {'configured':False,'connected':False,'reason':'Variables Kaggle manquantes'}
    try:
        _, label = _select_client()
        # No URL, password or other private information in the HTTP response.
        return {'configured':True,'connected':True,'tunnel':label}
    except Exception:
        _client_for.cache_clear()
        return {'configured':True,'connected':False,'reason':'Worker Kaggle indisponible'}


def _safe_result(result):
    if not isinstance(result,(list,tuple)) or len(result)!=2:
        raise WorkerUnavailable('Sortie Gradio incompatible avec notebook V3')
    path,meta=result
    if isinstance(path,dict):
        path=path.get('path')
    if not isinstance(path,(str,Path)):
        raise WorkerUnavailable('Chemin image retourné par Gradio invalide')
    p=Path(path)
    if not p.is_file() or p.stat().st_size>25*1024*1024:
        raise WorkerUnavailable('Image Gradio absente ou trop volumineuse')
    try:
        with Image.open(p) as src:
            if src.width*src.height>30_000_000:
                raise WorkerUnavailable('Résolution du rendu excessive')
            im=ImageOps.exif_transpose(src).convert('RGB').copy()
        # Gradio's local downloaded output was already copied into memory.
        # Do not leave an additional private photo in the client cache.
        cache=(conf.VTO_ROOT/'_gradio_cache').resolve()
        if p.resolve().is_relative_to(cache):
            p.unlink(missing_ok=True)
    except (OSError,ValueError,Image.DecompressionBombError):
        raise WorkerUnavailable('Rendu Kaggle illisible') from None
    # Only scalar technical metadata; never trust/save paths, URL or secrets from worker.
    safe={k:v for k,v in (meta if isinstance(meta,dict) else {}).items()
          if k in ('seconds','width','height','steps','seed','stage','kind','refs','oom_retry_512','is_uniform')
          and isinstance(v,(bool,int,float,str))}
    if safe.get('is_uniform') is True:
        raise WorkerUnavailable('Rendu vide retourné par le worker')
    return im,safe


def _predict(endpoint: str,*args):
    if not GPU_LOCK.acquire(blocking=False):
        raise WorkerBusy('Une génération VTO est déjà en cours')
    try:
        try:
            from gradio_client import handle_file
            client, tunnel = _select_client()
            job=client.submit(*[handle_file(x) if isinstance(x,Path) else x for x in args],api_name=endpoint)
            result=job.result(timeout=240)
            return _safe_result(result)
        except WorkerUnavailable:
            raise
        except TimeoutError:
            _client_for.cache_clear()
            raise WorkerUnavailable('Délai Kaggle dépassé') from None
        except Exception as e:
            log.warning('Gradio prediction failed endpoint=%s class=%s',endpoint,type(e).__name__)
            _client_for.cache_clear()
            # Do NOT retry the same GPU job on another tunnel: the first may still run.
            # On the next request, _select_client() checks both tunnels again.
            raise WorkerUnavailable('Génération Kaggle indisponible; vérifie le notebook et son URL') from None
    finally:
        GPU_LOCK.release()


def render_core(person:Path,upper:Path|None,lower:Path|None,onepiece:Path|None,
                original_is_dress:bool,seed:int,long_edge:int):
    return _predict('/render_core',person,upper,lower,onepiece,original_is_dress,seed,long_edge)


def add_accessory(current_look:Path,reference:Path,kind:str,seed:int,long_edge:int):
    return _predict('/add_accessory',current_look,reference,kind,seed,long_edge)
