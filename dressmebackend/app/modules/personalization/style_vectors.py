"""Les 7 vecteurs texte des styles, DANS L'ESPACE de P1 (même modèle, même révision que les vêtements).

Le quiz dit « j'aime classique, élégant » : pour le comparer à des vêtements, il faut un vecteur par style. On encode
une phrase par style avec le modèle de P1 (`model_adapters.embed_text`). Phrase et mots-clés = ceux du notebook :
ce sont des choix, pas des vérités.

Fichiers (dans le dossier où tourne uvicorn, ou `P2_STYLE_VECTORS`) :
    p1_style_vectors.json            {"casual": [768 valeurs], ...}   (même format que le notebook)
    p1_style_vectors.json.revision   révision du modèle utilisée (une ligne)
Absents ou incomplets : ils sont recalculés une fois (le modèle de P1 se charge, ~1 min la première fois).
"""
from __future__ import annotations

import json
import math
import os
import threading
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from .contracts import Style

PROMPT = "a photo of {} clothing"
STYLE_WORDS = {Style.CASUAL: "casual everyday", Style.STREETWEAR: "streetwear", Style.CLASSIC: "classic timeless",
               Style.SPORTY: "sporty athletic", Style.ELEGANT: "elegant dressy", Style.BOHEMIAN: "bohemian boho",
               Style.MINIMALIST: "minimalist plain neutral"}


def make_style_vectors(embed_text: Callable[[str], tuple], expected_dim: Optional[int] = 768) -> tuple[dict, str]:
    """`embed_text(texte) -> (vecteur, révision)`. Renvoie ({style: vecteur normalisé}, révision)."""
    out, revisions = {}, set()
    for s in Style:
        vec, rev = embed_text(PROMPT.format(STYLE_WORDS[s]))
        v = np.asarray(vec, dtype=float)
        if v.ndim != 1 or not np.isfinite(v).all() or np.linalg.norm(v) < 1e-9:
            raise ValueError(f"vecteur invalide pour le style {s.value!r}")
        if expected_dim is not None and v.shape[0] != expected_dim:
            raise ValueError(f"dimension {v.shape[0]} != {expected_dim} pour {s.value!r}")
        out[s.value] = (v / np.linalg.norm(v)).tolist()
        revisions.add(str(rev))
    if len(revisions) != 1:
        raise ValueError(f"plusieurs révisions du modèle : {revisions}")
    return out, revisions.pop()


class StyleVectorStore:
    """Donne (vecteurs {Style: liste}, révision). Lit les fichiers, sinon les calcule avec le modèle de P1."""

    def __init__(self, path: Optional[str] = None, embed_text: Optional[Callable[[str], tuple]] = None):
        self.path = Path(path or os.environ.get("P2_STYLE_VECTORS", "p1_style_vectors.json"))
        self.revision_path = self.path.with_name(self.path.name + ".revision")
        self._embed_text = embed_text
        self._lock = threading.Lock()
        self._cache: Optional[tuple[dict, str]] = None

    def get(self) -> tuple[dict[Style, list[float]], str]:
        with self._lock:
            if self._cache is None:
                self._cache = self._read() or self._compute()
            return self._cache

    def refresh(self) -> tuple[dict[Style, list[float]], str]:
        """Recalcule et réécrit les fichiers (script `p2_make_style_vectors`)."""
        with self._lock:
            self._cache = self._compute()
            return self._cache

    def _read(self) -> Optional[tuple[dict, str]]:
        if not (self.path.is_file() and self.revision_path.is_file()):
            return None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            vectors = {s: [float(x) for x in raw[s.value]] for s in Style}
            if any(not v or any(not math.isfinite(x) for x in v) for v in vectors.values()):
                return None
            rev = self.revision_path.read_text(encoding="utf-8").strip()
            return (vectors, rev) if rev else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _compute(self) -> tuple[dict, str]:
        embed = self._embed_text
        if embed is None:
            try:
                from app.modules.perception import model_adapters      # modèle de P1 (chargé ici, pas à l'import)
            except ImportError as exc:
                raise RuntimeError(f"modèle de P1 indisponible : {exc}") from exc
            embed = model_adapters.embed_text
        raw, rev = make_style_vectors(embed)
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        self.revision_path.write_text(rev, encoding="utf-8")
        return {Style(k): v for k, v in raw.items()}, rev
