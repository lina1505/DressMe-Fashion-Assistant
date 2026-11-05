"""Service M6A : recherche de produits candidats (notebook §12, retrieve_market_candidates).

Étapes (identiques au notebook) :
1. langue de la requête (FR / AR / EN) ; FR et AR traduits en anglais (opus-mt), stratégie retenue par NB1 ;
2. vecteur de la requête : encodeur texte FashionSigLIP de P1 (``model_adapters.embed_text``) — pas de second modèle ;
3. filtres DÉTERMINISTES (stock, produit périmé, catégorie, budget, genre, utilisable par M4) ;
4. similarité cosinus avec les embeddings produits, Top-K.

M6A ne calcule AUCUN verdict d'achat (P6). Les produits mock n'exposent aucun lien d'achat.
"""
from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from typing import Any, Optional

import numpy as np

from app.contracts.outfit import DataSource, Notice
from app.contracts.product import CandidatesRequest, CandidatesResponse, ProductCandidate
from app.modules.recommendation import config_m4 as conf
from app.modules.recommendation.catalog import EmbeddingSpace
from app.modules.recommendation.colour_query import colour_families, family_of, palette_for
from app.modules.recommendation.ports import ProductRecord, ProviderInfo, QueryEncoder, Translator
from app.modules.recommendation.product_catalog import CatalogUnavailableError, LoadedCatalog, get_catalog

log = logging.getLogger("dressme.m6a")


class M6AError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---------------------------------------------------------------------------
# Langue (notebook §12, detect_lang)
# ---------------------------------------------------------------------------
_AR = re.compile(r"[؀-ۿ]")
_FR_WORDS = {"robe", "chemise", "pantalon", "veste", "manteau", "pull", "chaussures", "baskets", "talons", "noir", "noire",
             "noirs", "blanc", "blanche", "rouge", "bleu", "bleue", "vert", "verte", "gris", "grise", "jupe", "pour", "avec",
             "une", "des", "les", "sac"}


def detect_lang(text: str) -> str:
    if _AR.search(text):
        return "ar"
    t = text.lower()
    if re.search(r"[àâçéèêëîïôûùüÿœ]", t) or any(w in _FR_WORDS for w in re.findall(r"\w+", t)):
        return "fr"
    return "en"


# ---------------------------------------------------------------------------
# Encodeur de requêtes : modèle de P1 (réel)
# ---------------------------------------------------------------------------
class P1TextEncoder:
    """Port QueryEncoder : réutilise le FashionSigLIP déjà chargé par P1 (model_adapters.embed_text)."""

    info = ProviderInfo(name="p1_fashionsiglip_text", kind="real", version="model_adapters.embed_text", owner="P1",
                        note="même modèle et même révision que les embeddings de la garde-robe")

    def encode_text(self, text: str) -> tuple[np.ndarray, EmbeddingSpace]:
        from app.modules.perception import model_adapters
        vec, revision = model_adapters.embed_text(text)
        return np.asarray(vec, dtype=np.float32), EmbeddingSpace(model_adapters.SIGLIP_MODEL, revision, len(vec))


# ---------------------------------------------------------------------------
# Traduction FR / AR -> EN (D5)
# ---------------------------------------------------------------------------
class OpusMtTranslator:
    """opus-mt-{fr,ar}-en (Helsinki-NLP), chargé à la première requête de chaque langue, puis gardé en mémoire."""

    info = ProviderInfo(name="opus_mt_to_en", kind="real", version="Helsinki-NLP/opus-mt-{lang}-en", owner="P5",
                        note="arabe standard testé (NB1) ; darija / arabizi non couverts")

    def __init__(self):
        self._models: dict[str, tuple] = {}
        self._lock = threading.Lock()

    def _load(self, lang: str):
        with self._lock:
            if lang not in self._models:
                from transformers import MarianMTModel, MarianTokenizer
                repo = f"Helsinki-NLP/opus-mt-{lang}-en"
                self._models[lang] = (MarianTokenizer.from_pretrained(repo),
                                      MarianMTModel.from_pretrained(repo).to(conf_device()).eval())
            return self._models[lang]

    def to_english(self, text: str, lang: str) -> str:
        import torch
        tok, mod = self._load(lang)
        with self._lock, torch.no_grad():
            batch = tok([text], return_tensors="pt", padding=True).to(conf_device())
            out = mod.generate(**batch, max_new_tokens=32)
        return tok.batch_decode(out, skip_special_tokens=True)[0].rstrip(".")


def conf_device() -> str:
    from app.core import p1_config
    return p1_config.DEVICE


class NoTranslation:
    info = ProviderInfo(name="no_translation", kind="rules", version="off", owner="P5",
                        note="M6A_TRANSLATION=0 : requêtes FR / AR encodées telles quelles")

    def to_english(self, text: str, lang: str) -> str:
        return text


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
def _source(info: ProviderInfo) -> DataSource:
    return DataSource(kind=info.kind, name=info.name, version=info.version, owner=info.owner, note=info.note)


class M6AService:
    def __init__(self, encoder: QueryEncoder, translator: Translator, catalog_loader=get_catalog,
                 cache_size: int = 2000, rules_factory=None):
        self.encoder, self.translator, self.catalog_loader = encoder, translator, catalog_loader
        self.rules_factory = rules_factory or _default_rules_factory
        self._cache: "OrderedDict[str, tuple[np.ndarray, EmbeddingSpace]]" = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()

    def _catalog(self) -> LoadedCatalog:
        try:
            return self.catalog_loader()
        except CatalogUnavailableError as exc:
            raise M6AError(503, exc.code, f"{exc} : {'; '.join(exc.errors[:3])}") from exc

    def _encode(self, text: str) -> tuple[np.ndarray, EmbeddingSpace]:
        # DRESSME_M6A_SERIALIZED_ENCODER_V1 : proteger toute l'initialisation de
        # FashionSigLIP; les deux recherches simultanees ne chargent plus le
        # modele dans des threads differents (race tqdm / snapshot_download).
        with self._lock:
            hit = self._cache.get(text)
            if hit is not None:
                self._cache.move_to_end(text)
                return hit
            try:
                vec, space = self.encoder.encode_text(text)
            except (RuntimeError, OSError, ValueError, ImportError) as exc:
                log.exception("encodeur de requêtes indisponible")
                raise M6AError(503, "ENCODER_UNAVAILABLE", f"Encodeur FashionSigLIP indisponible : {type(exc).__name__}: {exc}") from exc
            vec = np.asarray(vec, dtype=np.float32)
            self._cache[text] = (vec, space)
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
            return vec, space

    @staticmethod
    def _resolve_category(cat: LoadedCatalog, category: Optional[str]) -> Optional[str]:
        if category is None:
            return None
        known = {s for s in cat.slot.tolist() if s} | set(cat.art.tolist())
        match = {k.casefold(): k for k in known}.get(category.strip().casefold())
        if match is None:
            raise M6AError(422, "UNKNOWN_CATEGORY",
                           f"Catégorie inconnue du catalogue : {category!r} (slot ex. SHOES, ou article ex. Jackets)")
        return match

    def candidates(self, req: CandidatesRequest) -> CandidatesResponse:
        cat = self._catalog()
        category = self._resolve_category(cat, req.category)
        warnings: list[Notice] = []

        lang = req.lang or detect_lang(req.query)
        query_used, translated = req.query, False
        if lang != "en":
            try:
                query_used = self.translator.to_english(req.query, lang)
                translated = query_used != req.query
            except Exception as exc:          # modèle de traduction absent / hors ligne : recherche dégradée, signalée
                log.exception("traduction impossible")
                warnings.append(Notice(code="TRANSLATION_FAILED", message=(
                    f"Traduction {lang}->en impossible ({type(exc).__name__}) : requête encodée telle quelle, "
                    "pertinence probablement réduite.")))
            if isinstance(self.translator, NoTranslation):
                warnings.append(Notice(code="TRANSLATION_DISABLED", message=(
                    "Traduction désactivée (M6A_TRANSLATION=0) : requête non anglaise encodée telle quelle.")))
            if lang == "ar":
                warnings.append(Notice(code="ARABIC_MSA_ONLY", message=(
                    "Arabe standard pris en charge ; darija et arabizi non évalués.")))

        qv, qspace = self._encode(query_used)
        if qspace != cat.index.embedding_space:
            raise M6AError(409, "EMBEDDING_INCOMPATIBLE",
                           f"Requête encodée dans {qspace.model_id}@{qspace.revision} mais catalogue dans "
                           f"{cat.index.embedding_space.model_id}@{cat.index.embedding_space.revision}. "
                           "Fixer P1_SIGLIP_REVISION dans .env sur la révision du catalogue.")

        # Filtres déterministes d'abord, similarité ensuite (notebook retrieve_market_candidates)
        sims = cat.index.embeddings @ qv
        mask = cat.ok.copy()
        if category:
            mask &= (cat.slot == category) | (cat.art == category)
        if req.budget_tnd is not None:
            mask &= cat.price <= req.budget_tnd
        if req.only_usable_by_m4:
            mask &= cat.usable
        if req.gender:
            mask &= (cat.gender == req.gender) | (cat.gender == "Unisex")
        # Couleur : demandée explicitement, ou citée dans la recherche (FR / EN / AR, avant et après traduction).
        if req.colour is not None:
            fam = family_of(req.colour)
            if fam is None:
                raise M6AError(422, "UNKNOWN_COLOUR", f"Couleur inconnue : {req.colour!r} (ex. white, blanc, أبيض)")
            families, colour_source = [fam], "request"
        elif req.colour_from_query:
            families, colour_source = colour_families(req.query, query_used), "query"
        else:
            families, colour_source = [], None
        n_before_colour = int(mask.sum())
        if families:
            palette = palette_for(families)
            mask &= np.isin(_colours(cat), list(palette))
            names = " / ".join(families)
            warnings.append(Notice(code="COLOUR_FILTER", message=(
                f"Couleur {names} : seuls les produits de cette couleur sont affichés"
                + (" (couleur lue dans la recherche)." if colour_source == "query" else "."))))
            if not mask.any() and n_before_colour > 0:
                warnings.append(Notice(code="NO_PRODUCT_IN_COLOUR", message=(
                    f"{n_before_colour} produit(s) correspondent aux autres filtres, mais aucun dans cette couleur.")))
        n_before_context = int(mask.sum())
        if req.context is not None:
            mask &= self._allowed_in_context(cat, req.context.model_dump(), mask)
        sims = np.where(mask, sims, -np.inf)
        top = np.argsort(-sims, kind="stable")[:req.top_k]
        chosen = [int(i) for i in top if np.isfinite(sims[i])]

        products = cat.index.products
        cands = [self._candidate(products[i], float(sims[i]), bool(cat.usable[i])) for i in chosen]
        n_after = int(mask.sum())
        if n_after == 0 and req.context is not None and n_before_context > 0:
            warnings.append(Notice(code="NO_PRODUCT_FOR_CONTEXT", message=(
                f"{n_before_context} produit(s) correspondent à la recherche, mais aucun n'est adapté à ce contexte "
                "(occasion / météo) selon les règles de M4.")))
        elif n_after == 0 and not families:
            warnings.append(Notice(code="NO_PRODUCT_AFTER_FILTERS",
                                   message="Aucun produit disponible ne respecte les filtres (catégorie, budget, genre)."))
        if any(p.is_mock for p in products[:1]):
            warnings.append(Notice(code="CATALOG_MOCK", message=(
                "Catalogue de démonstration : produits d'un dataset public ; prix, boutiques et stock FICTIFS, "
                "aucun lien d'achat. Remplacé par le Product Index de P3.")))
        return CandidatesResponse(
            retrieval_version=conf.M6A_VERSION, query_original=req.query, query_used=query_used, lang_detected=lang,
            translation_applied=translated,
            filters=dict(category=category, budget_tnd=req.budget_tnd, gender=req.gender,
                         only_usable_by_m4=req.only_usable_by_m4, in_stock_only=True,
                         context=req.context.model_dump() if req.context is not None else None,
                         colour=sorted(palette_for(families)) or None, colour_source=colour_source if families else None),
            candidates=cands, n_after_filters=n_after, warnings=warnings,
            data_sources={"catalog": _source(cat.index.info), "query_encoder": _source(self.encoder.info),
                          "translation": _source(self.translator.info)})

    def _allowed_in_context(self, cat: LoadedCatalog, ctx: dict, mask: np.ndarray) -> np.ndarray:
        """Contraintes DURES de M4 (port ContextRules, mock ou P2) appliquées aux produits : un produit proposé
        pour compléter une tenue doit pouvoir y entrer (même règle que OutfitGain ; sinon « Tester » donne 0)."""
        rules = self.rules_factory()
        view = _rules_view(cat)
        out = np.zeros(len(mask), dtype=bool)
        for i in np.flatnonzero(mask & cat.usable):
            out[i] = bool(rules.item_allowed(view, int(i), ctx))
        return out

    @staticmethod
    def _candidate(p: ProductRecord, score: float, usable: bool) -> ProductCandidate:
        return ProductCandidate(
            product_id=p.product_id, title=p.title, brand=p.brand, article=p.article, category_source=p.category_source,
            slot=p.slot, colour=p.colour, usage=p.usage, gender=p.gender, season=p.season, price_tnd=p.price_tnd,
            retailer=p.retailer, in_stock=p.in_stock, stale=p.stale, last_seen=p.last_seen,
            retrieval_score=round(min(1.0, max(-1.0, score)), 4), usable_by_m4=usable, is_mock=p.is_mock,
            purchase_url=None if p.is_mock else p.url, image_url=None if p.is_mock else p.image_url)


def _default_rules_factory():
    """Règles de contexte configurées pour M4 (M4_CONTEXT_PROVIDER : mock, ou le module de P2)."""
    from app.modules.recommendation.m4_service import CONTEXT_PROVIDERS
    return CONTEXT_PROVIDERS[conf.CONTEXT_PROVIDER]()


_COLOURS: dict[int, np.ndarray] = {}


def _colours(cat: LoadedCatalog) -> np.ndarray:
    """Couleur (palette du catalogue) de chaque produit, calculée une fois par catalogue chargé."""
    key = id(cat)
    if key not in _COLOURS:
        _COLOURS.clear()
        _COLOURS[key] = np.array([p.colour for p in cat.index.products], dtype=object)
    return _COLOURS[key]


_RULES_VIEWS: dict[int, Any] = {}


def _rules_view(cat: LoadedCatalog):
    """Vue « catalogue M4 » des produits (mêmes attributs que pour OutfitGain : tags météo par article)."""
    key = id(cat)
    if key not in _RULES_VIEWS:
        from types import SimpleNamespace
        from app.modules.recommendation.taxonomy_m4 import RAIN_MOCK, WARMTH_MOCK
        P = cat.index.products
        _RULES_VIEWS.clear()
        _RULES_VIEWS[key] = SimpleNamespace(
            art=tuple(p.article for p in P), slot=tuple(p.slot for p in P), use=tuple(p.usage for p in P),
            sea=tuple(p.season for p in P), col=tuple(p.colour for p in P), gen=tuple(p.gender for p in P),
            warmth=tuple(WARMTH_MOCK.get(p.article) for p in P), rain_ok=tuple(RAIN_MOCK.get(p.article) for p in P))
    return _RULES_VIEWS[key]


_service_lock = threading.Lock()
_service: Optional[M6AService] = None


def default_service() -> M6AService:
    global _service
    with _service_lock:
        if _service is None:
            _service = M6AService(P1TextEncoder(), OpusMtTranslator() if conf.M6A_TRANSLATION else NoTranslation())
        return _service
