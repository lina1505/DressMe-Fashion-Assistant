"""Manual real-model check using one local image; keeps PostgreSQL untouched.
Example: python -m scripts.check_p1_real --file ../vetement/sweater.jpg --kind clothing
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from PIL import Image
from app.modules.perception.pipeline import analyze_item


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--file', type=Path, required=True)
    p.add_argument('--kind', choices=('clothing','accessory'), required=True)
    args = p.parse_args()
    with Image.open(args.file) as im:
        analysis = analyze_item(im.convert('RGB'), args.kind)
    data = analysis.model_dump(mode='json')
    # Print only the public representation; the 768D vector stays internal.
    vec = data.pop('embedding_vector')
    print(json.dumps(data, ensure_ascii=False, indent=2))
    print(f'Embedding FashionSigLIP: {len(vec)} dimensions; first 4 floats: {vec[:4]}')


if __name__ == '__main__':
    main()
