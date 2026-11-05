"""Explications par template FR/EN et validation des affirmations d'un texte (LLM ou autre)."""
from __future__ import annotations
import re
import unicodedata
from typing import Callable, Optional

from .contracts import Explanation, FashionEvidence, ValidationReport

CAT_NAMES = {
    "fr": {"top": "haut", "bottom": "bas", "outerwear": "veste", "dress": "robe", "shoes": "chaussures",
           "bag": "sac", "accessory": "accessoire", "jewellery": "bijou", "hat": "chapeau", "scarf": "foulard",
           "sunglasses": "lunettes", "other": "pièce"},
    "en": {"top": "top", "bottom": "bottom", "outerwear": "jacket", "dress": "dress", "shoes": "shoes",
           "bag": "bag", "accessory": "accessory", "jewellery": "jewellery", "hat": "hat", "scarf": "scarf",
           "sunglasses": "sunglasses", "other": "item"},
}
OCC_FR = {"wedding": "mariage", "work": "travail", "interview": "entretien", "party": "soirée", "casual": "quotidien"}

T = {
    "fr": {
        "model": {"high": "Score de compatibilité : {pct}% — selon le modèle, ces pièces vont bien ensemble.",
                  "medium": "Score de compatibilité : {pct}% — selon le modèle, l'association est incertaine.",
                  "low": "Score de compatibilité : {pct}% — selon le modèle, cette association est inhabituelle."},
        "weakest": "Point faible de la tenue : l'association {a} + {b} ({pct}%).",
        "no_weakest": "Aucun point faible marqué : toutes les paires de pièces sont au moins moyennement compatibles.",
        "facts_header": "Faits complémentaires (règles indépendantes du modèle) :",
        "color_harmony": {
            "neutral_base": "Les couleurs reposent sur une base neutre, facile à associer.",
            "monochrome": "Palette monochrome : une seule famille de couleur, rendu harmonieux.",
            "monochrome_accent": "Une seule couleur vive sur une base neutre : un accent harmonieux.",
            "analogous": "Couleurs voisines sur le cercle chromatique : une harmonie douce.",
            "complementary": "Couleurs complémentaires : un contraste fort mais harmonieux.",
            "contrast": "Couleurs contrastées : une association plus audacieuse, à assumer.",
            "triadic": "Trois familles de couleurs équilibrées : une association audacieuse, à assumer.",
            "busy": "Trop de familles de couleurs différentes : risque de surcharge visuelle."},
        "style_coherence": {
            "coherent": "Le style est cohérent ({dominant}).",
            "mixed": "Les styles sont mélangés ({styles}) : un mélange à assumer.",
            "conflicting": "Styles en conflit ({conflicts}) : l'ensemble manque d'unité."},
        "season": {
            "fits_target_season": "Toutes les pièces conviennent à la saison visée ({season}).",
            "season_consistent": "Les pièces conviennent à la même saison ({season}).",
            "partial_season_fit": "Certaines pièces sont moyennement adaptées à la saison ({season}).",
            "season_mismatch": "Les pièces ne sont pas prévues pour la même saison."},
        "context": {
            "cold_no_outerwear": "Il fait {t}°C : il manque une pièce chaude par-dessus.",
            "too_warm_outerwear": "Il fait {t}°C : la veste risque d'être de trop.",
            "weather_ok": "Tenue adaptée à la météo ({t}°C).",
            "formality_ok": "Niveau de formalité adapté à l'occasion ({occ}).",
            "formality_slight_gap": "Niveau de formalité moyennement aligné avec l'occasion ({occ}).",
            "formality_gap": "Niveau de formalité éloigné de l'occasion ({occ})."},
        "personal_style": {"positive": "Cohérent avec ton style personnel.",
                           "neutral": "Moyennement aligné avec ton style personnel.",
                           "negative": "Assez éloigné de ton style personnel."},
        "season_names": {"summer": "été", "winter": "hiver", "spring": "printemps", "autumn": "automne"},
    },
    "en": {
        "model": {"high": "Compatibility score: {pct}% — according to the model, these pieces go well together.",
                  "medium": "Compatibility score: {pct}% — according to the model, the combination is uncertain.",
                  "low": "Compatibility score: {pct}% — according to the model, this is an unusual combination."},
        "weakest": "Weakest link of the outfit: the {a} + {b} combination ({pct}%).",
        "no_weakest": "No marked weakest link: every pair of pieces is at least moderately compatible.",
        "facts_header": "Complementary facts (rules independent of the model):",
        "color_harmony": {
            "neutral_base": "The colours rest on a neutral base that is easy to match.",
            "monochrome": "Monochrome palette: a single colour family, a harmonious result.",
            "monochrome_accent": "A single bright colour on a neutral base: a harmonious accent.",
            "analogous": "Neighbouring colours on the colour wheel: a soft harmony.",
            "complementary": "Complementary colours: a strong yet harmonious contrast.",
            "contrast": "Contrasting colours: a bolder combination to own.",
            "triadic": "Three balanced colour families: a bold combination to own.",
            "busy": "Too many different colour families: risk of visual overload."},
        "style_coherence": {
            "coherent": "The style is coherent ({dominant}).",
            "mixed": "The styles are mixed ({styles}): a blend to own.",
            "conflicting": "Conflicting styles ({conflicts}): the outfit lacks unity."},
        "season": {
            "fits_target_season": "All pieces suit the target season ({season}).",
            "season_consistent": "The pieces suit the same season ({season}).",
            "partial_season_fit": "Some pieces are only moderately suited to the season ({season}).",
            "season_mismatch": "The pieces are not meant for the same season."},
        "context": {
            "cold_no_outerwear": "It is {t}°C: a warm outer layer is missing.",
            "too_warm_outerwear": "It is {t}°C: the jacket may be too much.",
            "weather_ok": "Outfit suited to the weather ({t}°C).",
            "formality_ok": "Formality level suited to the occasion ({occ}).",
            "formality_slight_gap": "Formality level moderately aligned with the occasion ({occ}).",
            "formality_gap": "Formality level far from the occasion ({occ})."},
        "personal_style": {"positive": "Consistent with your personal style.",
                           "neutral": "Moderately aligned with your personal style.",
                           "negative": "Rather far from your personal style."},
        "season_names": {"summer": "summer", "winter": "winter", "spring": "spring", "autumn": "autumn"},
    },
}


WEAK_PAIR_MAX = 0.30      # une paire n'est « point faible » que sous ce seuil (= limite de la bande basse)


def _pct(x: float) -> int:
    return int(round(100 * x))


def generate_template_explanation(ev: FashionEvidence, lang: str = "fr") -> Explanation:
    t, names = T[lang], CAT_NAMES[lang]
    comp = ev.compatibility
    lines = [t["model"][comp.band].format(pct=_pct(comp.score))]
    w = comp.weakest_pair
    if w is not None and len(comp.pairs) > 1:
        # point faible annoncé seulement s'il l'est vraiment : paire sous WEAK_PAIR_MAX (même seuil que la bande basse)
        if w.probability < WEAK_PAIR_MAX:
            lines.append(t["weakest"].format(a=names[w.category_a], b=names[w.category_b], pct=_pct(w.probability)))
        else:
            lines.append(t["no_weakest"])
    facts = []
    for f in ev.facts:
        if f.facet == "model_compatibility" or f.status == "unknown":
            continue
        if f.facet == "color_harmony":
            facts.append(t["color_harmony"][f.label])
        elif f.facet == "style_coherence":
            facts.append(t["style_coherence"][f.label].format(
                dominant=f.details.get("dominant_style"), styles=", ".join(f.details.get("styles", [])),
                conflicts=", ".join("/".join(c) for c in f.details.get("conflicts", []))))
        elif f.facet == "season":
            s = f.details.get("target_season") or f.details.get("best_common_season") or ""
            facts.append(t["season"][f.label].format(season=t["season_names"].get(s, s)))
        elif f.facet == "context":
            occ = f.details.get("occasion") or ""
            occ = OCC_FR.get(occ, occ) if lang == "fr" else occ
            for chk in f.details.get("checks", {}):
                facts.append(t["context"][chk].format(t=f.details.get("temperature_c"), occ=occ))
        elif f.facet == "personal_style":
            facts.append(t["personal_style"][f.status])
    if facts:
        lines.append(t["facts_header"])
        lines.extend(f"- {s}" for s in facts)
    return Explanation(language=lang, text="\n".join(lines), generator="template_v1", validated=True)


# ------------------------------------------------------------------ validator
def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


# Convention des lexiques : "mot" = mot entier ; "prefixe*" = tout mot commençant par ce préfixe.
FACET_KEYWORDS = [  # ordre = priorité
    ("personal_style", ["style personnel", "ton style", "tes gouts", "your style", "personal style", "your taste"]),
    ("model_compatibility", ["compatib*", "vont bien ensemble", "vont ensemble", "vont parfaitement ensemble",
                             "vont tres bien ensemble", "vont mal ensemble", "vont pas ensemble", "go well together",
                             "go together", "go perfectly together", "work together", "assorti*", "matching outfit"]),
    ("color_harmony", ["couleur*", "palette*", "chromatique*", "teinte*", "colour*", "color*", "neutre*", "neutral*"]),
    ("season", ["saison*", "season*", "ete", "hiver", "printemps", "automne", "summer", "winter"]),
    ("context", ["meteo", "weather", "occasion*", "formalit*", "formality", "il fait", "it is"]),
    ("style_coherence", ["style*"]),
]
INFO_MARKERS = ["point faible", "weakest", "faits complementaires", "complementary facts",
                "score de compatibilite :", "compatibility score:"]
NEG_WORDS = ["conflit*", "surcharge*", "incompatible*", "peu compatible*", "manque*", "eloigne*", "de trop", "risque*",
             "jure*", "clash*", "mismatch*", "poorly", "overload*", "lacks", "missing", "too much", "far from",
             "ne vont pas", "ne sont pas", "pas adapte*", "not suited", "not meant", "don't", "do not", "doesn't",
             "mal assorti*", "a eviter", "avoid*", "mauvais*", "bad"]
NEUTRAL_WORDS = ["moyennement", "acceptable", "incertain*", "uncertain", "moderately", "a assumer", "to own", "audacieu*", "bolder", "bold",
                 "melange*", "mixed", "certaines", "some pieces"]
POS_WORDS = ["harmon*", "coheren*", "consistent", "adapte*", "suited", "vont bien", "go well", "parfait*", "perfect*",
             "excellent*", "tres compatible*", "highly compatible", "reussi*", "great", "facile a associer",
             "easy to match", "conviennent", "suit", "ideal*", "correspond*"]
STRONG_POS = ["parfait*", "perfect*", "excellent*", "tres compatible*", "highly compatible", "ideal*", "impeccable*"]
CATEGORY_WORDS = {
    "shoes": ["chaussure*", "basket*", "sneaker*", "escarpin*", "sandale*", "botte*", "shoe*", "boots", "heels"],
    "bag": ["sac", "sacs", "sacoche*", "handbag*", "bag", "bags"],
    "outerwear": ["veste*", "manteau*", "blazer*", "jacket*", "coat*", "cardigan*"],
    "dress": ["robe", "robes", "jebba*", "kaftan*", "caftan*", "dress", "dresses", "jumpsuit*", "combinaison*"],
    "bottom": ["pantalon*", "jupe*", "jean", "jeans", "short", "shorts", "trousers", "pants", "skirt*"],
    "top": ["chemise*", "t-shirt*", "blouse*", "pull", "pulls", "shirt*", "sweater*", "hoodie*", "top", "tops"],
    "hat": ["chapeau*", "casquette*", "hat", "hats", "cap", "caps"],
    "scarf": ["foulard*", "echarpe*", "scarf", "scarves"],
    "jewellery": ["bijou*", "collier*", "bracelet*", "boucle* d'oreille*", "necklace*", "earring*", "jewel*"],
    "sunglasses": ["lunettes", "sunglasses"],
}
_RX_CACHE: dict = {}


def _rx(word: str):
    if word not in _RX_CACHE:
        parts = [re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w) for w in word.split(" ")]
        _RX_CACHE[word] = re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)")
    return _RX_CACHE[word]


def _has(s: str, words) -> bool:
    return any(_rx(w).search(s) for w in words)


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip(" -•\t") for p in parts if p and p.strip(" -•\t")]


def _polarity(s: str) -> str:
    if _has(s, NEG_WORDS):
        return "negative"
    if _has(s, NEUTRAL_WORDS):
        return "neutral"
    if _has(s, POS_WORDS):
        return "positive"
    return "none"


def _allowed_numbers(ev: FashionEvidence) -> list[float]:
    vals = [ev.compatibility.score, ev.compatibility.mean, ev.compatibility.robust_score, ev.compatibility.min_pair]
    vals += [p.probability for p in ev.compatibility.pairs]
    vals += [f.value for f in ev.facts if f.value is not None]
    return [100 * v for v in vals]


def validate_explanation_claims(text: str, ev: FashionEvidence, tol_pct: float = 1.5) -> ValidationReport:
    violations: list[str] = []
    allowed = _allowed_numbers(ev)
    temp = (ev.context or {}).get("temperature_c")
    status = {f.facet: f.status for f in ev.facts}
    present = set(ev.categories.values())
    sents = _sentences(text)
    for raw in sents:
        s = " " + _strip_accents(raw.lower()) + " "
        # 1) chiffres
        for m in re.finditer(r"(\d{1,3}(?:[.,]\d+)?)\s?%", s):
            v = float(m.group(1).replace(",", "."))
            if not any(abs(v - a) <= tol_pct for a in allowed):
                violations.append(f"Chiffre non justifié par les calculs : {m.group(0).strip()} — « {raw} »")
        for m in re.finditer(r"(-?\d{1,2}(?:[.,]\d+)?)\s?°\s?c", s):
            if temp is None or abs(float(m.group(1).replace(",", ".")) - temp) > 0.5:
                violations.append(f"Température non conforme au contexte : {m.group(0).strip()} — « {raw} »")
        # 4) catégories hallucinées
        for cat, words in CATEGORY_WORDS.items():
            if cat not in present and _has(s, words):
                if cat == "outerwear" and _has(s, ["manque*", "missing"]):
                    continue    # recommandation d'ajouter une veste : légitime
                violations.append(f"Mentionne une pièce absente de la tenue ({cat}) — « {raw} »")
        if any(mk in s for mk in INFO_MARKERS):
            # phrase informative (score chiffré / maillon faible) : seule la polarité globale est contrôlée
            if "score" in s:
                pol = _polarity(s)
                band = ev.compatibility.band
                if (band == "low" and pol == "positive") or (band == "high" and pol == "negative"):
                    violations.append(f"Verdict global contraire au score ({band}) — « {raw} »")
            continue
        facet = next((f for f, kws in FACET_KEYWORDS if _has(s, kws)), None)
        if facet is None:
            continue
        pol = _polarity(s)
        st = status.get(facet, "unknown")
        if facet == "context" and st != "unknown":
            # la facette contexte regroupe plusieurs vérifications (météo, formalité) : on compare la phrase
            # à SA vérification, pas au statut global de la facette
            checks = (ev.fact("context").details or {}).get("checks", {})
            kind = "formality" if _has(s, ["formalit*", "formality", "occasion*"]) else "weather"
            sub = [v for k, v in checks.items() if k.startswith("formality") == (kind == "formality")]
            if sub:
                st = "negative" if "negative" in sub else "neutral" if "neutral" in sub else "positive"
        # 3) facette sans preuve
        if st == "unknown" and pol != "none":
            violations.append(f"Affirmation sur « {facet} » sans fait calculé — « {raw} »")
            continue
        # 2) polarité contradictoire  /  5) verdict global
        if facet == "model_compatibility":
            band = ev.compatibility.band
            if (band == "low" and pol == "positive") or (band == "high" and pol == "negative") or \
               (band != "high" and _has(s, STRONG_POS)):
                violations.append(f"Verdict global contraire au score ({band}, {ev.compatibility.score:.0%}) — « {raw} »")
        elif (st == "negative" and pol == "positive") or (st == "positive" and pol == "negative"):
            violations.append(f"Contredit le fait « {facet} » (statut {st}) — « {raw} »")
    return ValidationReport(valid=not violations, violations=violations, checked_sentences=len(sents))


def explain(ev: FashionEvidence, lang: str = "fr",
            rewriter: Optional[Callable[[str, FashionEvidence, str], str]] = None) -> Explanation:
    """Template par défaut ; réécriture optionnelle (LLM) validée, sinon repli sur le template."""
    base = generate_template_explanation(ev, lang)
    if rewriter is None:
        return base
    try:
        text = rewriter(base.text, ev, lang)
    except Exception as e:     # le LLM ne doit jamais casser le service
        return base.model_copy(update={"generator": "template_v1(fallback)", "violations": [f"rewriter error: {e}"]})
    rep = validate_explanation_claims(text, ev)
    if rep.valid:
        return Explanation(language=lang, text=text, generator="llm", validated=True)
    return base.model_copy(update={"generator": "template_v1(fallback)", "violations": rep.violations})


# ---------------------------------------------------------------- explication de la similarité (paire de pièces)
from .contracts import SimilarityEvidence  # noqa: E402

ATTR_FR = {"plain": "uni", "solid": "uni", "striped": "rayé", "stripes": "rayé", "checked": "à carreaux",
           "check": "à carreaux", "plaid": "à carreaux", "floral": "fleuri", "printed": "imprimé", "print": "imprimé",
           "graphic": "imprimé graphique", "dotted": "à pois", "polka dot": "à pois", "animal": "imprimé animal",
           "sleeveless": "sans manches", "short": "courtes", "short sleeve": "courtes", "elbow length": "mi-longues",
           "three quarter": "trois-quarts", "wrist length": "longues", "long": "longues", "long sleeve": "longues",
           "present": "avec col", "absent": "sans col", "yes": "avec col", "no": "sans col"}
ATTR_NAME = {"fr": {"pattern": "motif", "sleeve_length": "manches", "collar": "col"},
             "en": {"pattern": "pattern", "sleeve_length": "sleeves", "collar": "collar"}}
STYLE_SEASON_FR = {"summer": "été", "winter": "hiver", "spring": "printemps", "autumn": "automne"}

TS = {
    "fr": {
        "duplicate_color_ok": "Doublon probable : similarité visuelle de {sim}%, au-dessus du seuil de doublon des pièces « {cat} » ({thr}%), et couleurs principales {col}.",
        "duplicate_color_unknown": "Doublon probable : similarité visuelle de {sim}%, au-dessus du seuil de doublon des pièces « {cat} » ({thr}%). Couleur principale inconnue : elle n'a pas pu être vérifiée.",
        "similar_color_gate": "Pièces très ressemblantes (similarité visuelle de {sim}%, au-dessus du seuil de {thr}%), mais pas un doublon : les couleurs principales sont nettement différentes ({ca} / {cb}).",
        "similar_below": "Pièces proches, mais pas un doublon : similarité visuelle de {sim}%, sous le seuil de doublon des pièces « {cat} » ({thr}%).",
        "different_below": "Pièces différentes : similarité visuelle de {sim}%, loin du seuil de doublon des pièces « {cat} » ({thr}%).",
        "different_category": "Pas un doublon : ce sont des pièces de catégories différentes ({a} et {b}).",
        "col": {"same_color": "identiques", "close_color": "proches"},
        "unreliable": "Attention : le seuil de doublon de cette catégorie est peu fiable{prec} ; à prendre comme un signal souple.",
        "prec": " (précision mesurée {p}%)",
        "others": "Autres points (non utilisés pour la décision) :",
        "color_match": {"same_color": "Même couleur principale ({ca}).", "close_color": "Couleurs principales proches ({ca} / {cb}).",
                        "different_color": "Couleurs principales différentes ({ca} / {cb})."},
        "category_match": {"same_type": "Même type de pièce ({ta}).",
                           "same_category_other_type": "Même catégorie, mais types différents ({ta} / {tb})."},
        "attr_same": "Mêmes détails : {items}.", "attr_diff": "Détails différents : {items}.",
        "style": {"shared": "Styles en commun : {common}.", "partly_shared": "Quelques styles en commun : {common}.",
                  "none_shared": "Aucun style en commun ({a} / {b})."},
        "season": {"shared": "Mêmes saisons : {common}.", "partly_shared": "Une saison en commun : {common}.",
                   "none_shared": "Pas de saison en commun ({a} / {b})."},
    },
    "en": {
        "duplicate_color_ok": "Likely duplicate: visual similarity of {sim}%, above the duplicate threshold for “{cat}” items ({thr}%), and the main colours are {col}.",
        "duplicate_color_unknown": "Likely duplicate: visual similarity of {sim}%, above the duplicate threshold for “{cat}” items ({thr}%). Main colour unknown: it could not be checked.",
        "similar_color_gate": "Very alike pieces (visual similarity of {sim}%, above the {thr}% threshold), but not a duplicate: the main colours are clearly different ({ca} / {cb}).",
        "similar_below": "Close pieces, but not a duplicate: visual similarity of {sim}%, below the duplicate threshold for “{cat}” items ({thr}%).",
        "different_below": "Different pieces: visual similarity of {sim}%, far from the duplicate threshold for “{cat}” items ({thr}%).",
        "different_category": "Not a duplicate: these pieces belong to different categories ({a} and {b}).",
        "col": {"same_color": "identical", "close_color": "close"},
        "unreliable": "Note: the duplicate threshold for this category is not very reliable{prec}; treat it as a soft signal.",
        "prec": " (measured precision {p}%)",
        "others": "Other points (not used for the decision):",
        "color_match": {"same_color": "Same main colour ({ca}).", "close_color": "Close main colours ({ca} / {cb}).",
                        "different_color": "Different main colours ({ca} / {cb})."},
        "category_match": {"same_type": "Same type of piece ({ta}).",
                           "same_category_other_type": "Same category, but different types ({ta} / {tb})."},
        "attr_same": "Same details: {items}.", "attr_diff": "Different details: {items}.",
        "style": {"shared": "Shared styles: {common}.", "partly_shared": "Some shared styles: {common}.",
                  "none_shared": "No shared style ({a} / {b})."},
        "season": {"shared": "Same seasons: {common}.", "partly_shared": "One shared season: {common}.",
                   "none_shared": "No shared season ({a} / {b})."},
    },
}


def _attr_txt(v: str, lang: str) -> str:
    return ATTR_FR.get(v, v) if lang == "fr" else v


def _attr_item(d: dict, lang: str, same: bool) -> str:
    name = ATTR_NAME[lang][d["attribute"]]
    if same:
        v = _attr_txt(d["a"], lang)
        if d["attribute"] == "collar" and lang == "fr":
            return v                                     # « avec col » / « sans col »
        return f"{name} {v}" if lang == "fr" else f"{v} {name}"
    return f"{name} ({_attr_txt(d['a'], lang)} / {_attr_txt(d['b'], lang)})"


def _lst(xs, lang: str, seasons: bool = False) -> str:
    xs = [STYLE_SEASON_FR.get(x, x) if (seasons and lang == "fr") else x for x in xs]
    return ", ".join(x.replace("_", " ") for x in xs)


def generate_similarity_explanation(ev: SimilarityEvidence, lang: str = "fr") -> Explanation:
    t, names = TS[lang], CAT_NAMES[lang]
    s = ev.similarity
    vis, col = ev.fact("visual_similarity"), ev.fact("color_match")
    cd = col.details if col else {}
    ca, cb = cd.get("color_a") or "?", cd.get("color_b") or "?"
    cat = names.get(s.category_a, s.category_a)
    sim, thr = _pct(s.cosine), (None if s.threshold is None else _pct(s.threshold))
    color_in_lead = False
    if ev.verdict == "different" and "different_category" in ev.decision:
        lead = t["different_category"].format(a=names.get(s.category_a, s.category_a),
                                              b=names.get(s.category_b, s.category_b))
    elif ev.verdict == "duplicate":
        color_in_lead = True
        if col and col.label in ("same_color", "close_color"):
            lead = t["duplicate_color_ok"].format(sim=sim, cat=cat, thr=thr, col=t["col"][col.label])
        else:
            lead = t["duplicate_color_unknown"].format(sim=sim, cat=cat, thr=thr)
    elif "color_gate" in ev.decision:
        color_in_lead = True
        lead = t["similar_color_gate"].format(sim=sim, thr=thr, ca=ca, cb=cb)
    elif ev.verdict == "similar":
        lead = t["similar_below"].format(sim=sim, cat=cat, thr=thr)
    else:
        lead = t["different_below"].format(sim=sim, cat=cat, thr=thr)
    lines = [lead]
    if s.threshold is not None and s.threshold_reliable is False:
        p = (vis.details or {}).get("threshold_precision") if vis else None
        lines.append(t["unreliable"].format(prec="" if p is None else t["prec"].format(p=_pct(p))))
    others = []
    if col and col.status != "unknown" and not color_in_lead:
        others.append(t["color_match"][col.label].format(ca=ca, cb=cb))
    cm = ev.fact("category_match")
    if cm and cm.label in t["category_match"]:
        others.append(t["category_match"][cm.label].format(ta=cm.details.get("type_a") or cat,
                                                           tb=cm.details.get("type_b") or cat))
    am = ev.fact("attribute_match")
    if am and am.status != "unknown":
        if am.details.get("same"):
            others.append(t["attr_same"].format(items=", ".join(_attr_item(d, lang, True) for d in am.details["same"])))
        if am.details.get("different"):
            others.append(t["attr_diff"].format(items=", ".join(_attr_item(d, lang, False) for d in am.details["different"])))
    for facet, key, seasons in (("style_overlap", "style", False), ("season_overlap", "season", True)):
        f = ev.fact(facet)
        if f and f.status != "unknown":
            d = f.details
            others.append(t[key][f.label].format(common=_lst(d["common"], lang, seasons),
                                                 a=_lst(d["a"], lang, seasons), b=_lst(d["b"], lang, seasons)))
    if others:
        lines.append(t["others"])
        lines.extend(f"- {o}" for o in others)
    return Explanation(language=lang, text="\n".join(lines), generator="template_v1", validated=True)


SIM_DUP_WORDS = [r"doublon", r"duplicate"]
SIM_THRESHOLD_NAME = r"seuils? de doublon|duplicate thresholds?"
SIM_NEG = [r"\bpas\b", r"\bnot\b", r"\bne peuvent\b", r"\bcannot\b", r"\bjamais\b", r"\bnever\b", r"\bno\b"]
SIM_SAME_COLOR = [r"meme couleur", r"couleurs? (principales? )?(sont )?(identiques|proches)", r"same (main )?colou?r",
                  r"(close|similar|identical) (main )?colou?rs?", r"colou?rs? (are )?(identical|close|similar)"]
SIM_DIFF_COLOR = [r"couleurs? (principales? )?(sont )?(nettement )?differentes", r"different (main )?colou?rs?",
                  r"colou?rs? (are )?(clearly )?different"]
SIM_SAME_CAT = [r"meme (categorie|type)", r"same (category|type)"]
SIM_DIFF_CAT = [r"categories differentes", r"different categories"]


def _any(s: str, pats) -> bool:
    return any(re.search(p, s) for p in pats)


def validate_similarity_claims(text: str, ev: SimilarityEvidence, tol_pct: float = 1.5) -> ValidationReport:
    """Vérifie un texte (LLM ou autre) contre les faits calculés : chiffres, verdict doublon, couleurs, catégories."""
    s0 = ev.similarity
    vis = ev.fact("visual_similarity")
    allowed = [s0.cosine] + ([s0.threshold] if s0.threshold is not None else [])
    if ev.redundancy is not None:
        allowed.append(ev.redundancy)
    p = (vis.details or {}).get("threshold_precision") if vis else None
    if p is not None:
        allowed.append(p)
    allowed = [100 * v for v in allowed]
    col = ev.fact("color_match")
    col_label = col.label if col else "unknown_color"
    same_cat = s0.category_a == s0.category_b
    violations: list[str] = []
    sents = _sentences(text)
    for raw in sents:
        s = " " + _strip_accents(raw.lower()) + " "
        for m in re.finditer(r"(?<![\w-])(-?\d{1,3}(?:[.,]\d+)?)\s?%", s):   # cosinus négatif possible
            v = float(m.group(1).replace(",", "."))
            if not any(abs(v - a) <= tol_pct for a in allowed):
                violations.append(f"Chiffre non justifié par les calculs : {m.group(0).strip()} — « {raw} »")
        # « seuil de doublon » / « duplicate threshold » nomme le seuil : ce n'est pas une affirmation de doublon
        s_dup = re.sub(SIM_THRESHOLD_NAME, " ", s)
        if _any(s_dup, SIM_DUP_WORDS):
            negated = _any(s_dup, SIM_NEG)
            if ev.verdict == "duplicate" and negated:
                violations.append(f"Nie un doublon alors que M3 conclut à un doublon — « {raw} »")
            elif ev.verdict != "duplicate" and not negated:
                violations.append(f"Affirme un doublon alors que M3 n'en voit pas ({ev.verdict}) — « {raw} »")
        if _any(s, SIM_SAME_COLOR) and col_label not in ("same_color", "close_color"):
            violations.append(f"Couleurs dites proches, contraire au fait couleur ({col_label}) — « {raw} »")
        if _any(s, SIM_DIFF_COLOR) and col_label != "different_color":
            violations.append(f"Couleurs dites différentes, contraire au fait couleur ({col_label}) — « {raw} »")
        if _any(s, SIM_SAME_CAT) and not same_cat:
            violations.append(f"Même catégorie affirmée, alors que les catégories diffèrent — « {raw} »")
        if _any(s, SIM_DIFF_CAT) and same_cat:
            violations.append(f"Catégories dites différentes, alors que c'est la même — « {raw} »")
    return ValidationReport(valid=not violations, violations=violations, checked_sentences=len(sents))


def explain_similarity(ev: SimilarityEvidence, lang: str = "fr",
                       rewriter: Optional[Callable[[str, SimilarityEvidence, str], str]] = None) -> Explanation:
    """Template par défaut ; réécriture optionnelle (LLM) validée, sinon repli sur le template."""
    base = generate_similarity_explanation(ev, lang)
    if rewriter is None:
        return base
    try:
        text = rewriter(base.text, ev, lang)
    except Exception as e:
        return base.model_copy(update={"generator": "template_v1(fallback)", "violations": [f"rewriter error: {e}"]})
    rep = validate_similarity_claims(text, ev)
    if rep.valid:
        return Explanation(language=lang, text=text, generator="llm", validated=True)
    return base.model_copy(update={"generator": "template_v1(fallback)", "violations": rep.violations})
