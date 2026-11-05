"""Fetch public weight artifacts outside the Git/archive. Do not retrain anything.

Usage: python -m scripts.download_p1_models
       python -m scripts.download_p1_models --only moda

The heavyweight HF models are cached in the normal Hugging Face hub cache; MODA Crop
is placed under artifacts/models/moda-ner-v-crop because its loader expects a folder.
"""
from __future__ import annotations
import argparse
import os
from pathlib import Path
from huggingface_hub import snapshot_download
from app.core import p1_config as c

HF_MODELS = {
    'autocatalog': ('mohsin416/autocatalogai-clip-multitask-v2', 'P1_AUTOCATALOG_REVISION'),
    'florence_base': ('anushreeberlia/fashion-florence', 'P1_FLORENCE_BASE_REVISION'),
    'florence_lora': ('anushreeberlia/fashion-florence-v2', 'P1_FLORENCE_LORA_REVISION'),
    'siglip': ('Marqo/marqo-fashionSigLIP', 'P1_SIGLIP_REVISION'),
    'moda_encoder': ('HopitAI/moda-fashion-distilled', 'P1_MODA_ENCODER_REVISION'),
}
# Avoid 5GB+ duplicate weight variants in repositories offering PyTorch, ONNX, TF.
MINIMAL_WEIGHTS = [
    'config.json', '*.py', '*.txt', '*.model', '*tokenizer*',
    '*processor*', '*preprocessor*', '*special_tokens*',
    'generation_config.json', '*.safetensors', '*.safetensors.index.json',
    'pytorch_model*.bin', 'model.pt', 'label_maps.json', 'metrics.json',
    'consistency_rules.json', 'open_clip_config.json', 'open_clip_model.safetensors',
    '*.joblib', '*.json', '*.pkl',
]


def fetch_one(name: str):
    if name == 'moda':
        print(f'\n[MODA Crop] {c.MODA_HF_REPO} -> {c.MODA_WEIGHTS}')
        c.MODA_WEIGHTS.mkdir(parents=True, exist_ok=True)
        dest = snapshot_download(repo_id=c.MODA_HF_REPO,
                                 revision=c.MODA_HF_REVISION,
                                 local_dir=str(c.MODA_WEIGHTS),
                                 allow_patterns=MINIMAL_WEIGHTS)
        checkpoint = Path(dest) / 'model.safetensors'
        if not checkpoint.is_file():
            raise RuntimeError('MODA model.safetensors absent : vérifier la sortie Hugging Face')
        print(f'OK MODA: {checkpoint}')
        return
    repo, revision_var = HF_MODELS[name]
    print(f'\n[{name}] Hugging Face : {repo}')
    # Restrict Marqo download to just the OpenCLIP artifacts; excludes ONNX and duplicates.
    patterns = (['open_clip_config.json', 'open_clip_model.safetensors',
                 'tokenizer*', 'special_tokens_map.json', 'spiece.model']
                if name == 'siglip' else MINIMAL_WEIGHTS)
    dest = snapshot_download(repo_id=repo,
                             revision=os.getenv(revision_var) or None,
                             allow_patterns=patterns)
    print(f'OK {name}: {dest}')


def main():
    p = argparse.ArgumentParser(description='Précharger les poids des 4 modèles P1')
    p.add_argument('--only', choices=['all', 'moda', *HF_MODELS], default='all')
    args = p.parse_args()
    names = ['moda', 'moda_encoder', 'autocatalog', 'florence_base', 'florence_lora', 'siglip'] if args.only == 'all' else [args.only]
    for name in names:
        fetch_one(name)
    print('\nPoids récupérés. Étape suivante : python -m scripts.verify_p1_environment')

if __name__ == '__main__':
    main()
