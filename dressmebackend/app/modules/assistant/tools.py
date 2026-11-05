"""Outils de l'agent : schémas, registre de contraintes (« ledger »), ToolBox, vérification de la réponse finale.

Le LLM choisit les outils ; le CODE valide, borne, exécute et vérifie. Repris du notebook (§C-D) avec ces changements :
  * plus de mocks : chaque outil appelle l'interface `Backends` (P6 / P2 / M4 / M5 / M6A / P1) ;
  * AUCUN calcul de score ici : tout verdict vient de P6 (`evaluate_candidates`, `check_photo`, `check_link`) ;
  * identifiants courts pour le LLM (`P001`, `O1`) : il ne voit jamais d'UUID, d'`item_id` ni d'id de catalogue brut ;
  * `user_id` n'est un argument d'AUCUN outil (il est lié au `Backends` de la requête) ;
  * `check_link` n'ouvre qu'une URL écrite par l'utilisateur ; `check_photo` n'accepte qu'un prix écrit par lui.
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from collections import Counter
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.contracts.purchase import ShouldIBuyError
from app.modules.assistant.backends import Backends, BackendError
from app.modules.assistant.config import AssistantConfig
from app.modules.assistant.nlu import Intent, extract_urls

log = logging.getLogger("dressme.assistant")

Category = Literal["top", "bottom", "shoes", "dress", "outerwear", "accessory"]
Occasion = Literal["wedding", "work", "party", "sport", "casual"]


class ToolError(Exception):
    """Erreur lisible par le modèle : elle dit ce qui a échoué et ce qu'il peut faire ensuite."""


# =============================================================== schémas d'arguments (générés par Pydantic)
class SearchArgs(BaseModel):
    query: str = Field(description="Short English phrase, e.g. 'linen dress' or 'leather loafers'.")
    category: Optional[Category] = Field(default=None, description="Product category filter.")
    color: Optional[str] = Field(default=None, description="Color filter (soft).")
    occasion: Optional[Occasion] = Field(default=None, description="Occasion (soft hint added to the search text).")
    max_price_tnd: Optional[float] = Field(default=None, description="Price ceiling in TND. Code clamps it to the user's hard budget.")


class EvaluateArgs(BaseModel):
    product_ids: list[str] = Field(min_length=1, max_length=10, description="Ids (like P001) returned by search_products.")


class BundleArgs(BaseModel):
    product_ids: list[str] = Field(min_length=1, max_length=10, description="Ids already scored by evaluate_candidates.")
    budget_tnd: Optional[float] = Field(default=None, description="Optional smaller budget; never larger than the hard cap.")


class GapsArgs(BaseModel):
    occasion: Optional[Occasion] = Field(default=None, description="Also check whether the closet can make an outfit for this occasion.")


class OutfitsArgs(BaseModel):
    required_product_id: Optional[str] = Field(default=None, description="A product id (like P001) from search_products that every outfit must include.")
    occasion: Optional[Occasion] = None
    n: Optional[int] = Field(default=None, ge=1, le=5, description="How many outfits.")


class NoArgs(BaseModel):
    pass


class CheckPhotoArgs(BaseModel):
    price_tnd: float = Field(gt=0, description="The price in TND that the user WROTE in their messages. Never guess it.")


class CheckLinkArgs(BaseModel):
    url: str = Field(min_length=8, max_length=2048, description="A product link that the user pasted, copied exactly.")
    price_tnd: Optional[float] = Field(default=None, gt=0, description="Only if the user wrote a price in TND.")


class AskArgs(BaseModel):
    question: str = Field(min_length=3, description="ONE short clarifying question, in the user's language.")


class FinalArgs(BaseModel):
    message: str = Field(min_length=3, description="Answer for the user in their language. Use only numbers returned by tools. Never print ids.")
    product_ids: list[str] = Field(default_factory=list, description="Recommended or judged product ids (must have been scored). Empty if nothing fits.")
    outfit_ids: list[str] = Field(default_factory=list, description="Outfit ids (like O1) returned by suggest_outfits.")
    assumptions: list[str] = Field(default_factory=list, description="Assumptions made because information was missing.")


TOOL_DEFS = {   # nom -> (modèle d'arguments, description : quand l'utiliser / quand ne pas l'utiliser)
    "search_products": (SearchArgs, "Search the Tunisian shop catalog (hard filters + semantic). Use first to find candidates TO BUY. Returns up to 5 items with ids. "
                                    "On empty results returns the reason and the cheapest alternative. Do NOT use to score items."),
    "evaluate_candidates": (EvaluateArgs, "Score a BATCH of candidate ids with DressMe's purchase score (style fit, outfit value, similarity to the closet, budget). "
                                          "Call once with all ids, not once per id. Returns the top 5 by score. The ONLY source of scores and verdicts."),
    "build_bundle": (BundleArgs, "Pick the best combination of already-evaluated products that fits the budget (knapsack). Use only when the user "
                                 "needs several items together under one budget. Do NOT use for a single item."),
    "get_wardrobe_gaps": (GapsArgs, "What the closet lacks: isolated pieces (nothing in the closet goes with them) and missing basics. Use when the user asks "
                                    "what is missing or when no category was given. Zero isolated pieces does NOT mean the closet is complete."),
    "suggest_outfits": (OutfitsArgs, "Outfits made of the user's OWN closet pieces, or (with required_product_id) outfits that include one shop product. "
                                     "Use for 'show me N outfits' or 'goes with my wardrobe'. Returns outfit ids."),
    "get_closet_summary": (NoArgs, "How many pieces the closet has per category, a few examples, and whether the style quiz is done. Use for questions about what the user owns."),
    "get_budget": (NoArgs, "Remaining monthly budget in TND (or 'not declared'). Rarely needed: the ledger already has the cap."),
    "check_photo": (CheckPhotoArgs, "Should-I-buy verdict for the PHOTO the user attached (a piece seen in a store). Needs the price the user wrote. "
                                    "If the user gave no price, use ask_user instead."),
    "check_link": (CheckLinkArgs, "Should-I-buy verdict for a product LINK the user pasted. The price is read from the page unless the user wrote one."),
    "ask_user": (AskArgs, "Ask the user ONE clarifying question and stop. Only when a hard constraint is missing and a wrong guess is costly."),
    "final_answer": (FinalArgs, "Finish. Code verifies the answer first; if it is rejected you get the reasons and must fix them."),
}
TOOL_MODELS = {k: v[0] for k, v in TOOL_DEFS.items()}
CONDITIONAL_TOOLS = {"check_photo": "image", "check_link": "link"}        # n'existent que si la demande en a besoin


def _clean_schema(s):
    """Schéma JSON Pydantic -> schéma simple d'appel de fonction (sans titres/défauts, Optional[X] aplati)."""
    if isinstance(s, dict):
        if "anyOf" in s:
            non_null = [x for x in s["anyOf"] if x.get("type") != "null"]
            if len(non_null) == 1:
                s = {**{k: v for k, v in s.items() if k != "anyOf"}, **non_null[0]}
        return {k: _clean_schema(v) for k, v in s.items() if k not in ("title", "default")}
    if isinstance(s, list):
        return [_clean_schema(x) for x in s]
    return s


def tool_specs(ask_mode: str, has_image: bool = False, has_link: bool = False) -> list[dict]:
    out = []
    for name, (model, desc) in TOOL_DEFS.items():
        if name == "ask_user" and ask_mode != "ask":
            continue
        need = CONDITIONAL_TOOLS.get(name)
        if (need == "image" and not has_image) or (need == "link" and not has_link):
            continue
        parameters = _clean_schema(model.model_json_schema())
        # Le validateur strict de Groq rejette TOUTE la requête si le modèle émet un synonyme d'occasion (« formal »).
        # Schéma permissif côté fournisseur ; exec_tool canonise et valide.
        props = parameters.get("properties", {})
        if "occasion" in props:
            props["occasion"] = {"type": "string", "description": "Optional occasion. Canonical values: wedding, work, party, sport, casual. "
                                                                   "Synonyms are accepted and normalized by the application."}
        # NULLABLE_FIX : les modèles émettent souvent null pour un argument optionnel ; Groq valide côté serveur (HTTP 400).
        required = set(parameters.get("required", []))
        for pname, pschema in parameters.get("properties", {}).items():
            if pname in required or not isinstance(pschema, dict):
                continue
            t = pschema.get("type")
            if isinstance(t, str):
                pschema["type"] = [t, "null"]
            elif isinstance(t, list) and "null" not in t:
                pschema["type"] = t + ["null"]
            if isinstance(pschema.get("enum"), list) and None not in pschema["enum"]:
                pschema["enum"] = pschema["enum"] + [None]
        out.append({"type": "function", "function": {"name": name, "description": desc, "parameters": parameters}})
    return out


# =============================================================== texte non fiable, ledger, vérifications
_INJ = re.compile(r"ignore (all |any |the )?(previous |prior |above )?(instructions|rules)|system prompt|you are now|assistant:|final_answer|tool_call|<\|", re.I)


def clean_text(s, n: int = 60) -> str:
    """Les titres de produits viennent du web : NON FIABLES. Tronqués, et masqués s'ils ressemblent à une injection."""
    s = re.sub(r"[\r\n\t]+", " ", str(s))
    return "[title hidden: suspicious text]" if _INJ.search(s) else s[:n]


class Ledger(BaseModel):
    hard: dict
    soft: dict = {}
    notes: list[str] = []
    corrections: list[str] = []
    relaxed: list[str] = []
    assumed: list[str] = []

    def correct(self, m):
        if m not in self.corrections:
            self.corrections.append(m)

    def relax(self, m):
        if m not in self.relaxed:
            self.relaxed.append(m)

    def assume(self, m):
        if m not in self.assumed:
            self.assumed.append(m)

    def show(self) -> str:
        t = "CONSTRAINT LEDGER (owned by code; tool arguments that break HARD constraints are corrected or rejected)\n"
        t += "HARD: " + (", ".join(f"{k}={v:g}" if isinstance(v, float) else f"{k}={v}" for k, v in self.hard.items()) or "none") + "\n"
        t += "SOFT: " + (", ".join(f"{k}={v}" for k, v in self.soft.items()) or "none") + "\n"
        for n in self.notes:
            t += "NOTE: " + n + "\n"
        if self.relaxed:
            t += "RELAXED SO FAR (you must mention it): " + "; ".join(self.relaxed) + "\n"
        if self.corrections:
            t += "CORRECTED BY CODE: " + "; ".join(self.corrections) + "\n"
        return t


def build_ledger(intent: Intent, budget: dict) -> Ledger:
    """Contraintes DURES : plafond de budget = min(demandé, restant), catégorie. Pas de budget déclaré et pas de plafond
    demandé -> pas de plafond (on n'invente jamais un budget : même règle que la porte budgétaire de P6)."""
    c = intent.constraints
    remaining = budget.get("remaining_tnd") if budget.get("declared") else None
    remaining = None if remaining is None else max(0.0, float(remaining))
    notes, hard = [], {}
    cap = None
    if c.budget_max_tnd:
        cap = float(min(c.budget_max_tnd, remaining) if remaining is not None else c.budget_max_tnd)
    elif remaining is not None:
        cap = remaining
    if cap is not None:
        hard["budget_cap_tnd"] = cap
    else:
        notes.append("The user has no monthly budget set and gave no price limit: there is no budget cap (do not invent one).")
    if c.category:
        hard["category"] = c.category
    if intent.name == "should_buy":
        hard["named_product_query"] = c.query[:60]
    soft = {k: v for k, v in {"occasion": c.occasion, "color": c.color, "n_outfits": c.n_outfits, "season": c.season, "weather": c.weather}.items() if v}
    ledger = Ledger(hard=hard, soft=soft, notes=notes)
    if c.budget_max_tnd and remaining is not None and c.budget_max_tnd > remaining:
        ledger.correct(f"requested budget {c.budget_max_tnd:g} TND -> cap {remaining:g} TND (remaining monthly budget)")
    return ledger


_OCC_WORDS = {   # mots qui AFFIRMENT une occasion : interdits pour une tenue non vérifiée pour cette occasion
    "work": re.compile(r"\b(work|office|professional|business|workplace|formal|travail|bureau|professionnel\w*|عمل|خدمة|شغل)", re.I),
    "party": re.compile(r"\b(party|evening|soir[ée]e|cocktail|fête|fete|سهرية|حفلة)", re.I),
    "wedding": re.compile(r"\b(wedding|mariage|bridal|عرس|زواج)", re.I),
    "sport": re.compile(r"\b(sport|gym|workout|running|training|entra[iî]nement|رياضة)", re.I),
}
_GARMENT_RX = {g: re.compile(r"\b(" + "|".join(ws) + r")s?\b", re.I) for g, ws in {
    "dress": ["dress", "dresses", "gown", "robe"],
    "top": ["top", "shirt", "blouse", "tee", "t-shirt", "tshirt", "sweater", "jumper", "pullover", "knit", "chemise", "haut", "bustier", "tank"],
    "bottom": ["pants", "trousers", "jeans", "skirt", "shorts", "pantalon", "jupe", "leggings", "bottom"],
    "outerwear": ["jacket", "blazer", "coat", "cardigan", "trench", "veste", "manteau", "outerwear", "parka"],
    "shoes": ["shoes", "sneakers", "heels", "boots", "sandals", "loafers", "flats", "pumps", "chaussures", "baskets", "casual_shoes"],
    "bag": ["bag", "handbag", "purse", "tote", "sac", "clutch"],
}.items()}
_SAFE_TEXT = {
    "en": {"verified": "Here is what I found for {occ}:", "unverified": "I could not build a verified {occ} outfit, so this is an everyday look instead:",
           "plain": "Here is a look from your wardrobe:", "outfit": "- {items} (match {pct}%)", "products": "Best options I found:",
           "product": "- {title}: {price:.0f} TND, {verdict} ({pct}%)"},
    "fr": {"verified": "Voici ce que j'ai trouvé pour {occ} :", "unverified": "Je n'ai pas pu construire une tenue vérifiée pour {occ} ; voici plutôt une tenue du quotidien :",
           "plain": "Voici une tenue de ton dressing :", "outfit": "- {items} (compatibilité {pct}%)", "products": "Les meilleures options trouvées :",
           "product": "- {title} : {price:.0f} TND, {verdict} ({pct}%)"},
    "ar": {"verified": "هاو شنوة لقيت ل {occ}:", "unverified": "ما لقيتش تنسيقة مأكدة ل {occ}، هاذي تنسيقة عادية:",
           "plain": "هاذي تنسيقة من دولابك:", "outfit": "- {items} ({pct}%)", "products": "أحسن الخيارات:",
           "product": "- {title}: {price:.0f} دينار، {verdict} ({pct}%)"},
}

_NUMRX = re.compile(r"\d+(?:[.,]\d+)?")
_ALIAS_RX = re.compile(r"\bP\d{3}\b")
_UUID_RX = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_URL_RX = re.compile(r"https?://\S+", re.I)
_SKIP_KEYS = {"id", "product_id", "real_id", "outfit_id", "item_id", "item_ids", "url", "image_url", "path", "template", "model_version"}


def collect_numbers(obj: Any, out: Optional[set] = None) -> set:
    """Tous les nombres présents dans des résultats d'outils (hors identifiants, URL...), arrondis à 0/1/2 décimales."""
    out = set() if out is None else out
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        if math.isfinite(obj):
            out |= {round(float(obj), 0), round(float(obj), 1), round(float(obj), 2)}
    elif isinstance(obj, str):
        for n in _NUMRX.findall(_ALIAS_RX.sub(" ", obj)):
            x = float(n.replace(",", "."))
            out |= {round(x, 0), round(x, 1), round(x, 2)}
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in _SKIP_KEYS:
                collect_numbers(v, out)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            collect_numbers(v, out)
    return out


def unsupported_claims(text: str, allowed: set, known_aliases: set) -> list[str]:
    """Nombres / identifiants du message qu'aucun résultat d'outil ne soutient (entiers <= 9 tolérés : « 2 tenues »)."""
    bad = [i for i in _ALIAS_RX.findall(text) if i not in known_aliases]
    bad += _UUID_RX.findall(text)
    body = _UUID_RX.sub(" ", _URL_RX.sub(" ", _ALIAS_RX.sub(" ", text)))
    for n in _NUMRX.findall(body):
        x = float(n.replace(",", "."))
        if not (x <= 9 and x == int(x)) and round(x, 2) not in allowed and round(x, 0) not in allowed:
            bad.append(n)
    return bad


def solve_budget_bundle(candidates: list[dict], max_budget: float, min_score: float, max_items: int = 3) -> dict:
    """Sac à dos 0/1 (programmation dynamique sur des TND entiers), meilleur candidat par catégorie d'abord. Logique pure
    du notebook ; le seuil `min_score` est celui de P6 (`t_think_twice`), pas un seuil propre au notebook."""
    ok = [c for c in candidates if c["verdict"] != "Not Recommended" and c["score"] >= min_score]
    best_per_cat = {}
    for c in sorted(ok, key=lambda c: -c["score"]):
        best_per_cat.setdefault(c["category"], c)
    pool = list(best_per_cat.values())
    cap = int(max_budget)
    n = len(pool)
    dp = [[0.0] * (cap + 1) for _ in range(n + 1)]
    for i, c in enumerate(pool, 1):
        w, v = int(math.ceil(c["price_tnd"])), c["score"]
        for b in range(cap + 1):
            dp[i][b] = dp[i - 1][b]
            if w <= b and dp[i - 1][b - w] + v > dp[i][b]:
                dp[i][b] = dp[i - 1][b - w] + v
    sel, b = [], cap
    for i in range(n, 0, -1):
        if dp[i][b] != dp[i - 1][b]:
            sel.append(pool[i - 1])
            b -= int(math.ceil(pool[i - 1]["price_tnd"]))
    sel = sorted(sel, key=lambda c: -c["score"])[:max_items]
    return {"selected": [{k: c[k] for k in ("product_id", "title", "category", "price_tnd", "score", "score_pct", "verdict", "reasons")} for c in sel],
            "total_tnd": float(sum(c["price_tnd"] for c in sel)), "max_budget": float(max_budget)}


def _p6_message(e: ShouldIBuyError) -> str:
    msg = e.message
    if e.code == "price_required":
        found = e.extra.get("extracted") or {}
        seen = ", ".join(f"{k}={found[k]}" for k in ("title", "price", "currency") if found.get(k))
        return f"{msg} Ask the user for the price in TND (ask_user)." + (f" Found on the page: {seen}." if seen else "")
    if e.code in ("bad_image", "image_too_large"):
        return f"{msg} Ask the user for another photo."
    if e.code in ("bad_link", "link_unreachable", "no_product_found", "link_image_unusable"):
        return f"{msg} Suggest uploading a photo of the piece instead."
    return msg


# =============================================================== ToolBox
class ToolBox:
    """État d'UNE requête + les outils que le LLM peut appeler. Chaque méthode reçoit des arguments Pydantic validés."""

    def __init__(self, be: Backends, intent: Intent, ledger: Ledger, cfg: AssistantConfig, ask_mode: str, *, user_text: str,
                 prior_user_texts: Optional[list[str]] = None, image: Optional[bytes] = None, image_new: bool = False,
                 bundle_min_score: float = 0.42, rejected_outfits: Optional[list[list[str]]] = None):
        self.be, self.intent, self.L, self.cfg, self.ask_mode = be, intent, ledger, cfg, ask_mode
        self.image, self.image_new, self.bundle_min_score = image, image_new, bundle_min_score
        self.rejected = {frozenset(x) for x in (rejected_outfits or []) if x}   # tenues que l'utilisatrice a refusées : jamais reproposées
        self._lock = threading.RLock()                     # les outils indépendants d'un même tour s'exécutent en parallèle
        prior = list(prior_user_texts or [])
        self.allowed_urls = {u for t in prior + [user_text] for u in extract_urls(t)}
        self.link_now = bool(extract_urls(user_text))
        self.user_numbers = collect_numbers([user_text, *prior])
        self._user_blob = " ".join([user_text, *prior]).lower()
        self.alias_to_real: dict[str, str] = {}
        self.real_to_alias: dict[str, str] = {}
        self.products: dict[str, dict] = {}        # alias -> produit du marché (champs d'affichage inclus)
        self.scores: dict[str, dict] = {}          # alias -> décision P6 (voir backends.score_dict)
        self.outfits: dict[str, dict] = {}         # "O1" -> tenue (pièces résolues pour les cartes)
        self._outfit_keys: dict[frozenset, str] = {}
        self.gaps: Optional[dict] = None
        self.bundle: Optional[dict] = None
        self.bundle_rows: list[dict] = []
        self.obstacles: list[str] = []
        self.question: Optional[str] = None
        self.final: Optional[FinalArgs] = None
        self.budget_info: dict = {}
        self.context: dict = {}
        self.closet_info: Optional[dict] = None
        self.attempted: set[str] = set()
        self.checked: set[str] = set()             # alias issus de check_photo / check_link
        self._closet_map_cache: Optional[dict] = None

    # ---------------------------------------------------------------- aides
    metrics = None                                         # TurnMetrics (posé par agent_run) : chronomètre chaque appel de service interne

    def _call(self, name: str, **kw):
        started, ok = time.perf_counter(), False
        try:
            out = getattr(self.be, name)(**kw)
            ok = True
            return out
        except ToolError:
            raise
        except ShouldIBuyError as e:
            raise ToolError(_p6_message(e))
        except BackendError as e:
            raise ToolError(f"{name} is unavailable right now ({e}). Try another approach or report the limitation.")
        except Exception as e:                                                        # détail dans les logs, pas chez le LLM
            log.exception("assistant backend '%s' failed", name)
            raise ToolError(f"{name} failed ({type(e).__name__}). Try another approach or report the limitation.")
        finally:
            if self.metrics is not None:
                self.metrics.backend(name, (time.perf_counter() - started) * 1000, ok, started)

    def _soft(self, key, val):
        want = self.L.soft.get(key)
        if want is not None and val != want:
            self.L.relax(f"{key} '{want}' -> {val if val else 'dropped'}")
        elif want is None and val is not None:
            self.L.assume(f"{key}={val} (added by the agent)")
        return val

    def _occasion(self, arg):
        """L'occasion DEMANDÉE fait foi (registre du code). Le LLM qui l'oublie dans un appel ne change rien ; s'il en donne une autre, on corrige.
        Sans occasion demandée, celle que le LLM suppose est notée comme hypothèse."""
        want = self.L.soft.get("occasion")
        if want is None:
            if arg is not None:
                self.L.assume(f"occasion={arg} (added by the agent)")
            return arg
        if arg is not None and arg != want:
            self.L.correct(f"occasion '{arg}' -> '{want}' (what the user asked)")
        return want

    def _alias(self, real_id: str) -> str:
        with self._lock:                                   # deux search_products parallèles ne doivent pas se partager un alias
            a = self.real_to_alias.get(real_id)
            if a is None:
                a = f"P{len(self.real_to_alias) + 1:03d}"
                self.real_to_alias[real_id] = a
                self.alias_to_real[a] = real_id
            return a

    def _closet_map(self) -> dict:
        if self._closet_map_cache is None:
            self._closet_map_cache = {c.item_id: c for c in self._call("closet")}
        return self._closet_map_cache

    def _register_market(self, row: dict) -> str:
        alias = self._alias(row["product_id"])
        self.products[alias] = {**row, "title": clean_text(row["title"], 70), "brand": clean_text(row.get("brand", ""), 30)}
        return alias

    def _register_score(self, s: dict) -> str:
        alias = self._alias(s["real_id"])
        s = {**s, "product_id": alias, "title": clean_text(s["title"], 70)}
        self.scores[alias] = s
        return alias

    def _score_view(self, alias: str, n_reasons: int = 3) -> dict:
        s = self.scores[alias]
        return {"id": alias, "title": s["title"], "price_tnd": s["price_tnd"], "score_pct": s["score_pct"], "verdict": s["verdict"],
                "reasons": s["reasons"][:n_reasons], "rules_triggered": s["rules_triggered"], "degraded_signals": s["degraded_signals"],
                "outfits_found": s["n_outfits"]}

    def _price_in_user_text(self, price: float) -> bool:
        return round(price, 2) in self.user_numbers or round(price, 0) in self.user_numbers

    def _diagnose(self, cat, cap, color, hard_cap: bool) -> str:
        try:
            cheapest = self._call("cheapest", category=cat)
        except ToolError:
            return "No match for that query."
        if cheapest is None:
            return f"No available '{cat or 'product'}' products exist in the catalog."
        if cap is not None and cheapest > cap:
            return (f"No {cat or 'product'} at or under {cap:.0f} TND{' (hard budget)' if hard_cap else ''}; the cheapest is {cheapest:.0f} TND. "
                    "Do not retry with a higher price: tell the user and offer to raise the budget or look at another category.")
        if color:
            return f"Some items fit the budget but none matched color '{color}' (soft). You may retry without color, and must say so."
        return "No match for that query text; try different words."

    # ---------------------------------------------------------------- outils : marché + P6
    def search_products(self, a: SearchArgs):
        L = self.L
        cap = L.hard.get("budget_cap_tnd")
        price = cap
        if a.max_price_tnd is not None:
            if cap is not None and a.max_price_tnd > cap:
                L.correct(f"max_price_tnd {a.max_price_tnd:g} -> hard cap {cap:g}")
            price = a.max_price_tnd if cap is None else min(a.max_price_tnd, cap)
        cat, hc = a.category, L.hard.get("category")
        if hc and cat != hc:
            if cat:
                L.correct(f"category '{cat}' -> hard category '{hc}'")
            cat = hc
        if cat == "accessory":
            msg = "Accessories are not covered by DressMe's purchase score yet: only tops, bottoms, dresses, outerwear and shoes can be searched and judged."
            self.obstacles.append(msg)
            raise ToolError(msg)
        occ, color = self._occasion(a.occasion), self._soft("color", a.color)
        query = " ".join(x for x in (a.query, occ) if x)           # l'occasion n'est qu'un indice de recherche, pas un filtre dur
        res = self._call("search_market", query=query, category=cat, max_price_tnd=price, color=color, top_k=5)
        items = res["products"]
        if not items:
            msg = self._diagnose(cat, price, color, hard_cap=cap is not None)
            self.obstacles.append(msg)
            raise ToolError(msg)
        out = []
        for row in items:
            alias = self._register_market(row)
            p = self.products[alias]
            out.append({"id": alias, "title": p["title"], "price_tnd": p["price_tnd"], "category": p["category"], "color": p.get("color"), "brand": p["brand"]})
        return {"results": out, "applied_filters": {"category": cat, "max_price_tnd": price, "color": color, "occasion_hint": occ}}

    def evaluate_candidates(self, a: EvaluateArgs):
        aliases = list(dict.fromkeys(a.product_ids))
        unknown = [i for i in aliases if i not in self.products]
        if unknown:
            raise ToolError(f"unknown ids {unknown}: only ids returned by search_products or get_wardrobe_gaps can be evaluated.")
        todo = [i for i in aliases if i not in self.scores]
        skipped = []
        if todo:
            res = self._call("evaluate", product_ids=[self.alias_to_real[i] for i in todo])
            for s in res["scores"]:
                self._register_score(s)
            skipped = [{"id": self.real_to_alias.get(k["real_id"], "?"), "reason": k["reason"]} for k in res["skipped"]]
            if not res["scores"] and not any(i in self.scores for i in aliases):
                if res["skipped"] and all(k["code"] == "backend_unavailable" for k in res["skipped"]):
                    raise ToolError("The purchase-score service is unavailable right now. Tell the user to try again in a moment; do not guess a verdict.")
                msg = "None of these candidates could be scored: " + "; ".join(f"{k['id']}: {k['reason']}" for k in skipped)
                self.obstacles.append(msg)
                raise ToolError(msg)
        out = sorted((self.scores[i] for i in aliases if i in self.scores), key=lambda s: -s["score"])
        res = {"evaluated": len(out), "top": [self._score_view(s["product_id"]) for s in out[:5]]}
        if skipped:
            res["skipped"] = skipped
        return res

    def build_bundle(self, a: BundleArgs):
        miss = [i for i in a.product_ids if i not in self.scores]
        if miss:
            raise ToolError(f"ids {miss} are not evaluated yet: call evaluate_candidates first.")
        cap = self.L.hard.get("budget_cap_tnd")
        b = a.budget_tnd if a.budget_tnd is not None else cap
        if b is None:
            raise ToolError("No budget is known: ask the user for a budget (ask_user) before building a bundle.")
        if cap is not None and b > cap:
            self.L.correct(f"bundle budget {b:g} -> hard cap {cap:g}")
            b = cap
        r = solve_budget_bundle([self.scores[i] for i in dict.fromkeys(a.product_ids)], b, self.bundle_min_score, self.cfg.bundle_max_items)
        self.bundle = r
        if not r["selected"]:
            msg = f"No combination of these candidates passes the score/budget gates under {b:.0f} TND."
            self.obstacles.append(msg)
            raise ToolError(msg)
        return {"selected": [{"id": s["product_id"], "title": s["title"], "price_tnd": s["price_tnd"], "score_pct": s["score_pct"], "verdict": s["verdict"]} for s in r["selected"]],
                "total_tnd": r["total_tnd"], "max_budget": r["max_budget"]}

    # ---------------------------------------------------------------- outils : closet, gaps, tenues, budget
    def get_closet_summary(self, a: NoArgs):
        items, style = self._call("closet"), self._call("style_summary")
        counts = Counter(i.category.lower() for i in items)
        examples: dict[str, list[str]] = {}
        for i in items:
            examples.setdefault(i.category.lower(), [])
            if len(examples[i.category.lower()]) < 3:
                examples[i.category.lower()].append(i.label)
        self.closet_info = {"total_pieces": len(items), "counts": dict(counts), "examples": examples,
                            "needs_review": sum(i.needs_review for i in items), "quiz_done": style["quiz_done"], "styles": style["styles"]}
        return self.closet_info

    def get_wardrobe_gaps(self, a: GapsArgs):
        occ = self._occasion(a.occasion)
        g = self._call("wardrobe_gaps", budget_tnd=self.L.hard.get("budget_cap_tnd"))
        closet = self._closet_map()
        isolated = [{"label": closet[x["item_id"]].label if x["item_id"] in closet else "a piece", "why": x["reason"][:120]} for x in g["isolated"]][:5]
        missing = None
        if occ:
            ctx = self.be.context(occ, self.L.soft.get("weather"), self.L.soft.get("season"))
            r = self._call("recommend_outfits", occasion=occ, temp_c=ctx["temp_c"], precip_mm=ctx["precip_mm"], top_k=1)
            missing = {"occasion": occ, "closet_can_make_an_outfit": bool(r["outfits"]), "missing_slots": r["missing_slots"]}
        self.gaps = {"isolated": isolated, "coverage": g["coverage"][:4], "suggested_categories": g["suggested_categories"], "missing_for_occasion": missing,
                     "suggestions": []}     # les produits suggérés par M5 ne sont pas évaluables tels quels : on cherche par catégorie (search_products)
        return {**{k: v for k, v in self.gaps.items() if k != "suggestions"},
                "note": "Zero isolated pieces does NOT mean the closet is complete: read 'coverage'. To shop for a missing category, call search_products (then evaluate_candidates)."}

    def _outfit_ui(self, item_ids: list[str], score: float, template, product_alias: Optional[str] = None, occasion: Optional[str] = None,
                   verified: bool = True) -> str:
        with self._lock:
            return self._outfit_ui_locked(item_ids, score, template, product_alias, occasion, verified)

    def _outfit_ui_locked(self, item_ids, score, template, product_alias, occasion=None, verified=True):
        key = frozenset(item_ids)
        if key in self._outfit_keys:
            return self._outfit_keys[key]
        closet, pieces = self._closet_map(), []
        real_p = self.alias_to_real.get(product_alias) if product_alias else None
        foreign = [i for i in item_ids if i not in closet]
        if real_p and real_p not in item_ids and len(foreign) == 1:        # P5 peut nommer la pièce du catalogue autrement : la seule pièce hors Closet, c'est elle
            real_p = foreign[0]
        for iid in item_ids:
            if product_alias and iid == real_p:
                p, s = self.products.get(product_alias, {}), self.scores.get(product_alias, {})
                pieces.append({"source": "market", "product_id": iid, "label": s.get("title") or p.get("title", "new piece"),
                               "category": s.get("category") or p.get("category"), "price_tnd": s.get("price_tnd") or p.get("price_tnd"),
                               "image_url": (s.get("_ui") or {}).get("image_url") or p.get("image_url", "")})
            else:
                c = closet.get(iid)
                pieces.append({"source": "closet", "item_id": iid, "label": c.label if c else "accessory", "category": c.category.lower() if c else "accessory"})
        oid = f"O{len(self.outfits) + 1}"
        self.outfits[oid] = {"outfit_id": oid, "score": round(score, 3), "score_pct": int(round(score * 100)), "items": [p["label"] for p in pieces],
                             "pieces": pieces, "uses_product": product_alias, "template": template, "item_ids": list(item_ids),
                             "occasion": occasion, "occasion_verified": bool(verified)}
        self._outfit_keys[key] = oid
        return oid

    def _no_outfit_error(self, occ: Optional[str], missing: list[str], rejected_only: bool = False) -> str:
        if rejected_only:
            return ("The only outfits the closet can make for these constraints are the ones the user just rejected, and they are excluded. "
                    "Do not show them again. Tell the user honestly that nothing better exists in the closet, and offer to look in the shop "
                    "(search_products, then suggest_outfits with required_product_id) for a piece that completes a better look.")
        what = f"a verified '{occ}' outfit" if occ else "a complete outfit"
        miss = ", ".join(missing) or "pieces suited to that occasion"
        return (f"The closet cannot make {what} (missing: {miss}). This is a real result, not an error to work around. "
                f"NEVER present another outfit as '{occ or 'requested'}' unless a tool confirms it. Either tell the user honestly what is missing, "
                "or search_products for the missing piece and call suggest_outfits with required_product_id (that check is done for the occasion).")

    def _product_outfits(self, pid: str, occ: Optional[str], ctx: dict, n: int) -> tuple[list, bool]:
        """Tenues qui incluent le produit `pid`. Avec une occasion : calculées par P5 POUR cette occasion. Si P5 est indisponible,
        repli sur les tenues de P6 (contextes de référence) MARQUÉES comme non vérifiées pour l'occasion : jamais présentées comme telles."""
        s, real = self.scores[pid], self.alias_to_real[pid]
        want = min(10, n + len(self.rejected))
        if occ:
            try:
                res = self._call("outfits_with_product", product_id=real, occasion=occ, temp_c=ctx["temp_c"], precip_mm=ctx["precip_mm"], top_k=want)
            except ToolError as e:
                log.warning("occasion-aware outfits unavailable (%s): falling back to unverified everyday outfits", e)
                res = None
            if res is not None:
                title = s["title"]
                if res.get("blocked"):
                    msg = f"{title} is not suited to this context ({res.get('reason')}), so it does not make a {occ} outfit."
                    self.obstacles.append(msg)
                    raise ToolError(msg)
                if res.get("unusable"):
                    msg = f"{title} cannot be matched with the closet ({res.get('reason') or 'incomplete product data'})."
                    self.obstacles.append(msg)
                    raise ToolError(msg)
                rows = [(o["item_ids"] + o.get("accessory_ids", []), o["score"], o["template"]) for o in res["outfits"]]
                rows = [r for r in rows if frozenset(r[0]) not in self.rejected]
                if not rows:
                    msg = (f"With this piece the closet still cannot make a verified '{occ}' outfit. Do not present any outfit as '{occ}'; "
                           "say so honestly or try another piece.")
                    self.obstacles.append(msg)
                    raise ToolError(msg)
                return [self._outfit_ui(i, sc, t, pid, occasion=occ, verified=True) for i, sc, t in sorted(rows, key=lambda r: -r[1])[:n]], True
            self.L.relax(f"these looks are NOT verified for '{occ}' (they are everyday looks)")
        rows = [(o["item_ids"], o["score"], o["template"]) for o in sorted(s["compat_outfits"], key=lambda o: -o["score"])]
        rows = [r for r in rows if frozenset(r[0]) not in self.rejected]
        if not rows:
            msg = "This product cannot form a complete outfit with the user's closet."
            self.obstacles.append(msg)
            raise ToolError(msg)
        return [self._outfit_ui(i, sc, t, pid, occasion=occ, verified=not occ) for i, sc, t in rows[:n]], not occ

    def suggest_outfits(self, a: OutfitsArgs):
        occ = self._occasion(a.occasion)
        want = self.L.soft.get("n_outfits")
        n = a.n or want or 3
        if want and n < want:
            self.L.correct(f"n outfits {n} -> {want} (user asked)")
            n = want
        n = min(n, 5)
        ctx = self.be.context(occ, self.L.soft.get("weather"), self.L.soft.get("season"))
        self.context = {"temp_c": ctx["temp_c"], "season": ctx["season"], "source": ctx["source"]}
        verified = True
        if a.required_product_id:
            pid = a.required_product_id
            if pid not in self.products and pid not in self.scores:
                raise ToolError(f"unknown required_product_id '{pid}': use an id returned by search_products.")
            if pid not in self.scores:
                self.evaluate_candidates(EvaluateArgs(product_ids=[pid]))
            if self.scores.get(pid) is None:
                raise ToolError(f"{pid} could not be scored, so no outfit can be built with it.")
            ids, verified = self._product_outfits(pid, occ, ctx, n)
        else:
            r = self._call("recommend_outfits", occasion=occ, temp_c=ctx["temp_c"], precip_mm=ctx["precip_mm"], top_k=min(10, n + len(self.rejected)))
            if occ == "wedding" and r.get("m4_occasion") == "party":
                self.L.assume("'wedding' outfits use DressMe's 'party' dress code")
            fresh = [o for o in r["outfits"] if frozenset(o["item_ids"] + o.get("accessory_ids", [])) not in self.rejected]
            ids = [self._outfit_ui(o["item_ids"] + o.get("accessory_ids", []), o["score"], o["template"], occasion=occ, verified=True) for o in fresh[:n]]
            if not ids:
                msg = self._no_outfit_error(occ, r["missing_slots"], rejected_only=bool(r["outfits"]))
                self.obstacles.append(msg)
                raise ToolError(msg)
        out = {"outfits": [{"outfit_id": i, "items": self.outfits[i]["items"], "score_pct": self.outfits[i]["score_pct"],
                            **({"occasion_verified": verified} if occ else {})} for i in ids], "context": self.context}
        if occ and not verified:
            out["WARNING"] = (f"These outfits are NOT verified for '{occ}'. Never call them {occ}/professional/office looks; call them everyday looks "
                              f"and say plainly that no verified {occ} outfit could be built.")
        return out

    def get_budget(self, a: NoArgs):
        self.budget_info = self._call("budget")
        return self.budget_info

    # ---------------------------------------------------------------- outils : photo / lien (P6)
    def check_photo(self, a: CheckPhotoArgs):
        self.attempted.add("check_photo")
        if self.image is None:
            raise ToolError("No photo is attached to this conversation: ask the user to attach one.")
        if not self._price_in_user_text(a.price_tnd):
            raise ToolError(f"The price {a.price_tnd:g} TND does not appear in the user's messages. Ask the user for the price (ask_user). Never guess it.")
        alias = self._register_score(self._call("check_photo", image=self.image, price_tnd=a.price_tnd))
        self.checked.add(alias)
        return self._score_view(alias, n_reasons=5)

    def check_link(self, a: CheckLinkArgs):
        self.attempted.add("check_link")
        url = a.url.strip().rstrip(".,;:!?)]}")
        if url not in self.allowed_urls:
            raise ToolError("That link is not one the user wrote. Only links pasted by the user can be opened: use the exact link from the user's message.")
        if a.price_tnd is not None and not self._price_in_user_text(a.price_tnd):
            raise ToolError(f"The price {a.price_tnd:g} TND does not appear in the user's messages: omit price_tnd (the page price is used) or ask the user.")
        alias = self._register_score(self._call("check_link", url=url, price_tnd=a.price_tnd))
        self.checked.add(alias)
        return self._score_view(alias, n_reasons=5)

    # ---------------------------------------------------------------- fin de boucle
    def ask_user(self, a: AskArgs):
        if self.ask_mode != "ask":
            raise ToolError("asking is disabled: make a reasonable assumption and list it in final_answer.assumptions.")
        self.question = a.question
        return {"asked": True}

    def facts_for(self) -> dict:
        """Tout ce que le modèle a eu le droit de voir (les nombres du message final doivent venir d'ici)."""
        return {"ledger": {"hard": self.L.hard, "soft": self.L.soft}, "scores": [self._score_view(i, 5) for i in self.scores],
                "outfits": [{"score_pct": o["score_pct"], "items": o["items"]} for o in self.outfits.values()],
                "gaps": self.gaps, "bundle": self.bundle, "budget": self.budget_info, "obstacles": self.obstacles, "closet": self.closet_info,
                "products": [{"price_tnd": p["price_tnd"], "title": p["title"]} for p in self.products.values()],
                "requested": self.intent.constraints.model_dump(exclude_none=True, exclude={"query"}), "corrections": self.L.corrections,
                "context": self.context, "user_numbers": sorted(self.user_numbers)}

    def verify_final(self, a: FinalArgs) -> list[str]:
        L, c, E = self.L, self.intent.constraints, []
        cap = L.hard.get("budget_cap_tnd")
        should_buy = self.intent.name == "should_buy"
        verdict_only = should_buy or bool(self.checked)                  # un « dois-je acheter ? » peut conclure « non »
        prods = []
        for pid in dict.fromkeys(a.product_ids):
            s = self.scores.get(pid)
            if not s:
                E.append(f"{pid}: not scored (or unknown). Only ids scored by evaluate_candidates, check_photo or check_link may be used.")
                continue
            prods.append((pid, s))
            if L.hard.get("category") and s["category"] != L.hard["category"] and pid not in self.checked:
                E.append(f"{pid}: category '{s['category']}' violates hard category '{L.hard['category']}'.")
            if not verdict_only and s["verdict"] == "Not Recommended":
                E.append(f"{pid}: verdict is Not Recommended; do not recommend it.")
        total = sum(s["price_tnd"] for pid, s in prods if pid not in self.checked)
        if cap is not None and not verdict_only and total > cap + 1e-6:
            E.append(f"total {total:.0f} TND exceeds the hard budget cap {cap:.0f} TND.")
        for oid in a.outfit_ids:
            if oid not in self.outfits:
                E.append(f"{oid}: not an outfit returned by suggest_outfits.")
        wants_out = c.wants_outfits or bool(L.soft.get("n_outfits")) or self.intent.name == "outfit"
        if wants_out and not self.outfits and not self.obstacles:
            E.append("the user wants outfits but suggest_outfits was never called.")
        elif wants_out and self.outfits:
            need = min(L.soft.get("n_outfits") or 1, len(self.outfits))
            if len(a.outfit_ids) < need:
                E.append(f"{len(a.outfit_ids)} outfit id(s) given but {need} requested/available.")
        if self.image_new and "check_photo" not in self.attempted and not self.question:
            E.append("the user attached a photo with this message: call check_photo with the price they wrote, or ask_user for the price.")
        if self.link_now and "check_link" not in self.attempted and not self.question:
            E.append("the user's message contains a product link: call check_link with that exact link.")
        viable = [s for s in self.scores.values() if s["verdict"] != "Not Recommended" and (cap is None or s["price_tnd"] <= cap)]
        if (c.wants_purchase or should_buy) and not prods:
            if not self.scores and not self.obstacles and not self.attempted & {"check_photo", "check_link"}:
                E.append("no product recommended and no search/evaluation done: search first, or report a concrete obstacle.")
            elif viable:
                E.append(f"viable scored candidates exist ({', '.join(s['product_id'] for s in viable[:3])}); recommend one or explain why not.")
        # (1) une occasion n'est JAMAIS affirmée pour une tenue que le code n'a pas vérifiée pour cette occasion
        used = [self.outfits[o] for o in dict.fromkeys(a.outfit_ids) if o in self.outfits]
        occ = L.soft.get("occasion")
        unverified = [o["outfit_id"] for o in used if o.get("occasion") and not o.get("occasion_verified", True)]
        rx = _OCC_WORDS.get(occ or "")
        if unverified and rx and rx.search(a.message):
            E.append(f"{', '.join(unverified)} are NOT verified for '{occ}': do not call them {occ}/professional/office outfits and do not use that word. "
                     f"Say plainly that no verified {occ} outfit could be built and present them as everyday looks.")
        # (2) pas de type de vêtement que AUCUN outil n'a renvoyé
        if a.outfit_ids or a.product_ids:
            ghost = sorted(self._garment_groups(a.message) - self._seen_groups())
            if ghost:
                E.append(f"the message mentions garments that no tool result contains ({', '.join(ghost)}). Describe only pieces returned by tools.")
        allowed = collect_numbers(self.facts_for())
        bad = unsupported_claims(a.message, allowed, set(self.alias_to_real))
        if bad:
            E.append(f"the message contains values not found in tool results: {bad[:6]}. Rewrite using only tool values and never print ids.")
        return E

    # ---------------------------------------------------------------- vérification des pièces citées
    def _garment_groups(self, text: str) -> set:
        low = (text or "").lower()
        return {g for g, rx in _GARMENT_RX.items() if rx.search(low)}

    def _seen_groups(self) -> set:
        """Types de vêtements présents dans TOUT ce que les outils ont renvoyé (indulgent : groupes larges) + les mots de l'utilisatrice."""
        parts = [self._user_blob]
        for o in self.outfits.values():
            parts += o["items"] + [str(p.get("category") or "") for p in o["pieces"]]
        for s in self.scores.values():
            parts += [s["title"], s["category"]]
        for p in self.products.values():
            parts += [p["title"], str(p.get("category") or "")]
        if self.closet_info:
            parts += list(self.closet_info.get("counts", {})) + [x for v in self.closet_info.get("examples", {}).values() for x in v]
        if self.gaps:
            parts += [x["label"] for x in self.gaps["isolated"]] + list(self.gaps["coverage"]) + list(self.gaps["suggested_categories"])
            parts += [str(m) for m in ((self.gaps.get("missing_for_occasion") or {}).get("missing_slots") or [])]
        return self._garment_groups(" ".join(parts))

    # ---------------------------------------------------------------- réponses construites par le CODE
    def safe_answer(self) -> Optional[FinalArgs]:
        """Réponse écrite par le code à partir des seuls résultats d'outils. Sert quand le LLM n'arrive pas à finir proprement
        (limites du fournisseur, rejets répétés) : l'utilisatrice reçoit des faits vérifiés, jamais un texte inventé. None = rien à montrer."""
        lang = self.intent.language if self.intent.language in ("en", "fr", "ar") else "en"
        c = self.intent.constraints
        occ = self.L.soft.get("occasion")
        n = max(1, min(3, self.L.soft.get("n_outfits") or 1))
        outs = [o for o in self.outfits.values() if frozenset(o["item_ids"]) not in self.rejected][:n]
        cap = self.L.hard.get("budget_cap_tnd")
        prods = []
        if c.wants_purchase or self.intent.name in ("should_buy", "product_search"):
            prods = sorted((s for s in self.scores.values() if s["verdict"] != "Not Recommended" and (cap is None or s["price_tnd"] <= cap)),
                           key=lambda s: -s["score"])[:3]
        if not outs and not prods:
            return None
        T = _SAFE_TEXT[lang]
        lines = []
        if outs:
            ok = all(o.get("occasion_verified", True) for o in outs)
            lines.append(T["verified"].format(occ=occ) if (occ and ok) else T["unverified"].format(occ=occ) if occ else T["plain"])
            lines += [T["outfit"].format(items=" + ".join(o["items"]), pct=o["score_pct"]) for o in outs]
        if prods:
            lines.append(T["products"])
            lines += [T["product"].format(title=s["title"], price=s["price_tnd"], verdict=s["verdict"], pct=s["score_pct"]) for s in prods]
        return FinalArgs(message="\n".join(lines), product_ids=[s["product_id"] for s in prods], outfit_ids=[o["outfit_id"] for o in outs])

    def try_plain_final(self, content: str) -> bool:
        """gpt-oss répond parfois en texte au lieu d'appeler final_answer (et le forçage échoue ensuite). Si ce texte passe EXACTEMENT les mêmes
        vérifications que final_answer, on l'accepte : même garantie, sans une minute de tentatives. Jamais pour un achat (il faut des ids)."""
        c = self.intent.constraints
        if c.wants_purchase or self.intent.name in ("should_buy", "product_search") or self.image_new or self.link_now or len((content or "").strip()) < 12:
            return False
        outs = [o["outfit_id"] for o in self.outfits.values() if frozenset(o["item_ids"]) not in self.rejected]
        need = max(1, self.L.soft.get("n_outfits") or 1)
        try:
            fa = FinalArgs(message=content.strip()[:1200], outfit_ids=outs[:need] if self.outfits else [])
        except Exception:
            return False
        if self.verify_final(fa):
            return False
        self.final = fa
        return True

    def final_answer(self, a: FinalArgs):
        errs = self.verify_final(a)
        if errs:
            raise ToolError("final_answer REJECTED: " + " | ".join(errs))
        self.final = a
        return {"accepted": True}

    # ---------------------------------------------------------------- données pour les cartes (jamais montrées au LLM)
    def card_product(self, alias: str) -> dict:
        s, ui = self.scores[alias], self.scores[alias].get("_ui", {})
        p = self.products.get(alias, {})
        return {"id": alias, "product_id": s["real_id"], "title": s["title"], "brand": clean_text(ui.get("brand") or p.get("brand", ""), 30),
                "price_tnd": s["price_tnd"], "category": s["category"], "verdict": s["verdict"], "score_pct": s["score_pct"],
                "reasons": s["reasons"], "rules_triggered": s["rules_triggered"], "degraded_signals": s["degraded_signals"],
                "features": s["features"], "path": s["path"], "image_url": ui.get("image_url") or p.get("image_url", ""),
                "url": ui.get("url") or p.get("url", ""), "availability": ui.get("availability", True), "price_note": ui.get("price_note")}

    def ui(self, a: FinalArgs) -> dict:
        bundle = None
        if self.bundle and self.bundle["selected"]:
            bundle = {"items": [self.card_product(s["product_id"]) for s in self.bundle["selected"] if s["product_id"] in self.scores],
                      "total_tnd": self.bundle["total_tnd"], "max_budget": self.bundle["max_budget"]}
        gaps = None
        if self.gaps is not None:
            gaps = {**self.gaps, "suggestions": [self.card_product(s["id"]) if s["id"] in self.scores else
                                                 {"id": s["id"], "product_id": self.alias_to_real[s["id"]], **self.products[s["id"]]} for s in self.gaps["suggestions"]]}
        return {"products": [self.card_product(i) for i in dict.fromkeys(a.product_ids) if i in self.scores],
                "outfits": [self.outfits[o] for o in dict.fromkeys(a.outfit_ids) if o in self.outfits],
                "gaps": gaps, "bundle": bundle, "context": self.context}
