"""Le SEUL fichier de l'assistant qui touche au reste du dépôt (comme `RepoBackends` pour P6).

Un `RealBackends` = UN utilisateur authentifié (construit par requête, `user_id` vient de `require_user`, jamais d'un
argument d'outil). Les tools de l'agent ne parlent qu'à l'interface `Backends` ; les tests la remplacent par un faux.

Comment chaque brique est jointe
--------------------------------
  P6  Should I Buy ....... `app.modules.purchase.service.should_i_buy` (aucun verdict n'est calculé ici)
  P1  Closet ............. `app.db.wardrobe_repository.list_items` (même appel que P6 : étiquettes seulement)
  P2  quiz / budget ...... `app.services.personalization_service` (get_profile / get_budget, comme P6)
  M4  tenues ............. POST /m4/outfits/recommend   ┐
  M5  gaps + coverage .... GET  /gaps                   ├ appelés EN MÉMOIRE par leur contrat HTTP documenté dans le
  M6A catalogue .......... POST /m6a/candidates         ┘ guide, avec le cookie de l'utilisateur (voir `_api`)

Pourquoi l'API interne pour M4/M5/M6A : le guide documente leurs corps de requête/réponse, mais je n'ai pas vu les
noms de fonctions de leurs services. Passer par la route évite de deviner ces noms et applique la même authentification
et la même isolation par compte que le navigateur. Si vous préférez des appels Python directs, seules les trois
méthodes `recommend_outfits`, `wardrobe_gaps` et `search_market` sont à réécrire (5 lignes chacune).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import re
from datetime import date
from typing import Any, Optional, Protocol
from uuid import UUID

from app.contracts.purchase import ShouldIBuyError, ShouldIBuyResponse, cand_id
from app.modules.assistant.config import AssistantConfig
from app.modules.purchase import service as p6_service
from app.modules.purchase.provider import ClosetItem, RealProvider, RepoBackends
from app.modules.purchase.taxonomy import to_slot

log = logging.getLogger("dressme.assistant")


class BackendError(RuntimeError):
    """Un service amont a échoué. Le message est sans danger pour le LLM (pas de détails internes)."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


# =============================================================== interface
class Backends(Protocol):
    def closet(self) -> list[ClosetItem]: ...
    def style_summary(self) -> dict: ...
    def budget(self) -> dict: ...
    def context(self, occasion: Optional[str], weather: Optional[str], season: Optional[str]) -> dict: ...
    def search_market(self, query: str, category: Optional[str], max_price_tnd: Optional[float],
                      color: Optional[str], top_k: int) -> dict: ...
    def cheapest(self, category: Optional[str]) -> Optional[float]: ...
    def evaluate(self, product_ids: list[str]) -> dict: ...                 # {"scores": [...], "skipped": [...]}
    def check_photo(self, image: bytes, price_tnd: float) -> dict: ...
    def check_link(self, url: str, price_tnd: Optional[float]) -> dict: ...
    def recommend_outfits(self, occasion: Optional[str], temp_c: float, precip_mm: float, top_k: int) -> dict: ...
    def wardrobe_gaps(self, budget_tnd: Optional[float]) -> dict: ...
    def outfits_with_product(self, product_id: str, occasion: Optional[str], temp_c: float, precip_mm: float, top_k: int) -> dict: ...


# =============================================================== petits utilitaires purs
def _as_dict(x: Any) -> dict:
    if x is None:
        return {}
    if isinstance(x, dict):
        return x
    for attr in ("model_dump", "dict"):
        if hasattr(x, attr):
            return getattr(x, attr)()
    return dict(getattr(x, "__dict__", {}))


def _g(d: dict, *names: str, default=None):
    for n in names:
        v = d.get(n)
        if v not in (None, ""):
            return v
    return default


def _find_list(data: Any, keys: tuple[str, ...]) -> Optional[list]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
    return None


def _float(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ P6 -> dict « de l'agent »
def score_dict(resp: ShouldIBuyResponse) -> dict:
    """Décision P6 -> dict utilisé par l'agent. Les clés SANS underscore sont visibles du LLM ; `_ui` et `compat_outfits`
    ne le sont jamais (ils servent aux cartes). Aucune valeur n'est recalculée : tout vient de `resp`."""
    d, c = resp.decision, resp.candidate
    f = d.features
    is_tmp = not hasattr(c, "product_id")
    title = (getattr(c, "title", "") or ("the piece in your photo" if is_tmp else cand_id(c)))
    return {
        "real_id": cand_id(c),
        "title": title,
        "category": str(c.category).lower(),
        "price_tnd": float(c.price_tnd),
        "score": round(float(d.score), 3),
        "score_pct": int(round(d.score * 100)),
        "verdict": d.verdict,
        "reasons": list(d.reasons),
        "rules_triggered": list(d.rules_triggered),
        "degraded_signals": list(d.degraded_signals),
        "features": {
            "style_fit_pct": int(round(f.style_fit * 100)), "outfit_value_pct": int(round(f.outfit_gain * 100)),
            "similarity_to_closet_pct": int(round(f.redundancy * 100)), "near_duplicate": bool(f.near_duplicate),
        },
        "path": resp.path,
        "n_outfits": len(d.compatible_outfits),
        "compat_outfits": [{"outfit_id": o.outfit_id, "item_ids": list(o.item_ids), "score": float(o.score),
                            "template": (o.evidence[0] if o.evidence else None)} for o in d.compatible_outfits],
        "_ui": {"image_url": getattr(c, "image_url", "") or "", "url": getattr(c, "url", "") or "",
                "brand": getattr(c, "brand", "") or "", "availability": bool(getattr(c, "availability", True)),
                "price_note": getattr(c, "price_note", None), "model_version": d.model_version},
    }


# ------------------------------------------------------------------ M6A : réponse -> produits
def _market_row(p: dict) -> Optional[dict]:
    pid = _g(p, "product_id", "id")
    price = _float(_g(p, "price_tnd", "price"))
    if pid is None or price is None or price <= 0:
        return None
    raw_cat = _g(p, "category", "slot", default="")
    slot = to_slot(raw_cat)
    colour = _g(p, "colour", "color")
    if isinstance(colour, list):
        colour = colour[0] if colour else None
    in_stock = p.get("in_stock", p.get("availability", True))
    return {"product_id": str(pid), "title": str(_g(p, "title", "name", "article", default=pid)),
            "brand": str(_g(p, "brand", "seller", "retailer", "shop", "vendor", default="")),
            "price_tnd": price, "category": (slot or str(raw_cat)).lower(), "color": str(colour).lower() if colour else None,
            "url": str(_g(p, "purchase_url", "url", default="")), "image_url": str(_g(p, "image_url", "image", default="")),
            "availability": bool(in_stock) and not bool(p.get("stale", False))}


def parse_market_products(data: Any) -> Optional[list[dict]]:
    """Réponse de POST /m6a/candidates -> produits. None = forme inconnue (l'appelant bascule sur la recherche lexicale)."""
    rows = _find_list(data, ("candidates", "products", "items", "results"))
    if rows is None:
        return None
    out = []
    for r in rows:
        r = _as_dict(r)
        p = _as_dict(r.get("product")) if isinstance(r.get("product"), dict) else r
        row = _market_row(p)
        if row and row["availability"]:
            out.append(row)
    return out


# ------------------------------------------------------------------ catalogue : recherche lexicale (repli)
_STOP = {"a", "an", "the", "for", "and", "or", "with", "my", "me", "to", "of", "in", "on", "find", "show", "need", "looking", "look",
         "buy", "want", "some", "pair", "under", "tnd", "dt", "i", "please", "something", "goes", "go", "wardrobe",
         *("wedding", "work", "party", "sport", "casual", "top", "bottom", "shoes", "dress", "outerwear")}


def _record_row(p: Any) -> Optional[dict]:
    d = {k: getattr(p, k, None) for k in ("product_id", "title", "name", "brand", "seller", "retailer", "shop", "price_tnd", "price",
                                            "slot", "category", "colour", "color", "purchase_url", "url", "image_url", "in_stock", "stale")}
    d = {k: v for k, v in d.items() if v is not None}
    d["availability"] = d.get("in_stock", True)
    row = _market_row(d)
    return row


def lexical_search(products, query: str, slot: Optional[str], max_price: Optional[float], color: Optional[str], top_k: int) -> list[dict]:
    """Repli sans embeddings : recouvrement de mots entre la requête (normalisée FR/AR) et titre+couleur+catégorie.
    Toujours filtré par catégorie, prix et stock. Les ex æquo se départagent par le prix croissant."""
    from app.modules.assistant.nlu import normalize_query
    toks = [t for t in re.findall(r"\w+", normalize_query(query)) if t not in _STOP and len(t) > 1]
    scored = []
    for p in products:
        row = _record_row(p)
        if row is None or not row["availability"]:
            continue
        if slot and to_slot(row["category"]) != slot:
            continue
        if max_price is not None and row["price_tnd"] > max_price:
            continue
        hay = set(re.findall(r"\w+", f"{row['title']} {row['brand']} {row['color'] or ''} {row['category']}".lower()))
        hits = sum(t in hay for t in toks)
        if color and (row["color"] == color.lower() or color.lower() in hay):
            hits += 1
        elif color and toks == []:
            continue
        if toks and hits == 0:
            continue
        scored.append((-(hits / (len(toks) or 1)), row["price_tnd"], row))
    scored.sort(key=lambda s: (s[0], s[1]))
    return [r for _, _, r in scored[:top_k]]


# ------------------------------------------------------------------ M4 : réponse -> tenues
M4_OCCASION = {"work": "work", "casual": "casual", "sport": "sport", "party": "party", "wedding": "party"}   # M4 n'a pas « wedding »


def parse_outfits(data: Any) -> dict:
    rows = _find_list(data, ("outfits", "recommendations", "results", "items")) or []
    diag = _as_dict(data.get("diagnosis")) if isinstance(data, dict) else {}
    outfits = []
    for o in rows:
        o = _as_dict(o)
        ids = [str(i) for i in (str(_g(_as_dict(it), "item_id", "id", default="")) for it in (o.get("items") or [])) if i]
        acc = [str(i) for i in (str(_g(_as_dict(it), "item_id", "id", default="")) for it in (o.get("accessories") or [])) if i]
        if not ids:
            continue
        score = _float(_as_dict(o.get("scores")).get("total"))
        outfits.append({"item_ids": ids, "accessory_ids": acc, "score": min(1.0, max(0.0, score if score is not None else 0.0)),
                        "template": o.get("template")})
    missing = []
    for m in diag.get("missing_slots") or diag.get("missing") or []:
        missing.append(str(_g(m, "slot", "category", "name", default="")) if isinstance(m, dict) else str(m))
    return {"outfits": outfits, "ok": diag.get("ok"), "missing_slots": [m for m in missing if m]}


# ------------------------------------------------------------------ M5 : réponse -> gaps + coverage
def _notice_text(n: Any) -> str:
    n = _as_dict(n)
    text = _g(n, "message", "text", "description", "detail", "reason", "title", "label")
    return str(text) if text else " ".join(str(n[k]) for k in ("code", "category", "kind", "slot") if n.get(k))


_COVER_SLOT = (("top", r"\b(tops?|shirts?|tees?|haut|hauts)\b"), ("bottom", r"\b(bottoms?|pants|trousers?|jeans|pantalons?|bas)\b"),
               ("shoes", r"\b(shoes?|footwear|chaussures?)\b"), ("outerwear", r"\b(jackets?|coats?|outerwear|veste|manteau)\b"),
               ("dress", r"\b(dress(es)?|robes?)\b"))


def parse_gaps(data: Any) -> dict:
    d = _as_dict(data)
    isolated, suggestions = [], []
    for g in d.get("gaps") or []:
        g = _as_dict(g)
        iid = _g(g, "item_id", "id")
        if iid:
            isolated.append({"item_id": str(iid), "reason": str(_g(g, "reason", "message", default=""))})
        for s in (g.get("suggestions") or g.get("products") or []):
            row = _market_row(_as_dict(s.get("product") if isinstance(s, dict) and isinstance(s.get("product"), dict) else s))
            if row:
                suggestions.append(row)
    coverage = [t for t in (_notice_text(n) for n in d.get("wardrobe_coverage") or []) if t]
    cats = []
    for text in coverage:
        for cat, rx in _COVER_SLOT:
            if re.search(rx, text.lower()) and cat not in cats:
                cats.append(cat)
    return {"isolated": isolated, "coverage": coverage, "suggested_categories": cats, "suggestions": suggestions}


# ------------------------------------------------------------------ contexte (saison -> température estimée)
_SEASON_TEMP = {"winter": 11, "spring": 19, "summer": 32, "autumn": 22}


def estimate_context(city: str, occasion: Optional[str] = None, weather: Optional[str] = None,
                     season: Optional[str] = None, today: Optional[date] = None) -> dict:
    """Température SAISONNIÈRE ESTIMÉE (pas la météo en direct) : M4 attend `temp_c` et `precip_mm`."""
    m = (today or date.today()).month
    if season not in _SEASON_TEMP:
        season = "winter" if m in (12, 1, 2) else "spring" if m in (3, 4, 5) else "summer" if m in (6, 7, 8) else "autumn"
    return {"city": city, "season": season, "temp_c": _SEASON_TEMP[season], "precip_mm": 6.0 if weather == "rainy" else 0.0,
            "rainy": weather == "rainy", "occasion": occasion, "source": "seasonal_estimate"}


# =============================================================== implémentation réelle
class RealBackends:
    def __init__(self, user_id: str, *, app, loop: asyncio.AbstractEventLoop, cfg: AssistantConfig,
                 forward_headers: Optional[dict] = None, repo: Optional[RepoBackends] = None):
        self.user_id = str(user_id)
        self._app, self._loop, self.cfg = app, loop, cfg
        self._headers = {k: v for k, v in (forward_headers or {}).items() if v}          # cookie de session (+ en-tête dev)
        self._repo = repo or RepoBackends()
        self._closet_cache: Optional[list[ClosetItem]] = None

    # -------------------------------------------------------------- API interne (M4 / M5 / M6A)
    def _api(self, method: str, path: str, *, json: Any = None, params: Optional[dict] = None) -> Any:
        """Appelle une route de l'application elle-même, en mémoire (pas de port, pas de réseau), avec le cookie de
        l'utilisateur : `require_user` y retrouve le MÊME compte. Peut être appelée depuis n'importe quel thread :
        la requête s'exécute sur la boucle d'événements du serveur, que la route de chat a libérée (run_in_threadpool)."""
        try:
            import httpx
        except ImportError as e:                                                     # pragma: no cover
            raise BackendError("httpx is required (pip install httpx)") from e
        timeout = self.cfg.internal_api_timeout_s

        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self._app), base_url="http://assistant.internal",
                                         headers=self._headers, timeout=timeout) as client:
                return await client.request(method, path, json=json, params=params)

        fut = asyncio.run_coroutine_threadsafe(go(), self._loop)
        try:
            r = fut.result(timeout=timeout + 5)
        except concurrent.futures.TimeoutError:
            fut.cancel()
            raise BackendError(f"{path} timed out")
        except Exception as e:
            raise BackendError(f"{path} failed ({type(e).__name__})") from e
        if r.status_code >= 400:
            log.warning("internal API %s %s -> HTTP %s: %s", method, path, r.status_code, r.text[:300])
            raise BackendError(f"{path} returned HTTP {r.status_code}", status=r.status_code)
        try:
            return r.json()
        except ValueError:
            raise BackendError(f"{path} returned a non-JSON answer")

    # -------------------------------------------------------------- P1 : closet (étiquettes seulement)
    def closet(self) -> list[ClosetItem]:
        """Pièces du compte avec une étiquette lisible (« black jacket »). Pas de vecteurs : l'agent ne voit jamais d'images."""
        if self._closet_cache is None:
            from app.db import wardrobe_repository as repo
            uid, items, offset = UUID(self.user_id), [], 0
            while True:
                page = repo.list_items(uid, limit=100, offset=offset)
                if not page:
                    break
                for it in page:
                    attrs = getattr(it, "attributes", None)
                    items.append(ClosetItem(item_id=str(it.item_id), category=to_slot(getattr(it, "category", None)) or "ACCESSORY",
                                            raw_category=str(getattr(it, "category", "")), color=getattr(attrs, "primary_color", None),
                                            needs_review=bool(getattr(it, "needs_review", False))))
                if len(page) < 100:
                    break
                offset += 100
            self._closet_cache = items
        return self._closet_cache

    # -------------------------------------------------------------- P2
    def style_summary(self) -> dict:
        from app.services import personalization_service as p2
        prof = _as_dict(p2.get_profile(UUID(self.user_id)))                          # le taste_vector ne sort JAMAIS d'ici
        quiz = _as_dict(prof.get("quiz") or prof.get("answers"))
        styles = prof.get("favorite_styles") or quiz.get("favorite_styles") or []
        return {"quiz_done": prof.get("vector_status") == "ready" or bool(styles), "styles": [str(s) for s in styles][:7]}

    def budget(self) -> dict:
        from app.services import personalization_service as p2
        remaining = self._repo.remaining_budget(self.user_id)                         # même valeur que la porte budgétaire de P6
        if remaining is None:
            return {"declared": False}
        raw = _as_dict(p2.get_budget(UUID(self.user_id)))
        total = next((float(raw[k]) for k in ("monthly_budget_tnd", "budget_tnd", "amount_tnd") if raw.get(k) is not None), None)
        out = {"declared": True, "remaining_tnd": round(float(remaining), 2)}
        if total is not None:
            out.update(budget_tnd=round(total, 2), spent_tnd=round(total - float(remaining), 2))
        return out

    def context(self, occasion, weather, season) -> dict:
        return estimate_context(self.cfg.default_city, occasion, weather, season)

    # -------------------------------------------------------------- M6A (+ repli lexical sur le catalogue de P6)
    def search_market(self, query, category, max_price_tnd, color, top_k) -> dict:
        slot = to_slot(category) if category else None
        body: dict = {"query": query, "top_k": top_k}
        if slot:
            body["category"] = slot
        if max_price_tnd is not None:
            body["budget_tnd"] = float(max_price_tnd)
        if color:
            body["color"] = color
        products, mode = None, "m6a"
        try:
            products = parse_market_products(self._api("POST", "/m6a/candidates", json=body))
            if products is None:
                log.warning("M6A answer shape not recognised -> lexical fallback")
        except BackendError as e:
            log.warning("M6A search failed (%s) -> lexical fallback", e)
        if products is None:
            mode = "lexical"
            products = lexical_search(RepoBackends._index().products, query, slot, max_price_tnd, color, top_k)
        return {"products": products[:top_k], "mode": mode}

    def cheapest(self, category) -> Optional[float]:
        slot = to_slot(category) if category else None
        prices = [r["price_tnd"] for r in (_record_row(p) for p in RepoBackends._index().products)
                  if r and r["availability"] and (slot is None or to_slot(r["category"]) == slot)]
        return min(prices) if prices else None

    # -------------------------------------------------------------- P6 : LES SEULS verdicts
    def evaluate(self, product_ids: list[str]) -> dict:
        """Verdict P6 de produits du catalogue. Un provider partagé = un seul chargement du compte (closet, quiz, budget) ;
        les appels P6 (donc M4) tournent en parallèle. Un produit refusé par P6 va dans `skipped`, il ne casse pas le lot."""
        cfg, _ = p6_service.get_runtime()
        prov = RealProvider(self.user_id, cfg, self._repo)
        prov.get_wardrobe(self.user_id)                                              # snapshot AVANT les threads

        def one(pid: str):
            try:
                return score_dict(p6_service.should_i_buy(self.user_id, product_id=pid, provider=prov, backends=self._repo)), None
            except ShouldIBuyError as e:
                return None, {"real_id": pid, "code": e.code, "reason": e.message}

        with concurrent.futures.ThreadPoolExecutor(max(1, self.cfg.evaluate_workers)) as ex:
            res = list(ex.map(one, product_ids))
        return {"scores": [s for s, _ in res if s], "skipped": [k for _, k in res if k]}

    def check_photo(self, image: bytes, price_tnd: float) -> dict:
        return score_dict(p6_service.should_i_buy(self.user_id, image=image, price_tnd=price_tnd, backends=self._repo))

    def check_link(self, url: str, price_tnd: Optional[float]) -> dict:
        return score_dict(p6_service.should_i_buy(self.user_id, url=url, price_tnd=price_tnd, backends=self._repo))

    # -------------------------------------------------------------- M4 : tenues du Closet
    def recommend_outfits(self, occasion, temp_c, precip_mm, top_k) -> dict:
        ctx = {"temp_c": temp_c, "precip_mm": precip_mm}
        if occasion in M4_OCCASION:
            ctx["occasion"] = M4_OCCASION[occasion]
        out = parse_outfits(self._api("POST", "/m4/outfits/recommend",
                                      json={"top_k": top_k, "include_accessories": False, "context": ctx}))
        out["m4_occasion"] = ctx.get("occasion")
        return out

    # -------------------------------------------------------------- P5 (OutfitGain) : tenues avec UN produit du catalogue, pour UNE occasion
    def outfits_with_product(self, product_id, occasion, temp_c, precip_mm, top_k) -> dict:
        """compute_outfit_potential(user_id, product_id, contexts=[...]) : documenté dans le guide P5->P6 (§1.3). Contrairement aux tenues
        de `should_i_buy` (contextes de référence), celles-ci sont calculées POUR l'occasion demandée. `user_id` vient de la session.
        Lève BackendError si P5 est indisponible : l'appelant le dit à l'utilisatrice, il ne se rabat pas en silence."""
        ctx = {"temp_c": temp_c, "precip_mm": precip_mm}
        if occasion in M4_OCCASION:
            ctx["occasion"] = M4_OCCASION[occasion]
        try:
            from app.modules.recommendation.tools import compute_outfit_potential
        except ImportError as e:                                                     # pragma: no cover
            raise BackendError("the outfit-potential service (P5) is not importable") from e
        try:
            gain = compute_outfit_potential(self.user_id, product_id, contexts=[ctx], top_k=max(1, min(10, int(top_k))))
        except Exception as e:                                                       # P5ToolError(code, message, status) ou autre
            code = getattr(e, "code", "")
            if code in ("PRODUCT_NOT_USABLE_BY_M4", "PRODUCT_NOT_FOUND"):
                return {"outfits": [], "blocked": False, "reason": str(getattr(e, "message", e)), "unusable": True}
            raise BackendError(f"{code or type(e).__name__}: {getattr(e, 'message', e)}") from e
        g = _as_dict(gain)
        pcs = g.get("per_context") or []
        pc = _as_dict(pcs[0]) if pcs else {}
        outs = parse_outfits({"outfits": [_as_dict(o) for o in (pc.get("outfits") or [])]})
        return {"outfits": outs["outfits"], "blocked": bool(pc.get("blocked")), "reason": "blocked in this context (weather or occasion)" if pc.get("blocked") else "",
                "unusable": False, "m4_occasion": ctx.get("occasion")}

    # -------------------------------------------------------------- M5 : pièces isolées + couverture
    def wardrobe_gaps(self, budget_tnd) -> dict:
        params = {"budget_tnd": budget_tnd} if budget_tnd else None
        return parse_gaps(self._api("GET", "/gaps", params=params))
