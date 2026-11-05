"""Vérifie, un par un, tout ce que l'assistant suppose du dépôt. À lancer AVANT le premier test dans le navigateur.

    cd dressmebackend
    python scripts/assistant_diagnose.py --user-id <UUID d'un compte démo>            # tout sauf les LLM
    python scripts/assistant_diagnose.py --user-id <UUID> --llm                       # + ping Groq / Gemini et liste des modèles Gemini

Chaque ligne affiche OK / FAIL et l'erreur exacte (le traceback complet avec -v). Les appels M4 / M5 / M6A passent par
l'application elle-même (`from app.main import app`) avec l'en-tête de dev `X-Dev-User-Id` : il faut donc P1_DEV_AUTH=1
dans l'environnement de ce script (localhost uniquement).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import threading
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("P1_DEV_AUTH", "1")
os.environ.setdefault("M4_PROFILE_PROVIDER", "p2")
os.environ.setdefault("M4_COMPAT_PROVIDER", "m3")
os.environ.setdefault("M4_CONTEXT_PROVIDER", "rules")

VERBOSE = False


def check(label, fn):
    try:
        out = fn()
        print(f"  OK    {label}" + (f"  -> {out}" if out is not None else ""))
        return out
    except Exception as e:
        print(f"  FAIL  {label}: {type(e).__name__}: {str(e)[:300]}")
        if VERBOSE:
            traceback.print_exc()
        return None


def main():
    global VERBOSE
    ap = argparse.ArgumentParser()
    ap.add_argument("--user-id", required=True)
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    VERBOSE = a.v

    from app.modules.assistant.config import load_config
    from app.modules.assistant.llm import GeminiClient, GroqClient, get_secret

    cfg = load_config()
    print("Configuration")
    check("GROQ_API_KEY present", lambda: bool(get_secret("GROQ_API_KEY")) or (_ for _ in ()).throw(RuntimeError("missing")))
    check("GEMINI_API_KEY present (optional backup)", lambda: bool(get_secret("GEMINI_API_KEY")) or (_ for _ in ()).throw(RuntimeError("missing")))

    if a.llm:
        print("LLM")
        if get_secret("GROQ_API_KEY"):
            check(f"Groq {cfg.agent_model}", lambda: GroqClient(cfg.agent_model).complete("Reply with one word.", "ping", max_tokens=64)[:40])
        if get_secret("GEMINI_API_KEY"):
            check(f"Gemini {cfg.gemini_model}", lambda: GeminiClient(cfg.gemini_model).complete("Reply with one word.", "ping", max_tokens=64)[:40])

            def models():
                import requests
                r = requests.get("https://generativelanguage.googleapis.com/v1beta/openai/models", headers={"Authorization": f"Bearer {get_secret('GEMINI_API_KEY')}"}, timeout=20)
                r.raise_for_status()
                ids = sorted(m["id"].split("/")[-1] for m in r.json().get("data", []))
                return [i for i in ids if "flash" in i][:12]
            check("Gemini models available to your key (flash)", models)

    print("Voice")
    def voices():
        import asyncio as aio
        import edge_tts
        from app.modules.assistant.voice import pick_voice
        have = {v["ShortName"] for v in aio.run(edge_tts.list_voices())}
        for lang in ("fr", "en", "ar"):
            name = pick_voice(lang, cfg)
            if name not in have:
                raise RuntimeError(f"voice {name} not offered by Edge (set ASSISTANT_VOICE_{lang.upper()})")
        return "fr/en/ar voices found"
    check("Edge TTS voices (needs outbound HTTPS to Microsoft)", voices)
    def speak():
        import asyncio as aio
        from app.modules.assistant.voice import synthesize
        return " ".join(f"{l}:{len(aio.run(synthesize(t, l, cfg))[0])}B" for l, t in (("fr", "Bonjour darling"), ("en", "Hello darling"), ("ar", "مرحبا يا غالية")))
    check("Edge TTS synthesis fr/en/ar", speak)
    check("Groq STT key (same GROQ_API_KEY)", lambda: bool(get_secret("GROQ_API_KEY")) or (_ for _ in ()).throw(RuntimeError("missing")))

    print("Application")
    from app.main import app
    from app.modules.assistant.backends import RealBackends

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    be = RealBackends(a.user_id, app=app, loop=loop, cfg=cfg, forward_headers={"x-dev-user-id": a.user_id})

    closet = check("P1  closet (labels)", lambda: f"{len(be.closet())} pieces")
    check("P2  style summary", lambda: be.style_summary())
    check("P2  budget", lambda: be.budget())
    found = check("M6A search 'black trousers' (HTTP /m6a/candidates)", lambda: (lambda r: f"mode={r['mode']} n={len(r['products'])}")(be.search_market("black trousers", "bottom", None, None, 5)))
    prods = (check("M6A search 'dress'", lambda: be.search_market("dress", "dress", None, None, 3)) or {}).get("products", [])
    check("M4  recommend outfits (HTTP /m4/outfits/recommend)", lambda: (lambda r: f"n={len(r['outfits'])} ok={r['ok']} missing={r['missing_slots']}")(be.recommend_outfits("work", 22, 0.0, 3)))
    check("M5  gaps + coverage (HTTP /gaps)", lambda: (lambda r: f"isolated={len(r['isolated'])} coverage={r['coverage'][:2]}")(be.wardrobe_gaps(None)))
    if prods:
        check(f"P6  should_i_buy catalog product {prods[0]['product_id']}", lambda: (lambda r: f"{r['scores'][0]['verdict']} {r['scores'][0]['score_pct']}" if r['scores'] else r['skipped'])(be.evaluate([prods[0]["product_id"]])))
    print("\nIf M6A says mode=lexical, the /m6a/candidates call failed or returned an unknown shape: see the WARNING line in the backend log.")
    loop.call_soon_threadsafe(loop.stop)


if __name__ == "__main__":
    main()
