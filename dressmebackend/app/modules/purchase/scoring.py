"""M6B — logique canonique du score d'achat (reprise du notebook, sans aucun mock).

Un seul `purchase_score()` pour Product Ranking, Should I Buy et le futur Goal Solver.
Ce module n'importe AUCUN code du dépôt : il ne dépend que d'un `FeatureProvider`.
Le verdict ne vient jamais d'un LLM ; les raisons sont générées par gabarits sur des faits calculés.
"""
from __future__ import annotations

import json
import logging
from typing import Optional, Protocol

import numpy as np

from app.contracts.purchase import (
    VERDICT_RANK, VERDICTS, Candidate, OutfitPotential, PurchaseDecision, PurchaseFeatures,
    Redundancy, TemporaryCandidate, cand_id,
)
from app.modules.purchase.config import ARTIFACTS_DIR, PurchaseConfig, load_config

log = logging.getLogger("dressme.p6")

FEATURE_NAMES = ["style_fit", "outfit_gain", "nonred"]


# --------------------------------------------------------------------------- provider (point d'échange)
class FeatureProvider(Protocol):
    """Tout signal amont passe par ici. Implémentation réelle : provider.RealProvider."""
    def get_wardrobe(self, user_id: str) -> list: ...                                   # éléments avec .category/.item_id
    def get_product(self, product_id: str) -> Optional[Candidate]: ...                  # M6A
    def style_fit(self, user_id: str, cand: Candidate) -> float: ...                    # P2
    def remaining_budget(self, user_id: str) -> Optional[float]: ...                    # P2
    def gap_need(self, user_id: str, category: str) -> float: ...                       # M5
    def redundancy(self, cand: Candidate, wardrobe: list) -> Redundancy: ...            # M3
    def outfit_potential(self, user_id: str, cand: Candidate) -> OutfitPotential: ...   # M4
    def degraded_signals(self) -> list[str]: ...                                        # signaux manquants


# --------------------------------------------------------------------------- scorers
def feature_vector(f: PurchaseFeatures) -> np.ndarray:
    return np.array([f.style_fit, f.outfit_gain, 1 - f.redundancy])


class BaselineScorer:
    """Somme pondérée. Retourne (score dans [0,1], verdict avant règles dures)."""
    name = "baseline"

    def __init__(self, cfg: PurchaseConfig):
        self.cfg = cfg

    @property
    def version(self) -> str:
        return self.cfg.model_version

    def __call__(self, f: PurchaseFeatures):
        c = self.cfg
        s = float(np.clip(c.w_style * f.style_fit + c.w_gain * f.outfit_gain + c.w_nonred * (1 - f.redundancy), 0, 1))
        v = "Recommended" if s >= c.t_recommended else "Think Twice" if s >= c.t_think_twice else "Not Recommended"
        return s, v


def _sigmoid(x):
    return 1 / (1 + np.exp(-x))


class OrdinalScorer:
    """Logit ordinal à odds proportionnels ; inférence en numpy pur (poids exportés en JSON)."""
    name = "ordinal"

    def __init__(self, beta, thresholds, version="purchase-ordinal-0.1.0"):
        self.beta, self.th, self.version = np.asarray(beta, float), np.asarray(thresholds, float), version

    def proba(self, X):
        z = np.atleast_2d(X) @ self.beta
        c0, c1 = _sigmoid(self.th[0] - z), _sigmoid(self.th[1] - z)
        return np.column_stack([c0, c1 - c0, 1 - c1])

    def __call__(self, f: PurchaseFeatures):
        p = self.proba(feature_vector(f))[0]
        return float(p @ np.array([0., .5, 1.])), VERDICTS[int(np.argmax(p))]


def load_active_scorer(cfg: PurchaseConfig):
    """Ordinal UNIQUEMENT s'il a été entraîné sur de VRAIES notes et adopté par la règle de décision.
    Sinon baseline (règle du recap : si l'étude est instable, on garde la baseline)."""
    p = ARTIFACTS_DIR / "purchase_ordinal_v0.json"
    if p.exists():
        try:
            d = json.loads(p.read_text())
            if d.get("data_source") == "REAL" and d.get("chosen") == "ordinal":
                beta = [d["beta"][n] for n in FEATURE_NAMES]
                return OrdinalScorer(beta, d["thresholds"], version=d.get("version", "purchase-ordinal-0.1.0"))
        except Exception:
            log.exception("purchase_ordinal_v0.json illisible -> baseline")
    return BaselineScorer(cfg)


# --------------------------------------------------------------------------- règles dures (plafonds uniquement)
def apply_hard_rules(verdict: str, f: PurchaseFeatures, cfg: PurchaseConfig,
                     photo_confidence: Optional[float] = None, degraded: Optional[list[str]] = None):
    """Les plafonds ne peuvent que BAISSER un verdict. Retourne (verdict_final, règles_déclenchées)."""
    rules, v = [], verdict
    cap = VERDICT_RANK["Think Twice"]

    def capv(name):
        nonlocal v
        rules.append(name)
        if VERDICT_RANK[v] > cap:
            v = "Think Twice"

    if f.near_duplicate:
        capv("near_duplicate_cap")
    if cfg.budget_gate and f.remaining_budget is not None and f.price > f.remaining_budget:
        capv("budget_gate")
    if photo_confidence is not None and photo_confidence < cfg.min_photo_confidence:
        capv("low_photo_confidence_cap")
    if cfg.cap_on_missing_signal and degraded:
        capv("missing_signal_cap")
    return v, rules


# --------------------------------------------------------------------------- features + raisons
def _gather(user_id: str, cand: Candidate, provider: FeatureProvider):
    wardrobe = provider.get_wardrobe(user_id)
    red = provider.redundancy(cand, wardrobe)
    pot = provider.outfit_potential(user_id, cand)
    f = PurchaseFeatures(
        style_fit=provider.style_fit(user_id, cand), outfit_gain=pot.gain, marginal_gain=pot.marginal_gain,
        redundancy=red.score,
        # besoin = max(besoin de la catégorie dans le placard, besoin propre au produit : occasions qu'il débloque)
        gap_need=max(provider.gap_need(user_id, cand.category), pot.context_need), remaining_budget=provider.remaining_budget(user_id),
        price=cand.price_tnd, near_duplicate=red.near_duplicate)
    return f, pot, red, wardrobe


def compute_purchase_features(user_id: str, cand: Candidate, provider: FeatureProvider) -> PurchaseFeatures:
    return _gather(user_id, cand, provider)[0]


def weakest_term(f: PurchaseFeatures, cfg: PurchaseConfig) -> str:
    """Terme du score qui s'éloigne le plus de son maximum pondéré (celui qui « retient » le verdict).
    Approximation avec les poids de la baseline, y compris quand le scorer actif est l'ordinal."""
    deficit = {"style": cfg.w_style * (1 - f.style_fit), "outfits": cfg.w_gain * (1 - f.outfit_gain),
               "variety": cfg.w_nonred * f.redundancy}
    return max(deficit, key=deficit.get)


_HELD_BACK = {
    "style": "Held back mainly by style: it is not that close to your taste profile.",
    "outfits": "Held back mainly by outfit value: it would add little beyond the outfits you can already make.",
    "variety": "Held back mainly by similarity: you already own something close to it.",
}


def build_reasons(f, pot, red, rules, cand, wardrobe, degraded=(), max_reasons=5, verdict=None, cfg=None):
    """Explication par gabarits à partir des faits calculés (pas de LLM)."""
    near = red.nearest_item_label or "a piece in your closet"
    r = []
    # Un verdict < Recommended sans règle dure doit dire POURQUOI, sinon les raisons positives le contredisent.
    if verdict in ("Think Twice", "Not Recommended") and not rules and cfg is not None:
        r.append(_HELD_BACK[weakest_term(f, cfg)])
    if "near_duplicate_cap" in rules:
        r.append(f"Very similar to something you already own ({near}, similarity {red.score:.2f}).")
    if "budget_gate" in rules:
        r.append(f"Over your remaining budget: {f.price:.0f} TND vs {f.remaining_budget:.0f} TND left this month.")
    if "low_photo_confidence_cap" in rules:
        if getattr(cand, "source", "photo") == "link":
            r.append("The product picture on that page could not be analysed reliably (it may show several items or a "
                     "full outfit); upload a clear photo of the piece on its own for a firmer verdict.")
        else:
            r.append("The photo was not clear enough to analyse reliably; retake it for a firmer verdict.")
    if "style" in degraded:
        r.append("Complete your style quiz so the style match can be taken into account.")
    if "closet_vectors" in degraded:
        r.append("Some of your closet pieces could not be analysed yet, so this verdict is provisional.")
    if "style" not in degraded:
        r.append(("Strong" if f.style_fit >= .7 else "Moderate" if f.style_fit >= .4 else "Weak")
                 + f" match with your style profile ({f.style_fit:.2f}).")
    if "outfit_gain" in degraded:
        if getattr(cand, "source", "photo") == "link":
            r.append("We could not check outfits for this product (M4 cannot use its picture); the verdict is provisional.")
        else:
            r.append("We cannot check outfits for a store photo yet; add the piece from the shop for a full verdict.")
    elif pot.n_outfits == 0:
        r.append("It cannot form a complete outfit with your current wardrobe.")
    elif pot.n_good_outfits > 0 and pot.outfits:
        r.append(f"Works in {pot.n_good_outfits} outfit(s) with pieces you own (best score {pot.outfits[0].score:.2f}).")
    elif pot.n_good_outfits > 0:
        r.append(f"Works in {pot.n_good_outfits} outfit(s) with pieces you own.")
    else:
        r.append("None of the outfits it would create reach a good compatibility score.")
    if "near_duplicate_cap" not in rules:
        if red.score < .6:
            r.append("Adds variety: nothing similar in your wardrobe.")
        else:
            r.append(f"Fairly close to {near} (similarity {red.score:.2f}).")
    if pot.unlocked_contexts > 0:
        r.append(f"Unlocks outfits for {pot.unlocked_contexts} occasion(s) your closet cannot cover today.")
    elif f.gap_need >= .5:
        n = sum(w.category == cand.category for w in wardrobe)
        r.append(f"Fills a real gap: you own only {n} {cand.category.lower()} item(s).")
    if "budget_gate" not in rules and f.remaining_budget is not None and f.remaining_budget > 0:
        r.append(f"Fits your budget: {f.remaining_budget - f.price:.0f} TND left after buying.")
    return r[:max_reasons]


# --------------------------------------------------------------------------- service canonique
def purchase_score(user_id: str, cand: Candidate, provider: FeatureProvider,
                   cfg: PurchaseConfig, scorer) -> PurchaseDecision:
    f, pot, red, wardrobe = _gather(user_id, cand, provider)
    degraded = list(provider.degraded_signals())
    score, raw_verdict = scorer(f)
    conf = cand.confidence if isinstance(cand, TemporaryCandidate) else None
    verdict, rules = apply_hard_rules(raw_verdict, f, cfg, conf, degraded)
    return PurchaseDecision(
        score=score, verdict=verdict, reasons=build_reasons(f, pot, red, rules, cand, wardrobe, degraded, verdict=verdict, cfg=cfg),
        compatible_outfits=pot.outfits, features=f, model_version=getattr(scorer, "version", cfg.model_version),
        candidate_id=cand_id(cand), rules_triggered=rules, degraded_signals=degraded)


def rank_products(user_id: str, candidates: list[Candidate], provider: FeatureProvider,
                  cfg: PurchaseConfig, scorer, top_k: Optional[int] = None) -> list[PurchaseDecision]:
    """Palier de verdict d'abord, puis score, puis GapNeed en départage (priorisation seulement)."""
    scored = [(c, purchase_score(user_id, c, provider, cfg, scorer)) for c in candidates]
    scored.sort(key=lambda cd: (-VERDICT_RANK[cd[1].verdict], -round(cd[1].score, 2), -cd[1].features.gap_need))
    out = [d for _, d in scored]
    return out[:top_k] if top_k else out
