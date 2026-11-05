"""Pure style algorithm integration: Eya's math + DressMe outfit events.

No database or new model: all images/text use FashionSigLIP vectors from P1.
No likes on individual closet pieces. Only *currently favorite* saved outfits
contribute positive feedback; removing a favorite removes its signal.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping, Sequence

import numpy as np

from app.modules.personalization.config import settings
from app.modules.personalization.contracts import (
    Category, ItemRepresentation, QuizAnswers, Season, Style, WardrobeEntry,
)
from app.modules.personalization.services.user_modeling.prior import compute_prior_from_quiz
from app.modules.personalization.services.user_modeling.taste_vector import blend, wardrobe_centroid
from app.modules.personalization.services.user_modeling.feedback import FeedbackEvent, apply_feedback
from app.modules.personalization.services.user_modeling.style_profile import compute_style_profile
from app.modules.personalization.services.user_modeling.style_match import cosine, style_match
from app.modules.personalization.services.user_modeling.vectors import unit_or_none

# P1 labels are much broader than P2's six categories. An unknown family is
# excluded (not silently classified as a garment) and reported to the caller.
TOP = {'top', 'tops', 'shirt', 'tshirt', 't-shirt', 'tee', 'blouse', 'sweater', 'hoodie',
       'sweatshirt', 'tank', 'tank_top', 'polo', 'crop_top', 'cardigan'}
BOTTOM = {'bottom', 'bottomwear', 'bottoms', 'pants', 'trousers', 'jeans', 'shorts',
          'skirt', 'leggings', 'joggers', 'culottes'}
DRESS = {'dress', 'dresses', 'jumpsuit', 'romper', 'onepiece', 'one_piece'}
OUTER = {'jacket', 'coat', 'blazer', 'outerwear', 'trench', 'parka', 'vest'}
FOOT = {'shoes', 'shoe', 'footwear', 'sneakers', 'sneaker', 'boots', 'boot',
        'heels', 'sandals', 'flats', 'loafers', 'slippers'}
ACCESS = {'accessory', 'accessories', 'bag', 'bags', 'handbag', 'backpack',
          'jewelry', 'jewellery', 'watch', 'ring', 'bracelet', 'necklace',
          'earrings', 'glasses', 'hat', 'scarf', 'belt', 'cap'}


def p2_category(row: dict) -> Category | None:
    category = str(row.get('category') or '').lower().strip()
    family = str(row.get('family') or '').lower().strip()
    master = str(row.get('master_category') or '').lower().strip()
    if family == 'unknown':
        return None
    if family == 'footwear' or category in FOOT or master in FOOT:
        return Category.SHOES
    if family in ('bag', 'jewelry', 'watch', 'accessory') or category in ACCESS or master in ACCESS:
        return Category.ACCESSORY
    if category in OUTER or master in OUTER:
        return Category.OUTERWEAR
    if category in DRESS or master in DRESS:
        return Category.DRESS
    if category in TOP or master in TOP or master == 'upperwear':
        return Category.TOP
    if category in BOTTOM or master in BOTTOM:
        return Category.BOTTOM
    return None  # unknown categories are not invented


def prepare_entries(raw_items: Sequence[dict], wears: Mapping[str, int]):
    entries, skipped = [], []
    for row in raw_items:
        uid = str(row['item_id'])
        cat = p2_category(row)
        vector = row.get('embedding')
        if vector is None or cat is None:
            skipped.append({'item_id': uid, 'reason': 'missing_embedding' if vector is None else 'unmapped_category'})
            continue
        vector = np.asarray(vector, dtype=float)
        if vector.shape != (settings.embedding_dim,) or not np.isfinite(vector).all():
            skipped.append({'item_id': uid, 'reason': 'invalid_embedding'})
            continue
        vector = unit_or_none(vector)
        if vector is None:
            skipped.append({'item_id': uid, 'reason': 'zero_embedding'})
            continue
        attrs = row.get('attributes') or {}
        color = attrs.get('primary_color')
        season = str(attrs.get('season') or '').lower()
        if season == 'fall': season = 'autumn'
        item = ItemRepresentation(
            item_id=uid, category=cat,
            colors=[str(color)] if color else [],
            pattern=attrs.get('pattern'),
            tags=[str(t) for t in (attrs.get('style_tags') or [])],
            seasons=[Season(season)] if season in {s.value for s in Season} else [],
            embedding=vector.tolist(), model_version=str(row.get('model_revision') or ''),
        )
        entries.append(WardrobeEntry(item=item, wears=int(wears.get(uid, 0))))
    return entries, skipped


class _ReferenceEmbedder:
    def __init__(self, references):
        self.references = references

    def embed_style(self, style: Style):
        return self.references[style]


def analyze_style(quiz: QuizAnswers | None, entries: Sequence[WardrobeEntry],
                  favorites: Sequence[dict], references: Mapping[Style, np.ndarray],
                  *, now: datetime | None = None):
    """Return testable analysis; item usage is derived from real My Looks events.

    Eya exact math: weighted wardrobe centroid; alpha=k/(k+n);
    Rocchio recency with current favorite outfit vectors; style assignment
    by nearest text vector; cosine01 and percentile for StyleMatch.
    """
    now = now or datetime.now(timezone.utc)
    emb = {e.item.item_id: np.asarray(e.item.embedding, dtype=float) for e in entries}
    prior = None
    if quiz and len(references) == len(Style):
        prior = compute_prior_from_quiz(quiz, _ReferenceEmbedder(references), settings)
    centroid = wardrobe_centroid(entries, settings.wear_weight_base)
    base, alpha = blend(prior, centroid, len(entries), settings.prior_k)

    feedback = []
    for favorite in favorites:
        fv = [emb[str(i)] for i in favorite.get('item_ids', []) if str(i) in emb]
        if not fv:
            continue
        vector = unit_or_none(np.mean(fv, axis=0))
        if vector is None:
            continue
        when = favorite.get('favorited_at') or favorite.get('created_at') or now
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        age_days = max(0., (now - when).total_seconds() / 86400.)
        feedback.append(FeedbackEvent(vector, True, age_days))
    taste = apply_feedback(base, feedback, settings.rocchio_a, settings.rocchio_b,
                           settings.rocchio_g, settings.feedback_k, settings.feedback_half_life_days)

    profile = compute_style_profile(entries, references, cfg=settings) if entries and len(references) >= 2 else None
    rankings = []
    if taste is not None:
        reference_vectors = list(emb.values())
        for entry in entries:
            vector = emb[entry.item.item_id]
            rankings.append({
                'item_id': entry.item.item_id,
                'category': entry.item.category.value,
                'wears': entry.wears,
                'style_match': round(style_match(taste, vector, mode=settings.style_match_mode,
                                                 reference=reference_vectors), 6),
                'cosine01': round(style_match(taste, vector, mode='cosine01'), 6),
                'percentile': round(style_match(taste, vector, mode='percentile',
                                                reference=reference_vectors), 6),
                'cosine': round(cosine(taste, vector), 6),
            })
        rankings.sort(key=lambda r: (-r['style_match'], r['item_id']))
    vector_style_scores = []
    if taste is not None and references:
        vector_style_scores = sorted(
            [{'style': s.value, 'score': round(float(cosine(taste, v)), 6)}
             for s, v in references.items()], key=lambda r: -r['score'])
    style_shares = ([{'style': s.value, 'share': round(value, 6)} for s,value in profile.shares.items()]
                    if profile else [])
    return {
        'prior_vector': prior.tolist() if prior is not None else None,
        'taste_vector': taste.tolist() if taste is not None else None,
        'prior_weight': round(alpha, 6),
        'favorite_outfit_signals': len(feedback),
        'style_shares': style_shares,
        'dominant_styles': [s.value for s in profile.dominant] if profile else [],
        'style_ambiguity': round(profile.ambiguity, 6) if profile else None,
        'assignments': {k:v.value for k,v in profile.assignment.items()} if profile else {},
        'vector_style_scores': vector_style_scores,
        'current_style': (vector_style_scores[0]['style'] if vector_style_scores else (
            style_shares[0]['style'] if style_shares else (
                quiz.favorite_styles[0].value if quiz else None))),
        'ranked_pieces': rankings,
    }
