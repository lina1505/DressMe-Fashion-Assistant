"""API publique de M3 (P2) : compatibilité, similarité/redondance, evidence, explication, counterfactual."""
from __future__ import annotations
import copy, itertools, json, warnings
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Union
from uuid import UUID
import numpy as np

from .adapter import M3Item, VectorStore, to_m3_item
from .contracts import (CompatibilityResult, CounterfactualResult, Explanation, FashionEvidence,
                        PairCompatibility, RedundancyResult, SimilarityResult, ValidationReport,
                        CleanupCategory, CleanupPair, SimilarityEvidence, WardrobeCleanupResult)
from .evidence import (colors_compatible, color_harmony_fact, personal_style_from_wardrobe, context_fact, model_fact, personal_style_fact, season_fact,
                       style_coherence_fact, SIMILAR_MIN_REDUNDANCY, attribute_match_fact, category_match_fact,
                       color_match_fact, season_overlap_fact, style_overlap_fact, visual_similarity_fact)
from .explain import explain as _explain
from .explain import generate_template_explanation as _gen_template
from .explain import validate_explanation_claims as _validate
from .explain import explain_similarity as _explain_sim
from .explain import validate_similarity_claims as _validate_sim
from .scoring import Calibrator, PairScorer, load_siamese, outfit_logit
from .similarity import SimilarityThresholds, cosine, redundancy_from_cos
from .pair_cache import MemoryPairCache

ItemLike = Union[M3Item, str, UUID, dict, Any]   # ItemRepresentation / ItemAnalysis / id déjà enregistré


class ModelVersionMismatch(ValueError):
    pass


class M3Service:
    def __init__(self, scorer: PairScorer, thresholds: SimilarityThresholds, cache_path: str = ":memory:",
                 lambda_std: float = 0.5, bands: tuple[float, float] = (0.65, 0.40), strict_version: bool = True,
                 vector_store: Optional[VectorStore] = None, outfit_calibrator: Optional[Calibrator] = None,
                 item_resolver: Optional[Callable[[str], Any]] = None, pair_cache=None):
        """vector_store : embedding_id -> vecteur 768-d (dict ou fonction), fourni par le backend,
        car ItemRepresentation (contrat public de P1) ne transporte pas le vecteur."""
        self.scorer, self.thresholds, self.vector_store = scorer, thresholds, vector_store
        self.lambda_std, self.bands, self.strict_version = lambda_std, tuple(bands), strict_version
        # moyenne des paires -> P(tenue compatible) ; None = pas de calibration tenue (score = moyenne)
        self.outfit_calibrator = outfit_calibrator
        self.expected_dim = scorer.model.config["d_in"]
        self.registry: dict[str, M3Item] = {}
        # item_id -> ItemRepresentation (ou None) : permet d'appeler le service avec de simples item_id ;
        # c'est au backend de restreindre le resolver aux items de l'utilisateur authentifié.
        self.item_resolver = item_resolver
        # Never persist to SQLite. The actual DressMe API injects a user-scoped PostgreSQL cache.
        if cache_path not in (None, ":memory:"):
            raise ValueError("M3 SQLite supprimé : utiliser pair_cache=PostgresPairCache(user_id)")
        self.pair_cache = pair_cache if pair_cache is not None else MemoryPairCache()
        self.taste_provider: Optional[Callable[[], dict]] = None   # only for standalone legacy tests
        self.taste_vector_provider: Optional[Callable[[], Any]] = None  # verified P2, server-side

    # ------------------------------------------------------------ chargement
    @classmethod
    def from_artifacts(cls, art_dir: Union[str, Path], device: str = "cpu", cache_path: str = ":memory:",
                       **kw) -> "M3Service":
        art_dir = Path(art_dir)
        manifest = json.loads((art_dir / "manifest.json").read_text())
        model, _ = load_siamese(art_dir / "siamese.pt", map_location=device)
        cal = Calibrator.from_dict(json.loads((art_dir / "calibrator.json").read_text()))
        thr = SimilarityThresholds.from_dict(json.loads((art_dir / "similarity_thresholds.json").read_text()))
        oc_path = art_dir / "outfit_calibrator.json"
        ocal = Calibrator.from_dict(json.loads(oc_path.read_text())) if oc_path.exists() else None
        return cls(PairScorer(model, cal, manifest["backbone_version"], device=device), thr, cache_path=cache_path,
                   lambda_std=manifest.get("lambda_std", 0.5), bands=tuple(manifest.get("bands", (0.65, 0.40))),
                   outfit_calibrator=ocal, **kw)

    def scoped(self, item_resolver: Optional[Callable[[str], Any]] = None,
               vector_store: Optional[VectorStore] = None,
               taste_provider: Optional[Callable[[], dict]] = None,
               taste_vector_provider: Optional[Callable[[], Any]] = None,
               pair_cache=None) -> "M3Service":
        """Vue par requête / par utilisateur : partage le modèle, les seuils et le cache des paires, mais a son propre
        registre d'items et son propre resolver. Un utilisateur ne peut donc jamais atteindre un item d'un autre
        utilisateur via le registre : chaque item passe par SON resolver."""
        view = copy.copy(self)
        view.registry = {}
        view.item_resolver = item_resolver
        view.vector_store = vector_store
        # item_id -> vecteur de TOUTE la garde-robe de l'utilisateur (style personnel provisoire, sans M1)
        view.taste_provider = taste_provider
        view.taste_vector_provider = taste_vector_provider
        if pair_cache is not None:
            view.pair_cache = pair_cache
        return view

    @property
    def model_version(self) -> str:
        return self.scorer.model_version

    @property
    def calibrator_version(self) -> str:
        return self.scorer.calibrator.version

    @property
    def outfit_calibrator_version(self) -> str:
        return self.outfit_calibrator.version if self.outfit_calibrator is not None else "none"

    def outfit_probability(self, pair_mean: float) -> float:
        if self.outfit_calibrator is None:
            return float(pair_mean)
        return float(self.outfit_calibrator.transform([outfit_logit(pair_mean)])[0])

    # ------------------------------------------------------------ items
    def register(self, rep: Any, embedding: Optional[Any] = None, item_id: Optional[Union[str, UUID]] = None) -> M3Item:
        """Enregistre un ItemRepresentation (vecteur via vector_store ou `embedding`) ou un ItemAnalysis (+ item_id)."""
        item = rep if isinstance(rep, M3Item) else to_m3_item(rep, self.vector_store, item_id=item_id,
                                                                embedding=embedding)
        if item.embedding.shape[0] != self.expected_dim:
            raise ValueError(f"{item.item_id}: dimension {item.embedding.shape[0]} ≠ {self.expected_dim}")
        if not item.model_version.startswith(self.scorer.backbone_version):
            msg = (f"{item.item_id}: embedding produit par '{item.model_version}' mais le Siamese a été entraîné sur "
                   f"'{self.scorer.backbone_version}'. Ré-entraîner M3 sur le backbone choisi par P1.")
            if self.strict_version:
                raise ModelVersionMismatch(msg)
            warnings.warn(msg)
        self.registry[item.item_id] = item
        return item

    def _item(self, x: ItemLike) -> M3Item:
        if isinstance(x, UUID):
            x = str(x)
        if isinstance(x, str):
            if x not in self.registry:
                rep = self.item_resolver(x) if self.item_resolver is not None else None
                if rep is None:
                    raise KeyError(f"item inconnu : {x}")
                return self.register(rep)
            return self.registry[x]
        return self.register(x)

    def forget(self, item_id: Union[str, UUID]) -> None:
        """À appeler quand P1 modifie ou supprime un item (nouvelle photo, correction de tags, suppression)."""
        iid = str(item_id)
        # An API caller must resolve (and thus own) the item before invalidating its cache.
        # Deletion already cascades through the PostgreSQL foreign keys.
        self._item(iid)
        self.registry.pop(iid, None)
        self.pair_cache.forget(iid)

    def _items(self, xs: Iterable[ItemLike]) -> list[M3Item]:
        items = [self._item(x) for x in xs]
        ids = [i.item_id for i in items]
        if len(set(ids)) != len(ids):
            raise ValueError(f"item en double dans la tenue : {ids}")
        return items

    # ------------------------------------------------------------ compatibilité (§2.3)
    def _pairs(self, pairs: list[tuple[M3Item, M3Item]]) -> list[PairCompatibility]:
        mv, cv = self.model_version, self.calibrator_version
        out: list[Optional[PairCompatibility]] = [None] * len(pairs)
        todo = []
        for k, (a, b) in enumerate(pairs):
            row = self.pair_cache.get(a, b, mv, cv)
            if row is not None:
                out[k] = PairCompatibility(item_a=a.item_id, item_b=b.item_id, category_a=a.category,
                                           category_b=b.category, logit=row[0], probability=row[1],
                                           model_version=mv, calibrator_version=cv, cached=True)
            else:
                todo.append(k)
        if todo:
            ea = np.stack([pairs[k][0].embedding for k in todo]); eb = np.stack([pairs[k][1].embedding for k in todo])
            logits, probs = self.scorer.score_pairs(ea, eb)
            rows = []
            for k, lg, p in zip(todo, logits, probs):
                a, b = pairs[k]
                out[k] = PairCompatibility(item_a=a.item_id, item_b=b.item_id, category_a=a.category,
                                           category_b=b.category, logit=float(lg), probability=float(p),
                                           model_version=mv, calibrator_version=cv, cached=False)
                rows.append((a, b, mv, cv, float(lg), float(p)))
            self.pair_cache.put_many(rows)
        return out  # type: ignore[return-value]

    def predict_pair_compatibility(self, a: ItemLike, b: ItemLike) -> PairCompatibility:
        ia, ib = self._item(a), self._item(b)
        if ia.item_id == ib.item_id:
            raise ValueError("une paire nécessite deux items distincts")
        return self._pairs([(ia, ib)])[0]

    def predict_outfit_compatibility(self, items: Iterable[ItemLike]) -> CompatibilityResult:
        its = self._items(items)
        if len(its) < 2:
            raise ValueError("une tenue nécessite au moins 2 items")
        pairs = self._pairs(list(itertools.combinations(its, 2)))
        p = np.array([x.probability for x in pairs])
        mean, std = float(p.mean()), float(p.std())
        score = self.outfit_probability(mean)
        band = "high" if score >= self.bands[0] else "medium" if score >= self.bands[1] else "low"
        weakest = min(pairs, key=lambda x: x.probability)
        return CompatibilityResult(item_ids=[i.item_id for i in its], score=score, mean=mean, std=std,
                                   min_pair=float(p.min()), robust_score=mean - self.lambda_std * std,
                                   lambda_std=self.lambda_std, band=band, bands=self.bands, pairs=pairs,
                                   weakest_pair=weakest, model_version=self.model_version,
                                   calibrator_version=self.calibrator_version,
                                   outfit_calibrator_version=self.outfit_calibrator_version)

    def update_pair_matrix(self, new_item: ItemLike, wardrobe: Optional[Iterable[ItemLike]] = None) -> int:
        """Pré-calcule les paires (nouvel item × garde-robe). Retourne le nombre de paires calculées."""
        n = self._item(new_item)
        others = [self._item(w) for w in wardrobe] if wardrobe is not None else list(self.registry.values())
        others = [o for o in others if o.item_id != n.item_id]
        return sum(not p.cached for p in self._pairs([(n, o) for o in others]))

    # ------------------------------------------------------------ similarité / redondance (§2.3)
    def compute_similarity(self, a: ItemLike, b: ItemLike) -> SimilarityResult:
        ia, ib = self._item(a), self._item(b)
        c = cosine(ia.embedding, ib.embedding)
        same_cat = ia.category == ib.category
        thr = self.thresholds.get(ia.category)["threshold"] if same_cat else None
        cc = self._color_ok(ia, ib) if same_cat else None
        return SimilarityResult(item_a=ia.item_id, item_b=ib.item_id, category_a=ia.category, category_b=ib.category,
                                cosine=c, threshold=thr,
                                is_near_duplicate=bool(thr is not None and c >= thr and cc is not False),
                                threshold_reliable=self.thresholds.reliable(ia.category) if same_cat else None,
                                color_compatible=cc, model_version=ia.model_version)

    def build_similarity_evidence(self, a: ItemLike, b: ItemLike) -> SimilarityEvidence:
        """Faits expliquant la similarité d'une paire. Le verdict reprend EXACTEMENT la décision de compute_similarity
        (doublon) et le seuil « très proche » de wardrobe_cleanup : l'explication est fidèle par construction."""
        ia, ib = self._item(a), self._item(b)
        if ia.item_id == ib.item_id:
            raise ValueError("une paire nécessite deux items distincts")
        sim = self.compute_similarity(ia, ib)
        same = ia.category == ib.category
        info = self.thresholds.get(ia.category) if same else None
        red = redundancy_from_cos(sim.cosine, info) if same else None
        if not same:
            verdict, decision = "different", ["different_category"]
        elif sim.is_near_duplicate:
            verdict = "duplicate"
            decision = ["above_threshold", "color_unknown" if sim.color_compatible is None else "colors_not_different"]
        elif sim.cosine >= sim.threshold:
            verdict, decision = "similar", ["above_threshold", "color_gate"]
        elif red >= SIMILAR_MIN_REDUNDANCY:
            verdict, decision = "similar", ["below_threshold", "high_redundancy"]
        else:
            verdict, decision = "different", ["below_threshold"]
        facts = [visual_similarity_fact(sim, info, red),
                 color_match_fact(ia, ib, getattr(self.thresholds, "color_gate", None)),
                 category_match_fact(ia, ib), attribute_match_fact(ia, ib),
                 style_overlap_fact(ia, ib), season_overlap_fact(ia, ib)]
        return SimilarityEvidence(item_ids=[ia.item_id, ib.item_id],
                                  categories={ia.item_id: ia.category, ib.item_id: ib.category},
                                  similarity=sim, redundancy=red, verdict=verdict, decision=decision, facts=facts)

    def explain_similarity(self, a: ItemLike, b: ItemLike, lang: str = "fr",
                           rewriter=None) -> tuple[SimilarityEvidence, Explanation]:
        ev = self.build_similarity_evidence(a, b)
        return ev, _explain_sim(ev, lang, rewriter)

    def validate_similarity_claims(self, text: str, evidence: SimilarityEvidence) -> ValidationReport:
        return _validate_sim(text, evidence)

    def _color_ok(self, a: M3Item, b: M3Item) -> Optional[bool]:
        gate = getattr(self.thresholds, "color_gate", None)
        return colors_compatible(a, b, gate) if gate else None

    def compute_redundancy(self, candidate: ItemLike, wardrobe: Iterable[ItemLike]) -> RedundancyResult:
        c = self._item(candidate)
        same = [w for w in (self._item(x) for x in wardrobe) if w.category == c.category and w.item_id != c.item_id]
        info = self.thresholds.get(c.category)
        src = self.thresholds.source + ("" if c.category in self.thresholds.per_category else ":global")
        rel = dict(threshold=info["threshold"], threshold_source=src,
                   threshold_reliable=self.thresholds.reliable(c.category),
                   threshold_precision=info.get("precision"), threshold_recall=info.get("recall"),
                   color_gate=getattr(self.thresholds, "color_gate", None))
        if not same:
            return RedundancyResult(candidate_id=c.item_id, category=c.category, redundancy=0.0, max_similarity=None,
                                    most_similar_item_id=None, near_duplicates=[], n_compared=0, **rel)
        sims = np.stack([w.embedding for w in same]) @ c.embedding
        j = int(np.argmax(sims))
        ok = np.array([self._color_ok(c, w) is not False for w in same])
        above = sims >= info["threshold"]
        red = redundancy_from_cos(float(sims[ok].max()), info) if ok.any() else 0.0
        return RedundancyResult(candidate_id=c.item_id, category=c.category,
                                redundancy=red, max_similarity=float(sims[j]),
                                most_similar_item_id=same[j].item_id,
                                near_duplicates=[w.item_id for w, a, o in zip(same, above, ok) if a and o],
                                excluded_by_color=[w.item_id for w, a, o in zip(same, above, ok) if a and not o],
                                n_compared=len(same), **rel)

    def wardrobe_cleanup(self, wardrobe: Iterable[ItemLike], min_redundancy: float = 0.5,
                         max_pairs: int = 60) -> WardrobeCleanupResult:
        """Nettoyage de garde-robe : toutes les paires de pièces de même catégorie, avec les mêmes seuils et la même
        porte de couleur que compute_redundancy. « duplicate » = doublon probable ; « similar » = très proche
        (redondance ≥ min_redundancy) sans atteindre le seuil. Les catégories non fiables restent signalées."""
        items = self._items(wardrobe)
        by_cat: dict[str, list[M3Item]] = {}
        for it in items:
            if it.category != "other":
                by_cat.setdefault(it.category, []).append(it)
        pairs, cats, n_cmp = [], [], 0
        for cat in sorted(by_cat):
            group, info = by_cat[cat], self.thresholds.get(cat)
            reliable = self.thresholds.reliable(cat)
            cats.append(CleanupCategory(category=cat, n_items=len(group), threshold=info["threshold"],
                                        threshold_reliable=reliable))
            if len(group) < 2:
                continue
            S = np.stack([g.embedding for g in group]) @ np.stack([g.embedding for g in group]).T
            for i, j in itertools.combinations(range(len(group)), 2):
                n_cmp += 1
                c, cc = float(S[i, j]), self._color_ok(group[i], group[j])
                dup = c >= info["threshold"] and cc is not False
                red = 1.0 if dup else (redundancy_from_cos(c, info) if cc is not False else 0.0)
                if dup or red >= min_redundancy:
                    pairs.append(CleanupPair(item_a=group[i].item_id, item_b=group[j].item_id, category=cat,
                                             cosine=c, redundancy=red, status="duplicate" if dup else "similar",
                                             threshold=info["threshold"], threshold_reliable=reliable,
                                             color_compatible=cc))
        pairs.sort(key=lambda p: (p.status != "duplicate", not p.threshold_reliable, -p.cosine))
        # groupes de doublons (composantes connexes)
        parent: dict[str, str] = {}
        def root(x):
            while parent.setdefault(x, x) != x:
                x = parent[x]
            return x
        for p in pairs:
            if p.status == "duplicate":
                parent[root(p.item_a)] = root(p.item_b)
        groups: dict[str, list[str]] = {}
        for x in list(parent):
            groups.setdefault(root(x), []).append(x)
        return WardrobeCleanupResult(n_items=len(items), n_compared_pairs=n_cmp, pairs=pairs[:max_pairs],
                                     duplicate_groups=sorted((sorted(g) for g in groups.values() if len(g) > 1),
                                                             key=len, reverse=True),
                                     categories=cats, min_redundancy=min_redundancy,
                                     color_gate=getattr(self.thresholds, "color_gate", None),
                                     threshold_source=self.thresholds.source, model_version=self.model_version)

    # ------------------------------------------------------------ evidence & explication (§2.4)
    def build_fashion_evidence(self, outfit: Iterable[ItemLike], context: Optional[dict] = None,
                               user_taste_vector: Optional[np.ndarray] = None,
                               wardrobe_taste: bool = True) -> FashionEvidence:
        """Style personnel : vecteur de goût de M1 s'il est fourni ; sinon (wardrobe_taste) centroïde des autres pièces
        de la garde-robe via taste_provider ; sinon fait « unknown »."""
        its = self._items(outfit)
        comp = self.predict_outfit_compatibility(its)
        # P2 taste is derived on the server from the authenticated user's quiz, wear
        # events and favorited outfits. Never accept taste vectors from HTTP requests.
        if user_taste_vector is None and self.taste_vector_provider is not None:
            user_taste_vector = self.taste_vector_provider()
        provider = getattr(self, "taste_provider", None)
        if user_taste_vector is None and wardrobe_taste and provider is not None:
            # Only for standalone backwards compatibility. The DressMe session route
            # deliberately DOES NOT install this approximated centroid provider.
            style = personal_style_from_wardrobe(its, provider() or {})
        else:
            style = personal_style_fact(its, user_taste_vector)
        facts = [model_fact(comp), color_harmony_fact(its), style_coherence_fact(its),
                 season_fact(its, (context or {}).get("season")), context_fact(its, context), style]
        return FashionEvidence(item_ids=[i.item_id for i in its], categories={i.item_id: i.category for i in its},
                               compatibility=comp, facts=facts, context=context or {})

    def generate_template_explanation(self, evidence: FashionEvidence, lang: str = "fr") -> Explanation:
        return _gen_template(evidence, lang)

    def validate_explanation_claims(self, text: str, evidence: FashionEvidence) -> ValidationReport:
        return _validate(text, evidence)

    def explain(self, outfit: Iterable[ItemLike], lang: str = "fr", context: Optional[dict] = None,
                user_taste_vector: Optional[np.ndarray] = None, rewriter=None,
                wardrobe_taste: bool = True) -> tuple[FashionEvidence, Explanation]:
        ev = self.build_fashion_evidence(outfit, context, user_taste_vector, wardrobe_taste)
        return ev, _explain(ev, lang, rewriter)

    # ------------------------------------------------------------ counterfactual (fidèle au modèle)
    def compare_counterfactual(self, original: Iterable[ItemLike], replacement: ItemLike,
                               replaced: Optional[ItemLike] = None, context: Optional[dict] = None,
                               min_delta: float = 0.02) -> CounterfactualResult:
        orig = self._items(original)
        rep = self._item(replacement)
        if replaced is None:
            same = [i for i in orig if i.category == rep.category]
            if len(same) != 1:
                raise ValueError("préciser 'replaced' : aucune ou plusieurs pièces de même catégorie")
            old = same[0]
        else:
            old = self._item(replaced)
        if old.item_id not in [i.item_id for i in orig]:
            raise ValueError(f"{old.item_id} n'est pas dans la tenue")
        new = [rep if i.item_id == old.item_id else i for i in orig]
        ev0, ev1 = self.build_fashion_evidence(orig, context), self.build_fashion_evidence(new, context)
        s0, s1 = ev0.compatibility.score, ev1.compatibility.score
        d = s1 - s0
        verdict = "improves" if d > min_delta else "worsens" if d < -min_delta else "neutral"
        return CounterfactualResult(original_ids=ev0.item_ids, new_ids=ev1.item_ids, replaced_id=old.item_id,
                                    replacement_id=rep.item_id, score_before=s0, score_after=s1, delta=d,
                                    verdict=verdict, facts_before={f.facet: f.label for f in ev0.facts},
                                    facts_after={f.facet: f.label for f in ev1.facts}, model_version=self.model_version)

    def leave_one_out(self, outfit: Iterable[ItemLike]) -> list[dict]:
        """Contribution de chaque pièce = score(tenue) − score(tenue sans la pièce). Requiert ≥ 3 pièces."""
        its = self._items(outfit)
        if len(its) < 3:
            raise ValueError("leave-one-out requiert au moins 3 pièces")
        base = self.predict_outfit_compatibility(its).score
        out = []
        for i in its:
            s = self.predict_outfit_compatibility([j for j in its if j.item_id != i.item_id]).score
            out.append({"item_id": i.item_id, "category": i.category, "contribution": base - s})
        return sorted(out, key=lambda r: r["contribution"])
