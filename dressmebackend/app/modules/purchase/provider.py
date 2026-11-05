"""RealProvider : branche le score d'achat sur les VRAIS services DressMe.

    P1  wardrobe_repository      -> Closet de l'utilisateur + vecteurs 768D
    P2  personalization_service  -> taste_vector, budget restant
    M3  seuils de similarité     -> near-duplicate par catégorie (cosine sur le même backbone)
    M4  m4_service (outfit-gain) -> OutfitGain
    M5  gaps.coverage            -> GapNeed (explication seulement)
    M6A catalogue                -> produits + vecteurs

TOUT appel à du code du dépôt est dans `RepoBackends` (imports paresseux, un bloc "VERIFY" par
méthode). `RealProvider` ne contient que de la logique pure, testée sans base de données.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.contracts.purchase import (
    CATEGORIES, Candidate, OutfitPotential, OutfitResult, Product, Redundancy, ShouldIBuyError,
)
from app.modules.purchase.config import PurchaseConfig
from app.modules.purchase.taxonomy import to_slot

log = logging.getLogger("dressme.p6")

GAP_TARGET = {"TOP": 5, "BOTTOM": 4, "DRESS": 2, "OUTERWEAR": 3, "SHOES": 4}   # cibles de la règle M5 du notebook
REL_SLOTS = ("TOP", "BOTTOM", "SHOES")      # pièces de base de toute tenue : comparées entre elles (besoin relatif)
EXPECTED_REVISION = os.getenv("P1_EMBEDDING_REVISION")      # révision FashionSigLIP attendue (optionnel)
_M3_THRESHOLDS = Path(__file__).resolve().parents[3] / "artifacts" / "m3" / "similarity_thresholds.json"


# --------------------------------------------------------------------------- petits types internes
@dataclass
class ClosetItem:
    item_id: str
    category: str                      # emplacement P6 (TOP/BOTTOM/...)
    raw_category: str                  # catégorie P1 d'origine
    color: Optional[str] = None
    embedding: Optional[np.ndarray] = None
    needs_review: bool = False

    @property
    def label(self) -> str:
        return " ".join(x for x in (self.color, self.raw_category) if x) or self.category.lower()


@dataclass
class PhotoAnalysis:
    category: Optional[str]            # emplacement P6 ou None si non reconnu
    colors: list[str]
    embedding: np.ndarray
    confidence: float
    analysis: Any = None               # ItemAnalysis P1 brut, transmis tel quel au constructeur d'Item M4


def _unit(v) -> np.ndarray:
    a = np.asarray(v, dtype=float)
    n = np.linalg.norm(a)
    return a / n if n > 0 else a


def photo_from_analysis(a: Any) -> PhotoAnalysis:
    """ItemAnalysis (P1) -> PhotoAnalysis. Logique pure, testée sans modèle."""
    slot = to_slot(getattr(a, "category", None)) or to_slot(getattr(a, "master_category", None))
    ev = (getattr(a, "prediction_metadata", None) or {}).get("category")
    score = getattr(ev, "score", None)
    if score is None and isinstance(ev, dict):
        score = ev.get("score")
    # score MODA = softmax NON calibré (cf. contrat P1) : sert de garde-fou grossier, pas de probabilité.
    conf = float(score) if isinstance(score, (int, float)) else (0.5 if getattr(a, "needs_review", False) else 0.9)
    attrs = getattr(a, "attributes", None)
    primary = getattr(attrs, "primary_color", None)
    return PhotoAnalysis(category=slot, colors=[primary] if primary else [],
                         embedding=_unit(a.embedding_vector), confidence=float(np.clip(conf, 0, 1)), analysis=a)


def stored_vector(raw: Any) -> Optional[np.ndarray]:
    """Normalise ce que renvoie le dépôt P1 pour un vecteur : liste/ndarray, mais aussi (vecteur, révision),
    {"vector": ...} ou un objet à attribut `.vector`. Retourne un vecteur unitaire 1-D, ou None s'il est
    inutilisable (le signal « closet_vectors » est alors marqué dégradé au lieu de faire échouer la requête)."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        raw = raw.get("vector", raw.get("embedding"))
    elif hasattr(raw, "vector") and not isinstance(raw, (list, tuple, np.ndarray)):
        raw = raw.vector
    if isinstance(raw, tuple) and len(raw) == 2 and not np.isscalar(raw[0]):
        raw = raw[0]                                               # (vecteur, model_revision)
    try:
        arr = np.asarray(raw, dtype=float)
    except (TypeError, ValueError):
        log.warning("vecteur P1 illisible (type %s)", type(raw).__name__)
        return None
    if arr.ndim != 1 or arr.size == 0 or not np.all(np.isfinite(arr)):
        log.warning("vecteur P1 de forme inattendue %s", arr.shape)
        return None
    return _unit(arr)


def _as_dict(x: Any) -> dict:
    if x is None:
        return {}
    if isinstance(x, dict):
        return x
    for attr in ("model_dump", "dict"):
        if hasattr(x, attr):
            return getattr(x, attr)()
    return dict(getattr(x, "__dict__", {}))


# --------------------------------------------------------------------------- liaison avec le dépôt
class RepoBackends:
    """Seul endroit qui importe du code du dépôt. Chaque méthode : signature supposée d'après le guide
    technique ; la docstring dit quoi vérifier. Toutes les méthodes sont synchrones (appelées via threadpool)."""

    # -- P1 ---------------------------------------------------------------------------------
    def closet(self, user_id: str) -> list[ClosetItem]:
        """VERIFY app/db/wardrobe_repository.py : list_items(user_id, limit, offset) et
        get_stored_vector(user_id, item_id) -> séquence de 768 floats | None. Copier la façon dont
        app/api/routes/gaps.py charge « le Closet du compte et les vecteurs » si les signatures diffèrent."""
        from uuid import UUID
        from app.db import wardrobe_repository as repo

        uid, items, offset = UUID(str(user_id)), [], 0
        while True:
            page = repo.list_items(uid, limit=100, offset=offset)
            if not page:
                break
            for it in page:
                slot = to_slot(getattr(it, "category", None))
                if slot is None:                                  # accessoires, etc. : hors périmètre P6
                    continue
                vec = repo.get_stored_vector(uid, it.item_id)
                attrs = getattr(it, "attributes", None)
                items.append(ClosetItem(
                    item_id=str(it.item_id), category=slot, raw_category=str(it.category),
                    color=getattr(attrs, "primary_color", None),
                    embedding=stored_vector(vec),
                    needs_review=bool(getattr(it, "needs_review", False))))
            if len(page) < 100:
                break
            offset += 100
        return items

    def analyze_photo(self, image_bytes: bytes) -> PhotoAnalysis:
        """Appelle `app.modules.perception.pipeline.analyze_item` (contrat P1 : ItemAnalysis avec
        embedding_vector 768D, category, attributes, prediction_metadata). Aucune persistance :
        on n'appelle jamais save_item, la photo magasin n'entre pas dans le Closet."""
        import io
        from PIL import Image
        from app.modules.perception import pipeline

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        analysis = pipeline.analyze_item(img, "clothing")
        if getattr(analysis, "category", "unknown") == "unknown" and \
                str(getattr(analysis, "master_category", "")).lower() in {"footwear", "shoes"}:
            try:                                                   # MODA a vu des chaussures : parcours dédié
                analysis = pipeline.analyze_item(img, "shoes")
            except Exception:
                log.warning("analyse chaussures indisponible, on garde l'analyse vêtement", exc_info=True)
        return photo_from_analysis(analysis)

    # -- P2 ---------------------------------------------------------------------------------
    def profile(self, user_id: str) -> dict:
        """VERIFY app/services/personalization_service.py : get_profile(user_id) -> dict avec
        vector_status, taste_vector, model_revision (cf. guide §6)."""
        from uuid import UUID
        from app.services import personalization_service as p2
        return _as_dict(p2.get_profile(UUID(str(user_id))))

    def remaining_budget(self, user_id: str) -> Optional[float]:
        """VERIFY personalization_service.get_budget(user_id) : clés réelles (remaining / budget / spent).
        Retourne None si aucun budget déclaré -> pas de porte budgétaire (on n'invente pas de budget)."""
        from uuid import UUID
        from app.services import personalization_service as p2
        b = _as_dict(p2.get_budget(UUID(str(user_id))))
        for k in ("remaining_tnd", "remaining", "remaining_budget_tnd"):
            if b.get(k) is not None:
                return float(b[k])
        total = next((b[k] for k in ("monthly_budget_tnd", "budget_tnd", "amount_tnd") if b.get(k) is not None), None)
        if total is None:
            return None
        spent = next((b[k] for k in ("spent_tnd", "spent", "month_spent_tnd") if b.get(k) is not None), 0.0)
        return float(total) - float(spent)

    # -- M3 ---------------------------------------------------------------------------------
    def similarity_thresholds(self) -> dict[str, float]:
        """Seuils near-duplicate par catégorie (artifacts/m3/similarity_thresholds.json). Format inconnu ->
        on ignore et on retombe sur cfg.near_duplicate_threshold. VERIFY le format et l'échelle."""
        try:
            raw = json.loads(_M3_THRESHOLDS.read_text())
            raw = raw.get("thresholds", raw) if isinstance(raw, dict) else {}
            return {s: float(v) for k, v in raw.items() if (s := to_slot(k)) and isinstance(v, (int, float))}
        except Exception:
            return {}

    # -- M4 ---------------------------------------------------------------------------------
    def outfit_gain(self, user_id: str, cand: Candidate, cfg: PurchaseConfig) -> OutfitPotential:
        """`M4Service.outfit_gain` via `default_service()` : ce que fait la route POST /m4/outfit-gain, sans HTTP.
        - produit du catalogue : `candidate_product_id` (comportement historique de M4) ;
        - photo : MÊME appel avec l'id temporaire de la photo, résolu par une sous-classe de M4Service propre à la
          requête (m4_photo.py) : M4 n'est pas modifié, rien n'est sauvegardé.
        Une photo que M4 ne peut pas utiliser -> OutfitSignalUnavailable (signal dégradé, jamais inventé)."""
        from uuid import UUID
        from app.contracts.outfit import OutfitGainRequest
        from app.modules.recommendation.m4_service import M4Error, default_service

        svc = default_service()
        if not isinstance(cand, Product):
            from app.modules.purchase.m4_photo import build_m4_candidate_item, photo_gain_service
            try:
                svc = photo_gain_service(svc, build_m4_candidate_item(cand, svc.space))
            except OutfitSignalUnavailable as e:
                log.warning("OutfitGain indisponible pour la photo : %s", e)
                raise
        try:
            res = svc.outfit_gain(UUID(str(user_id)), OutfitGainRequest(candidate_product_id=_cand_key(cand)))
        except M4Error as e:
            if e.status == 404:
                raise ShouldIBuyError("unknown_product", e.message)
            if e.code == "PRODUCT_NOT_USABLE_BY_M4":
                raise ShouldIBuyError("unsupported_category", "this product cannot be combined into outfits by DressMe yet")
            log.error("M4 outfit-gain a échoué : %s %s", e.code, e.message)
            raise ShouldIBuyError("backend_unavailable", f"outfit service unavailable ({e.code})")
        return potential_from_gain_result(res, cfg)

    # -- M5 ---------------------------------------------------------------------------------
    def coverage_missing_slots(self, user_id: str) -> set[str]:
        """VERIFY app/modules/gaps/coverage.py : inspect_wardrobe_coverage(items) prend les items P1 BRUTS
        (la détection se fait avant simplification des catégories). Retourne les emplacements signalés absents."""
        from uuid import UUID
        from app.db import wardrobe_repository as repo
        from app.modules.gaps.coverage import inspect_wardrobe_coverage

        items = repo.list_items(UUID(str(user_id)), limit=500, offset=0)
        out: set[str] = set()
        for n in inspect_wardrobe_coverage(items):
            n = _as_dict(n)
            text = " ".join(str(n.get(k, "")) for k in ("category", "code", "kind", "slot")).lower()
            for slot, kw in (("TOP", "top"), ("BOTTOM", "bottom"), ("BOTTOM", "pant"), ("SHOES", "shoe")):
                if kw in text:
                    out.add(slot)
        return out

    # -- M6A / catalogue ----------------------------------------------------------------------
    # Même source que M4 et M6A : product_catalog.get_catalog().index (products + embeddings + embedding_space).
    @staticmethod
    def _index():
        from app.modules.recommendation.product_catalog import get_catalog
        return get_catalog().index

    def catalog_product(self, product_id: str) -> Optional[Product]:
        idx = self._index()
        k = _pid_map(idx).get(product_id)
        return None if k is None else product_from_record(idx.products[k], idx.embeddings[k])

    def catalog_pool(self, limit: int) -> list[Product]:
        idx, out = self._index(), []
        for k, p in enumerate(idx.products):
            if to_slot(getattr(p, "slot", None)) is None:
                continue
            try:
                out.append(product_from_record(p, idx.embeddings[k]))
            except ShouldIBuyError:                                # produit sans prix/catégorie exploitable : ignoré
                continue
            if len(out) >= limit:
                break
        return out

    def catalog_matrix(self, limit: int = 2000) -> np.ndarray:
        """Échantillon de vecteurs du catalogue (calibration de StyleFit par utilisateur)."""
        idx = self._index()
        rows = [_unit(idx.embeddings[k]) for k, p in enumerate(idx.products) if to_slot(getattr(p, "slot", None))]
        return np.array(rows[:limit]) if rows else np.zeros((0, 1))


class OutfitSignalUnavailable(Exception):
    """Le signal OutfitGain ne peut pas être calculé pour ce candidat (ex. photo) : dégradé, pas inventé."""


_PID_CACHE: dict = {}


def _pid_map(idx) -> dict:
    key = id(idx)
    if _PID_CACHE.get("key") != key:
        _PID_CACHE.update(key=key, map={p.product_id: k for k, p in enumerate(idx.products)})
    return _PID_CACHE["map"]


def _cand_key(cand: Candidate) -> str:
    return cand.product_id if isinstance(cand, Product) else cand.candidate_id


def _first(obj: Any, *names: str, default=None):
    for n in names:
        v = getattr(obj, n, None)
        if v not in (None, ""):
            return v
    return default


def product_from_record(p: Any, vector: Any) -> Product:
    """ProductRecord (catalogue M6A) -> Product P6. Les noms de champs absents du record retombent sur un
    équivalent ; slot/prix manquants -> erreur explicite plutôt qu'une valeur inventée."""
    pid = str(p.product_id)
    slot = to_slot(_first(p, "slot", "category"))
    if slot is None:
        raise ShouldIBuyError("unsupported_category", f"product '{pid}' is not a top, bottom, dress, jacket or shoes item")
    price = _first(p, "price_tnd", "price")
    if price is None or float(price) <= 0:
        raise ShouldIBuyError("price_required", f"product '{pid}' has no price in the catalog; enter the price you saw")
    colour = _first(p, "colour", "color")
    return Product(
        product_id=pid, title=str(_first(p, "title", "name", "article", default=pid)),
        brand=str(_first(p, "brand", "retailer", "shop", "seller", default="")), price_tnd=float(price),
        url=str(_first(p, "purchase_url", "url", default="")), image_url=str(_first(p, "image_url", default="")),
        category=slot, availability=bool(getattr(p, "in_stock", True)) and not bool(getattr(p, "stale", False)),
        last_seen=str(_first(p, "last_seen", "fetched_at", "updated_at", default="")),
        colors=[str(colour)] if colour else [], embedding=[float(x) for x in np.asarray(vector, dtype=float)])


def potential_from_gain_result(raw: Any, cfg: PurchaseConfig) -> OutfitPotential:
    """OutfitGainResult (M4) -> OutfitPotential. gain = gain M4 (0..1). Les tenues viennent de per_context[].outfits
    (uniques, triées par scores.total) ; n_outfits = max des n_new par contexte (tenues valides contenant le produit)."""
    d = _as_dict(raw)
    contexts = [_as_dict(c) for c in (d.get("per_context") or [])]
    found: dict[tuple, OutfitResult] = {}
    for c in contexts:
        for o in c.get("outfits") or []:
            o = _as_dict(o)
            ids = tuple(str(it.get("item_id") or it.get("product_id")) for it in map(_as_dict, o.get("items") or []))
            if not ids:
                continue
            sc = float(np.clip(_as_dict(o.get("scores")).get("total", 0.0), 0, 1))
            key = tuple(sorted(ids))
            if key not in found or sc > found[key].score:
                found[key] = OutfitResult(outfit_id="+".join(ids), item_ids=list(ids), score=sc,
                                          evidence=[str(o["template"])] if o.get("template") else [])
    ranked = sorted(found.values(), key=lambda r: -r.score)
    n_out = max([int(c.get("n_new", 0)) for c in contexts] + [len(ranked)])
    # Usabilité : qualité moyenne des 3 meilleures tenues contenant le produit, pondérée par la couverture
    # (combien de tenues valides). Le gain marginal M4 reste un composant minoritaire (cf. config).
    top = [r.score for r in ranked[:3]]
    usability = float(np.mean(top)) * min(1.0, n_out / cfg.usability_full_at) if top else 0.0
    marginal = float(np.clip(d.get("gain", 0.0), 0, 1))
    w = cfg.outfit_marginal_weight
    # Besoin du placard propre au PRODUIT : contextes où l'utilisateur n'a aucune tenue aujourd'hui (n_before == 0)
    # et que ce produit débloque (n_new > 0).
    unlocked = sum(int(c.get("n_before", 0)) == 0 and int(c.get("n_new", 0)) > 0 for c in contexts)
    return OutfitPotential(gain=float(np.clip((1 - w) * usability + w * marginal, 0, 1)), n_outfits=n_out,
                           n_good_outfits=sum(r.score >= cfg.good_outfit_score for r in ranked), outfits=ranked[:3],
                           marginal_gain=marginal, unlocked_contexts=unlocked,
                           context_need=unlocked / len(contexts) if contexts else 0.0)


# --------------------------------------------------------------------------- RealProvider (logique pure)
class RealProvider:
    """Un provider = UN utilisateur authentifié (instancié par requête). Les données du compte sont lues
    une seule fois (snapshot) puis réutilisées pour tous les candidats d'un /rank."""

    _catalog_cache: Optional[np.ndarray] = None                    # partagé : le catalogue n'est pas privé

    def __init__(self, user_id: str, cfg: PurchaseConfig, backends: Optional[RepoBackends] = None):
        self.user_id, self.cfg, self.b = str(user_id), cfg, backends or RepoBackends()
        self._closet: Optional[list[ClosetItem]] = None
        self._taste: Optional[np.ndarray] = None
        self._budget: Optional[float] = None
        self._thr: dict[str, float] = {}
        self._cal: Optional[tuple[float, float]] = None
        self._cov: Optional[set[str]] = None
        self._degraded: list[str] = []

    # -- snapshot ------------------------------------------------------------------------------
    def _check(self, user_id: str):
        if str(user_id) != self.user_id:
            raise ShouldIBuyError("forbidden", "provider is bound to another user")

    def _load(self):
        if self._closet is not None:
            return
        self._closet = self.b.closet(self.user_id)
        profile = self.b.profile(self.user_id)
        ready = profile.get("vector_status") == "ready" and profile.get("taste_vector") is not None
        rev_ok = not (EXPECTED_REVISION and profile.get("model_revision") not in (None, EXPECTED_REVISION))
        if ready and rev_ok:
            self._taste = _unit(profile["taste_vector"])
        else:
            self._add_degraded("style")
        self._budget = self.b.remaining_budget(self.user_id)
        self._thr = self.b.similarity_thresholds()
        if any(i.embedding is None for i in self._closet):
            self._add_degraded("closet_vectors")

    def _add_degraded(self, name: str):
        if name not in self._degraded:
            self._degraded.append(name)

    def degraded_signals(self) -> list[str]:
        self._load()
        return list(self._degraded)

    # -- FeatureProvider -------------------------------------------------------------------------
    def get_wardrobe(self, user_id):
        self._check(user_id); self._load()
        return self._closet

    def get_product(self, product_id):
        return self.b.catalog_product(product_id)

    def remaining_budget(self, user_id):
        self._check(user_id); self._load()
        return self._budget

    def _calibration(self) -> Optional[tuple[float, float]]:
        """Cosine brut taste/produit -> [0,1] via les percentiles 5/95 du catalogue réel, par utilisateur
        (même principe que le mock, mais sur le vrai catalogue ; P2 pourra fournir sa propre calibration)."""
        if self._cal is None and self._taste is not None:
            if RealProvider._catalog_cache is None:
                RealProvider._catalog_cache = self.b.catalog_matrix()
            mat = RealProvider._catalog_cache
            if mat is None or len(mat) < 50:
                self._add_degraded("style_calibration"); self._cal = (0.0, 1.0)
            else:
                lo, hi = np.percentile(mat @ self._taste, [5, 95])
                self._cal = (float(lo), float(hi)) if hi - lo > 1e-6 else (0.0, 1.0)
        return self._cal

    def style_fit(self, user_id, cand):
        self._check(user_id); self._load()
        if self._taste is None or not len(cand.embedding):
            if not len(cand.embedding):
                self._add_degraded("candidate_vector")
            return 0.5                                             # neutre ; le verdict est plafonné (missing_signal_cap)
        lo, hi = self._calibration()
        c = float(self._taste @ _unit(cand.embedding))
        return float(np.clip((c - lo) / (hi - lo), 0, 1))

    def gap_need(self, user_id, category):
        self._check(user_id); self._load()
        counts = {c: sum(i.category == c for i in self._closet) for c in CATEGORIES}
        n = counts[category]
        # (1) besoin ABSOLU : trop peu de pièces par rapport à la cible (petite garde-robe).
        need = 1 - min(1.0, n / GAP_TARGET[category])
        # (2) besoin RELATIF : une fois les cibles atteintes, le besoin absolu vaut 0 pour tout produit (signal
        # saturé). On compare alors la catégorie aux autres pièces de base : celle qui est en retard par rapport à
        # la médiane (haut / bas / chaussures) est le maillon faible des tenues.
        if category in REL_SLOTS:
            med = float(np.median([counts[c] for c in REL_SLOTS]))
            if med > 0:
                need = max(need, 1 - n / med)
        if category == "OUTERWEAR" and date.today().month in (10, 11, 12, 1, 2, 3):   # besoin saisonnier (hémisphère nord)
            need += 0.10
        if self._cov is None:
            try:
                self._cov = self.b.coverage_missing_slots(self.user_id)
            except Exception:
                log.warning("coverage M5 indisponible : gap_need basé sur les comptes seuls", exc_info=True)
                self._cov = set()
        if category in self._cov:
            need = max(need, 0.6)                                  # observation M5 : couverture manquante
        return float(np.clip(need, 0, 1))

    def redundancy(self, cand, wardrobe):
        if not len(cand.embedding):
            return Redundancy(score=0.0, near_duplicate=False)
        same = [w for w in wardrobe if w.category == cand.category and w.embedding is not None]
        if not same:
            return Redundancy(score=0.0, near_duplicate=False)
        v = _unit(cand.embedding)
        sims = [float(v @ w.embedding) for w in same]
        j = int(np.argmax(sims))
        s = float(np.clip(sims[j], 0, 1))
        thr = self._thr.get(cand.category, self.cfg.near_duplicate_threshold)
        return Redundancy(score=s, near_duplicate=s >= thr, nearest_item_id=same[j].item_id, nearest_item_label=same[j].label)

    def outfit_potential(self, user_id, cand):
        self._check(user_id); self._load()
        if not len(cand.embedding):
            return OutfitPotential(gain=0.0, n_outfits=0, n_good_outfits=0, outfits=[])
        try:
            return self.b.outfit_gain(self.user_id, cand, self.cfg)
        except OutfitSignalUnavailable:
            self._add_degraded("outfit_gain")                      # signal absent : jamais un gain inventé
            return OutfitPotential(gain=0.0, n_outfits=0, n_good_outfits=0, outfits=[])
