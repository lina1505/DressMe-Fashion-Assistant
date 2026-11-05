"""Compréhension de la demande : normalisation FR / AR / darija, extraction d'intention (LLM), suivi de conversation.

Repris du notebook (§3-4 et §A) : `normalize_query`, `heuristic_understand`, `compute_routing`, `inherit`,
`apply_cheaper`, `understand`, `Session`. Ajouts :
  * l'intention n'est qu'un INDICE pour l'agent (il peut le contredire) ; une valeur invalide renvoyée par le LLM
    (occasion inconnue, catégorie inconnue...) est neutralisée au lieu de faire échouer toute la requête ;
  * `Session` porte aussi la photo en attente (« 120 TND » dans le message suivant) et un verrou par conversation.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Literal, Optional

from pydantic import BaseModel

# ------------------------------------------------------------------ contrats de la couche chat
Category = Literal["top", "bottom", "shoes", "dress", "outerwear", "accessory"]
CATEGORY_NAMES = ("top", "bottom", "shoes", "dress", "outerwear", "accessory")
OCCASION_NAMES = ("wedding", "work", "party", "sport", "casual")
SEASON_NAMES = ("winter", "summer", "spring", "autumn")


class Constraints(BaseModel):
    query: str = ""                      # texte normalisé pour la recherche sémantique
    occasion: Optional[str] = None       # wedding | work | party | sport | casual
    budget_max_tnd: Optional[float] = None
    category: Optional[str] = None
    n_outfits: Optional[int] = None
    color: Optional[str] = None
    season: Optional[str] = None
    weather: Optional[str] = None        # rainy | None
    wants_purchase: bool = False         # l'utilisatrice veut des produits du marché
    wants_outfits: bool = False          # l'utilisatrice veut des tenues avec ses vêtements
    wardrobe_aware: bool = False         # le résultat doit s'accorder avec ce qu'elle possède
    asks_gaps: bool = False


IntentName = Literal["outfit", "product_search", "should_buy", "gaps", "budget", "chitchat"]
INTENT_NAMES = ("outfit", "product_search", "should_buy", "gaps", "budget", "chitchat")


class Intent(BaseModel):
    name: IntentName
    constraints: Constraints
    language: str = "en"
    source: Literal["llm", "heuristic"] = "heuristic"
    engines: list[str] = []              # capacités nécessaires (calculé par le code, pas par le LLM)
    multi_constraint: bool = False       # décision de routage (calculée par le code)
    feedback: Optional[Literal["reject"]] = None   # « ces tenues ne conviennent pas » : calculé par le code (apply_feedback)


# ------------------------------------------------------------------ normalisation FR / AR / darija -> jetons anglais
OCCASIONS = {
    "wedding": ["wedding", "mariage", "3orss", "3ors", "عرس", "زواج", "فرح"],
    "work":    ["work", "office", "bureau", "travail", "interview", "entretien", "خدمة", "شغل"],
    "party":   ["party", "soirée", "soiree", "fête", "fete", "hfla", "حفلة", "سهرية"],
    "sport":   ["gym", "sport", "running", "entrainement", "entraînement", "رياضة"],
    "casual":  ["casual", "everyday", "weekend", "décontracté", "decontracte", "sortie"],
}
CATEGORIES = {
    "dress":     ["dress", "robe", "فستان"],
    "shoes":     ["shoes", "sneakers", "loafers", "chaussures", "sabat", "sebbet", "سباط", "صباط"],
    "outerwear": ["coat", "jacket", "blazer", "manteau", "veste", "blouson", "كبوط", "جاكيت"],
    "bottom":    ["pants", "jeans", "trousers", "pantalon", "chino", "chinos", "skirt", "jupe", "سروال"],
    "top":       ["shirt", "top", "tee", "t-shirt", "chemise", "sweater", "hoodie", "polo", "قميص"],
}
COLORS = ["black", "white", "navy", "beige", "grey", "brown", "olive", "burgundy"]
OCC_ALIASES = {                     # synonymes que le modèle peut produire ; l'application les canonise
    "marriage": "wedding", "mariage": "wedding", "formal": "wedding",
    "office": "work", "business": "work", "professional": "work",
    "evening": "party", "night out": "party", "soirée": "party", "soiree": "party",
    "sports": "sport", "gym": "sport", "workout": "sport",
    "daily": "casual", "everyday": "casual", "informal": "casual",
}


def canon_occasion(value) -> Optional[str]:
    """Occasion canonique ou None (l'occasion est un filtre SOUPLE : une valeur inconnue est écartée, pas fatale)."""
    if value in (None, "", "null"):
        return None
    v = str(value).strip().lower()
    v = OCC_ALIASES.get(v, v)
    return v if v in OCCASION_NAMES else None


_AR = re.compile(r"[؀-ۿ]")
_AR_PREFIX = r"(?:لل|ال|[لبوفك])?"        # clitiques arabes collés au mot : لعرس (« pour le mariage »), بالسباط, والفستان...


def _kw_re(words):
    return re.compile("|".join(rf"(?<!\w){_AR_PREFIX if _AR.search(w) else ''}{re.escape(w)}(?!\w)" for w in words), re.I)


_OCC_RE = {k: _kw_re(v) for k, v in OCCASIONS.items()}
_CAT_RE = {k: _kw_re(v) for k, v in CATEGORIES.items()}


def normalize_query(text: str) -> str:
    t = text.lower()
    extra = [k for k, rx in _OCC_RE.items() if rx.search(t)] + [k for k, rx in _CAT_RE.items() if rx.search(t)]
    return (t + " " + " ".join(extra)).strip()


_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "un": 1, "une": 1, "deux": 2, "trois": 3}
_RX = {
    "should_buy": re.compile(r"(?<!what )should i buy|is it worth|worth (it|buying)|dois[- ]je acheter|vaut[- ]il|نشري ولا", re.I),
    "budget_q":   re.compile(r"remaining budget|budget left|how much (do i have )?left|how much have i spent|budget restant|combien (il )?(me )?reste|ما بقى", re.I),
    "purchase":   _kw_re(["buy", "purchase", "shop", "shopping", "acheter", "achat", "find", "looking for", "search", "cherche", "show me", "i need", "need a", "nheb nechri", "نشري", "نلوج"]),
    "outfit":     _kw_re(["outfit", "outfits", "wear", "tenue", "tenues", "look", "looks", "porter", "mettre", "nlbes", "نلبس", "لبسة"]),
    "wardrobe":   _kw_re(["my wardrobe", "what i have", "goes with", "go with", "match", "garde-robe", "garde robe", "avec mes", "complete", "already own", "ملابسي", "عندي"]),
    "gaps":       _kw_re(["gap", "gaps", "missing", "manque", "lacking", "what do i need", "what am i missing"]),
    "rain":       _kw_re(["rain", "rainy", "pluie", "شتا", "مطر"]),
}
URL_RX = re.compile(r"https?://[^\s<>\"']+", re.I)


def extract_urls(text: str) -> list[str]:
    """URLs d'un texte, ponctuation finale retirée. C'est la SEULE source de liens qu'un outil a le droit d'ouvrir."""
    return [u.rstrip(".,;:!?)]}»") for u in URL_RX.findall(text or "")]


def detect_language(t: str) -> str:
    if re.search(r"[؀-ۿ]", t):
        return "ar"
    if re.search(r"\b(je|les|des|une|pour|avec|robe|tenue|mon|ma|mes|budget restant)\b", t, re.I):
        return "fr"
    return "en"


def heuristic_understand(text: str) -> Intent:
    t = text.strip()
    low = t.lower()
    c = Constraints(query=normalize_query(t))
    c.occasion = next((k for k, rx in _OCC_RE.items() if rx.search(low)), None)
    c.category = next((k for k, rx in _CAT_RE.items() if rx.search(low)), None)
    c.color = next((col for col in COLORS if re.search(rf"\b{col}\b", low)), None)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:tnd|dt|dinars?|دينار|د\b)", low) or re.search(r"(?:under|below|max|budget(?: of)?|moins de|<)\s*(\d+(?:[.,]\d+)?)", low)
    if m:
        c.budget_max_tnd = float(m.group(1).replace(",", "."))
    m = re.search(r"(\d+|one|two|three|four|five|un|une|deux|trois)\s*(?:outfits?|tenues?|looks?)", low)
    if m:
        c.n_outfits = int(m.group(1)) if m.group(1).isdigit() else _NUM[m.group(1)]
    c.season = "winter" if re.search(r"winter|hiver|شتاء", low) else "summer" if re.search(r"summer|été|ete\b|صيف", low) else None
    c.weather = "rainy" if _RX["rain"].search(low) else None
    c.wants_purchase = bool(_RX["purchase"].search(low))
    c.wants_outfits = bool(_RX["outfit"].search(low))
    c.wardrobe_aware = bool(_RX["wardrobe"].search(low))
    c.asks_gaps = bool(_RX["gaps"].search(low))
    if _RX["should_buy"].search(low):
        name = "should_buy"
    elif _RX["budget_q"].search(low) and not (c.wants_purchase or c.wants_outfits):
        name = "budget"
    elif c.asks_gaps and not (c.wants_purchase or c.wants_outfits):
        name = "gaps"
    elif c.wants_outfits and not c.wants_purchase:
        name = "outfit"
    elif c.wants_purchase:
        name = "product_search"
    elif c.wants_outfits:
        name = "outfit"
    elif c.asks_gaps:
        name = "gaps"
    else:
        name = "chitchat"
    return Intent(name=name, constraints=c, language=detect_language(t), source="heuristic")


UNDERSTAND_SYSTEM = """You are the NLU layer of a fashion assistant. Convert the user message (EN/FR/Arabic/Tunisian Darija) to JSON ONLY.
Never compute scores or give advice. Schema:
{"name": "outfit|product_search|should_buy|gaps|budget|chitchat",
 "language": "en|fr|ar",
 "constraints": {"query": "<short English search phrase>", "occasion": "wedding|work|party|sport|casual|null",
   "budget_max_tnd": number|null, "category": "top|bottom|shoes|dress|outerwear|accessory|null", "n_outfits": int|null,
   "color": string|null, "season": "winter|summer|spring|autumn|null", "weather": "rainy|null",
   "wants_purchase": bool, "wants_outfits": bool, "wardrobe_aware": bool, "asks_gaps": bool}}
wants_purchase = user wants products to buy. wants_outfits = user wants outfits from owned clothes. wardrobe_aware = result must fit what they already own.
A photo or a product link sent by the user asking if they should buy it is "should_buy"."""


def compute_routing(intent: Intent) -> Intent:
    c, n, e = intent.constraints, intent.name, []
    if c.wants_purchase or n == "product_search":
        e.append("retrieval")
    if c.wants_outfits or n == "outfit" or (c.wardrobe_aware and c.wants_purchase):
        e.append("outfits")
    if c.asks_gaps or n == "gaps" or (c.wants_purchase and not c.category and c.occasion):
        e.append("gaps")
    intent.engines = sorted(set(e))
    intent.multi_constraint = n not in ("should_buy", "budget", "chitchat") and len(intent.engines) >= 2
    return intent


# ------------------------------------------------------------------ session
class Session:
    """Mémoire de conversation : intention précédente, dernier total dépensé, historique texte, photo en attente."""

    def __init__(self, user_id: str, session_id: str = ""):
        self.user_id = user_id
        self.session_id = session_id
        self.history: list[tuple[str, str]] = []
        self.prev: Optional[Intent] = None
        self.last_total: Optional[float] = None
        self.image: Optional[bytes] = None            # photo en attente (jamais enregistrée dans le Closet)
        self.image_at: float = 0.0
        self.shown_outfits: list[list[str]] = []      # tenues montrées au tour précédent (listes d'item_ids)
        self.rejected_outfits: list[list[str]] = []   # tenues refusées par l'utilisatrice : plus jamais reproposées
        self.touched: float = time.time()
        self.lock = threading.Lock()                  # une seule requête à la fois par conversation

    def context_text(self, n: int = 6) -> str:
        return "\n".join(f"{r}: {t}" for r, t in self.history[-n:])

    def recent_user_texts(self, n: int = 6) -> list[str]:
        return [t for r, t in self.history if r == "user"][-n:]


_FOLLOW = _kw_re(["cheaper", "less expensive", "moins cher", "another", "other", "different", "instead", "what about", "how about",
                  "also", "same", "aussi", "pareil", "أرخص", "ارخص", "كيف"])
_CHEAPER = _kw_re(["cheaper", "less expensive", "moins cher", "أرخص", "ارخص"])


def inherit(intent: Intent, session: Optional[Session], text: str) -> Intent:
    """Les relances (« moins cher », « et les chaussures ? », « 2 tenues ») reprennent les contraintes du tour précédent."""
    prev = session.prev if session else None
    if prev is None:
        return intent
    low = text.lower()
    n_words = len(low.split())
    c, p = intent.constraints, prev.constraints
    follow = n_words <= 6 or bool(_FOLLOW.search(low))
    if not follow or (intent.name == "chitchat" and n_words <= 3 and not _FOLLOW.search(low)):
        return intent                                 # « merci », « ok »
    for f in ("occasion", "budget_max_tnd", "category", "color", "season", "weather", "n_outfits"):
        if getattr(c, f) is None:
            setattr(c, f, getattr(p, f))
    for f in ("wants_purchase", "wants_outfits", "wardrobe_aware", "asks_gaps"):
        setattr(c, f, getattr(c, f) or getattr(p, f))
    if intent.name == "chitchat":
        intent.name = prev.name
    c.query = f"{p.query} {c.query}".strip()
    return intent


# « ces tenues ne sont pas adaptées au travail », « pas professionnel », « مش مناسب »... : une critique n'est PAS une nouvelle demande.
_CRITIQUE = re.compile(
    r"\b(not|n't|never)\b[\w\s]{0,25}\b(appropriate|suitable|professional|formal|smart|office|work|right|good|what i (asked|wanted))\b"
    r"|\b(inappropriate|unprofessional|too casual|too (formal|dressy|sporty|short)|wrong (outfit|look|style))\b"
    r"|\b(don't|do not|dont) like (these|them|it|this)\b"
    r"|\b(pas|ne)\s+(adapt|convien|professionnel|approprie|appropri)\w*"
    r"|(مش|موش|ماهيش|ماهوش|غير)\s*(مناسب|ملائم|رسمي|مهني)\w*", re.I)


def is_critique(text: str) -> bool:
    return bool(_CRITIQUE.search(text or ""))


def apply_feedback(intent: Intent, session: Optional[Session], text: str) -> Intent:
    """Une critique des tenues montrées : on les EXCLUT (le code, pas le LLM) et on garde la demande précédente."""
    prev = session.prev if session else None
    if prev is None or not is_critique(text):
        return intent
    intent.feedback = "reject"
    c, p = intent.constraints, prev.constraints
    for f in ("occasion", "budget_max_tnd", "category", "color", "season", "weather", "n_outfits"):
        if getattr(c, f) is None:
            setattr(c, f, getattr(p, f))
    if intent.name in ("chitchat", "budget"):
        intent.name = prev.name
    if prev.name == "outfit" or p.wants_outfits:
        intent.name, c.wants_outfits = "outfit", True
    known = {frozenset(x) for x in session.rejected_outfits}
    for ids in session.shown_outfits:
        if ids and frozenset(ids) not in known:
            session.rejected_outfits.append(list(ids))
            known.add(frozenset(ids))
    session.rejected_outfits[:] = session.rejected_outfits[-30:]
    session.shown_outfits = []
    return intent


def apply_cheaper(intent: Intent, session: Optional[Session], text: str) -> Intent:
    if session and _CHEAPER.search(text.lower()):
        base = session.last_total or (session.prev.constraints.budget_max_tnd if session.prev else None)
        if base:
            intent.constraints.budget_max_tnd = float(round(0.8 * base))
    return intent


def _extract_json_object(raw: str) -> dict:
    """Premier objet JSON complet d'un texte, sans supposer qu'une regex le trouve."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("The model returned no text for intent extraction.")
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    decoder = json.JSONDecoder()
    for pos, char in enumerate(cleaned):
        if char == "{":
            try:
                obj, _ = decoder.raw_decode(cleaned[pos:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    raise ValueError(f"The model response did not contain a valid JSON object. Preview: {cleaned[:300]!r}")


def _as_float(v) -> Optional[float]:
    try:
        x = float(str(v).replace(",", ".").strip())
        return x if x > 0 else None
    except (TypeError, ValueError):
        return None


def coerce_constraints(raw: dict, text: str) -> dict:
    """Neutralise les valeurs hors vocabulaire : l'intention est un indice, pas un contrat."""
    c = {k: v for k, v in raw.items() if v not in ("null", "", None)}
    c["query"] = str(c.get("query") or normalize_query(text))[:200]
    c["occasion"] = canon_occasion(c.get("occasion"))
    cat = str(c.get("category") or "").strip().lower()
    c["category"] = cat if cat in CATEGORY_NAMES else None
    c["budget_max_tnd"] = _as_float(c.get("budget_max_tnd"))
    n = c.get("n_outfits")
    try:
        c["n_outfits"] = max(1, min(5, int(n))) if n is not None else None
    except (TypeError, ValueError):
        c["n_outfits"] = None
    season = str(c.get("season") or "").strip().lower()
    c["season"] = season if season in SEASON_NAMES else None
    c["weather"] = "rainy" if str(c.get("weather") or "").strip().lower() == "rainy" else None
    color = str(c.get("color") or "").strip().lower()
    c["color"] = color[:30] or None
    for flag in ("wants_purchase", "wants_outfits", "wardrobe_aware", "asks_gaps"):
        c[flag] = bool(c.get(flag))
    return {k: v for k, v in c.items() if v is not None}


def understand(text: str, llm=None, session: Optional[Session] = None, use_llm: bool = True, has_image: bool = False) -> Intent:
    """Extraction d'intention par le LLM. Ne retombe JAMAIS en silence sur les heuristiques (comme le notebook) :
    une panne remonte en RuntimeError et le service la transforme en message explicite. `use_llm=False` est réservé
    aux tests déterministes."""
    if not use_llm:
        return compute_routing(apply_feedback(apply_cheaper(inherit(heuristic_understand(text), session, text), session, text), session, text))
    if llm is None or not llm.live:
        raise RuntimeError("Intent extraction is unavailable: no live LLM client.")
    ctx = ""
    if session and session.prev:
        ctx = ("Previous turn constraints (reuse them if the new message is a follow-up such as 'cheaper', 'what about shoes', 'and 2 outfits'): "
               + json.dumps(session.prev.constraints.model_dump(exclude_none=True, exclude={"query"})) + "\n")
    if has_image:
        ctx += "The user attached a photo of a piece with this message.\n"
    prompt = (ctx + "User message: " + text + "\n\nReturn exactly one valid JSON object matching the schema. Do not include analysis, "
              "reasoning, markdown, or any text outside the JSON object. Use null for unknown optional values.")
    try:
        raw = llm.complete(UNDERSTAND_SYSTEM, prompt, max_tokens=1600, json_mode=False)
        js = _extract_json_object(raw)
        if not isinstance(js.get("constraints"), dict):
            raise ValueError("JSON is missing the 'constraints' object.")
        name = js.get("name") if js.get("name") in INTENT_NAMES else "chitchat"
        lang = js.get("language") if js.get("language") in ("en", "fr", "ar") else detect_language(text)
        intent = Intent(name=name, language=lang, constraints=Constraints(**coerce_constraints(js["constraints"], text)), source="llm")
        intent = apply_cheaper(intent, session, text)
        intent = inherit(intent, session, text)
        intent = apply_feedback(intent, session, text)
        return compute_routing(intent)
    except Exception as e:
        # Échec visible avec la cause racine ; on ne masque pas une panne du LLM par une route heuristique.
        raise RuntimeError(f"Intent extraction failed ({type(e).__name__}: {e}). No heuristic fallback was used.") from e
