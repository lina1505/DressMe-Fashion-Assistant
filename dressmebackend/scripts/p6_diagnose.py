"""Diagnostic du score d'achat sur de VRAIES données : à lancer AVANT de toucher aux poids.

Pourquoi : un verdict isolé ne dit rien du modèle. Il faut voir la distribution de chaque signal et du verdict
sur un échantillon de produits pour un vrai compte. Si 90 % des produits sont « Skip it » ou si un signal est
quasi constant (ex. outfit_gain ~ 0 partout), le problème est la définition/calibration du signal, pas un poids.

Usage (depuis dressmebackend, venv actif) :
    python scripts/p6_diagnose.py --user-id <UUID> --n 40
    python scripts/p6_diagnose.py --user-id <UUID> --product mock:10035688     # détail M4 par contexte
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.contracts.purchase import VERDICTS  # noqa: E402

FEATURES = ["style_fit", "outfit_gain", "marginal_gain", "redundancy", "gap_need"]


def summarize(decisions: list, cfg) -> dict:
    """Pure : distribution des signaux, du score et du verdict + terme qui retient le plus souvent."""
    from app.modules.purchase.scoring import weakest_term
    feats = {k: np.array([getattr(d.features, k) for d in decisions]) for k in FEATURES
             if all(getattr(d.features, k) is not None for d in decisions)}
    scores = np.array([d.score for d in decisions])
    q = lambda a: {n: float(np.percentile(a, p)) for n, p in (("min", 0), ("p25", 25), ("median", 50), ("p75", 75), ("max", 100))}
    return {
        "n": len(decisions),
        "verdicts": {v: sum(d.verdict == v for d in decisions) for v in VERDICTS},
        "rules": dict(Counter(r for d in decisions for r in d.rules_triggered)),
        "degraded": dict(Counter(x for d in decisions for x in d.degraded_signals)),
        "features": {k: q(v) for k, v in feats.items()}, "score": q(scores),
        "held_back_by": dict(Counter(weakest_term(d.features, cfg) for d in decisions)),
        "near_duplicates": int(sum(d.features.near_duplicate for d in decisions)),
    }


def print_summary(s: dict) -> None:
    print(f"\n=== {s['n']} products scored ===")
    print("verdicts      :", s["verdicts"])
    print("hard rules    :", s["rules"] or "none", "| near-duplicates:", s["near_duplicates"])
    print("degraded      :", s["degraded"] or "none")
    print("held back by  :", s["held_back_by"], "(weakest weighted term per product)")
    print(f"\n{'signal':<14}{'min':>7}{'p25':>7}{'median':>8}{'p75':>7}{'max':>7}")
    for name, d in {**s["features"], "score": s["score"]}.items():
        print(f"{name:<14}{d['min']:>7.2f}{d['p25']:>7.2f}{d['median']:>8.2f}{d['p75']:>7.2f}{d['max']:>7.2f}")
    print("\nHow to read it: a signal whose min..max range is narrow (e.g. outfit_gain stuck near 0, redundancy stuck")
    print("near 0.7) carries no information and drags every verdict the same way: fix its definition/calibration")
    print("before touching weights. If verdicts are all one class, thresholds or signals are miscalibrated.")


def print_closet_report(prov, user_id: str) -> None:
    """Comptes par catégorie et besoin (closet need) correspondant : montre d'où viennent les 0."""
    from app.contracts.purchase import CATEGORIES
    from app.modules.purchase.provider import GAP_TARGET
    closet = prov.get_wardrobe(user_id)
    print(f"\nCloset: {len(closet)} usable pieces; without a vector: {sum(i.embedding is None for i in closet)}")
    print(f"{'category':<11}{'owned':>6}{'target':>8}{'closet need':>13}")
    for c in CATEGORIES:
        print(f"{c:<11}{sum(i.category == c for i in closet):>6}{GAP_TARGET[c]:>8}{prov.gap_need(user_id, c):>13.2f}")


def explain_m4(user_id: str, product_id: str) -> None:
    from uuid import UUID
    from app.contracts.outfit import OutfitGainRequest
    from app.modules.recommendation.m4_service import default_service
    res = default_service().outfit_gain(UUID(user_id), OutfitGainRequest(candidate_product_id=product_id))
    print(f"\nM4 gain for {product_id}: {res.gain:.3f}  (unlocks_new_context={res.unlocks_new_context})")
    print(f"{'context':<34}{'n_before':>9}{'n_new':>7}{'best':>7}{'mean top':>10}  base top scores")
    for c in res.per_context:
        ctx = c.context.model_dump()
        label = ", ".join(str(v) for v in ctx.values() if v is not None)[:33]
        best = "-" if c.best_score is None else f"{c.best_score:.2f}"
        print(f"{label:<34}{c.n_before:>9}{c.n_new:>7}{best:>7}{c.mean_top:>10.2f}  {[round(x, 2) for x in c.base_scores]}")
    print("\nM4 gain = mean over contexts of 0.5*share + 0.5*quality, with share = n_new/(n_before+n_new) and quality =")
    print("fraction of your CURRENT best outfits that the best outfit with this piece beats. It is a MARGINAL gain:")
    print("with a large, already-good closet, share and quality are both small for almost any product.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user-id", required=True)
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--product")
    a = ap.parse_args()

    from app.modules.purchase.provider import RealProvider, RepoBackends
    from app.modules.purchase.scoring import purchase_score
    from app.modules.purchase.service import get_runtime

    if a.product:
        explain_m4(a.user_id, a.product)
        return
    cfg, scorer = get_runtime()
    backends = RepoBackends()
    prov = RealProvider(a.user_id, cfg, backends)
    print_closet_report(prov, a.user_id)
    pool = [p for p in backends.catalog_pool(1000) if p.availability]
    random.Random(0).shuffle(pool)
    decisions, t0 = [], time.perf_counter()
    for i, p in enumerate(pool[: a.n], 1):
        decisions.append(purchase_score(a.user_id, p, prov, cfg, scorer))
        print(f"\r{i}/{min(a.n, len(pool))} scored", end="", flush=True)
    print(f"  ({time.perf_counter() - t0:.0f}s, scorer={scorer.name})")
    print_summary(summarize(decisions, cfg))


if __name__ == "__main__":
    main()
