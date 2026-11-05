"""Voice tests: text cleaning, voice choice, STT/TTS routes with fake providers. No network, no model."""
from __future__ import annotations

import sys
import types
import uuid

import pytest

try:
    from app.core.auth_session import require_user                   # noqa: F401
except Exception:                                                    # standalone run: same stand-in as test_assistant_service.py
    core, sess = types.ModuleType("app.core"), types.ModuleType("app.core.auth_session")
    sess.require_user = lambda: uuid.UUID(int=1)
    sys.modules.setdefault("app.core", core)
    sys.modules["app.core.auth_session"] = sess

from fastapi import FastAPI                                          # noqa: E402
from fastapi.testclient import TestClient                            # noqa: E402

from app.api.routes import chat as chat_route                        # noqa: E402
from app.modules.assistant import voice                              # noqa: E402
from app.modules.assistant.config import AssistantConfig             # noqa: E402

CFG = AssistantConfig()


def test_clean_for_speech_drops_links_ids_emoji_markdown_and_says_dinars():
    t = voice.clean_for_speech("Take the **satin dress** ✨ for 180 TND, see https://shop.tn/mock:1 (P001)", "en")
    assert "http" not in t and "P001" not in t and "✨" not in t and "TND" not in t and "*" not in t
    assert "180 dinars" in t and "satin dress" in t
    assert "دينار" in voice.clean_for_speech("السعر 120 TND", "ar")


def test_language_detection_and_voice_choice():
    assert voice.detect_text_language("فستان ساتان مناسب للعرس") == "ar"
    assert voice.detect_text_language("Je te conseille cette robe pour la soirée") == "fr"
    assert voice.detect_text_language("I would pick the black dress") == "en"
    assert voice.pick_voice("ar", CFG) == "ar-TN-ReemNeural" and voice.pick_voice("fr", CFG).startswith("fr-FR")
    assert voice.pick_voice("en", CFG).startswith("en-")


def fake_edge(monkeypatch, audio=b"ID3" + b"\x00" * 50, fail=False):
    seen = {}

    class Communicate:
        def __init__(self, text, voice_name, **kw):
            seen["text"], seen["voice"] = text, voice_name

        async def stream(self):
            if fail:
                raise RuntimeError("403 Forbidden")
            yield {"type": "WordBoundary"}
            yield {"type": "audio", "data": audio[:20]}
            yield {"type": "audio", "data": audio[20:]}
    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
    return seen


def app_client(monkeypatch):
    monkeypatch.setattr(voice, "_limiter", None)
    app = FastAPI()
    app.include_router(chat_route.router)
    chat_route.register_chat_errors(app)
    app.dependency_overrides[chat_route.require_user] = lambda: uuid.UUID(int=1)
    return TestClient(app)


def test_speak_returns_mp3_with_the_right_voice(monkeypatch):
    seen = fake_edge(monkeypatch)
    c = app_client(monkeypatch)
    r = c.post("/api/chat/voice/speak", json={"text": "فستان بـ 120 TND", "language": "ar"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
    assert seen["voice"] == "ar-TN-ReemNeural" and "TND" not in seen["text"] and r.headers["x-voice-language"] == "ar"
    r = c.post("/api/chat/voice/speak", json={"text": "Je te conseille la robe noire"})          # language detected
    assert r.headers["x-voice-language"] == "fr" and seen["voice"].startswith("fr-FR")


def test_speak_failures_are_clean_errors(monkeypatch):
    fake_edge(monkeypatch, fail=True)
    c = app_client(monkeypatch)
    r = c.post("/api/chat/voice/speak", json={"text": "hello there"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "tts_unavailable"
    fake_edge(monkeypatch)
    assert c.post("/api/chat/voice/speak", json={"text": "✨ 🙂"}).json()["detail"]["code"] == "bad_request"   # nothing readable
    assert c.post("/api/chat/voice/speak", json={"text": "x", "language": "de"}).status_code == 422


def fake_groq(monkeypatch, payloads):
    calls = []

    def fake_post(url, headers=None, data=None, files=None, timeout=None):
        calls.append({"url": url, "data": data, "file": files["file"][0], "auth": headers["Authorization"]})
        js = payloads[min(len(calls) - 1, len(payloads) - 1)]
        return types.SimpleNamespace(status_code=200, ok=True, json=lambda: js, text="")
    import requests
    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(voice, "get_secret", lambda name, default=None: "gsk_test")
    return calls


AUDIO = b"\x1aE\xdf\xa3" + b"\x00" * 2000


def test_transcribe_detects_language_and_keeps_user_id_out(monkeypatch):
    calls = fake_groq(monkeypatch, [{"text": " Je cherche une robe pour un mariage ", "language": "french", "segments": [{"no_speech_prob": 0.01}]}])
    c = app_client(monkeypatch)
    r = c.post("/api/chat/voice/transcribe", content=AUDIO, headers={"content-type": "audio/webm;codecs=opus"})
    assert r.status_code == 200 and r.json() == {"text": "Je cherche une robe pour un mariage", "language": "fr"}
    assert calls[0]["file"] == "voice.webm" and "language" not in calls[0]["data"] and calls[0]["auth"] == "Bearer gsk_test"
    assert str(uuid.UUID(int=1)) not in str(calls[0]["data"])


def test_transcribe_retries_as_arabic_when_whisper_labels_darija_as_another_language(monkeypatch):
    calls = fake_groq(monkeypatch, [{"text": "???", "language": "maltese"}, {"text": "نحب فستان للعرس", "language": "arabic"}])
    r = app_client(monkeypatch).post("/api/chat/voice/transcribe", content=AUDIO, headers={"content-type": "audio/mp4"})
    assert r.json() == {"text": "نحب فستان للعرس", "language": "ar"} and calls[1]["data"]["language"] == "ar" and calls[0]["file"] == "voice.mp4"


def test_transcribe_honours_language_hint_and_drops_silence_hallucinations(monkeypatch):
    calls = fake_groq(monkeypatch, [{"text": "Thanks for watching!", "language": "english", "segments": [{"no_speech_prob": 0.2}]}])
    r = app_client(monkeypatch).post("/api/chat/voice/transcribe?language=en", content=AUDIO, headers={"content-type": "audio/ogg"})
    assert r.json()["text"] == "" and calls[0]["data"]["language"] == "en"
    fake_groq(monkeypatch, [{"text": "hello", "language": "english", "segments": [{"no_speech_prob": 0.95}]}])
    assert app_client(monkeypatch).post("/api/chat/voice/transcribe", content=AUDIO, headers={"content-type": "audio/webm"}).json()["text"] == ""


def test_transcribe_input_validation(monkeypatch):
    fake_groq(monkeypatch, [{"text": "x", "language": "english"}])
    c = app_client(monkeypatch)
    assert c.post("/api/chat/voice/transcribe", content=AUDIO, headers={"content-type": "application/json"}).json()["detail"]["code"] == "bad_request"
    assert c.post("/api/chat/voice/transcribe", content=b"tiny", headers={"content-type": "audio/webm"}).json()["detail"]["code"] == "bad_request"
    big = c.post("/api/chat/voice/transcribe", content=b"0" * (CFG.stt_max_bytes + 10), headers={"content-type": "audio/webm"})
    assert big.status_code == 413 and big.json()["detail"]["code"] == "audio_too_large"
    assert c.post("/api/chat/voice/transcribe?language=de", content=AUDIO, headers={"content-type": "audio/webm"}).status_code == 422


def test_stt_without_key_and_provider_errors_are_friendly(monkeypatch):
    monkeypatch.setattr(voice, "get_secret", lambda name, default=None: None)
    r = app_client(monkeypatch).post("/api/chat/voice/transcribe", content=AUDIO, headers={"content-type": "audio/webm"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "stt_unavailable"
    import requests
    monkeypatch.setattr(voice, "get_secret", lambda name, default=None: "k")
    monkeypatch.setattr(requests, "post", lambda *a, **k: types.SimpleNamespace(status_code=429, ok=False, text="", json=lambda: {}))
    assert app_client(monkeypatch).post("/api/chat/voice/transcribe", content=AUDIO, headers={"content-type": "audio/webm"}).status_code == 429


def test_voice_rate_limit_is_separate_from_chat(monkeypatch):
    from app.modules.assistant.service import RateLimiter
    fake_edge(monkeypatch)
    c = app_client(monkeypatch)
    monkeypatch.setattr(voice, "_limiter", RateLimiter(2, 600))
    assert [c.post("/api/chat/voice/speak", json={"text": "hello"}).status_code for _ in range(3)] == [200, 200, 429]


def test_chat_response_carries_the_answer_language(monkeypatch):
    T = pytest.importorskip("test_assistant_service")              # needs the full repo (P6 contracts)
    r = T.build_app(monkeypatch).post("/api/chat/message", json={"text": "find me a dress"})
    assert r.json()["language"] == "en"
