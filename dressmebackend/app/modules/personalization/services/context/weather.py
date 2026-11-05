"""Sources météo interchangeables (même principe que ItemSource / StyleEmbedder).

- OpenMeteoSource : API publique Open-Meteo, sans clé (usage non commercial). Biblio standard
  uniquement (urllib) : aucune dépendance en plus. Toute erreur (réseau, délai, JSON inattendu)
  devient WeatherUnavailable : l'appelant bascule alors sur le repli par la saison.
- StaticWeatherSource : valeurs fixes, pour les tests et les démos hors ligne.
Le format lu est celui de la documentation Open-Meteo : {"current": {"temperature_2m": .., "precipitation": ..}}.
"""
from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Optional, Protocol

TUNIS = (36.8065, 10.1815)    # position par défaut : Tunis


class WeatherUnavailable(Exception):
    """La météo n'a pas pu être obtenue (réseau, délai, réponse inattendue)."""


@dataclass(frozen=True)
class Weather:
    temp_c: float
    precipitation_mm: Optional[float]


class WeatherSource(Protocol):
    def current(self, lat: float, lon: float) -> Weather: ...


def parse_open_meteo(payload: object) -> Weather:
    """Lit la réponse JSON ; lève WeatherUnavailable si la forme n'est pas celle attendue."""
    try:
        cur = payload["current"]                       # type: ignore[index]
        temp = float(cur["temperature_2m"])
    except (KeyError, TypeError, ValueError) as e:
        raise WeatherUnavailable(f"réponse Open-Meteo inattendue : {e!r}") from e
    if not math.isfinite(temp) or not -60 <= temp <= 60:
        raise WeatherUnavailable(f"température absurde : {temp}")
    precip = None
    try:
        raw = cur.get("precipitation")
        if raw is not None and math.isfinite(float(raw)) and float(raw) >= 0:
            precip = float(raw)
    except (TypeError, ValueError):
        precip = None                                   # pluie inconnue ≠ température inconnue
    return Weather(temp_c=temp, precipitation_mm=precip)


class OpenMeteoSource:
    URL = "https://api.open-meteo.com/v1/forecast"

    def __init__(self, timeout_s: float = 5.0):
        self.timeout_s = timeout_s

    def current(self, lat: float, lon: float) -> Weather:
        query = urllib.parse.urlencode(
            {"latitude": lat, "longitude": lon, "current": "temperature_2m,precipitation", "timezone": "auto"})
        try:
            with urllib.request.urlopen(f"{self.URL}?{query}", timeout=self.timeout_s) as r:
                payload = json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise WeatherUnavailable(f"Open-Meteo injoignable : {e}") from e
        return parse_open_meteo(payload)


class StaticWeatherSource:
    def __init__(self, temp_c: float, precipitation_mm: Optional[float] = 0.0):
        self._w = Weather(temp_c, precipitation_mm)
        self.calls = 0

    def current(self, lat: float, lon: float) -> Weather:
        self.calls += 1
        return self._w


class FailingWeatherSource:
    """Simule une panne : sert à tester le repli."""
    def current(self, lat: float, lon: float) -> Weather:
        raise WeatherUnavailable("panne simulée")
