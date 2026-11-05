"""Faits de mode structurés, complémentaires au score du modèle appris."""
from __future__ import annotations
import itertools, math
from collections import Counter
from typing import Any, Optional
import numpy as np

from .adapter import M3Item
from .contracts import CompatibilityResult, EvidenceFact

# ---------------------------------------------------------------- couleurs
PALETTE_HEX = {
    "black": "#111111", "white": "#F5F5F5", "grey": "#8C8C8C", "beige": "#D9C3A0", "cream": "#F3E9D2",
    "brown": "#6B4423", "camel": "#C19A6B", "navy": "#1F2A44", "denim": "#3B5B92", "blue": "#2E5FA8",
    "light_blue": "#9CC3E6", "red": "#C0392B", "burgundy": "#800020", "pink": "#F4A6C0", "orange": "#E67E22",
    "yellow": "#F1C40F", "mustard": "#D4A017", "green": "#2E8B57", "olive": "#708238", "khaki": "#BDB76B",
    "teal": "#008080", "purple": "#7D3C98", "lavender": "#B497D6", "gold": "#D4AF37", "silver": "#C0C0C0",
}
COLOR_SYNONYMS = {
    "noir": "black", "blanc": "white", "gris": "grey", "gray": "grey", "crème": "cream", "creme": "cream",
    "marron": "brown", "bleu marine": "navy", "marine": "navy", "bleu": "blue", "bleu_clair": "light_blue",
    "light blue": "light_blue", "rouge": "red", "bordeaux": "burgundy", "rose": "pink", "jaune": "yellow",
    "moutarde": "mustard", "vert": "green", "kaki": "khaki", "violet": "purple", "lavande": "lavender",
    "doré": "gold", "dore": "gold", "argenté": "silver", "argente": "silver", "jean": "denim",
    "navy blue": "navy", "off white": "cream", "off-white": "cream", "ivory": "cream", "maroon": "burgundy",
    "wine": "burgundy", "charcoal": "grey", "tan": "camel", "coffee brown": "brown", "taupe": "beige",
    "nude": "beige", "skin": "beige", "turquoise": "teal", "sea green": "teal", "lime green": "green",
    "olive green": "olive", "magenta": "pink", "rose gold": "gold", "peach": "orange", "rust": "orange",
    "mauve": "lavender", "violet": "purple", "bronze": "gold", "steel": "silver", "metallic": "silver",
}
NEUTRALS = {"black", "white", "grey", "beige", "cream", "brown", "camel", "navy", "denim", "khaki", "gold", "silver"}
CHROMA_NEUTRAL = 15.0


def hex_to_lab(hx: str) -> list[float]:
    hx = hx.lstrip("#")
    rgb = np.array([int(hx[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float64) / 255.0
    rgb = np.where(rgb > 0.04045, ((rgb + 0.055) / 1.055) ** 2.4, rgb / 12.92)
    xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]) @ rgb
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return [float(116 * f[1] - 16), float(500 * (f[0] - f[1])), float(200 * (f[1] - f[2]))]


def canonical_color(name: str) -> str:
    n = (name or "").strip().lower()
    n = COLOR_SYNONYMS.get(n, COLOR_SYNONYMS.get(n.replace("_", " "), n))
    return n.replace(" ", "_").replace("-", "_")


def _color_lab(c: dict) -> Optional[list[float]]:
    if c.get("lab") is not None:
        return list(c["lab"])
    if c.get("hex"):
        return hex_to_lab(c["hex"])
    name = canonical_color(c.get("name", ""))
    return hex_to_lab(PALETTE_HEX[name]) if name in PALETTE_HEX else None


# Porte de couleur des quasi-doublons. Mesuré sur les vraies paires tunisiennes (Partie 9b) : une boutique
# photographie chaque coloris d'un même modèle dans la même pose, et le cosinus SigLIP juge ces coloris plus proches
# que deux vues d'une même pièce. Deux pièces dont les couleurs principales (P1 : attributes.primary_color) sont
# nettement différentes ne sont donc jamais des doublons. ΔE76 ≤ 30 garde ensemble les noms voisins que P1 peut
# confondre d'une photo à l'autre (noir/marine 22, rouge/bordeaux 26, vert/olive 27, bleu/denim 11) et sépare
# noir/gris (53), olive/noir (> 41), vert/noir (> 50). Couleur inconnue → pas de porte (None).
COLOR_GATE_MAX_DELTA_E = 30.0


def primary_color_lab(it: M3Item) -> Optional[list[float]]:
    """Lab de la couleur principale (1re couleur reconnue de l'item), None si inconnue (« multi », vide…)."""
    for c in it.colors[:1]:
        return _color_lab(c)
    return None


def colors_compatible(a: M3Item, b: M3Item, max_delta_e: float = COLOR_GATE_MAX_DELTA_E) -> Optional[bool]:
    """True / False si les deux couleurs principales sont connues (ΔE76 ≤ max_delta_e), None sinon."""
    la, lb = primary_color_lab(a), primary_color_lab(b)
    if la is None or lb is None:
        return None
    return bool(np.linalg.norm(np.subtract(la, lb)) <= max_delta_e)


def color_delta_e(a: M3Item, b: M3Item) -> Optional[float]:
    """Écart ΔE76 entre les couleurs principales (None si l'une est inconnue)."""
    la, lb = primary_color_lab(a), primary_color_lab(b)
    return None if la is None or lb is None else float(np.linalg.norm(np.subtract(la, lb)))


def _circ_mean(hues):
    r = np.radians(hues)
    return float(np.degrees(np.arctan2(np.sin(r).mean(), np.cos(r).mean())) % 360)


def _hue_dist(h1, h2):
    d = abs(h1 - h2) % 360
    return min(d, 360 - d)


def color_harmony_fact(items: list[M3Item]) -> EvidenceFact:
    dom = []
    for it in items:
        cols = [c for c in it.colors if _color_lab(c) is not None]
        if not cols:
            continue
        c = max(cols, key=lambda c: c.get("proportion", 1.0))
        L, a, b = _color_lab(c)
        chroma = math.hypot(a, b)
        name = canonical_color(c["name"])
        neutral = name in NEUTRALS or chroma < CHROMA_NEUTRAL
        dom.append({"item_id": it.item_id, "color": name, "neutral": neutral,
                    "hue": (math.degrees(math.atan2(b, a)) % 360), "chroma": chroma})
    if len(dom) < 2:
        return EvidenceFact(facet="color_harmony", status="unknown", label="no_color_info",
                            details={"items_with_color": len(dom)}, source="rule:itten_v1", derived_from_model=False)
    chromatic = [d for d in dom if not d["neutral"]]
    # familles de teintes (tolérance 30°)
    families: list[list[float]] = []
    for d in sorted(chromatic, key=lambda d: d["hue"]):
        for fam in families:
            if _hue_dist(_circ_mean(fam), d["hue"]) <= 30:
                fam.append(d["hue"]); break
        else:
            families.append([d["hue"]])
    centers = [_circ_mean(f) for f in families]
    has_neutral = any(d["neutral"] for d in dom)
    k = len(centers)
    if k == 0:
        label, value = "neutral_base", 0.85
    elif k == 1:
        label, value = ("monochrome_accent", 0.9) if has_neutral else ("monochrome", 0.85)
    elif k == 2:
        dist = _hue_dist(*centers)
        if dist <= 60:
            label, value = "analogous", 0.8
        elif dist >= 150:
            label, value = "complementary", 0.72
        else:
            label, value = "contrast", 0.55
    elif k == 3:
        ds = [_hue_dist(a, b) for a, b in itertools.combinations(centers, 2)]
        label, value = ("triadic", 0.6) if all(abs(d - 120) <= 25 for d in ds) else ("busy", 0.4)
    else:
        label, value = "busy", 0.25
    status = "positive" if value >= 0.7 else "neutral" if value >= 0.5 else "negative"
    return EvidenceFact(facet="color_harmony", status=status, label=label, value=value,
                        details={"dominant_colors": {d["item_id"]: d["color"] for d in dom},
                                 "hue_families": len(centers), "neutral_share": round(sum(d["neutral"] for d in dom) / len(dom), 2)},
                        source="rule:itten_v1", derived_from_model=False)


# ---------------------------------------------------------------- style
STYLE_CONFLICTS = [{"sporty", "formal"}, {"sporty", "elegant"}, {"streetwear", "formal"}, {"sporty", "business"},
                   {"sporty", "party"}, {"home", "formal"}]


def style_coherence_fact(items: list[M3Item]) -> EvidenceFact:
    tagged = [it for it in items if it.style_tags]
    if len(tagged) < 2:
        return EvidenceFact(facet="style_coherence", status="unknown", label="no_style_info",
                            details={"items_with_style": len(tagged)}, source="rule:style_tags_v1", derived_from_model=False)
    counts = Counter(t for it in tagged for t in it.style_tags)
    dominant, n_dom = counts.most_common(1)[0]
    share = n_dom / len(tagged)
    present = set(counts)
    conflicts = [sorted(c) for c in STYLE_CONFLICTS if c <= present and
                 not any(c <= it.style_tags for it in tagged)]   # conflit entre pièces, pas dans une même pièce
    value = max(0.0, share - 0.3 * len(conflicts))
    if conflicts:
        label, status = "conflicting", "negative"
    elif share >= 0.67:
        label, status = "coherent", "positive"
    else:
        label, status = "mixed", "neutral"
    return EvidenceFact(facet="style_coherence", status=status, label=label, value=round(value, 3),
                        details={"dominant_style": dominant, "styles": sorted(present), "conflicts": conflicts},
                        source="rule:style_tags_v1", derived_from_model=False)


# ---------------------------------------------------------------- saison
def season_fact(items: list[M3Item], target_season: Optional[str] = None) -> EvidenceFact:
    tagged = [it for it in items if it.season_tags]
    if len(tagged) < 2 and not (target_season and tagged):
        return EvidenceFact(facet="season", status="unknown", label="no_season_info",
                            details={"items_with_season": len(tagged)}, source="rule:season_v1", derived_from_model=False)
    def fits(it, s):
        return s in it.season_tags or "all_season" in it.season_tags or \
            ("mid_season" in it.season_tags and s in {"spring", "autumn"})
    if target_season:
        ok = [it.item_id for it in tagged if fits(it, target_season)]
        value = len(ok) / len(tagged)
        label = "fits_target_season" if value == 1 else "partial_season_fit" if value >= 0.5 else "season_mismatch"
        details = {"target_season": target_season, "not_fitting": [it.item_id for it in tagged if it.item_id not in ok]}
    else:
        seasons = ["summer", "winter", "spring", "autumn"]
        shares = {s: sum(fits(it, s) for it in tagged) / len(tagged) for s in seasons}
        best = max(shares, key=shares.get)
        value = shares[best]
        label = "season_consistent" if value == 1 else "season_mismatch" if value < 0.5 else "partial_season_fit"
        details = {"best_common_season": best, "shares": shares}
    status = "positive" if value == 1 else "neutral" if value >= 0.5 else "negative"
    return EvidenceFact(facet="season", status=status, label=label, value=round(value, 3), details=details,
                        source="rule:season_v1", derived_from_model=False)


# ---------------------------------------------------------------- contexte (météo / occasion)
OCCASION_FORMALITY = {"wedding": 2, "mariage": 2, "interview": 2, "entretien": 2, "ceremony": 2,
                      "work": 1, "bureau": 1, "travail": 1, "dinner": 1, "soirée": 1.5, "party": 1,
                      "casual": 0, "weekend": 0, "university": 0, "fac": 0, "sport": 0, "beach": 0, "plage": 0}


def context_fact(items: list[M3Item], context: Optional[dict]) -> EvidenceFact:
    if not context:
        return EvidenceFact(facet="context", status="unknown", label="no_context", source="rule:context_v1",
                            derived_from_model=False)
    checks = []
    cats = {it.category for it in items}
    t = context.get("temperature_c")
    if t is not None:
        if t < 12 and "outerwear" not in cats:
            checks.append(("cold_no_outerwear", "negative"))
        elif t >= 26 and "outerwear" in cats:
            checks.append(("too_warm_outerwear", "negative"))
        else:
            checks.append(("weather_ok", "positive"))
    occ = (context.get("occasion") or "").lower()
    if occ in OCCASION_FORMALITY:
        f = [it.formality for it in items if it.formality is not None]
        if f:
            gap = abs(float(np.mean(f)) - OCCASION_FORMALITY[occ])
            checks.append(("formality_ok", "positive") if gap <= 0.5 else
                          ("formality_slight_gap", "neutral") if gap <= 1.0 else ("formality_gap", "negative"))
    if not checks:
        return EvidenceFact(facet="context", status="unknown", label="context_not_evaluable",
                            details={"context": context}, source="rule:context_v1", derived_from_model=False)
    statuses = [s for _, s in checks]
    status = "negative" if "negative" in statuses else "neutral" if "neutral" in statuses else "positive"
    value = statuses.count("positive") / len(statuses)
    return EvidenceFact(facet="context", status=status, label="+".join(c for c, _ in checks), value=round(value, 3),
                        details={"checks": dict(checks), "temperature_c": t, "occasion": occ or None},
                        source="rule:context_v1", derived_from_model=False)


# ---------------------------------------------------------------- style personnel (M1)
def personal_style_fact(items: list[M3Item], taste_vector: Optional[np.ndarray],
                        thresholds: tuple[float, float] = (0.6, 0.4)) -> EvidenceFact:
    """Thresholds on taste cosine, indicative and not calibrated on P2 user ratings."""
    if taste_vector is None:
        return EvidenceFact(facet="personal_style", status="unknown", label="no_taste_vector",
                            source="p2:taste_vector", derived_from_model=False)
    tv = np.asarray(taste_vector, np.float64)
    m = np.mean([it.embedding for it in items], axis=0)
    cos = float(m @ tv / (np.linalg.norm(m) * np.linalg.norm(tv) + 1e-12))
    status = "positive" if cos >= thresholds[0] else "neutral" if cos >= thresholds[1] else "negative"
    return EvidenceFact(facet="personal_style", status=status, label=f"taste_{status}", value=round(cos, 3),
                        details={"thresholds": list(thresholds), "thresholds_calibrated": False}, source="p2:taste_vector", derived_from_model=False)


def personal_style_from_wardrobe(items: list[M3Item], wardrobe: dict, min_items: int = 5,
                                 cuts: tuple[float, float] = (0.6, 0.3)) -> EvidenceFact:
    """Vecteur de goût provisoire tant que M1 (P3) n'en fournit pas : centroïde des AUTRES pièces de la garde-robe
    (les pièces de la tenue sont exclues, sinon la tenue se comparerait à elle-même). La tenue est située par rapport
    aux pièces de la garde-robe : percentile de sa proximité au centroïde parmi celles des autres pièces.
    cuts = (positif, neutre) sur ce percentile."""
    ids = {it.item_id for it in items}
    others = [np.asarray(v, np.float64) for k, v in wardrobe.items() if str(k) not in ids]
    if len(others) < min_items:
        return EvidenceFact(facet="personal_style", status="unknown", label="wardrobe_too_small",
                            details={"n_wardrobe": len(others), "min_items": min_items},
                            source="wardrobe_centroid", derived_from_model=False)
    M = np.stack(others); M /= np.linalg.norm(M, axis=1, keepdims=True)
    c = M.mean(0); c /= np.linalg.norm(c)
    ref = M @ c
    val = float(np.mean([np.asarray(it.embedding, np.float64) @ c / np.linalg.norm(it.embedding) for it in items]))
    pct = float((ref <= val).mean())
    status = "positive" if pct >= cuts[0] else "neutral" if pct >= cuts[1] else "negative"
    return EvidenceFact(facet="personal_style", status=status, label=f"wardrobe_{status}", value=round(pct, 3),
                        details={"cosine_to_centroid": round(val, 4), "percentile": round(pct, 3),
                                 "n_wardrobe": len(others), "cuts": list(cuts)},
                        source="wardrobe_centroid", derived_from_model=False)


# ---------------------------------------------------------------- score du modèle
def model_fact(comp: CompatibilityResult) -> EvidenceFact:
    status = {"high": "positive", "medium": "neutral", "low": "negative"}[comp.band]
    w = comp.weakest_pair
    return EvidenceFact(facet="model_compatibility", status=status, label=comp.band, value=round(comp.score, 4),
                        details={"robust_score": round(comp.robust_score, 4), "std": round(comp.std, 4),
                                 "weakest_pair": None if w is None else
                                 {"items": [w.item_a, w.item_b], "categories": [w.category_a, w.category_b],
                                  "probability": round(w.probability, 4)}},
                        source="model:siamese", derived_from_model=True)


# ---------------------------------------------------------------- explication de la similarité (paire de pièces)
SAME_COLOR_MAX_DELTA_E = 10.0     # sous ce ΔE : « même couleur » ; jusqu'à la porte de couleur : « couleurs proches »
SIMILAR_MIN_REDUNDANCY = 0.5      # même seuil que « Very similar » de My Wardrobe cleanup


def _main_color(it: M3Item) -> Optional[str]:
    return canonical_color(it.colors[0].get("name", "")) if it.colors else None


def _main_hex(it: M3Item) -> Optional[str]:
    """Couleur principale en hexadécimal, pour l'affichage (pastilles de couleur du front)."""
    if not it.colors:
        return None
    c = it.colors[0]
    return c.get("hex") or PALETTE_HEX.get(canonical_color(c.get("name", "")))


def visual_similarity_fact(sim, info: Optional[dict], redundancy: Optional[float]) -> EvidenceFact:
    """Cosinus FashionSigLIP comparé au seuil de doublon de la catégorie (le critère principal de la décision)."""
    det = {"cosine": round(sim.cosine, 4)}
    if sim.threshold is None:
        return EvidenceFact(facet="visual_similarity", status="unknown", label="no_threshold", value=sim.cosine,
                            details=det, source="model:fashionsiglip_cosine", derived_from_model=True)
    above = sim.cosine >= sim.threshold
    close = redundancy is not None and redundancy >= SIMILAR_MIN_REDUNDANCY
    label = "above_threshold" if above else "close_to_threshold" if close else "far_from_threshold"
    det.update(threshold=round(sim.threshold, 4), redundancy=None if redundancy is None else round(redundancy, 4),
               threshold_reliable=sim.threshold_reliable, threshold_precision=(info or {}).get("precision"))
    return EvidenceFact(facet="visual_similarity", status="positive" if above else "neutral" if close else "negative",
                        label=label, value=sim.cosine, details=det, source="model:fashionsiglip_cosine+threshold",
                        derived_from_model=True)


def color_match_fact(a: M3Item, b: M3Item, gate: Optional[float]) -> EvidenceFact:
    ca, cb, d = _main_color(a), _main_color(b), color_delta_e(a, b)
    det = {"color_a": ca, "color_b": cb, "hex_a": _main_hex(a), "hex_b": _main_hex(b),
           "delta_e": None if d is None else round(d, 1), "gate": gate,
           "same_color_max": SAME_COLOR_MAX_DELTA_E}
    if d is None:
        return EvidenceFact(facet="color_match", status="unknown", label="unknown_color", details=det,
                            source="rule:delta_e76", derived_from_model=False)
    label = ("same_color" if d <= SAME_COLOR_MAX_DELTA_E else
             "close_color" if gate is None or d <= gate else "different_color")
    status = {"same_color": "positive", "close_color": "neutral", "different_color": "negative"}[label]
    return EvidenceFact(facet="color_match", status=status, label=label, details=det, source="rule:delta_e76",
                        derived_from_model=False)


def category_match_fact(a: M3Item, b: M3Item) -> EvidenceFact:
    det = {"category_a": a.category, "category_b": b.category,
           "type_a": (a.raw_category or "").replace("_", " ").lower() or None,
           "type_b": (b.raw_category or "").replace("_", " ").lower() or None}
    if a.category != b.category:
        label, status = "different_category", "negative"
    elif det["type_a"] and det["type_a"] == det["type_b"]:
        label, status = "same_type", "positive"
    else:
        label, status = "same_category_other_type", "neutral"
    return EvidenceFact(facet="category_match", status=status, label=label, details=det, source="rule:category",
                        derived_from_model=False)


def attribute_match_fact(a: M3Item, b: M3Item) -> EvidenceFact:
    same, diff = [], []
    for key in ("pattern", "sleeve_length", "collar"):
        va, vb = getattr(a, key, None), getattr(b, key, None)
        if va and vb:
            (same if va == vb else diff).append({"attribute": key, "a": va, "b": vb})
    det = {"same": same, "different": diff}
    if not same and not diff:
        return EvidenceFact(facet="attribute_match", status="unknown", label="unknown_details", details=det,
                            source="rule:p1_attributes", derived_from_model=False)
    label = "same_details" if not diff else "different_details" if not same else "mixed_details"
    status = {"same_details": "positive", "different_details": "negative", "mixed_details": "neutral"}[label]
    return EvidenceFact(facet="attribute_match", status=status, label=label, details=det,
                        source="rule:p1_attributes", derived_from_model=False)


def _overlap_fact(facet: str, sa: set, sb: set, source: str) -> EvidenceFact:
    if not sa or not sb:
        return EvidenceFact(facet=facet, status="unknown", label="unknown", details={}, source=source,
                            derived_from_model=False)
    common = sorted(sa & sb)
    j = len(common) / len(sa | sb)
    label = "shared" if j >= 0.5 else "partly_shared" if common else "none_shared"
    return EvidenceFact(facet=facet, status={"shared": "positive", "partly_shared": "neutral",
                                             "none_shared": "negative"}[label],
                        label=label, value=round(j, 4),
                        details={"common": common, "a": sorted(sa), "b": sorted(sb)}, source=source,
                        derived_from_model=False)


def style_overlap_fact(a: M3Item, b: M3Item) -> EvidenceFact:
    return _overlap_fact("style_overlap", set(a.style_tags), set(b.style_tags), "rule:style_tags")


def season_overlap_fact(a: M3Item, b: M3Item) -> EvidenceFact:
    return _overlap_fact("season_overlap", set(a.season_tags), set(b.season_tags), "rule:season_tags")
