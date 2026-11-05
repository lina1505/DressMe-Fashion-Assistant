"""Siamese MLP de compatibilité + calibration (Platt / isotonic)."""
from __future__ import annotations
import hashlib, json
from typing import Optional
import numpy as np
import torch
import torch.nn as nn


class SiameseCompat(nn.Module):
    def __init__(self, d_in: int = 768, d_proj: int = 256, d_hidden: int = 512, dropout: float = 0.2):
        super().__init__()
        self.config = dict(d_in=d_in, d_proj=d_proj, d_hidden=d_hidden, dropout=dropout)
        self.encoder = nn.Sequential(
            nn.Linear(d_in, d_hidden), nn.LayerNorm(d_hidden), nn.GELU(), nn.Dropout(dropout),
            nn.Linear(d_hidden, d_proj))
        self.head = nn.Sequential(
            nn.Linear(3 * d_proj, d_hidden // 2), nn.GELU(), nn.Dropout(dropout), nn.Linear(d_hidden // 2, 1))

    def encode(self, x: torch.Tensor) -> torch.Tensor:
        return self.encoder(x)

    def head_logits(self, za: torch.Tensor, zb: torch.Tensor) -> torch.Tensor:
        return self.head(torch.cat([za * zb, (za - zb).abs(), za + zb], dim=-1)).squeeze(-1)

    def forward(self, a: torch.Tensor, b: torch.Tensor) -> torch.Tensor:
        return self.head_logits(self.encode(a), self.encode(b))


def state_fingerprint(model: nn.Module) -> str:
    h = hashlib.sha1()
    for k, v in sorted(model.state_dict().items()):
        h.update(k.encode()); h.update(v.detach().cpu().numpy().tobytes())
    return h.hexdigest()[:10]


def save_siamese(model: SiameseCompat, path, extra: Optional[dict] = None):
    torch.save({"state_dict": model.state_dict(), "config": model.config, "extra": extra or {}}, path)


def load_siamese(path, map_location="cpu") -> tuple[SiameseCompat, dict]:
    ckpt = torch.load(path, map_location=map_location, weights_only=False)
    model = SiameseCompat(**ckpt["config"])
    model.load_state_dict(ckpt["state_dict"])
    model.eval()
    return model, ckpt.get("extra", {})


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.asarray(x, dtype=np.float64)))


class Calibrator:
    """Transforme des logits en probabilités calibrées. Sérialisable en JSON (pas de pickle)."""

    def __init__(self, method: str = "identity", params: Optional[dict] = None):
        assert method in {"identity", "platt", "isotonic"}
        self.method, self.params = method, params or {}

    @classmethod
    def fit(cls, logits, labels, method: str) -> "Calibrator":
        logits = np.asarray(logits, dtype=np.float64); labels = np.asarray(labels, dtype=np.float64)
        if method == "identity":
            return cls("identity")
        if method == "platt":
            from sklearn.linear_model import LogisticRegression
            lr = LogisticRegression(C=1e6, max_iter=1000).fit(logits.reshape(-1, 1), labels)
            return cls("platt", {"a": float(lr.coef_[0, 0]), "b": float(lr.intercept_[0])})
        if method == "isotonic":
            from sklearn.isotonic import IsotonicRegression
            iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(logits, labels)
            return cls("isotonic", {"x": iso.X_thresholds_.tolist(), "y": iso.y_thresholds_.tolist()})
        raise ValueError(method)

    def transform(self, logits) -> np.ndarray:
        logits = np.asarray(logits, dtype=np.float64)
        if self.method == "identity":
            return _sigmoid(logits)
        if self.method == "platt":
            return _sigmoid(self.params["a"] * logits + self.params["b"])
        return np.interp(logits, self.params["x"], self.params["y"])

    @property
    def version(self) -> str:
        h = hashlib.sha1(json.dumps({"m": self.method, "p": self.params}, sort_keys=True).encode()).hexdigest()[:8]
        return f"{self.method}-{h}"

    def to_dict(self) -> dict:
        return {"method": self.method, "params": self.params, "version": self.version}

    @classmethod
    def from_dict(cls, d: dict) -> "Calibrator":
        return cls(d["method"], d.get("params"))


def outfit_logit(pair_mean) -> np.ndarray:
    """Entrée du calibrateur niveau tenue : logit de la moyenne des probabilités des paires."""
    m = np.clip(np.asarray(pair_mean, dtype=np.float64), 1e-6, 1 - 1e-6)
    return np.log(m / (1 - m))


def band_report(probs, labels, bands: tuple[float, float]) -> dict:
    """Précision et couverture réelles des bandes (high ≥ bands[0], low < bands[1]) sur un jeu étiqueté."""
    p = np.asarray(probs, dtype=np.float64); y = np.asarray(labels, dtype=np.float64)
    hi, lo = p >= bands[0], p < bands[1]
    mid = ~hi & ~lo
    return {"bands": [float(bands[0]), float(bands[1])], "n": int(len(p)),
            "precision_high": float(y[hi].mean()) if hi.any() else None, "coverage_high": float(hi.mean()),
            "compatible_rate_medium": float(y[mid].mean()) if mid.any() else None, "coverage_medium": float(mid.mean()),
            "npv_low": float(1 - y[lo].mean()) if lo.any() else None, "coverage_low": float(lo.mean())}


def expected_calibration_error(probs, labels, n_bins: int = 15) -> float:
    probs = np.asarray(probs, dtype=np.float64); labels = np.asarray(labels, dtype=np.float64)
    bins = np.linspace(0, 1, n_bins + 1)
    idx = np.clip(np.digitize(probs, bins) - 1, 0, n_bins - 1)
    ece = 0.0
    for b in range(n_bins):
        m = idx == b
        if m.any():
            ece += m.mean() * abs(probs[m].mean() - labels[m].mean())
    return float(ece)


class PairScorer:
    """Encode les items une seule fois puis score des paires par lots."""

    def __init__(self, model: SiameseCompat, calibrator: Calibrator, backbone_version: str, device: str = "cpu"):
        self.model = model.to(device).eval()
        self.calibrator = calibrator
        self.device = device
        self.backbone_version = backbone_version
        self.model_version = f"{backbone_version}|siamese-{state_fingerprint(model)}"

    @torch.no_grad()
    def encode(self, emb: np.ndarray, batch: int = 4096) -> np.ndarray:
        emb = np.asarray(emb, dtype=np.float32)
        out = [self.model.encode(torch.from_numpy(emb[i:i + batch]).to(self.device)).cpu().numpy()
               for i in range(0, len(emb), batch)]
        return np.concatenate(out) if out else np.zeros((0, self.model.config["d_proj"]), np.float32)

    @torch.no_grad()
    def logits_from_z(self, za: np.ndarray, zb: np.ndarray, batch: int = 65536) -> np.ndarray:
        out = []
        for i in range(0, len(za), batch):
            a = torch.from_numpy(np.asarray(za[i:i + batch], np.float32)).to(self.device)
            b = torch.from_numpy(np.asarray(zb[i:i + batch], np.float32)).to(self.device)
            out.append(self.model.head_logits(a, b).cpu().numpy())
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    def score_pairs(self, ea: np.ndarray, eb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        logits = self.logits_from_z(self.encode(ea), self.encode(eb))
        return logits, self.calibrator.transform(logits)
