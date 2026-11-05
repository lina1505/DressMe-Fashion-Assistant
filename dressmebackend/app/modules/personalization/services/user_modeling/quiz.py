"""Ce que le quiz fournit en dehors du prior : poids des occasions et préférences.

Le prior (vecteur de goût) est dans prior.py. Ici :
- occasion_weights : fréquences 0..3 -> poids qui somment à 1 (P5 s'en sert pour prioriser les tenues) ;
- build_preferences : couleurs, pièces exclues, occasions, budget, dans un contrat UserPreferences.

Les préférences sont DÉRIVÉES des réponses stockées : pas de table en plus, pas de copie qui diverge.
"""
from __future__ import annotations

from typing import Optional

from app.modules.personalization.contracts import Occasion, QuizAnswers, UserPreferences


def occasion_weights(frequency: dict[Occasion, int]) -> dict[Occasion, float]:
    """Fréquences -> poids normalisés (somme = 1).

    - occasions non renseignées, alors que d'autres le sont : poids 0 ;
    - question sautée (rien de renseigné) ou tout à 0 : poids uniformes, c'est-à-dire neutres.
    """
    total = sum(frequency.get(o, 0) for o in Occasion)
    if total == 0:
        return {o: 1.0 / len(Occasion) for o in Occasion}
    return {o: frequency.get(o, 0) / total for o in Occasion}


def build_preferences(user_id: str, quiz: Optional[QuizAnswers]) -> UserPreferences:
    if quiz is None:   # utilisateur sans quiz : préférences neutres
        return UserPreferences(user_id=user_id, occasion_weights=occasion_weights({}))
    return UserPreferences(
        user_id=user_id,
        liked_colors=list(quiz.liked_colors),
        avoided_colors=list(quiz.avoided_colors),
        never_worn=list(quiz.never_worn),
        occasion_weights=occasion_weights(quiz.occasion_frequency),
        monthly_budget_tnd=quiz.monthly_budget_tnd,
    )
