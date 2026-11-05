"""La règle du gate budget, en fonction PURE (aucune base de données, facile à tester).

    reste = budget - dépenses confirmées
    prix > reste                       -> BLOCK   (ou WARN si la config ne bloque pas)
    prix >= warn_ratio * reste         -> WARN    (« ça consomme presque tout ce qui reste »)
    sinon                              -> OK
    pas de budget défini               -> NO_BUDGET (on ne bloque pas ce qu'on ne peut pas juger)

Le seuil 0.8 et le blocage sont dans Settings : l'équipe peut les changer sans toucher au code.
"""
from __future__ import annotations

from typing import Optional

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import AffordabilityDecision, AffordStatus


def decide(
    user_id: str, month: str, price_tnd: float, remaining_tnd: Optional[float],
    cfg: Settings = default_settings,
) -> AffordabilityDecision:
    if price_tnd < 0:
        raise ValueError("un prix ne peut pas être négatif")

    def make(status: AffordStatus, msg: str) -> AffordabilityDecision:
        after = None if remaining_tnd is None else round(remaining_tnd - price_tnd, 3)
        return AffordabilityDecision(
            user_id=user_id, month=month, price_tnd=price_tnd, status=status,
            allowed=status != AffordStatus.BLOCK, remaining_tnd=remaining_tnd,
            remaining_after_tnd=after, message_fr=msg,
        )

    if remaining_tnd is None:
        return make(AffordStatus.NO_BUDGET, "Aucun budget défini : définis-le pour être prévenue.")

    if price_tnd > remaining_tnd:
        over = round(price_tnd - remaining_tnd, 3)
        if cfg.budget_block_if_over_remaining:
            return make(AffordStatus.BLOCK, f"Dépasse ton budget restant de {over:g} TND (reste {max(remaining_tnd, 0):g} TND).")
        return make(AffordStatus.WARN, f"Dépasse ton budget restant de {over:g} TND.")

    if price_tnd >= cfg.budget_warn_ratio * remaining_tnd and price_tnd > 0:
        return make(AffordStatus.WARN, f"Il te restera {round(remaining_tnd - price_tnd, 3):g} TND ce mois-ci.")
    return make(AffordStatus.OK, f"Dans ton budget : il te restera {round(remaining_tnd - price_tnd, 3):g} TND.")
