"""Explainable budget gate adapted from Eya P2: facts + counterfactuals.

No SQLite, no LLM, no side effects. Pass purchases ALREADY restricted to the
signed-in user and the requested month. This function never edits purchases.
"""
from __future__ import annotations
from math import floor
from app.modules.personalization.config import settings
from app.modules.personalization.services.budget.gate import decide


def explain_budget(user_id: str, state: dict, price: float, confirmed_purchases: list[dict]):
    remaining = state['remaining_tnd']
    month = state['month']
    ratio = settings.budget_warn_ratio
    decision = decide(user_id, month, price, remaining, settings)
    facts = {
        'month': month, 'has_budget': state['monthly_budget_tnd'] is not None,
        'monthly_budget_tnd': state['monthly_budget_tnd'], 'spent_tnd': state['spent_tnd'],
        'remaining_tnd': remaining, 'price_tnd': price,
        'remaining_after_tnd': decision.remaining_after_tnd,
        'share_of_remaining': price / remaining if remaining is not None and remaining > 0 else None,
        'warn_ratio': ratio, 'blocks_over_remaining': settings.budget_block_if_over_remaining,
        'confirmed_purchases': len(confirmed_purchases),
    }
    counterfactuals = {}
    if remaining is not None:
        counterfactuals['comfortable_below_tnd'] = round(max(0., ratio * remaining), 3)
        counterfactuals['hard_limit_tnd'] = round(max(remaining, 0.), 3)
        if decision.status.value != 'ok' and ratio > 0:
            # Eya's spent+price/ratio threshold uses strict < for OK. With TND
            # thousandths, round UP one milli beyond the exact boundary.
            boundary = state['spent_tnd'] + price / ratio
            counterfactuals['budget_needed_for_ok_tnd'] = (floor(boundary * 1000 + 1e-7) + 1) / 1000
            counterfactuals['cancel_to_make_ok'] = None
            for purchase in sorted(confirmed_purchases, key=lambda p: float(p['price_tnd'])):
                alternative = decide(user_id, month, price, remaining + float(purchase['price_tnd']), settings)
                if alternative.status.value == 'ok':
                    counterfactuals['cancel_to_make_ok'] = {
                        'purchase_id': str(purchase['purchase_id']),
                        'title': purchase['title'],
                        'price_tnd': float(purchase['price_tnd']),
                    }
                    break
    return {
        'decision': decision.model_dump(mode='json'), 'facts': facts,
        'counterfactuals': counterfactuals,
        'budget_source': state.get('budget_source'),
        'quiz_budget_tnd': state.get('quiz_budget_tnd'),
    }
