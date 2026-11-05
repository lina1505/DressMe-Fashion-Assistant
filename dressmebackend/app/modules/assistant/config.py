"""Configuration du module Assistant (Cher). Tout se règle par variables d'environnement `ASSISTANT_*`.

Il n'y a PLUS ici de poids ni de seuils de score d'achat : le notebook en avait (`purchase_weights`,
`verdict_recommended`...), ils contredisaient ceux de P6. Tout verdict vient de `app.modules.purchase`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from functools import lru_cache


@dataclass(frozen=True)
class AssistantConfig:
    # --- modèles. VERIFY : les identifiants sont ceux du notebook ; `scripts/assistant_diagnose.py` les teste
    # et liste les modèles Gemini réellement disponibles pour votre clé.
    agent_model: str = "openai/gpt-oss-120b"
    understand_model: str = "openai/gpt-oss-120b"
    gemini_model: str = "gemini-3.8-flash"
    gemini_reasoning_effort: str | None = "low"
    provider_cooldown_s: int = 900            # un fournisseur à court de quota JOURNALIER est ignoré 15 min

    # --- boucle agent (inchangé du notebook)
    max_steps: int = 10
    max_retries: int = 4                      # rejets côté fournisseur : ne consomment pas d'étape
    max_replans: int = 2                      # réponses finales refusées tolérées
    tool_workers: int = 4
    tool_timeout_s: float = 30.0
    tool_timeouts: dict = field(default_factory=lambda: {            # M4 / P6 sont plus lents
        "evaluate_candidates": 120.0, "suggest_outfits": 120.0, "check_photo": 120.0, "check_link": 90.0,
        "get_wardrobe_gaps": 60.0,
    })
    ask_mode: str = "ask"                     # "ask" (le modèle peut poser une question) | "assume"
    bundle_max_items: int = 3
    default_city: str = "Tunis"
    evaluate_workers: int = 3                 # appels P6 (donc M4) en parallèle dans evaluate_candidates

    # --- API interne (M4 / M5 / M6A appelés en mémoire, avec le cookie de l'utilisateur)
    internal_api_timeout_s: float = 60.0

    # --- limites et sessions
    user_rate_limit: int = 30                 # messages / fenêtre / utilisateur (le quota Groq gratuit est partagé)
    user_rate_window_s: int = 600
    max_text_chars: int = 2000
    max_image_bytes: int = 8 * 1024 * 1024
    image_keep_s: int = 900                   # la photo reste liée à la conversation 15 min (« le prix, c'est 120 »)
    session_ttl_s: int = 7200
    max_sessions: int = 300
    session_busy_wait_s: float = 120.0

    # --- voix (STT Groq Whisper, TTS Microsoft Edge neural voices via edge-tts). Voir assistant/voice.py
    voice_enabled: bool = True
    stt_model: str = "whisper-large-v3"       # meilleur que -turbo sur l'arabe ; "whisper-large-v3-turbo" = plus rapide
    stt_max_bytes: int = 5 * 1024 * 1024      # ~ 60 s de webm/opus ; le client coupe l'enregistrement à 30 s
    stt_timeout_s: float = 30.0
    tts_timeout_s: float = 25.0
    tts_max_chars: int = 1500
    voice_fr: str = "fr-FR-DeniseNeural"
    voice_en: str = "en-US-JennyNeural"
    voice_ar: str = "ar-TN-ReemNeural"       # arabe tunisien (voix féminine). Masculine : ar-TN-HediNeural
    voice_rate_limit: int = 60                # requêtes vocales (transcription + synthèse) / fenêtre / utilisateur
    voice_rate_window_s: int = 600

    # --- métriques (voir assistant/telemetry.py)
    metrics_enabled: bool = True              # enregistre un « run » par tour : appels LLM, tokens, outils, latences
    metrics_store_text: bool = True           # 0 : ni le message ni la réponse ne sont conservés (seulement les chiffres)
    metrics_max_runs: int = 500               # fenêtre gardée en mémoire
    metrics_file: str = "logs/assistant_metrics.jsonl"   # relatif à dressmebackend/ ; "" = pas de fichier
    metrics_file_max_mb: int = 20
    metrics_open: bool = False                # 1 : tout utilisateur connecté peut voir /api/chat/metrics (dev seulement)
    metrics_user_ids: str = ""                # sinon : UUID autorisés, séparés par des virgules

    debug_trace: bool = False                 # ASSISTANT_DEBUG_TRACE=1 : la trace de l'agent est renvoyée au client


@lru_cache(maxsize=1)
def load_config() -> AssistantConfig:
    kw = {}
    for f in fields(AssistantConfig):
        raw = os.getenv("ASSISTANT_" + f.name.upper())
        if raw is None or f.name == "tool_timeouts":
            continue
        if f.type in ("int", int):
            kw[f.name] = int(raw)
        elif f.type in ("float", float):
            kw[f.name] = float(raw)
        elif f.type in ("bool", bool):
            kw[f.name] = raw.strip().lower() in ("1", "true", "yes", "on")
        elif f.name == "gemini_reasoning_effort":
            kw[f.name] = None if raw.strip().lower() in ("", "none", "null") else raw.strip()
        else:
            kw[f.name] = raw
    return AssistantConfig(**kw)
