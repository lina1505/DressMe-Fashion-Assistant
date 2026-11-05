"""Cher's voice: speech-to-text (Groq Whisper) and text-to-speech (Microsoft Edge neural voices, via `edge-tts`).

No HTTP here (see api/routes/chat.py). Nothing here touches the agent: a voice turn is
    audio --transcribe()--> text --chat_turn()--> answer --synthesize()--> mp3
so the agent, its tools, its rate limit and its verdicts behave exactly as for typed messages.

Languages: French (fr), English (en), Arabic (ar -> Tunisian voice).
  * STT   Whisper has no Tunisian Darija model: it transcribes it as Arabic (MSA-like spelling). The NLU already
          understands Arabic script, so this works, but expect more errors on heavy Darija / French code-switching.
  * TTS   `ar-TN-ReemNeural` speaks Arabic script with a Tunisian accent. It reads Latin letters (e.g. "Zara",
          Arabizi) poorly. `fr-FR` / `en-US` voices read their own language only.

Privacy: the recording goes to Groq (transcription only, never stored by us); the text of Cher's answer goes to
Microsoft's Edge read-aloud service. Neither receives the user id, photos or cookies.
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading
from typing import Optional

from app.contracts.chat import ChatError
from app.modules.assistant.config import AssistantConfig
from app.modules.assistant.llm import get_secret
from app.modules.assistant.nlu import detect_language

log = logging.getLogger("dressme.assistant.voice")

LANGS = ("fr", "en", "ar")
GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"

# ----------------------------------------------------------------------------------------------- text for speech
_URL = re.compile(r"https?://\S+", re.I)
_ID = re.compile(r"\b(?:P\d{2,}|O\d{1,3}|mock:\d+)\b")                        # internal ids must never be read aloud
_MD = re.compile(r"[*_`#>~|]+")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF️‍✨]+")
_TND = re.compile(r"\b(?:TND|DT)\b", re.I)
_CURRENCY = {"fr": "dinars", "en": "dinars", "ar": "دينار"}
_ARABIC = re.compile(r"[؀-ۿݐ-ݿ]")
_LATIN = re.compile(r"[A-Za-zÀ-ÿ]")
_FR_WORDS = re.compile(r"\b(le|la|les|des|une?|pour|avec|vous|je|est|pas|votre|tenue|robe|dinars|c'est|mais|très|sur)\b", re.I)


def detect_text_language(text: str) -> str:
    """Language of an answer, from its script and words. Used only when the caller gives no language."""
    ar, la = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    if ar and ar >= la:
        return "ar"
    if len(_FR_WORDS.findall(text)) >= 2 or re.search(r"[éèêàçùôîû]", text, re.I):
        return "fr"
    return detect_language(text)


def clean_for_speech(text: str, lang: str) -> str:
    """Strip what a voice must not read: links, markdown, emoji, internal ids. 'TND' becomes 'dinars'."""
    t = _URL.sub(" ", text or "")
    t = _ID.sub(" ", t)
    t = _EMOJI.sub(" ", t)
    t = _MD.sub(" ", t)
    t = _TND.sub(_CURRENCY.get(lang, "dinars"), t)
    return re.sub(r"\s+", " ", t).strip()


def pick_voice(lang: str, cfg: AssistantConfig) -> str:
    return {"fr": cfg.voice_fr, "en": cfg.voice_en, "ar": cfg.voice_ar}.get(lang, cfg.voice_en)


# ----------------------------------------------------------------------------------------------- TTS
async def synthesize(text: str, language: Optional[str], cfg: AssistantConfig) -> tuple[bytes, str, str]:
    """-> (mp3 bytes, language used, voice used). Raises ChatError('tts_unavailable') on any provider failure."""
    lang = language if language in LANGS else detect_text_language(text)
    spoken = clean_for_speech(text, lang)[: cfg.tts_max_chars]
    if not spoken:
        raise ChatError("bad_request", "Nothing to read aloud.")
    voice = pick_voice(lang, cfg)
    try:
        import edge_tts                                                     # imported lazily: the app must boot without it
    except ImportError:
        raise ChatError("tts_unavailable", "Text-to-speech is not installed on this server (pip install edge-tts).")

    async def _run() -> bytes:
        buf = bytearray()
        async for chunk in edge_tts.Communicate(spoken, voice).stream():
            if chunk.get("type") == "audio":
                buf += chunk["data"]
        return bytes(buf)

    try:
        audio = await asyncio.wait_for(_run(), timeout=cfg.tts_timeout_s)
    except Exception as e:                                                  # network, 403 (Microsoft changed something), timeout...
        log.warning("edge-tts failed (%s, %s): %s: %s", voice, lang, type(e).__name__, str(e)[:200])
        raise ChatError("tts_unavailable", "Cher's voice is unavailable right now.")
    if not audio:
        raise ChatError("tts_unavailable", "Cher's voice returned no audio.")
    return audio, lang, voice


# ----------------------------------------------------------------------------------------------- STT
_EXT = (("webm", "webm"), ("ogg", "ogg"), ("mp4", "mp4"), ("m4a", "m4a"), ("aac", "m4a"), ("mpeg", "mp3"), ("mp3", "mp3"), ("wav", "wav"), ("flac", "flac"))
# Prompt = vocabulary hint (not an instruction): helps Whisper spell Tunisian fashion words and the app's names.
_STT_PROMPT = "DressMe, Cher, tenue, robe, jupe, sandales, mariage, soirée, budget, dinars. فستان، سباط، عرس، سروال، قميص، دينار."
_NON_SPEECH = re.compile(r"^(?:[\s.\-–—…♪]*|(?:thanks for watching|thank you for watching|merci d'avoir regardé|sous-titr\w*.*|"
                         r"subtitles? by.*|ترجمة.*|اشترك.*)[\s.!]*)$", re.I)


def _ext(content_type: str) -> str:
    ct = (content_type or "").lower()
    return next((ext for key, ext in _EXT if key in ct), "webm")


def _groq(audio: bytes, content_type: str, cfg: AssistantConfig, key: str, language: Optional[str]) -> dict:
    import requests
    data = {"model": cfg.stt_model, "response_format": "verbose_json", "temperature": "0", "prompt": _STT_PROMPT}
    if language:
        data["language"] = language
    r = requests.post(GROQ_STT_URL, headers={"Authorization": f"Bearer {key}"}, data=data,
                      files={"file": (f"voice.{_ext(content_type)}", audio, content_type or "audio/webm")}, timeout=cfg.stt_timeout_s)
    if r.status_code == 429:
        raise ChatError("rate_limited", "Cher's ears are busy right now. Please try again in a minute.")
    if not r.ok:
        log.warning("groq stt HTTP %s: %s", r.status_code, r.text[:300])
        raise ChatError("stt_unavailable", "I couldn't process your voice message. Please type instead.")
    return r.json()


def _speech_probability_ok(js: dict) -> bool:
    segs = js.get("segments") or []
    return not segs or any(float(s.get("no_speech_prob", 0) or 0) < 0.6 for s in segs)


def transcribe(audio: bytes, content_type: str, cfg: AssistantConfig, language: Optional[str] = None) -> tuple[str, Optional[str]]:
    """Blocking (run it in a thread). -> (text, fr|en|ar|None). Empty text means 'no speech recognised'."""
    key = get_secret("GROQ_API_KEY")
    if not key or not key.strip():
        raise ChatError("stt_unavailable", "Voice input is not configured on this server.")
    try:
        js = _groq(audio, content_type, cfg, key.strip(), language if language in LANGS else None)
        detected = {"french": "fr", "english": "en", "arabic": "ar"}.get(str(js.get("language", "")).lower(), None)
        if not language and detected is None:
            # Tunisian Darija is often labelled Maltese / Persian / Urdu...: the app supports fr/en/ar only, so retry as Arabic.
            js, detected = _groq(audio, content_type, cfg, key.strip(), "ar"), "ar"
    except ChatError:
        raise
    except Exception as e:
        log.warning("stt failed: %s: %s", type(e).__name__, str(e)[:200])
        raise ChatError("stt_unavailable", "I couldn't process your voice message. Please type instead.")
    text = (js.get("text") or "").strip()
    if not text or not _speech_probability_ok(js) or _NON_SPEECH.match(text):
        return "", detected or language
    return text, detected or language


# one limiter for all voice calls of a user (a voice turn = transcribe + speak), separate from the chat limiter
_limiter = None
_limiter_lock = threading.Lock()


def check_rate(user_id: str, cfg: AssistantConfig) -> None:
    global _limiter
    from app.modules.assistant.service import RateLimiter
    with _limiter_lock:
        if _limiter is None:
            _limiter = RateLimiter(cfg.voice_rate_limit, cfg.voice_rate_window_s)
    _limiter.check(user_id)
