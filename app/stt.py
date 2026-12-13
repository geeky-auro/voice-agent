"""Speech-to-text for mixed Hindi/English (and other Indian languages).

Three providers, picked with STT_PROVIDER:

- whisper_local  faster-whisper on this machine. Free, no key, works offline once the
                 model is downloaded. "small" is a good start on a laptop CPU.
- groq           Whisper large-v3 on Groq's free API tier. Free key, very fast.
- sarvam         Sarvam AI saaras:v4 in `codemix` mode. Best at Hinglish, keeps
                 English brand names in Latin script. Paid, with free starter credits.

All take the raw WhatsApp audio (OGG/Opus) and the shop's product names, which
are used as hints so brands come out spelled the way the inventory knows them.
"""

from __future__ import annotations

import io
import json
import logging
import threading

import httpx

from . import config

log = logging.getLogger(__name__)


class STTError(Exception):
    pass


def transcribe(audio: bytes, mime_type: str = "audio/ogg", keyterms: list[str] | None = None) -> str:
    provider = config.STT_PROVIDER
    if provider == "whisper_local":
        text = _whisper_local(audio, keyterms)
    elif provider == "groq":
        text = _groq(audio, mime_type, keyterms)
    elif provider == "sarvam":
        text = _sarvam(audio, mime_type, keyterms)
    else:
        raise STTError(f"unknown STT_PROVIDER {provider!r}")
    log.info("STT[%s]: %s", provider, text)
    return text.strip()


def _clean_mime(mime_type: str) -> str:
    return mime_type.split(";")[0].strip() or "audio/ogg"


def _ext(mime_type: str) -> str:
    return {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/aac": "aac",
            "audio/amr": "amr", "audio/wav": "wav", "audio/x-wav": "wav",
            "audio/webm": "webm"}.get(_clean_mime(mime_type), "ogg")


def _hint(keyterms: list[str] | None) -> str:
    # Whisper's "initial prompt" nudges spelling and style: Hinglish in Latin script.
    base = "Dukaan ka hisaab: 10 packet Maggi aaye, 3 bik gaye. Aaj kitna becha?"
    return base + (" " + ", ".join(keyterms[:40]) if keyterms else "")


# --- local faster-whisper -------------------------------------------------------

_model = None
_model_lock = threading.Lock()


def _whisper_local(audio: bytes, keyterms: list[str] | None) -> str:
    global _model
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise STTError("faster-whisper is not installed: pip install faster-whisper")
    with _model_lock:
        if _model is None:
            log.info("loading Whisper model %s (first run downloads it)", config.WHISPER_MODEL)
            _model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
        segments, _info = _model.transcribe(
            io.BytesIO(audio),
            language=config.WHISPER_LANGUAGE or None,
            initial_prompt=_hint(keyterms),
            beam_size=5,
            vad_filter=True,
        )
        return " ".join(s.text.strip() for s in segments)


# --- Groq Whisper (free tier) ------------------------------------------------------

def _groq(audio: bytes, mime_type: str, keyterms: list[str] | None) -> str:
    if not config.GROQ_API_KEY:
        raise STTError("GROQ_API_KEY is not set")
    data = {"model": config.GROQ_STT_MODEL, "prompt": _hint(keyterms)[:800],
            "response_format": "json", "temperature": "0"}
    if config.WHISPER_LANGUAGE:
        data["language"] = config.WHISPER_LANGUAGE
    resp = httpx.post(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"},
        files={"file": (f"voice.{_ext(mime_type)}", audio, _clean_mime(mime_type))},
        data=data, timeout=60,
    )
    if resp.status_code != 200:
        raise STTError(f"Groq STT {resp.status_code}: {resp.text[:300]}")
    return resp.json().get("text", "")


# --- Sarvam AI ------------------------------------------------------------------

def _sarvam(audio: bytes, mime_type: str, keyterms: list[str] | None) -> str:
    if not config.SARVAM_API_KEY:
        raise STTError("SARVAM_API_KEY is not set")
    data = {"model": config.SARVAM_MODEL, "mode": config.SARVAM_MODE,
            "language_code": config.SARVAM_LANGUAGE}
    if keyterms:
        data["keyterms"] = json.dumps(keyterms[:50], ensure_ascii=False)
    resp = httpx.post(
        "https://api.sarvam.ai/speech-to-text",
        headers={"api-subscription-key": config.SARVAM_API_KEY},
        files={"file": (f"voice.{_ext(mime_type)}", audio, _clean_mime(mime_type))},
        data=data, timeout=60,
    )
    if resp.status_code != 200:
        raise STTError(f"Sarvam STT {resp.status_code}: {resp.text[:300]}")
    body = resp.json()
    log.info("Sarvam language=%s p=%s", body.get("language_code"), body.get("language_probability"))
    return body.get("transcript") or ""
