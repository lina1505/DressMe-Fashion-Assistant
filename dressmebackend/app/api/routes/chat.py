"""Routes du chat avec Cher.

    POST   /api/chat/message            {session_id?, text, image_b64?} -> {session_id, answer, route, cards[], suggestions[], assumptions[]}
    DELETE /api/chat/session/{id}       « nouvelle conversation »
    POST   /api/chat/voice/transcribe   raw audio body (Content-Type audio/*) [?language=fr|en|ar] -> {text, language}
    POST   /api/chat/feedback           {request_id, rating: up|down, comment?} -> {ok}  (thumbs under Cher's answers)
    GET    /api/chat/metrics/summary?limit=200   aggregate agent / LLM / tool metrics   (allow-listed users only)
    GET    /api/chat/metrics/runs?limit=50       compact list of recent turns
    GET    /api/chat/metrics/runs/{request_id}   full trace of one turn (LLM calls, tool calls, backend calls, timings)
    POST   /api/chat/voice/speak        {text, language?} -> audio/mpeg   (Cher's voice, Edge neural TTS)

`user_id` vient du cookie (`require_user`), jamais du corps ni d'un argument d'outil. Les erreurs ont la forme
{"detail": {code, message, request_id}} lue par `api()` du frontend (ApiError.guidance.code), comme pour P6.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import uuid
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from app.contracts.chat import ChatError, ChatMessageRequest, ChatMessageResponse, FeedbackRequest, SpeakRequest, TranscribeResponse
from app.core.auth_session import require_user
from app.modules.assistant import service, telemetry, voice
from app.modules.assistant.backends import RealBackends

router = APIRouter(prefix="/api/chat", tags=["Cher chat"])


def _decode(b64: Optional[str]) -> Optional[bytes]:
    if not b64:
        return None
    if "," in b64[:64]:                                            # tolère un data URL "data:image/jpeg;base64,..."
        b64 = b64.split(",", 1)[1]
    try:
        return base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ChatError("bad_request", "image_b64 is not valid base64")


def make_backends_factory(request: Request, loop: asyncio.AbstractEventLoop):
    """Fabrique des Backends d'UN utilisateur. Séparée de la route pour que les tests la remplacent."""
    cfg = service.runtime()[0]
    headers = {"cookie": request.headers.get("cookie", ""), "x-dev-user-id": request.headers.get("x-dev-user-id", "")}

    def factory(user_id: str):
        return RealBackends(user_id, app=request.app, loop=loop, cfg=cfg, forward_headers=headers)
    return factory


@router.post("/message", response_model=ChatMessageResponse)
async def post_message(req: ChatMessageRequest, request: Request, user_id: UUID = Depends(require_user)):
    image = _decode(req.image_b64)
    factory = make_backends_factory(request, asyncio.get_running_loop())
    return await run_in_threadpool(lambda: service.chat_turn(str(user_id), req.text, image, req.session_id, factory))


@router.delete("/session/{session_id}")
async def delete_session(session_id: str, user_id: UUID = Depends(require_user)):
    service.runtime()[1].delete(str(user_id), session_id)
    return {"ok": True}


async def _read_audio(request: Request, limit: int) -> bytes:
    """Raw body, refused as soon as it exceeds `limit` (never buffer an arbitrarily large upload)."""
    if int(request.headers.get("content-length") or 0) > limit:
        raise ChatError("audio_too_large", f"That recording is too long ({limit // (1024 * 1024)} MB max).")
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise ChatError("audio_too_large", f"That recording is too long ({limit // (1024 * 1024)} MB max).")
    return bytes(buf)


def _voice_cfg():
    cfg = service.runtime()[0]
    if not cfg.voice_enabled:
        raise ChatError("voice_disabled", "Voice is turned off on this server.")
    return cfg


@router.post("/voice/transcribe", response_model=TranscribeResponse)
async def voice_transcribe(request: Request, language: Optional[str] = Query(None, pattern="^(fr|en|ar)$"), user_id: UUID = Depends(require_user)):
    cfg = _voice_cfg()
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if not ctype.startswith(("audio/", "video/webm", "video/mp4")):          # MediaRecorder labels some webm/mp4 audio as video/*
        raise ChatError("bad_request", "Send the recording as the raw request body with an audio/* Content-Type.")
    audio = await _read_audio(request, cfg.stt_max_bytes)
    if len(audio) < 1000:
        raise ChatError("bad_request", "That recording is empty.")
    voice.check_rate(str(user_id), cfg)
    text, lang = await run_in_threadpool(voice.transcribe, audio, request.headers.get("content-type", ctype), cfg, language)
    return TranscribeResponse(text=text, language=lang)


@router.post("/voice/speak")
async def voice_speak(req: SpeakRequest, user_id: UUID = Depends(require_user)):
    cfg = _voice_cfg()
    voice.check_rate(str(user_id), cfg)
    audio, lang, used = await voice.synthesize(req.text, req.language, cfg)
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store", "X-Voice": used, "X-Voice-Language": lang})


@router.post("/feedback")
async def post_feedback(req: FeedbackRequest, user_id: UUID = Depends(require_user)):
    if not telemetry.get_store(service.runtime()[0]).feedback(req.request_id, telemetry.hash_user(str(user_id)), req.rating, req.comment):
        raise ChatError("bad_request", "Unknown conversation turn.")
    return {"ok": True}


def _metrics_guard(user_id: UUID):
    """Runs contain users' messages: visible only to ASSISTANT_METRICS_USER_IDS (or to everyone with ASSISTANT_METRICS_OPEN=1, dev only)."""
    cfg = service.runtime()[0]
    allowed = {x.strip().lower() for x in cfg.metrics_user_ids.split(",") if x.strip()}
    if not (cfg.metrics_open or str(user_id).lower() in allowed):
        raise HTTPException(status_code=404, detail="Not found")
    return telemetry.get_store(cfg)


@router.get("/metrics/summary")
async def metrics_summary(limit: int = Query(200, ge=1, le=2000), user_id: UUID = Depends(require_user)):
    store = _metrics_guard(user_id)
    return telemetry.summarize(store.runs(limit), dict(store.counters))


@router.get("/metrics/runs")
async def metrics_runs(limit: int = Query(50, ge=1, le=500), user_id: UUID = Depends(require_user)):
    return {"runs": [telemetry.compact(r) for r in reversed(_metrics_guard(user_id).runs(limit))]}


@router.get("/metrics/runs/{request_id}")
async def metrics_run(request_id: str, user_id: UUID = Depends(require_user)):
    run = _metrics_guard(user_id).get(request_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {**run, "trace_text": telemetry.format_run_trace(run)}


_STATUS = {"rate_limited": 429, "busy": 429, "image_too_large": 413, "audio_too_large": 413, "stt_unavailable": 503, "tts_unavailable": 503,
           "voice_disabled": 503}


def register_chat_errors(app: FastAPI) -> None:
    """À appeler une fois dans main.py."""
    @app.exception_handler(ChatError)
    async def _err(request: Request, exc: ChatError):
        return JSONResponse(status_code=_STATUS.get(exc.code, 422),
                            content={"detail": {"code": exc.code, "message": exc.message, "request_id": uuid.uuid4().hex[:12]}})
