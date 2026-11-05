"""Actual inference integrations from DressMePerso benchmark scripts. No YOLOE."""
from __future__ import annotations
import json
import hashlib
import re
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any
from PIL import Image
from app.core import p1_config as conf


@lru_cache(maxsize=1)
def _setup_threads():
    import torch
    if conf.DEVICE == 'cpu':
        torch.set_num_threads(conf.THREADS)


@lru_cache(maxsize=8)
def _fingerprint(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(4*1024*1024), b''):
            digest.update(chunk)
    return 'sha256:' + digest.hexdigest()


def moda_revision() -> str | None:
    checkpoint = conf.MODA_WEIGHTS / 'model.safetensors'
    return _fingerprint(str(checkpoint)) if checkpoint.is_file() else None


def autocatalog_revision() -> str | None:
    return _fingerprint(str(autocatalog().model_path))


def florence_revision() -> str | None:
    """Read exact cached commits without requiring network connectivity."""
    from huggingface_hub import hf_hub_download
    try:
        base_config = Path(hf_hub_download(repo_id=FLORENCE_BASE, filename='config.json',
                                           local_files_only=True))
        adapter_config = Path(hf_hub_download(repo_id=FLORENCE_LORA, filename='adapter_config.json',
                                              local_files_only=True))
        return f'base:{base_config.parent.name}|adapter:{adapter_config.parent.name}'
    except (OSError,ValueError):
        return None  # Never discard predicted tags because provenance lookup failed.


def _add_python_root(folder: Path) -> None:
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))


@lru_cache(maxsize=1)
def moda():
    if not (conf.MODA_REPO / 'suite' / '_model' / 'routes.py').is_file():
        raise RuntimeError(f'MODA source introuvable : {conf.MODA_REPO} (suite/_model/routes.py)')
    if not conf.MODA_WEIGHTS.is_dir():
        raise RuntimeError(f'MODA Crop weights absents : {conf.MODA_WEIGHTS}. Lance python -m scripts.download_p1_models --moda pour les installer.')
    _setup_threads()
    _add_python_root(conf.MODA_REPO)
    from suite._model import ROUTES
    from suite._model.routes import LocalRoute
    cls = ROUTES['crop']
    return cls(LocalRoute(conf.MODA_WEIGHTS, cls.package_dirname), conf.DEVICE)


def predict_moda(image: Image.Image) -> dict[str, dict[str, Any]]:
    """Official crop decoder + scores from the same forward pass (not calibrated)."""
    import torch
    b = moda()  # Initialise la source MODA avant d'importer suite
    from suite._model.calibration import decode_probabilities
    x = b.model.preprocess_val(image).unsqueeze(0).to(b.device)
    with torch.inference_mode():
        outputs = b.model(x)
    cats = {k: torch.softmax(v.float(), -1)[0].cpu().tolist() for k,v in outputs['categories'].items()}
    apps = {k: float(torch.sigmoid(v.float())[0].cpu()) for k,v in outputs['applicability'].items()}
    multi = set(b.vocabulary.multi_label_fields)
    vals = {k: (torch.sigmoid(v.float()) if k in multi else torch.softmax(v.float(), -1))[0].cpu().tolist() for k,v in outputs['values'].items()}
    decoded = decode_probabilities(cats, apps, vals, b.vocabulary, b.thresholds)
    result: dict[str, dict[str, Any]] = {}
    for field in ('master_category','category','pattern','sleeve_length','collar_presence'):
        chosen = decoded.get(field)
        if isinstance(chosen, list):
            chosen = chosen[0] if len(chosen) == 1 else None
        if chosen is not None and not isinstance(chosen, str):
            chosen = None
        labels = list(b.vocabulary.values[field])
        probs = (cats if field in ('master_category','category') else vals)[field]
        score = float(probs[labels.index(chosen)]) if chosen in labels else None
        result[field] = {'label': chosen, 'score': score, 'applicability': apps.get(field),
                         'app_threshold': float(b.thresholds.get(field,{}).get('applicability', 0.5))}
    return result


@lru_cache(maxsize=1)
def autocatalog():
    if not (conf.AUTOCATALOG_SOURCE / 'autocatalog' / 'inference' / 'predictor.py').is_file():
        raise RuntimeError(f'Code officiel AutoCatalog absent : {conf.AUTOCATALOG_SOURCE}')
    _setup_threads()
    _add_python_root(conf.AUTOCATALOG_SOURCE)
    from autocatalog.inference.predictor import AutoCatalogPredictor
    return AutoCatalogPredictor(device=conf.DEVICE, apply_consistency_rules=True)


def predict_autocatalog(image: Image.Image) -> dict[str, Any]:
    response = autocatalog().predict(image, top_k=3)
    if not isinstance(response, dict) or not isinstance(response.get('prediction'), dict):
        raise RuntimeError('AutoCatalogAI: format natif inattendu')
    return response['prediction']


FLORENCE_BASE = 'anushreeberlia/fashion-florence'
FLORENCE_LORA = 'anushreeberlia/fashion-florence-v2'
FLORENCE_PROMPT = 'Analyze this clothing item image and return structured fashion tags as JSON.'
_FLORENCE_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def florence():
    _setup_threads()
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoProcessor
    processor = AutoProcessor.from_pretrained(FLORENCE_BASE, trust_remote_code=True)
    base = AutoModelForCausalLM.from_pretrained(FLORENCE_BASE, torch_dtype=torch.float32, trust_remote_code=True)
    model = PeftModel.from_pretrained(base, FLORENCE_LORA).eval().to(conf.DEVICE)
    return processor, model


def _parse_complete_object(text: str) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    for pos, char in enumerate(text):
        if char == '{':
            try:
                obj, _ = decoder.raw_decode(text[pos:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
    raise ValueError('no complete JSON object')


def _decode_florence(text: str) -> tuple[dict[str, Any], bool]:
    """Parse or recover ONLY well-formed field values; never hallucinate missing labels."""
    try:
        return _parse_complete_object(text), False
    except ValueError:
        pass
    # Syntax-only repairs documented in Florence V2 experiments.
    fixed = text
    for key in ('season_tags','occasion_tags'):
        fixed = re.sub(r'("'+key+r'"\s*:)\s*\](?=\s*[,}])', r'\1null', fixed)
        fixed = re.sub(r'("'+key+r'"\s*:\s*"(?:\\.|[^"\\])*?")\s*\](?=\s*[,}])', r'\1', fixed)
        fixed = re.sub(r'("'+key+r'")\s*\](?=\s*[,}])', r'\1:null', fixed)
    fixed = re.sub(r',\s*}', '}', fixed)
    try:
        return _parse_complete_object(fixed), True
    except ValueError:
        pass
    # Partial recovery: independently parse only complete literal values of direct fields.
    recovered = {}
    decoder = json.JSONDecoder()
    for key in ('category','primary_color','secondary_colors','style_tags'):
        for match in re.finditer(r'"'+key+r'"\s*:\s*', text):
            try:
                val, _ = decoder.raw_decode(text[match.end():])
            except json.JSONDecodeError:
                continue
            if isinstance(val, str) if key in ('category','primary_color') else isinstance(val, list) and all(isinstance(x, str) for x in val):
                recovered[key] = val
                break
    if not recovered:
        raise ValueError('JSON invalide : aucun attribut direct complet récupérable')
    return recovered, True


def predict_florence(image: Image.Image) -> dict[str, Any]:
    import torch
    processor, model = florence()
    with _FLORENCE_LOCK, torch.inference_mode():
        inputs = processor(text=FLORENCE_PROMPT, images=image, return_tensors='pt')
        inputs = {k: v.to(conf.DEVICE) for k,v in inputs.items()}
        ids = model.generate(**inputs, max_new_tokens=conf.FLORENCE_MAX_NEW_TOKENS,
                             num_beams=1, do_sample=False)
        raw = processor.tokenizer.decode(ids[0].detach().cpu(), skip_special_tokens=True)
    parsed, repaired = _decode_florence(raw)
    clean = {}
    for key in ('primary_color','category'):
        value = parsed.get(key)
        clean[key] = value.strip() if isinstance(value, str) and value.strip() else None
    for key in ('secondary_colors','style_tags'):
        value = parsed.get(key)
        clean[key] = [v.strip() for v in value if v.strip()] if isinstance(value, list) and all(isinstance(v, str) for v in value) else []
    return {'tags': clean, 'repaired': repaired}


SIGLIP_MODEL = 'Marqo/marqo-fashionSigLIP'


@lru_cache(maxsize=1)
def siglip():
    _setup_threads()
    import open_clip
    import torch
    from huggingface_hub import hf_hub_download, snapshot_download
    # When pinned, use the local-dir OpenCLIP loader so the revision is actually respected.
    if conf.SIGLIP_REVISION:
        snapshot = Path(snapshot_download(repo_id=SIGLIP_MODEL, revision=conf.SIGLIP_REVISION,
                     allow_patterns=['open_clip_model.safetensors','open_clip_config.json','tokenizer*','special_tokens_map.json']))
        name = f'local-dir:{snapshot.as_posix()}'
        revision = conf.SIGLIP_REVISION
    else:
        name = f'hf-hub:{SIGLIP_MODEL}'
        weight = Path(hf_hub_download(SIGLIP_MODEL, 'open_clip_model.safetensors'))
        revision = weight.parent.name if len(weight.parent.name) == 40 else 'UNPINNED'
    model, _, preprocess = open_clip.create_model_and_transforms(name, device=conf.DEVICE)
    tokenizer = open_clip.get_tokenizer(name)
    model.eval()
    return model, preprocess, tokenizer, revision


def embed_image(image: Image.Image) -> tuple[list[float],str]:
    import numpy as np
    import torch
    model, preprocess, _, revision = siglip()
    x = preprocess(image).unsqueeze(0).to(conf.DEVICE)
    with torch.inference_mode():
        v = model.encode_image(x, normalize=True)[0].detach().cpu().float().numpy()
    v = np.asarray(v, dtype=np.float32)
    norm = float(np.linalg.norm(v))
    if v.shape != (768,) or not np.isfinite(v).all() or norm <= 1e-12:
        raise RuntimeError('Embedding FashionSigLIP invalide')
    return (v/norm).tolist(),revision


def embed_text(query: str) -> tuple[list[float],str]:
    import numpy as np
    import torch
    if not query.strip():
        raise ValueError('Requête vide')
    model, _, tokenizer, revision = siglip()
    tokens = tokenizer([query]).to(conf.DEVICE)
    with torch.inference_mode():
        v = model.encode_text(tokens, normalize=True)[0].detach().cpu().float().numpy()
    v = np.asarray(v, dtype=np.float32)
    norm = float(np.linalg.norm(v))
    if v.shape != (768,) or not np.isfinite(v).all() or norm <= 1e-12:
        raise RuntimeError('Embedding texte invalide')
    return (v/norm).tolist(),revision
