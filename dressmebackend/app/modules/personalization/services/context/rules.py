"""Règles pures du contexte : température -> classe météo, pluie, saison. Aucune entrée/sortie.

Seuils dans Settings (l'équipe peut les ajuster) :
    t <= 12 °C : cold   |   12 < t <= 20 : mild   |   20 < t <= 28 : warm   |   t > 28 : hot
    pluie = précipitation >= 0.5 mm
Saison = mois de l'année, hémisphère nord (Tunisie) : déc-fév hiver, mars-mai printemps,
juin-août été, sept-nov automne. C'est aussi le repli quand l'API météo est en panne.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

from app.modules.personalization.config import Settings, settings as default_settings
from app.modules.personalization.contracts import Season, WeatherClass


def classify_temperature(temp_c: float, cfg: Settings = default_settings) -> WeatherClass:
    if not math.isfinite(temp_c):
        raise ValueError("température invalide")
    if temp_c <= cfg.weather_cold_max_c:
        return WeatherClass.COLD
    if temp_c <= cfg.weather_mild_max_c:
        return WeatherClass.MILD
    if temp_c <= cfg.weather_warm_max_c:
        return WeatherClass.WARM
    return WeatherClass.HOT


def is_rain(precipitation_mm: Optional[float], cfg: Settings = default_settings) -> bool:
    return precipitation_mm is not None and precipitation_mm >= cfg.rain_mm_threshold


def season_of(d: date) -> Season:
    m = d.month
    if m in (12, 1, 2):
        return Season.WINTER
    if m in (3, 4, 5):
        return Season.SPRING
    if m in (6, 7, 8):
        return Season.SUMMER
    return Season.AUTUMN
