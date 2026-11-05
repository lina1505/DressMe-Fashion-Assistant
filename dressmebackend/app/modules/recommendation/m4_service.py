"""Service M4 : orchestration d'une recommandation pour UN utilisateur authentifié.

    P1 (garde-robe, réel) -> adaptateur -> Catalog (propre à la requête) -> profil (P2) -> moteur
    -> diagnostic -> contrat RecommendResponse (UUID P1, statuts, avertissements, data_sources)

Registre des fournisseurs : brancher un module réel = l'ajouter à un dictionnaire ``*_PROVIDERS`` ci-dessous
et choisir son nom dans config_m4 (variable d'environnement). Rien d'autre ne change.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Optional
from uuid import UUID

import numpy as np
import psycopg

from app.contracts.outfit import (
    AccessoryItem, ContextGain, DataSource, Diagnosis, EmbeddingSpaceInfo, Notice, Outfit, OutfitContext,
    OutfitEvidence, OutfitGainRequest, OutfitGainResult, OutfitItem, OutfitScores, PairEvidence, RecommendRequest,
    RecommendResponse, WardrobeReportResponse,
)
from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import NS_PRODUCT, NS_WARDROBE, Catalog, CatalogError, EmbeddingSpace, Item
from app.modules.recommendation.m4_adapter import AdaptedWardrobe, P1PostgresWardrobe, adapt_wardrobe
from app.modules.recommendation.m4_engine import (
    CompatContractError, M4Engine, explain_diagnosis, make_user_state, variant_weights,
)
from app.modules.recommendation.ports import (
    CompatibilityProvider, ContextRules, ProfileProvider, ProviderInfo, WardrobeProvider,
)
from app.modules.recommendation.product_catalog import CatalogUnavailableError, LoadedCatalog, get_catalog
from app.modules.recommendation.providers_mock import CentroidTasteProfile, NotebookContextRules, StandinCompatibility
from app.modules.recommendation.p2_profile_provider import EyaP2ProfileProvider
from app.modules.recommendation.context_provider import UserContextRules
from app.modules.recommendation.taxonomy_m4 import CORE_SLOTS, RAIN_MOCK, WARMTH_MOCK

log = logging.getLogger("dressme.m4")

# ---------------------------------------------------------------------------
# Registre : nom (config_m4) -> fabrique. Les collègues ajoutent ici leur implémentation réelle.
# ---------------------------------------------------------------------------
WARDROBE_PROVIDERS: dict[str, Callable[[], WardrobeProvider]] = {"p1": P1PostgresWardrobe}
PROFILE_PROVIDERS: dict[str, Callable[[], ProfileProvider]] = {"p2": EyaP2ProfileProvider, "mock": CentroidTasteProfile}       # P2
def _m3_compatibility() -> CompatibilityProvider:
    """M3 (P2) : Siamese + calibration. Import paresseux : torch et les poids ne sont chargés que si M3 est choisi."""
    from app.modules.compatibility.m4_provider import m3_compat_factory
    return m3_compat_factory()


COMPAT_PROVIDERS: dict[str, Callable[[], CompatibilityProvider]] = {"m3": _m3_compatibility,     # P2 (M3), défaut
                                                                    "mock": StandinCompatibility}  # tests / parité
CONTEXT_PROVIDERS: dict[str, Callable[[], ContextRules]] = {"rules": UserContextRules, "mock": NotebookContextRules}          # P2


class M4Error(Exception):
    """Erreur métier explicite -> HTTP {code, message}."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _pick(registry: dict, name: str, port: str):
    try:
        return registry[name]
    except KeyError:
        raise M4Error(503, "PROVIDER_NOT_CONFIGURED",
                      f"Fournisseur {port} inconnu : {name!r} (disponibles : {sorted(registry)})") from None


def _source(info: ProviderInfo) -> DataSource:
    return DataSource(kind=info.kind, name=info.name, version=info.version, owner=info.owner, note=info.note)


@dataclass
class _Prepared:
    adapted: AdaptedWardrobe
    catalog: Catalog


class M4Service:
    def __init__(self, wardrobe: WardrobeProvider, profile: ProfileProvider,
                 compat_factory: Callable[[], CompatibilityProvider], rules_factory: Callable[[], ContextRules],
                 space: Optional[EmbeddingSpace] = None, policy: str = conf.CLASSIFICATION_POLICY,
                 threshold: float = conf.CATEGORY_CONFIDENCE_THRESHOLD,
                 catalog_loader: Callable[[], LoadedCatalog] = get_catalog,
                 diversity: str = conf.DIVERSITY_MODE):
        self.wardrobe, self.profile = wardrobe, profile
        self.diversity = diversity                      # mode de diversité du Top-K de /m4/outfits/recommend
        self.catalog_loader = catalog_loader            # catalogue produits M6A (P3 remplacera le mock)
        self.compat_factory, self.rules_factory = compat_factory, rules_factory
        self.space = space or EmbeddingSpace.expected()
        self.policy, self.threshold = policy, threshold

    # ------------------------------------------------------------------ commun
    def _prepare(self, user_id: UUID, extra: tuple[Item, ...] = ()) -> _Prepared:
        """``extra`` : pièces ajoutées APRÈS la garde-robe (produit candidat d'OutfitGain), comme extend_catalog."""
        try:
            records = self.wardrobe.load_wardrobe(user_id)
        except (psycopg.Error, OSError) as exc:
            log.exception("lecture garde-robe P1 impossible")
            raise M4Error(503, "DB_UNAVAILABLE", f"Garde-robe P1 indisponible : {type(exc).__name__}") from exc
        adapted = adapt_wardrobe(records, self.space, self.policy, self.threshold)
        try:
            catalog = Catalog(tuple(adapted.items) + tuple(extra), self.space)
        except CatalogError as exc:
            raise M4Error(409 if exc.code == "EMBEDDING_INCOMPATIBLE" else 500, exc.code, str(exc)) from exc
        return _Prepared(adapted, catalog)

    def _data_sources(self, compat: Optional[ProviderInfo], rules: Optional[ProviderInfo]) -> dict[str, DataSource]:
        ds = {"wardrobe": _source(self.wardrobe.info), "profile": _source(self.profile.info),
              "classification": DataSource(kind="rules", name=f"p1_to_m4_{self.policy}", version=conf.ENGINE_VERSION,
                                           owner="P5", note=f"seuil de confiance {self.threshold} (non calibré)")}
        if compat:
            ds["compatibility"] = _source(compat)
            cal = conf.calibration_for(compat.version)
            ds["score_calibration"] = DataSource(
                kind="mock" if compat.kind == "mock" else "rules", name="norm_and_thresholds",
                version=cal.compat_model_version, owner="P5", note=cal.provenance)
        if rules:
            ds["context_rules"] = _source(rules)
        return ds

    def _space_info(self) -> EmbeddingSpaceInfo:
        return EmbeddingSpaceInfo(model_id=self.space.model_id, revision=self.space.revision, dim=self.space.dim)

    def _engine(self, user_id: UUID, p: _Prepared):
        cat, ad = p.catalog, p.adapted
        rules = self.rules_factory()
        try:
            compat = self.compat_factory()      # M3 sans artefacts ni calibration → CompatNotCalibratedError (503)
            engine = M4Engine(cat, compat, rules)
        except conf.CompatNotCalibratedError as exc:
            raise M4Error(503, exc.code, str(exc)) from exc
        prof = self.profile.get_profile(user_id, cat, ad.core)
        tv = np.asarray(prof.taste_vector, dtype=float)
        if prof.embedding_space != self.space or tv.shape != (self.space.dim,):
            raise M4Error(409, "EMBEDDING_INCOMPATIBLE",
                          f"Profil {prof.info.name} hors de l'espace {self.space.model_id}@{self.space.revision}")
        return engine, compat, rules, make_user_state(cat, ad.core, ad.accessories, tv)

    # ------------------------------------------------------------------ rapport
    def wardrobe_report(self, user_id: UUID) -> WardrobeReportResponse:
        p = self._prepare(user_id)
        return WardrobeReportResponse(engine_version=conf.ENGINE_VERSION, embedding_space=self._space_info(),
                                      wardrobe_report=p.adapted.report, warnings=p.adapted.warnings,
                                      data_sources=self._data_sources(None, None))

    # ------------------------------------------------------------------ recommandation
    def recommend(self, user_id: UUID, req: RecommendRequest) -> RecommendResponse:
        p = self._prepare(user_id)
        cat, ad = p.catalog, p.adapted
        warnings = list(ad.warnings)

        req_idx = None
        if req.required_item_id is not None:
            req_idx = cat.index_of_public(NS_WARDROBE, req.required_item_id)
            if req_idx is None:
                entry = next((e for e in ad.report.items if e.item_id == req.required_item_id), None)
                if entry is not None:            # pièce de CET utilisateur, mais inutilisable
                    raise M4Error(422, "REQUIRED_ITEM_EXCLUDED",
                                  f"La pièce imposée n'est pas utilisable par M4 ({entry.status}) : {entry.reason}")
                # absente OU appartenant à un autre utilisateur : même réponse (aucune information divulguée)
                raise M4Error(404, "REQUIRED_ITEM_NOT_FOUND", "Pièce imposée introuvable dans votre garde-robe")
            if req_idx not in ad.core:
                raise M4Error(422, "REQUIRED_ITEM_NOT_OUTFIT_PIECE",
                              "La pièce imposée est un accessoire : seules les pièces de tenue peuvent être imposées")

        engine, compat, rules, u = self._engine(user_id, p)
        if self.diversity not in conf.DIVERSITY_MODES:
            raise M4Error(503, "CONFIG_INVALID",
                          f"M4_DIVERSITY={self.diversity!r} inconnu (valeurs : {', '.join(conf.DIVERSITY_MODES)})")
        engine.cfg["diversity_mode"] = self.diversity

        ctx = req.context.model_dump() if req.context is not None else None
        # Le notebook interdit les robes dans le contexte Sport, mais son diagnostic
        # pouvait pourtant choisir « dress_shoes » comme template le plus proche.
        # Retirer uniquement les templates irréalisables dans CE contexte. Cette
        # configuration est propre à la requête ; moteur original et autres occasions intacts.
        if ctx is not None and ctx["occasion"] == "sport" and getattr(rules, "enabled", False):
            engine.cfg["templates"] = {
                name: slots for name, slots in engine.cfg["templates"].items()
                if "DRESS" not in slots
            }
        # Adaptation DressMe : une pièce explicitement imposée ne peut pas contourner
        # les contraintes du contexte. Le moteur original reste inchangé.
        if req_idx is not None and ctx is not None and not rules.item_allowed(cat, req_idx, ctx):
            raise M4Error(422, "REQUIRED_ITEM_NOT_SUITABLE_FOR_CONTEXT",
                          "La pièce choisie n'est pas adaptée à ce contexte. Retire-la ou change l'occasion/météo.")
        variant = "+context" if ctx is not None else "+personalization"
        try:
            raw = engine.recommend(u, ctx, required_item=req_idx, top_k=req.top_k, variant=variant,
                                   accessories=req.include_accessories)
            diag = engine.diagnose(u, ctx, req_idx, n_outfits=len(raw))
        except CompatContractError as exc:
            raise M4Error(502, exc.code, str(exc)) from exc

        outfits = [self._outfit(cat, o, rank, variant) for rank, o in enumerate(raw, start=1)]

        if any(o.uses_defaulted_items for o in outfits):
            warnings.append(Notice(code="OUTFITS_USE_DEFAULTED_ITEMS",
                                   message="Certaines tenues contiennent une pièce dont l'article a été attribué par défaut."))
        if any(o.uses_low_confidence_items for o in outfits):
            warnings.append(Notice(code="OUTFITS_USE_LOW_CONFIDENCE_ITEMS",
                                   message="Certaines tenues contiennent une pièce classée avec une confiance faible par P1."))
        if any(o.diversity == "relaxed" for o in outfits):
            warnings.append(Notice(code="DIVERSITY_RELAXED", message=(
                "Garde-robe trop petite pour des tenues toutes distinctes : certaines partagent plus d'une pièce.")))
        if compat.info.kind == "mock":
            warnings.append(Notice(code="COMPATIBILITY_MOCK", message=(
                "Compatibilité calculée par des règles de remplacement (couleur, usage, saison), "
                "pas par le modèle M3 (mettre M4_COMPAT_PROVIDER=m3).")))

        diag_model = Diagnosis(**diag, message=explain_diagnosis(diag))
        return RecommendResponse(
            engine_version=conf.ENGINE_VERSION, compat_model_version=compat.info.version,
            embedding_space=self._space_info(), context=req.context, outfits=outfits, diagnosis=diag_model,
            wardrobe_report=ad.report, warnings=warnings, data_sources=self._data_sources(compat.info, rules.info))

    @staticmethod
    def _outfit(cat: Catalog, o: dict, rank: int, variant: str) -> Outfit:
        def piece(i: int) -> dict:
            it = cat.items[i]
            ref = (dict(source="wardrobe", item_id=UUID(it.public_id)) if it.namespace == NS_WARDROBE
                   else dict(source="product", product_id=it.public_id))
            return dict(**ref, slot=it.slot, article=it.article, colour=it.colour,
                        classification=it.classification, flags=list(it.flags))

        def ids(side: str, i: int) -> dict:
            it = cat.items[i]
            return ({f"{side}_item_id": UUID(it.public_id)} if it.namespace == NS_WARDROBE
                    else {f"{side}_product_id": it.public_id})
        items = [OutfitItem(**piece(x["idx"])) for x in o["items"]]
        accessories = [AccessoryItem(**piece(a["idx"]), score=a["score"], compat_min=a["compat_min"])
                       for a in o.get("accessories", [])]

        def pair(p: dict) -> PairEvidence:
            return PairEvidence(a=p["a"], b=p["b"], **ids("a", p["a_idx"]), **ids("b", p["b_idx"]),
                                score=p["score"], colours=p["colours"])
        classes = {it.classification for it in items}
        return Outfit(rank=rank, template=o["template"], items=items, accessories=accessories,
                      scores=OutfitScores(**o["scores"]),
                      evidence=OutfitEvidence(pairs=[pair(x) for x in o["evidence"]["pairs"]],
                                              weakest_pair=pair(o["evidence"]["weakest_pair"])),
                      variant=variant, diversity=o["diversity"],
                      uses_defaulted_items="defaulted" in classes,
                      uses_low_confidence_items="low_confidence" in classes)

    # ------------------------------------------------------------------ OutfitGain (fourni à P6)
    def _product_item(self, product_id: str) -> tuple[Item, LoadedCatalog, list[Notice]]:
        try:
            lc = self.catalog_loader()
        except CatalogUnavailableError as exc:
            raise M4Error(503, exc.code, f"{exc} : " + " ; ".join(exc.errors)) from exc
        idx = lc.index
        k = next((k for k, p in enumerate(idx.products) if p.product_id == product_id), None)
        if k is None:
            raise M4Error(404, "PRODUCT_NOT_FOUND", f"Produit inconnu du catalogue : {product_id}")
        p = idx.products[k]
        if p.slot is None or p.season is None or p.slot not in CORE_SLOTS:
            raise M4Error(422, "PRODUCT_NOT_USABLE_BY_M4",
                          "Ce produit n'est pas une pièce de tenue utilisable par M4 (slot ou saison inconnus, ou accessoire).")
        if idx.embedding_space != self.space:
            raise M4Error(409, "EMBEDDING_INCOMPATIBLE", "Catalogue produits hors de l'espace d'embeddings de la garde-robe")
        notes = []
        if not p.in_stock or p.stale:
            notes.append(Notice(code="PRODUCT_UNAVAILABLE",
                                message="Produit hors stock ou fiche périmée : le gain est calculé quand même."))
        # MOCK[M2 perception] comme dans le notebook : tags météo déduits du type d'article
        item = Item(public_id=p.product_id, namespace=NS_PRODUCT, slot=p.slot, article=p.article, colour=p.colour,
                    usage=p.usage, season=p.season, gender=p.gender, embedding=idx.embeddings[k].astype(float),
                    embedding_space=idx.embedding_space, rain_ok=RAIN_MOCK.get(p.article),
                    warmth=WARMTH_MOCK.get(p.article), source_scope="full_image", classification="recognized",
                    flags=("market_product",))
        return item, lc, notes

    def outfit_gain(self, user_id: UUID, req: OutfitGainRequest) -> OutfitGainResult:
        """Notebook §13 evaluate_candidate() + outfit_gain(), sans purchase_score ni verdict (rôle de P6).

        Pour chaque contexte : n_before = tenues valides de la garde-robe seule ; n_new = tenues valides qui
        contiennent le produit (pièce imposée) ; part = n_new / (n_before + n_new) ; qualité = fraction des
        meilleures tenues actuelles (ou, si le contexte n'en avait aucune, des contextes de référence) que la
        meilleure tenue avec le produit dépasse. gain = moyenne de 0.5*part + 0.5*qualité.
        """
        item, lc, notes = self._product_item(req.candidate_product_id)
        p = self._prepare(user_id, extra=(item,))
        cat, ad = p.catalog, p.adapted
        engine, compat, rules, u = self._engine(user_id, p)
        # OutfitGain est consommé par un autre module : garder ses règles v6
        # et ses scores de référence tant que sa calibration n'a pas été revue.
        # Changement local à cette requête, sans effet sur /m4/outfits/recommend.
        if isinstance(rules, UserContextRules):
            rules.disable_enrichment()
        prod_idx = len(cat) - 1
        contexts = [c.model_dump() for c in req.contexts] if req.contexts else \
            [OutfitContext(**c).model_dump() for c in conf.REFERENCE_CONTEXTS]
        w, _ = variant_weights("+context", engine.cfg)
        top_k = req.top_k

        def totals(ctx, required=None):
            return engine.recommend(u, ctx, required_item=required, top_k=top_k, variant="+context", accessories=False)

        ref_cache: list[float] | None = None

        def ref_scores() -> list[float]:
            nonlocal ref_cache
            if ref_cache is None:
                ref_cache = []
                for c in conf.REFERENCE_CONTEXTS:
                    ref_cache += [o["scores"]["total"] for o in totals(OutfitContext(**c).model_dump())]
            return ref_cache

        per_ctx, parts, unlocks = [], [], []
        try:
            for ctx in contexts:
                n_before = len(engine.prune_candidates(engine.generate_outfit_candidates(u, {"context": ctx}, w)))
                base_scores = [o["scores"]["total"] for o in totals(ctx)]
                ref = [] if base_scores else ref_scores()
                if not rules.item_allowed(cat, prod_idx, ctx):
                    n_new, raw, mean_top, blocked = 0, [], 0.0, True
                else:
                    cons = {"context": ctx, "required_item": prod_idx}
                    n_new = len(engine.prune_candidates(engine.generate_outfit_candidates(u, cons, w)))
                    raw = totals(ctx, prod_idx)
                    mean_top = float(np.mean([o["scores"]["total"] for o in raw])) if raw else 0.0
                    blocked = False
                outfits = [self._outfit(cat, o, r, "+context") for r, o in enumerate(raw, start=1)]
                best = outfits[0].scores.total if outfits else None
                total = n_before + n_new
                share = n_new / total if total else 0.0
                refs = base_scores or ref
                if best is None:
                    quality = 0.0
                elif refs:
                    quality = float(np.mean([best > s for s in refs]))
                else:
                    quality = float(min(1.0, max(0.0, best)))
                parts.append(0.5 * share + 0.5 * quality)
                unlocks.append(n_before == 0 and n_new > 0)
                per_ctx.append(ContextGain(context=OutfitContext(**ctx), n_before=n_before, n_new=n_new, blocked=blocked,
                                           best_score=best, mean_top=mean_top, base_scores=base_scores,
                                           ref_scores=ref, outfits=outfits))
        except CompatContractError as exc:
            raise M4Error(502, exc.code, str(exc)) from exc

        warnings = list(ad.warnings) + notes
        if all(pr.is_mock for pr in lc.index.products):
            warnings.append(Notice(code="CATALOG_MOCK", message=(
                "Produit issu du catalogue de démonstration (mock) : prix, stock et liens ne sont pas réels.")))
        if compat.info.kind == "mock":
            warnings.append(Notice(code="COMPATIBILITY_MOCK", message=(
                "Compatibilité calculée par des règles de remplacement (couleur, usage, saison), "
                "pas par le modèle M3 (mettre M4_COMPAT_PROVIDER=m3).")))
        ds = self._data_sources(compat.info, rules.info)
        ds["catalog"] = _source(lc.index.info)
        return OutfitGainResult(candidate_product_id=item.public_id, gain=float(np.mean(parts)) if parts else 0.0,
                                unlocks_new_context=bool(any(unlocks)), per_context=per_ctx,
                                engine_version=conf.ENGINE_VERSION, compat_model_version=compat.info.version,
                                warnings=warnings, data_sources=ds)


@lru_cache(maxsize=1)
def default_service() -> M4Service:
    """Service configuré par config_m4 (fournisseurs sans état : partagés sans risque entre requêtes)."""
    # Mode application : jamais de profil de goût simulé ni de compatibilité mock.
    # Les mocks restent utilisables pour les tests de parité en injection explicite.
    if (conf.PROFILE_PROVIDER != "p2" or conf.COMPAT_PROVIDER != "m3"
            or conf.CONTEXT_PROVIDER != "rules"):
        raise M4Error(503, "M4_MOCK_CONFIG_FORBIDDEN",
                      "DressMe exige M4_PROFILE_PROVIDER=p2, M4_COMPAT_PROVIDER=m3 et M4_CONTEXT_PROVIDER=rules.")
    return M4Service(
        wardrobe=_pick(WARDROBE_PROVIDERS, "p1", "garde-robe")(),
        profile=_pick(PROFILE_PROVIDERS, conf.PROFILE_PROVIDER, "profil (P2)")(),
        compat_factory=_pick(COMPAT_PROVIDERS, conf.COMPAT_PROVIDER, "compatibilité (M3, P2)"),
        rules_factory=_pick(CONTEXT_PROVIDERS, conf.CONTEXT_PROVIDER, "contexte (P2)"),
    )
