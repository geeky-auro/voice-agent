"""All settings come from environment variables (see .env.example)."""

import os

from dotenv import load_dotenv

load_dotenv()  # reads .env in the working directory, if present


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


# --- LLM ----------------------------------------------------------------------
# Which brain to use. Free options first:
#   ollama      local model, no key, no cost (default)
#   groq        free API tier, no card: https://console.groq.com/keys
#   gemini      free API tier: https://aistudio.google.com/apikey
#   openrouter  free ":free" models: https://openrouter.ai/keys
#   openai_compat  any other OpenAI-compatible server (set LLM_BASE_URL)
#   anthropic   Claude (paid)
LLM_PROVIDER = (_env("LLM_PROVIDER", "ollama") or "ollama").lower()

_PRESETS = {
    "ollama": ("http://localhost:11434/v1", "qwen3:4b"),
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-2.5-flash"),
    "openrouter": ("https://openrouter.ai/api/v1", "openrouter/free"),
    "openai_compat": (None, None),
}
_base, _model = _PRESETS.get(LLM_PROVIDER, (None, None))
LLM_BASE_URL = _env("LLM_BASE_URL", _base)
LLM_MODEL = _env("LLM_MODEL", _model)
LLM_API_KEY = _env("LLM_API_KEY", "ollama" if LLM_PROVIDER == "ollama" else None)

# Claude (only when LLM_PROVIDER=anthropic)
CLAUDE_MODEL = _env("SHOP_AGENT_MODEL", "claude-opus-5-5")
# Short shop chats don't need deep reasoning; "low" keeps replies fast.
CLAUDE_EFFORT = _env("SHOP_AGENT_EFFORT", "low")

# --- Speech-to-text ------------------------------------------------------------
#   whisper_local  faster-whisper on this machine, no key, no cost (default)
#   groq           Whisper large-v3 on Groq's free tier (uses LLM_API_KEY or GROQ_API_KEY)
#   sarvam         Sarvam AI saaras:v4, best for Indian languages / code-mixing (paid, free credits)
STT_PROVIDER = (_env("STT_PROVIDER", "whisper_local") or "whisper_local").lower()
WHISPER_MODEL = _env("WHISPER_MODEL", "small")      # tiny | base | small | medium | large-v3
WHISPER_LANGUAGE = _env("WHISPER_LANGUAGE", "hi")   # "hi" handles Hinglish well; empty = auto
GROQ_API_KEY = _env("GROQ_API_KEY", LLM_API_KEY if LLM_PROVIDER == "groq" else None)
GROQ_STT_MODEL = _env("GROQ_STT_MODEL", "whisper-large-v3")
SARVAM_API_KEY = _env("SARVAM_API_KEY")
SARVAM_MODEL = _env("SARVAM_MODEL", "saaras:v4")
SARVAM_MODE = _env("SARVAM_MODE", "codemix")        # keeps English words in Latin script
SARVAM_LANGUAGE = _env("SARVAM_LANGUAGE", "unknown")  # auto-detect; or hi-IN, bn-IN, ...

# WhatsApp Cloud API (Meta)
WHATSAPP_TOKEN = _env("WHATSAPP_TOKEN")
WHATSAPP_PHONE_NUMBER_ID = _env("WHATSAPP_PHONE_NUMBER_ID")
WHATSAPP_VERIFY_TOKEN = _env("WHATSAPP_VERIFY_TOKEN", "change-me")
WHATSAPP_APP_SECRET = _env("WHATSAPP_APP_SECRET")   # enables webhook signature checks
GRAPH_API_VERSION = _env("GRAPH_API_VERSION", "v23.0")

# Comma-separated phone numbers allowed to use the bot (empty = anyone).
ALLOWED_NUMBERS = {n.strip() for n in (_env("ALLOWED_NUMBERS", "") or "").split(",") if n.strip()}

# App
DB_PATH = _env("DB_PATH", "shop.db")
TIMEZONE = _env("TIMEZONE", "Asia/Kolkata")
CHAT_MEMORY_TURNS = int(_env("CHAT_MEMORY_TURNS", "6"))
