"""M7 — workflow Should I Buy + classement M6B. Appelle les briques existantes : ce n'est pas un second modèle.

    photo/lien + prix -> analyse P1 (si photo) -> features -> purchase_score() -> verdict + raisons + tenues
"""
from __future__ import annotations

import base64
import io
import json
import logging
import threading
import time
import uuid
from collections import deque
from typing import Optional

from app.contracts.purchase import (
    CATEGORIES, Product, PurchaseDecision, ShouldIBuyError, ShouldIBuyResponse, TemporaryCandidate,
)
from app.modules.purchase import link_import
from app.modules.purchase.config import PurchaseConfig, load_config
from app.modules.purchase.provider import RealProvider, RepoBackends
from app.modules.purchase.scoring import FeatureProvider, load_active_scorer, purchase_score, rank_products

log = logging.getLogger("dressme.p6")
MAX_IMAGE_BYTES = 10 * 1024 * 1024

_cfg: Optional[PurchaseConfig] = None
_scorer = None
_link_hits: dict[str, deque] = {}                 # anti-abus : le serveur ouvre des URL à la demande de l'utilisateur
_link_lock = threading.Lock()


def get_runtime():
    """Config + scorer chargés une fois (poids exportés ; pas de réentraînement à la requête)."""
    global _cfg, _scorer
    if _cfg is None:
        _cfg = load_config()
        _scorer = load_active_scorer(_cfg)
        log.info(json.dumps({"module": "purchase", "event": "loaded", "scorer": _scorer.name, "version": _scorer.version}))
    return _cfg, _scorer


def _log(**kw):
    log.info(json.dumps(kw))


def _build_provider(user_id: str, provider: Optional[FeatureProvider], cfg: PurchaseConfig) -> FeatureProvider:
    return provider or RealProvider(user_id, cfg)


def _rate_limit(user_id: str, cfg: PurchaseConfig) -> None:
    now = time.monotonic()
    with _link_lock:
        q = _link_hits.setdefault(user_id, deque())
        while q and now - q[0] > cfg.link_rate_window_s:
            q.popleft()
        if len(q) >= cfg.link_rate_limit:
            raise ShouldIBuyError("rate_limited", "Too many links in a short time. Please wait a few minutes and try again.")
        q.append(now)


def _thumbnail(data: bytes, fallback: str) -> str:
    """Miniature JPEG inline (data URL) : le navigateur n'appelle jamais le site tiers. Repli : l'URL distante."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((320, 320))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return fallback


def _photo_candidate(shot, price_tnd: float, **extra) -> TemporaryCandidate:
    return TemporaryCandidate(candidate_id=f"tmp-{uuid.uuid4().hex[:8]}", category=shot.category, colors=shot.colors,
                              price_tnd=price_tnd, confidence=min(1.0, max(0.0, shot.confidence)),
                              embedding=[float(x) for x in shot.embedding], analysis=shot.analysis, **extra)


def _link_candidate(user_id: str, url: str, price_tnd: Optional[float], cfg: PurchaseConfig, backends: RepoBackends,
                    importer) -> TemporaryCandidate:
    """Lien produit -> TemporaryCandidate (même objet que la photo). Rien n'est enregistré."""
    _rate_limit(user_id, cfg)
    page = importer.fetch_product_page(url, fx=cfg.fx_to_tnd)
    _log(module="link_import", host=page.host, has_price=page.price is not None, currency=page.currency, images=len(page.image_urls))
    price = price_tnd or page.price_tnd                                       # prix saisi par l'utilisateur > prix de la page
    if price is None:
        shown = f"{page.price:g} {page.currency}" if page.price and page.currency else None
        raise ShouldIBuyError(
            "price_required",
            (f"This page shows {shown}, and no exchange rate is configured: enter the price in TND." if shown
             else "We found the product but not its price: enter the price in TND."),
            {"extracted": page.public()})
    hint = importer.guess_slot(f"{page.title} {page.category_text}")
    if hint == "ACCESSORY":
        raise ShouldIBuyError("unsupported_category", "this kind of item is not supported by Should I Buy yet")

    usable = fallback = None                                                  # 1re image dont la catégorie colle au titre
    seen_unsupported = False
    for img_url in page.image_urls[:cfg.link_max_images]:
        data = importer.fetch_image(img_url, referer=page.url)
        if not data:
            continue
        try:
            shot = backends.analyze_photo(data)
        except ShouldIBuyError:
            raise
        except Exception as e:
            log.info("link image not analysable: %s", type(e).__name__)
            continue
        if shot.category not in CATEGORIES:
            seen_unsupported = True
            continue
        if hint is None or shot.category == hint:
            usable = (data, shot, img_url)
            break
        fallback = fallback or (data, shot, img_url)
    mismatch = usable is None and fallback is not None
    chosen = usable or fallback
    if chosen is None:
        if seen_unsupported:
            raise ShouldIBuyError("unsupported_category", "this kind of item is not supported by Should I Buy yet")
        raise ShouldIBuyError("link_image_unusable", "We could not use the pictures on this page. Upload a photo of the piece instead.")
    data, shot, img_url = chosen
    if mismatch:                                                              # titre et image se contredisent : verdict plafonné
        _log(module="link_import", event="category_mismatch", hint=hint, analysed=shot.category)
        shot.confidence = min(shot.confidence, cfg.min_photo_confidence * 0.9)
    return _photo_candidate(shot, price, source="link", title=page.title, brand=page.brand, url=page.url,
                            image_url=_thumbnail(data, img_url), availability=page.availability, price_note=page.price_note
                            if not price_tnd else "Price entered by you.")


def should_i_buy(user_id: str, *, product_id: Optional[str] = None, image: Optional[bytes] = None,
                 url: Optional[str] = None, price_tnd: Optional[float] = None, provider: Optional[FeatureProvider] = None,
                 backends: Optional[RepoBackends] = None, importer=None) -> ShouldIBuyResponse:
    cfg, scorer = get_runtime()
    rid, t0, err = uuid.uuid4().hex[:12], time.perf_counter(), None
    try:
        if sum(x is not None for x in (product_id, image, url)) != 1:
            raise ShouldIBuyError("bad_request", "provide exactly one of product_id, image or url")
        prov = provider or RealProvider(user_id, cfg, backends)
        if product_id is not None:                                               # --- chemin catalogue
            cand = prov.get_product(product_id)
            if cand is None:
                raise ShouldIBuyError("unknown_product", f"product '{product_id}' not found")
            path = "catalog"
            if price_tnd is not None:                                            # prix vu en magasin
                cand = cand.model_copy(update={"price_tnd": price_tnd})
        elif url is not None:                                                    # --- chemin lien web
            cand = _link_candidate(user_id, url, price_tnd, cfg, backends or RepoBackends(), importer or link_import)
            path = "link"
        else:                                                                    # --- chemin photo
            if price_tnd is None:
                raise ShouldIBuyError("price_required", "a price (TND) is required for a photo")
            if len(image) > MAX_IMAGE_BYTES:
                raise ShouldIBuyError("image_too_large", "image exceeds 10 MB")
            try:
                shot = (backends or RepoBackends()).analyze_photo(image)         # P1, sans persistance
            except ShouldIBuyError:
                raise
            except Exception as e:
                raise ShouldIBuyError("bad_image", f"image could not be analysed: {type(e).__name__}")
            if shot.category not in CATEGORIES:
                raise ShouldIBuyError("unsupported_category", "this kind of item is not supported by Should I Buy yet")
            cand = _photo_candidate(shot, price_tnd)
            path = "photo"
        decision = purchase_score(user_id, cand, prov, cfg, scorer)
        resp = ShouldIBuyResponse(request_id=rid, path=path, decision=decision, candidate=cand,
                                  latency_ms=(time.perf_counter() - t0) * 1000)
        if not getattr(cand, "availability", True):
            resp.decision.reasons.append("Heads-up: this product is currently marked unavailable online.")
        return resp
    except ShouldIBuyError as e:
        err = e.code
        raise
    except Exception as e:                                                       # panne d'un service amont
        err = f"backend_unavailable:{type(e).__name__}"
        log.exception("should_i_buy failed")
        raise ShouldIBuyError("backend_unavailable", "a required service is temporarily unavailable") from e
    finally:
        _log(request_id=rid, module="should_i_buy", model_version=getattr(scorer, "version", None),
             latency_ms=round((time.perf_counter() - t0) * 1000, 2), error=err)


def rank(user_id: str, product_ids: Optional[list[str]], top_k: int, *,
         provider: Optional[FeatureProvider] = None, backends: Optional[RepoBackends] = None) -> list[PurchaseDecision]:
    cfg, scorer = get_runtime()
    t0, err = time.perf_counter(), None
    try:
        prov = provider or RealProvider(user_id, cfg, backends)
        if product_ids:
            pool = [prov.get_product(i) for i in dict.fromkeys(product_ids)]
            if any(p is None for p in pool):
                raise ShouldIBuyError("unknown_product", "one or more product_ids not found")
        else:
            pool = [p for p in (backends or RepoBackends()).catalog_pool(500) if p.availability]
            # pré-filtre peu coûteux (StyleFit seul) : le score complet n'est calculé que sur les meilleurs
            if len(pool) > cfg.rank_pool_max:
                pool = sorted(pool, key=lambda p: -prov.style_fit(user_id, p))[: cfg.rank_pool_max]
        return rank_products(user_id, pool, prov, cfg, scorer, top_k=top_k)
    except ShouldIBuyError as e:
        err = e.code
        raise
    except Exception as e:
        err = f"backend_unavailable:{type(e).__name__}"
        log.exception("rank failed")
        raise ShouldIBuyError("backend_unavailable", "a required service is temporarily unavailable") from e
    finally:
        _log(request_id=uuid.uuid4().hex[:12], module="rank_products", model_version=getattr(scorer, "version", None),
             latency_ms=round((time.perf_counter() - t0) * 1000, 2), error=err)
