"""ContextService : produit le ContextState (météo + saison + occasion) pour P5/P6.

Trois sources, par ordre de priorité :
  MANUAL   l'utilisatrice saisit la température / la pluie (elle sait mieux que l'API) ;
  API      Open-Meteo, mise en cache `weather_cache_minutes` minutes par position (~1 km) ;
  FALLBACK API en panne : on ne devine PAS une température. temp_c et weather_class restent None,
           la saison vient de la date. P5 doit alors ne pas filtrer sur la météo.

L'occasion n'est pas devinée : l'appelant la donne (défaut : casual).
`today` et `now` sont injectables pour des tests déterministes.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Optional

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import ContextSource, ContextState, Occasion

from .rules import classify_temperature, is_rain, season_of
from .weather import TUNIS, Weather, WeatherSource, WeatherUnavailable


class ContextService:
    def __init__(
        self, source: WeatherSource, cfg: Settings = default_settings,
        today: Callable[[], date] = date.today, now: Callable[[], datetime] = datetime.now,
    ):
        self.source = source
        self.cfg = cfg
        self.today = today
        self.now = now
        self._cache: dict[tuple[float, float], tuple[datetime, Weather]] = {}

    def get_context(
        self, occasion: Occasion = Occasion.CASUAL, location: tuple[float, float] = TUNIS,
    ) -> ContextState:
        season = season_of(self.today())
        try:
            w = self._weather(location)
        except WeatherUnavailable:
            return ContextState(season=season, occasion=occasion, source=ContextSource.FALLBACK)
        return ContextState(
            temp_c=round(w.temp_c, 1), weather_class=classify_temperature(w.temp_c, self.cfg),
            rain=is_rain(w.precipitation_mm, self.cfg), season=season, occasion=occasion,
            source=ContextSource.API,
        )

    def manual_context(
        self, occasion: Occasion = Occasion.CASUAL, temp_c: Optional[float] = None, rain: bool = False,
    ) -> ContextState:
        """Saisie par l'utilisatrice. Sans température : la classe météo reste inconnue (None)."""
        return ContextState(
            temp_c=temp_c, weather_class=None if temp_c is None else classify_temperature(temp_c, self.cfg),
            rain=rain, season=season_of(self.today()), occasion=occasion, source=ContextSource.MANUAL,
        )

    # ------------------------------------------------------------------ interne
    def _weather(self, location: tuple[float, float]) -> Weather:
        key = (round(location[0], 2), round(location[1], 2))      # ~1 km : même quartier, même cache
        hit = self._cache.get(key)
        ttl = timedelta(minutes=self.cfg.weather_cache_minutes)
        if hit and self.now() - hit[0] < ttl:
            return hit[1]
        w = self.source.current(*location)                         # peut lever WeatherUnavailable
        self._cache[key] = (self.now(), w)
        return w
