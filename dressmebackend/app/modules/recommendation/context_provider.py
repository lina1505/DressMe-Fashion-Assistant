"""Règles d'occasion DressMe alimentées par les attributs P1.

Le moteur M4 notebook et ses poids restent INCHANGÉS. Ce fournisseur interprète
les tags de style complets au lieu de réduire chaque pièce au premier tag.
Aucune inférence sur la matière ou l'imperméabilité n'est inventée.

Le fournisseur mock d'origine reste disponible dans providers_mock.py pour
rejouer les résultats de référence et vérifier la parité.
"""
from __future__ import annotations

import os

from app.modules.recommendation.ports import ProviderInfo, Context
from app.modules.recommendation.providers_mock import (
    BLOCKED_ARTICLES, OCC_AFFINITY, NotebookContextRules,
    season_consistency, target_season,
)
from app.modules.recommendation.taxonomy_m4 import P1_USAGE


SPORT_TAGS = frozenset({"sporty", "sport", "athletic"})
SPORT_HARD_BLOCKED = frozenset({
    "Heels", "Formal Shoes", "Flats", "Sandals", "Sports Sandals", "Flip Flops",
    "Blazers", "Waistcoat", "Nehru Jackets", "Dresses", "Jumpsuit", "Skirts",
    "Kurtas", "Kurtis", "Tunics", "Churidar", "Salwar", "Jeans",
})


class UserContextRules(NotebookContextRules):
    """Mêmes slots/contraintes météo que le notebook, occasion affinée depuis P1."""

    info = ProviderInfo(
        name="m4_p1_rich_context", kind="rules", version="m4-p1-context-v1",
        owner="P5", note="Usages multi-tags P1 ; adaptations Sport/Work/Party ; météo manuelle",
    )

    def __init__(self, cfg=None):
        super().__init__(cfg)
        self.enabled = os.environ.get("M4_ENRICHED_CONTEXT", "1").strip() != "0"
        if not self.enabled:
            self.disable_enrichment()

    def disable_enrichment(self):
        """Bascule locale sur les règles d'origine, sans modifier un moteur partagé."""
        self.enabled = False
        self.info = ProviderInfo(
            name="m4_notebook_user_context", kind="rules", version="notebook-v6-context",
            owner="P5", note="Règles d'occasion notebook-v6 (reference M4/P6)",
        )

    @staticmethod
    def _tags(cat, i: int) -> frozenset[str]:
        return frozenset(getattr(cat.items[i], "style_tags", ()) or ())

    def affinity_for_item(self, cat, i: int, occ: str) -> float:
        """Évalue tous les usages connus, sans dépendre de l'ordre des style_tags."""
        if not self.enabled:
            return self.occasion_affinity(occ, cat.use[i])
        tags = self._tags(cat, i)
        uses = {P1_USAGE[t] for t in tags if t in P1_USAGE}
        if not uses:
            uses = {cat.use[i]}  # compatibilité avec les pièces sans tags / catalogue produits
        affinities = OCC_AFFINITY.get(occ, {})
        score = max((affinities.get(use, 0.2) for use in uses), default=0.2)
        if occ == "sport" and cat.art[i] in {"Sports Shoes", "Track Pants"}:
            score = 1.0  # Type explicite, même quand les tags P1 sont absents.

        # Signaux contextuels supplémentaires, uniquement souples (pas de hard-filter).
        if occ == "party":
            if "romantic" in tags and cat.slot[i] in {"DRESS", "TOP"}:
                score = max(score, 0.85)
            if "edgy" in tags and cat.slot[i] in {"DRESS", "TOP", "BOTTOM", "SHOES"}:
                score = max(score, 0.55)
        # Réglage facultatif limité à Work et Party. Ne change PAS Sport/Casual,
        # les poids du moteur, les scores M3, le vecteur de goût ou les templates.
        if os.environ.get("M4_WORK_PARTY_TUNING", "1").strip() != "0":
            if occ == "work":
                # Un style edgy/streetwear/sporty n'est pas une preuve de tenue de bureau.
                # On conserve toutefois les pièces portant un vrai signal professionnel.
                office = {"formal", "business", "professional", "classic", "preppy", "elegant"}
                non_office = {"edgy", "streetwear", "sporty", "athletic"}
                if cat.slot[i] in {"TOP", "BOTTOM", "DRESS", "OUTERWEAR"}:
                    if (tags & non_office and not tags & office) or (
                        cat.slot[i] == "DRESS" and "romantic" in tags and not tags & office
                    ):
                        score = min(score, 0.20)  # sous le seuil historique 0.30
                elif cat.slot[i] == "SHOES" and tags & non_office and not tags & office:
                    score = min(score, 0.35)  # décourager sans interdire les baskets
            elif occ == "party":
                # Favoriser les pièces qui portent un signal « soirée » existant.
                # Ne pas inventer de matière, de coupe ou de dress code.
                if tags & {"party", "glamorous", "edgy"} and cat.slot[i] in {
                    "TOP", "BOTTOM", "DRESS", "OUTERWEAR", "SHOES"
                }:
                    score = max(score, 0.93)
                elif "romantic" in tags and cat.slot[i] in {"TOP", "DRESS"}:
                    score = max(score, 0.90)
                elif tags & {"casual", "sporty", "streetwear"} and cat.slot[i] in {
                    "TOP", "BOTTOM", "SHOES"
                }:
                    score = min(score, 0.55)  # reste éligible (>0.30)
        return score

    def item_ok_for_occasion(self, cat, i: int, occ: str) -> bool:
        if not self.enabled:
            return super().item_ok_for_occasion(cat, i, occ)
        art = cat.art[i]
        if occ == "sport":
            # Le notebook classe tous les « pants » comme Trousers, mais un pantalon
            # peut être explicitement sportif. Ne pas forcer une robe ou un jean.
            if art in SPORT_HARD_BLOCKED:
                return False
            if art == "Trousers" and not (self._tags(cat, i) & SPORT_TAGS):
                return False
            if art == "Casual Shoes" and not (self._tags(cat, i) & SPORT_TAGS):
                return False
            return self.affinity_for_item(cat, i, occ) >= self.hard_min_affinity
        return (art not in BLOCKED_ARTICLES.get(occ, ())
                and self.affinity_for_item(cat, i, occ) >= self.hard_min_affinity)

    def item_context_score(self, cat, i: int, ctx: Context) -> float:
        """Même agrégation occasion/saison/météo que le notebook ; seule l'affinité d'occasion change."""
        if not self.enabled:
            return super().item_context_score(cat, i, ctx)
        cw = self.ctx_w
        terms = [(cw["occasion"], self.affinity_for_item(cat, i, ctx["occasion"])),
                 (cw["season"], season_consistency(cat.sea[i], target_season(ctx["temp_c"])))]
        wf = self.weather_fit(cat, i, ctx)
        if wf is not None:
            terms.append((cw["weather"], wf))
        return sum(weight * val for weight, val in terms) / sum(weight for weight, _ in terms)
