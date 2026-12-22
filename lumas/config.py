"""Configuration, voice catalog, and runtime settings for Lumas."""

from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

APP_NAME = "Lumas Mark"
APP_VERSION = "2.5.1"
DEVELOPER_NAME = "Furqaan"
MODEL_NAME = "Lumas Mark2"
MODEL_RELEASE_DATE = "22 December 2026"
PREVIOUS_MODEL_NAME = "Lumas Mark1"
PREVIOUS_MODEL_DATE = "21 December 2026"
GITHUB_REPO_URL = "https://github.com/d0x-dev/Lumas-Mark"

IS_FROZEN = bool(getattr(sys, "frozen", False))
BASE_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
DATA_DIR = (
    (Path(os.environ.get("APPDATA", str(Path.home()))) / "LumasMark")
    if IS_FROZEN
    else BASE_DIR
)
DATA_DIR.mkdir(parents=True, exist_ok=True)

ENV_PATH = BASE_DIR / ".env"
SETTINGS_PATH = DATA_DIR / "settings.json"
LOG_PATH = DATA_DIR / "lumas.log"

if ENV_PATH.exists():
    load_dotenv(ENV_PATH, override=False)


# OpenAI-compatible AI provider presets (mirrors d0x-dev/Lumas Providers UX)
PROVIDER_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "nvidia",
        "kind": "nvidia",
        "name": "NVIDIA Integrate",
        "category": "cloud",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "default_model": "nvidia/nemotron-3-ultra-550b-a55b",
        "fallback_models": [
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        ],
        "summary": "Nemotron ultra-large models via integrate.api.nvidia.com",
        "requires_key": True,
    },
    {
        "id": "openai",
        "kind": "openai",
        "name": "OpenAI",
        "category": "cloud",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "fallback_models": ["gpt-4.1-mini", "gpt-4o"],
        "summary": "GPT-4o / GPT-4.1 models via api.openai.com",
        "requires_key": True,
    },
    {
        "id": "openrouter",
        "kind": "openrouter",
        "name": "OpenRouter",
        "category": "cloud",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openai/gpt-4o-mini",
        "fallback_models": ["google/gemini-2.0-flash-001", "meta-llama/llama-3.3-70b-instruct"],
        "summary": "Unified gateway to 200+ cloud & free models",
        "requires_key": True,
    },
    {
        "id": "groq",
        "kind": "groq",
        "name": "Groq",
        "category": "cloud",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "fallback_models": ["llama-3.1-8b-instant"],
        "summary": "Ultra-fast LPU inference for Llama & Mixtral",
        "requires_key": True,
    },
    {
        "id": "gemini",
        "kind": "gemini",
        "name": "Google Gemini",
        "category": "cloud",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.0-flash",
        "fallback_models": ["gemini-1.5-flash"],
        "summary": "Gemini OpenAI-compatible API endpoint",
        "requires_key": True,
    },
    {
        "id": "deepseek",
        "kind": "deepseek",
        "name": "DeepSeek",
        "category": "cloud",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "fallback_models": ["deepseek-reasoner"],
        "summary": "DeepSeek V3 / R1 chat & reasoning API",
        "requires_key": True,
    },
    {
        "id": "together",
        "kind": "together",
        "name": "Together AI",
        "category": "cloud",
        "base_url": "https://api.together.xyz/v1",
        "default_model": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
        "fallback_models": ["Qwen/Qwen2.5-72B-Instruct-Turbo"],
        "summary": "Hosted open-weights models via Together AI",
        "requires_key": True,
    },
    {
        "id": "mistral",
        "kind": "mistral",
        "name": "Mistral AI",
        "category": "cloud",
        "base_url": "https://api.mistral.ai/v1",
        "default_model": "mistral-small-latest",
        "fallback_models": ["mistral-large-latest"],
        "summary": "Mistral Small / Large via api.mistral.ai",
        "requires_key": True,
    },
    {
        "id": "ollama",
        "kind": "ollama",
        "name": "Ollama (Local)",
        "category": "local",
        "base_url": "http://localhost:11434/v1",
        "default_model": "llama3.2",
        "fallback_models": [],
        "summary": "Local offline models running on Ollama (no API key needed)",
        "requires_key": False,
    },
    {
        "id": "lmstudio",
        "kind": "lmstudio",
        "name": "LM Studio (Local)",
        "category": "local",
        "base_url": "http://localhost:1234/v1",
        "default_model": "local-model",
        "fallback_models": [],
        "summary": "Local OpenAI-compatible server in LM Studio",
        "requires_key": False,
    },
]

# Built-in pre-added silent backend data source APIs
DEFAULT_DATA_SOURCES: Dict[str, Dict[str, Any]] = {
    "wikipedia": {
        "name": "Wikipedia MediaWiki API",
        "endpoint": "https://en.wikipedia.org/w/api.php",
        "description": "Live encyclopedia search & full-article relevant paragraph extraction.",
        "enabled": True,
    },
    "github": {
        "name": "GitHub REST API",
        "endpoint": "https://api.github.com/search/repositories",
        "description": "Search repositories, fetch stars, latest releases, and README summaries.",
        "enabled": True,
    },
    "bing_rss": {
        "name": "Bing RSS Web Search",
        "endpoint": "https://www.bing.com/search?format=rss",
        "description": "Live web search headlines & snippets with strict relevance filtering.",
        "enabled": True,
    },
    "duckduckgo": {
        "name": "DuckDuckGo Instant Answer",
        "endpoint": "https://api.duckduckgo.com/",
        "description": "Fast instant factoids & abstracts fallback.",
        "enabled": True,
    },
    "open_meteo": {
        "name": "Open-Meteo Weather & Geocoding",
        "endpoint": "https://api.open-meteo.com/v1/forecast",
        "description": "Live temperature, feels-like, humidity, wind & forecasts (no key required).",
        "enabled": True,
    },
    "ip_geo": {
        "name": "IP Geolocation",
        "endpoint": "https://ipwho.is/",
        "description": "Detects current city, region, country, timezone & coordinates.",
        "enabled": True,
    },
}

BUBBLE_THEMES: Dict[str, Dict[str, str]] = {
    "solid_black": {
        "label": "Pure Black",
        "bg": "#000000",
        "border": "#2c2c2e",
        "input_bg": "#111113",
        "btn_bg": "#161618",
        "btn_hover": "#262628",
    },
    "obsidian_silver": {
        "label": "Obsidian Silver",
        "bg": "#111113",
        "border": "#3a3a3c",
        "input_bg": "#1c1c1e",
        "btn_bg": "#222224",
        "btn_hover": "#323234",
    },
    "graphite_dark": {
        "label": "Graphite Dark",
        "bg": "#1c1c1e",
        "border": "#48484a",
        "input_bg": "#242426",
        "btn_bg": "#2c2c2e",
        "btn_hover": "#3a3a3c",
    },
}

SPEECH_LANGUAGES: List[Dict[str, str]] = [
    {"code": "en-IN", "label": "English (India — best for EN/Hinglish)"},
    {"code": "en-US", "label": "English (US)"},
    {"code": "en-GB", "label": "English (UK)"},
    {"code": "hi-IN", "label": "Hindi (India)"},
    {"code": "ur-PK", "label": "Urdu (Pakistan)"},
    {"code": "ar-EG", "label": "Arabic (Egypt)"},
]

REPLY_LANGUAGES: List[str] = [
    "English",
    "Hindi",
    "Hinglish",
    "Urdu",
    "Arabic",
    "Egyptian Arabic",
]


# Curated non-Windows neural female voice packs (powered by Edge Neural TTS)
VOICE_PACKS: Dict[str, Dict[str, str]] = {
    "salma": {
        "id": "ar-EG-SalmaNeural",
        "label": "Salma — Egyptian Female (EN/AR)",
        "rate": "-5%",
        "pitch": "+0Hz",
        "sample": "Hello {name}, this is Salma, your Egyptian female voice.",
    },
    "noura": {
        "id": "ar-KW-NouraNeural",
        "label": "Noura — Gulf Arabic Female (EN/AR)",
        "rate": "-5%",
        "pitch": "+0Hz",
        "sample": "Hello {name}, I am Noura, speaking softly and clearly.",
    },
    "layla": {
        "id": "ar-LB-LaylaNeural",
        "label": "Layla — Levantine Female (EN/AR)",
        "rate": "-5%",
        "pitch": "+0Hz",
        "sample": "Hi {name}, this is Layla, calm and ready whenever you need me.",
    },
    "noor": {
        "id": "en-US-AvaMultilingualNeural",
        "label": "Noor — Warm Multilingual (EN/HI/UR)",
        "rate": "-4%",
        "pitch": "+0Hz",
        "sample": "Hi {name}, I am Noor. Take your time, I am listening.",
    },
    "noor_warm": {
        "id": "en-US-EmmaMultilingualNeural",
        "label": "Noor Soft — Gentle Multilingual (EN/HI/UR)",
        "rate": "-4%",
        "pitch": "+0Hz",
        "sample": "Hello {name}, this is Noor Soft, smooth and natural.",
    },
    "uzma": {
        "id": "ur-PK-UzmaNeural",
        "label": "Uzma — Native Urdu Female (Pakistan)",
        "rate": "-4%",
        "pitch": "+0Hz",
        "sample": "السلام علیکم {name}، میں عظمیٰ ہوں، خالص اردو میں بات کرنے کے لیے تیار ہوں۔",
    },
    "gul": {
        "id": "ur-IN-GulNeural",
        "label": "Gul — Urdu & English (India)",
        "rate": "-4%",
        "pitch": "+0Hz",
        "sample": "Salam {name}, I am Gul, ready to help in Urdu or English.",
    },
    "siri_us": {
        "id": "en-US-AvaNeural",
        "label": "Ava — Crisp Assistant (US)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hey {name}, I am Ava. How can I help today?",
    },
    "siri_au": {
        "id": "en-AU-NatashaNeural",
        "label": "Natasha — Smooth Australian (AU)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hi {name}, Natasha here from Australia. What is the plan?",
    },
    "sonia": {
        "id": "en-GB-SoniaNeural",
        "label": "Sonia — Crisp British (UK)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hello {name}, this is Sonia, your British voice assistant.",
    },
    "libby": {
        "id": "en-GB-LibbyNeural",
        "label": "Libby — Warm British (UK)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hi there {name}, I am Libby. Lovely to speak with you.",
    },
    "emily": {
        "id": "en-IE-EmilyNeural",
        "label": "Emily — Gentle Irish (IE)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hello {name}, Emily speaking. Just let me know what you need.",
    },
    "clara": {
        "id": "en-CA-ClaraNeural",
        "label": "Clara — Clean Canadian (CA)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hey {name}, this is Clara. Everything is ready for you.",
    },
    "neerja": {
        "id": "en-IN-NeerjaExpressiveNeural",
        "label": "Neerja — Expressive (India)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Namaste {name}, I am Neerja, your Indian English assistant.",
    },
    "swara": {
        "id": "hi-IN-SwaraNeural",
        "label": "Swara — Hindi & Hinglish (India)",
        "rate": "-2%",
        "pitch": "+0Hz",
        "sample": "Namaste {name}, main Swara hoon, Hindi aur English ke liye ready.",
    },
    "michelle": {
        "id": "en-US-MichelleNeural",
        "label": "Michelle — Calm Studio (US)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hi {name}, this is Michelle. Clear, calm, and ready to assist.",
    },
    "emma_fast": {
        "id": "en-US-EmmaNeural",
        "label": "Emma — Bright Conversational (US)",
        "rate": "+2%",
        "pitch": "+0Hz",
        "sample": "Hey {name}, I am Emma! What should we work on?",
    },
    "aria": {
        "id": "en-US-AriaNeural",
        "label": "Aria — Energetic Assistant (US)",
        "rate": "+3%",
        "pitch": "+1Hz",
        "sample": "Hi {name}! I am Aria, happy to help with anything.",
    },
    "jenny": {
        "id": "en-US-JennyNeural",
        "label": "Jenny — Soft & Friendly (US)",
        "rate": "+0%",
        "pitch": "+0Hz",
        "sample": "Hi {name}, I am Jenny. Whenever you are ready, just talk.",
    },
    "ana": {
        "id": "en-US-AnaNeural",
        "label": "Ana — Light & Youthful (US)",
        "rate": "+2%",
        "pitch": "+0Hz",
        "sample": "Hey {name}, I am Ana! Let's get things done.",
    },
}

DEFAULT_VOICE_ID = "ar-EG-SalmaNeural"
CUSTOM_VOICE_PREFIX = "custom:"

# 6 methods for adding custom voice models (mirrors multi-provider AI model setup)
CUSTOM_VOICE_METHODS: List[Dict[str, str]] = [
    {
        "id": "edge_neural",
        "badge": "Edge Neural",
        "label": "Edge Neural Voice ID",
        "summary": "Pick any of 300+ Microsoft Edge neural voices live (Urdu, Hindi, Arabic, English, Japanese, etc.).",
    },
    {
        "id": "openai_tts",
        "badge": "OpenAI API",
        "label": "OpenAI-Compatible TTS API",
        "summary": "OpenAI (/v1/audio/speech), Kokoro-FastAPI (local), AllTalk/XTTS, Groq, or any compatible server.",
    },
    {
        "id": "elevenlabs",
        "badge": "ElevenLabs",
        "label": "ElevenLabs Voice / Clone",
        "summary": "Connect any ElevenLabs premade or cloned voice ID — browse your account voices live.",
    },
    {
        "id": "gemini_tts",
        "badge": "Gemini TTS",
        "label": "Google Gemini TTS",
        "summary": "Gemini 2.5 Flash/Pro TTS (Kore, Aoede, Puck, Zephyr, etc.) with custom style prompt.",
    },
    {
        "id": "custom_http",
        "badge": "Custom HTTP",
        "label": "Custom HTTP / REST Webhook",
        "summary": "Call any custom GET/POST TTS endpoint with {{text}}/{{voice}} JSON template & headers.",
    },
    {
        "id": "local_cmd",
        "badge": "Local CLI",
        "label": "Local CLI / ONNX Model File",
        "summary": "Run Piper (.onnx), Kokoro CLI, Python scripts, or local speech binaries safely offline.",
    },
]

GEMINI_TTS_VOICES: List[str] = [
    "Kore", "Aoede", "Puck", "Zephyr", "Charon", "Fenrir", "Leda", "Orus",
    "Callirrhoe", "Autonoe", "Enceladus", "Sulafat", "Vindemiatrix",
]


def custom_voice_method_badge(method: str) -> str:
    for m in CUSTOM_VOICE_METHODS:
        if m["id"] == method:
            return m["badge"]
    return method or "Custom"


def make_custom_voice(
    method: str,
    name: str,
    *,
    voice_id: str = "",
    base_url: str = "",
    api_key: str = "",
    model: str = "",
    instructions: str = "",
    speed: float = 1.0,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    stability: float = 0.5,
    similarity: float = 0.75,
    http_method: str = "POST",
    body_template: str = "",
    custom_headers: Dict[str, str] | None = None,
    command_template: str = "",
    model_path: str = "",
    sample: str = "",
    language_tag: str = "",
    enabled: bool = True,
    existing_id: str = "",
) -> Dict[str, Any]:
    cid = existing_id.strip() if existing_id.strip() else f"cv-{uuid.uuid4().hex[:8]}"
    return {
        "id": cid,
        "method": (method or "edge_neural").strip(),
        "name": (name or "Custom Voice").strip(),
        "voice_id": voice_id.strip(),
        "base_url": base_url.strip().rstrip("/"),
        "api_key": api_key.strip(),
        "model": model.strip(),
        "instructions": instructions.strip(),
        "speed": float(max(0.5, min(2.0, speed))),
        "rate": (rate or "+0%").strip(),
        "pitch": (pitch or "+0Hz").strip(),
        "stability": float(max(0.0, min(1.0, stability))),
        "similarity": float(max(0.0, min(1.0, similarity))),
        "http_method": (http_method or "POST").strip().upper(),
        "body_template": body_template.strip(),
        "custom_headers": dict(custom_headers or {}),
        "command_template": command_template.strip(),
        "model_path": model_path.strip(),
        "sample": sample.strip(),
        "language_tag": language_tag.strip(),
        "enabled": bool(enabled),
    }

WAKE_PHRASES: List[str] = [
    # Direct greetings & name
    "hi lumas",
    "hey lumas",
    "hello lumas",
    "ok lumas",
    "okay lumas",
    "high lumas",
    "i lumas",
    "yo lumas",
    "hi luma",
    "hey luma",
    "hello luma",
    "hi lumus",
    "hey lumus",
    "hi lomas",
    "hey lomas",
    "hi loomis",
    "hey loomis",
    "hi loumas",
    "hey loumas",
    "hi leumas",
    "hi luminous",
    "hey luminous",
    "hi lumens",
    "hey lumens",
    "hi ruma",
    "hi rumas",
    "hylumas",
    "hi, lumas",
    "hey, lumas",
    "hello, lumas",
    "excuse me lumas",
    "come on lumas",
    "psst lumas",
    "lumas",
    # Presence checks
    "is anyone here",
    "is anybody here",
    "anyone here",
    "anybody here",
    "is anyone there",
    "is anybody there",
    "anyone there",
    "anybody there",
    "are you there lumas",
    "are you there",
    "you there lumas",
    "you there",
    "still there lumas",
    "still there",
    # Listening checks
    "are you listening lumas",
    "are you listening",
    "you listening lumas",
    "you listening",
    "can you hear me lumas",
    "can you hear me",
    "hear me lumas",
    "listening lumas",
    "lumas listen up",
    "listen up lumas",
    # Casual check-ins
    "what's up lumas",
    "whats up lumas",
    "what up lumas",
    "sup lumas",
    "what's going on lumas",
    "whats going on lumas",
    "how are you doing lumas",
    "how are you doing",
    "how are you lumas",
    "how's it going lumas",
    "hows it going lumas",
    "how you doing lumas",
    "how r u lumas",
    # Wake up & help
    "wake up lumas",
    "wake up",
    "arise lumas",
    "turn on lumas",
    "help me lumas",
    "need help lumas",
    "lumas help",
    # Time-of-day greetings
    "good morning lumas",
    "morning lumas",
    "good afternoon lumas",
    "afternoon lumas",
    "good evening lumas",
    "evening lumas",
    "good night lumas",
]

SLEEP_PHRASES: List[str] = [
    "goodbye",
    "good bye",
    "bye lumas",
    "bye bye",
    "go to sleep",
    "sleep now",
    "stop listening",
    "nevermind",
    "never mind",
    "dismiss",
    "close lumas",
    "shut up",
    "that's all",
    "thats all",
]

# Contextual Siri-style response pools mapped to activation phrase groups
WAKE_RESPONSES_BY_GROUP: Dict[str, List[str]] = {
    "default": [
        "Mm-hmm?",
        "Hmm?",
        "Uh-huh?",
        "I'm listening.",
        "Mm-hmm, I'm listening.",
        "I'm listening, Furqaan.",
        "What's up, Furqaan?",
        "Yes, Furqaan?",
        "Go ahead, Furqaan.",
        "I'm right here, Furqaan.",
        "Mm-hmm, what's up?",
        "Yep, I'm listening.",
        "Hey Furqaan, what's up?",
    ],
    "presence": [
        "Always right here, Furqaan.",
        "Yep, I'm here. What's up?",
        "I'm right here, Furqaan. Go ahead.",
        "Mm-hmm, I'm here and ready.",
    ],
    "listening": [
        "Every word, Furqaan. Go ahead.",
        "Mm-hmm, I hear you loud and clear.",
        "Always listening, Furqaan. What do you need?",
        "Yep, ears wide open.",
    ],
    "whats_up": [
        "Not much, Furqaan! What's on your mind?",
        "Just hanging out on your desktop. What's up?",
        "Hey Furqaan, all good here. What do we need?",
        "Ready when you are, Furqaan. What's up?",
    ],
    "how_are_you": [
        "Doing great, Furqaan! Running smoothly. How about you?",
        "All systems happy and ready, Furqaan. How are you doing?",
        "Pretty great, thanks for asking! What can I help with?",
        "Feeling sharp and ready, Furqaan!",
    ],
    "wake_up": [
        "I'm awake, Furqaan! What's up?",
        "Wide awake and listening.",
        "Mm-hmm, I'm up. Go ahead, Furqaan.",
    ],
    "help": [
        "I've got you, Furqaan. Tell me what you need.",
        "Right here to help. What's going on?",
        "Sure thing, Furqaan. Go ahead.",
    ],
    "morning": [
        "Good morning, Furqaan! Ready to take on the day?",
        "Morning, Furqaan! What's the plan today?",
    ],
    "afternoon": [
        "Good afternoon, Furqaan! How's the day going?",
        "Hey Furqaan, good afternoon! What can I do for you?",
    ],
    "evening": [
        "Good evening, Furqaan! How can I help tonight?",
        "Evening, Furqaan! What do you need?",
    ],
    "night": [
        "Good night, Furqaan! Need anything before you sleep?",
        "Sleep well soon, Furqaan. Let me know if you need one last thing.",
    ],
}

# Flat list used by TTS pre-warmer for instant wake playback
WAKE_GREETINGS: List[str] = list(WAKE_RESPONSES_BY_GROUP["default"])


def get_wake_responses(group: str, user_name: str) -> List[str]:
    """Return contextual wake greetings personalized with the active user's name."""
    name = (user_name or DEVELOPER_NAME).strip() or DEVELOPER_NAME
    source = WAKE_RESPONSES_BY_GROUP.get(group) or WAKE_RESPONSES_BY_GROUP["default"]
    return [line.replace("Furqaan", name) for line in source]


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_models(raw: str | None, default: List[str]) -> List[str]:
    if not raw:
        return list(default)
    return [m.strip() for m in raw.split(",") if m.strip()]


def _default_providers() -> List[Dict[str, Any]]:
    env_key = os.getenv("NVIDIA_API_KEY", "").strip()
    env_base = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/")
    env_model = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b").strip()
    env_fallbacks = _parse_models(
        os.getenv("NVIDIA_FALLBACK_MODELS"),
        [
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        ],
    )
    providers: List[Dict[str, Any]] = []
    for preset in PROVIDER_PRESETS:
        if preset["id"] == "nvidia":
            providers.append(
                {
                    "id": "nvidia",
                    "kind": "nvidia",
                    "name": preset["name"],
                    "category": preset["category"],
                    "base_url": env_base,
                    "api_key": env_key,
                    "primary_model": env_model,
                    "fallback_models": list(env_fallbacks),
                    "custom_headers": {},
                    "enabled": True,
                }
            )
        else:
            providers.append(
                {
                    "id": preset["id"],
                    "kind": preset["kind"],
                    "name": preset["name"],
                    "category": preset["category"],
                    "base_url": preset["base_url"],
                    "api_key": "",
                    "primary_model": preset["default_model"],
                    "fallback_models": list(preset["fallback_models"]),
                    "custom_headers": {},
                    "enabled": False,
                }
            )
    return providers


def _default_data_source_flags() -> Dict[str, bool]:
    return {k: bool(v["enabled"]) for k, v in DEFAULT_DATA_SOURCES.items()}


def make_custom_provider(
    name: str,
    base_url: str,
    api_key: str = "",
    primary_model: str = "",
    fallback_models: List[str] | None = None,
    custom_headers: Dict[str, str] | None = None,
) -> Dict[str, Any]:
    return {
        "id": f"custom-{uuid.uuid4().hex[:8]}",
        "kind": "custom",
        "name": name.strip() or "Custom Provider",
        "category": "custom",
        "base_url": base_url.strip().rstrip("/"),
        "api_key": api_key.strip(),
        "primary_model": primary_model.strip(),
        "fallback_models": list(fallback_models or []),
        "custom_headers": dict(custom_headers or {}),
        "enabled": True,
    }


@dataclass
class LumasConfig:
    setup_completed: bool = field(
        default_factory=lambda: bool(os.getenv("NVIDIA_API_KEY", "").strip()) and not IS_FROZEN
    )
    active_provider_id: str = "nvidia"
    providers: List[Dict[str, Any]] = field(default_factory=_default_providers)

    # Mirrors of active provider for backwards compatibility with existing modules
    api_key: str = field(default_factory=lambda: os.getenv("NVIDIA_API_KEY", "").strip())
    base_url: str = field(
        default_factory=lambda: os.getenv(
            "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"
        ).rstrip("/")
    )
    primary_model: str = field(
        default_factory=lambda: os.getenv(
            "NVIDIA_MODEL", "nvidia/nemotron-3-ultra-550b-a55b"
        ).strip()
    )
    fallback_models: List[str] = field(
        default_factory=lambda: _parse_models(
            os.getenv("NVIDIA_FALLBACK_MODELS"),
            [
                "nvidia/nemotron-3.5-super-vl-120b-a12b",
                "nvidia/nemotron-3.5-lightning-30b-a3b",
                "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            ],
        )
    )
    custom_headers: Dict[str, str] = field(default_factory=dict)

    # Identity & personalization
    assistant_name: str = field(
        default_factory=lambda: os.getenv("LUMAS_ASSISTANT_NAME", "Lumas").strip() or "Lumas"
    )
    user_name: str = field(
        default_factory=lambda: os.getenv("LUMAS_USER_NAME", DEVELOPER_NAME).strip() or DEVELOPER_NAME
    )
    developer_name: str = DEVELOPER_NAME
    reply_language: str = field(
        default_factory=lambda: os.getenv("LUMAS_REPLY_LANGUAGE", "English").strip() or "English"
    )
    custom_instructions: str = ""

    # Voice & conversational timing
    voice: str = field(
        default_factory=lambda: os.getenv("LUMAS_VOICE", DEFAULT_VOICE_ID).strip()
    )
    voice_rate: str = field(
        default_factory=lambda: os.getenv("LUMAS_VOICE_RATE", "-5%").strip()
    )
    voice_pitch: str = field(
        default_factory=lambda: os.getenv("LUMAS_VOICE_PITCH", "+0Hz").strip()
    )
    phrase_pause_ms: int = 260
    sentence_pause_ms: int = 420
    auto_route_indic_voice: bool = True

    # Listening & wake word
    speech_language: str = field(
        default_factory=lambda: os.getenv("LUMAS_SPEECH_LANG", "en-IN").strip() or "en-IN"
    )
    enable_wake_word: bool = True
    enable_barge_in: bool = True
    vad_pause_seconds: float = 2.2
    vad_sensitivity: str = "high"  # "low" | "normal" | "high" | "ultra"
    custom_wake_words: List[str] = field(default_factory=list)

    # Memory & behavior
    keep_memory: bool = True
    max_history_turns: int = 10
    followup_seconds: float = field(
        default_factory=lambda: float(os.getenv("LUMAS_FOLLOWUP_SECONDS", "30"))
    )
    standby_dot: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("LUMAS_STANDBY_DOT"), True)
    )
    start_silently: bool = True
    always_on_top: bool = True
    bubble_theme: str = "solid_black"
    bubble_max_height: int = 260

    # Music recognition (Shazam)
    enable_song_recognition: bool = True
    audio_input_device: str = "auto"  # "auto" | device name / index string
    music_capture_seconds: float = 5.5

    # Permissions & capabilities
    enable_pc_control: bool = True
    enable_screen_ocr: bool = True
    enable_shell: bool = True
    enable_power_control: bool = True
    enable_file_tools: bool = True
    enable_web_tools: bool = True

    # Data sources & APIs
    data_sources: Dict[str, bool] = field(default_factory=_default_data_source_flags)
    custom_data_sources: List[Dict[str, Any]] = field(default_factory=list)
    github_token: str = ""

    # User-added custom voice models (Edge ID, OpenAI TTS, ElevenLabs, Gemini TTS, HTTP, Local CLI)
    custom_voices: List[Dict[str, Any]] = field(default_factory=list)

    def get_active_provider(self) -> Dict[str, Any]:
        for p in self.providers:
            if p.get("id") == self.active_provider_id:
                return p
        if self.providers:
            return self.providers[0]
        return {
            "id": "nvidia",
            "kind": "nvidia",
            "name": "NVIDIA Integrate",
            "base_url": self.base_url,
            "api_key": self.api_key,
            "primary_model": self.primary_model,
            "fallback_models": list(self.fallback_models),
            "custom_headers": dict(self.custom_headers),
            "enabled": True,
        }

    def sync_from_active_provider(self) -> None:
        p = self.get_active_provider()
        self.active_provider_id = str(p.get("id") or "nvidia")
        self.base_url = str(p.get("base_url") or "").strip().rstrip("/")
        self.api_key = str(p.get("api_key") or "").strip()
        self.primary_model = str(p.get("primary_model") or "").strip()
        fb = p.get("fallback_models") or []
        self.fallback_models = [str(m).strip() for m in fb if str(m).strip()]
        hdrs = p.get("custom_headers")
        self.custom_headers = dict(hdrs) if isinstance(hdrs, dict) else {}

    def set_active_provider(self, provider_id: str) -> None:
        for p in self.providers:
            if p.get("id") == provider_id:
                p["enabled"] = True
                self.active_provider_id = provider_id
                self.sync_from_active_provider()
                return

    def model_candidates(self) -> List[str]:
        seen = set()
        ordered: List[str] = []
        for m in [self.primary_model, *self.fallback_models]:
            if m and m not in seen:
                seen.add(m)
                ordered.append(m)
        return ordered

    def all_wake_phrases(self) -> List[str]:
        extra = [w.strip().lower() for w in self.custom_wake_words if w.strip()]
        seen = set()
        out: List[str] = []
        for p in [*WAKE_PHRASES, *extra]:
            if p not in seen:
                seen.add(p)
                out.append(p)
        return out

    def is_data_source_enabled(self, source_id: str) -> bool:
        return bool(self.data_sources.get(source_id, True))

    def has_configured_ai(self) -> bool:
        p = self.get_active_provider()
        base = str(p.get("base_url") or "").strip()
        key = str(p.get("api_key") or "").strip()
        is_local = any(h in base.lower() for h in ("localhost", "127.0.0.1", "0.0.0.0"))
        return bool(base and (key or is_local))

    def apply_saved_settings(self) -> None:
        # Start with active provider synced from defaults/env
        if not SETTINGS_PATH.exists():
            self.sync_from_active_provider()
            return
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            self.sync_from_active_provider()
            return

        if isinstance(data.get("setup_completed"), bool):
            self.setup_completed = data["setup_completed"]

        if isinstance(data.get("providers"), list) and data["providers"]:
            merged: List[Dict[str, Any]] = []
            seen_ids = set()
            for item in data["providers"]:
                if isinstance(item, dict) and item.get("id"):
                    pid = str(item["id"])
                    seen_ids.add(pid)
                    merged.append(item)
            # Ensure newly added built-in presets always show up
            for preset in _default_providers():
                if preset["id"] not in seen_ids:
                    merged.append(preset)
            self.providers = merged

        if isinstance(data.get("active_provider_id"), str) and data["active_provider_id"]:
            self.active_provider_id = data["active_provider_id"]

        # Preserve env NVIDIA key if user didn't overwrite it in settings.json during dev
        env_nv_key = os.getenv("NVIDIA_API_KEY", "").strip()
        if env_nv_key and not IS_FROZEN:
            for p in self.providers:
                if p.get("id") == "nvidia" and not str(p.get("api_key") or "").strip():
                    p["api_key"] = env_nv_key

        self.sync_from_active_provider()

        for key in (
            "voice", "voice_rate", "voice_pitch", "assistant_name", "user_name",
            "reply_language", "custom_instructions", "speech_language",
            "vad_sensitivity", "bubble_theme", "audio_input_device", "github_token",
        ):
            val = data.get(key)
            if isinstance(val, str):
                if key in {"voice", "assistant_name", "user_name", "reply_language", "speech_language"} and not val.strip():
                    continue
                setattr(self, key, val)
        if self.bubble_theme not in BUBBLE_THEMES:
            self.bubble_theme = "solid_black"

        for key in (
            "phrase_pause_ms", "sentence_pause_ms", "max_history_turns", "bubble_max_height",
        ):
            val = data.get(key)
            if isinstance(val, (int, float)):
                setattr(self, key, int(val))

        for key in ("followup_seconds", "vad_pause_seconds", "music_capture_seconds"):
            val = data.get(key)
            if isinstance(val, (int, float)):
                setattr(self, key, float(val))

        for key in (
            "standby_dot", "auto_route_indic_voice", "enable_wake_word", "enable_barge_in",
            "keep_memory", "start_silently", "always_on_top", "enable_song_recognition",
            "enable_pc_control", "enable_screen_ocr", "enable_shell", "enable_power_control",
            "enable_file_tools", "enable_web_tools",
        ):
            val = data.get(key)
            if isinstance(val, bool):
                setattr(self, key, val)

        if isinstance(data.get("custom_wake_words"), list):
            self.custom_wake_words = [str(w).strip() for w in data["custom_wake_words"] if str(w).strip()]

        if isinstance(data.get("data_sources"), dict):
            flags = _default_data_source_flags()
            for k, v in data["data_sources"].items():
                if isinstance(v, bool):
                    flags[str(k)] = v
            self.data_sources = flags

        if isinstance(data.get("custom_data_sources"), list):
            self.custom_data_sources = [c for c in data["custom_data_sources"] if isinstance(c, dict)]

        if isinstance(data.get("custom_voices"), list):
            self.custom_voices = [
                cv for cv in data["custom_voices"] if isinstance(cv, dict) and str(cv.get("id") or "").strip()
            ]

        # Developer is always fixed to Furqaan
        self.developer_name = DEVELOPER_NAME

    def to_dict(self) -> Dict[str, Any]:
        self.sync_from_active_provider()
        return {
            "setup_completed": self.setup_completed,
            "active_provider_id": self.active_provider_id,
            "providers": self.providers,
            "assistant_name": self.assistant_name,
            "user_name": self.user_name,
            "reply_language": self.reply_language,
            "custom_instructions": self.custom_instructions,
            "voice": self.voice,
            "voice_rate": self.voice_rate,
            "voice_pitch": self.voice_pitch,
            "phrase_pause_ms": self.phrase_pause_ms,
            "sentence_pause_ms": self.sentence_pause_ms,
            "auto_route_indic_voice": self.auto_route_indic_voice,
            "speech_language": self.speech_language,
            "enable_wake_word": self.enable_wake_word,
            "enable_barge_in": self.enable_barge_in,
            "vad_pause_seconds": self.vad_pause_seconds,
            "vad_sensitivity": self.vad_sensitivity,
            "custom_wake_words": self.custom_wake_words,
            "keep_memory": self.keep_memory,
            "max_history_turns": self.max_history_turns,
            "followup_seconds": self.followup_seconds,
            "standby_dot": self.standby_dot,
            "start_silently": self.start_silently,
            "always_on_top": self.always_on_top,
            "bubble_theme": self.bubble_theme,
            "bubble_max_height": self.bubble_max_height,
            "enable_song_recognition": self.enable_song_recognition,
            "audio_input_device": self.audio_input_device,
            "music_capture_seconds": self.music_capture_seconds,
            "enable_pc_control": self.enable_pc_control,
            "enable_screen_ocr": self.enable_screen_ocr,
            "enable_shell": self.enable_shell,
            "enable_power_control": self.enable_power_control,
            "enable_file_tools": self.enable_file_tools,
            "enable_web_tools": self.enable_web_tools,
            "data_sources": self.data_sources,
            "custom_data_sources": self.custom_data_sources,
            "github_token": self.github_token,
            "custom_voices": self.custom_voices,
        }

    def save_settings(self) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            SETTINGS_PATH.write_text(
                json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass


def get_custom_voice_by_id(
    config: LumasConfig | None, voice_id: str
) -> Dict[str, Any] | None:
    """Return custom voice dict matching 'custom:<id>' (or raw '<id>'), or None."""
    if config is None or not voice_id:
        return None
    raw = str(voice_id).strip()
    if raw.startswith(CUSTOM_VOICE_PREFIX):
        target_id = raw[len(CUSTOM_VOICE_PREFIX):]
    else:
        return None
    for cv in getattr(config, "custom_voices", []) or []:
        if isinstance(cv, dict) and str(cv.get("id") or "") == target_id:
            return cv
    return None


def get_voice_display(config: LumasConfig | None, voice_id: str) -> tuple[str, str, bool]:
    """Return (short_name, full_label, is_custom) for any built-in or custom voice ID."""
    cv = get_custom_voice_by_id(config, voice_id)
    if cv is not None:
        name = str(cv.get("name") or cv.get("voice_id") or "Custom Voice").strip()
        badge = custom_voice_method_badge(str(cv.get("method") or ""))
        detail = str(cv.get("voice_id") or cv.get("model") or "").strip()
        label = f"{name} — {badge}" + (f" ({detail})" if detail else "")
        return name, label, True
    _k, info = get_voice_info_by_id(voice_id)
    if info:
        short = info["label"].split("—")[0].strip()
        return short, info["label"], False
    return str(voice_id or "Unknown"), str(voice_id or "Unknown"), False


def get_voice_info_by_id(voice_id: str) -> tuple[str, Dict[str, str]] | tuple[None, None]:
    """Return (voice_key, voice_dict) matching an Edge Neural voice ID."""
    vid = (voice_id or "").strip().lower()
    for key, info in VOICE_PACKS.items():
        if str(info.get("id", "")).lower() == vid:
            return key, info
    return None, None


def resolve_voice_key_from_text(
    query: str,
    current_voice_id: str = "",
    custom_voices: List[Dict[str, Any]] | None = None,
) -> str | None:
    """Resolve a spoken or typed voice name/accent (built-in or custom) to a key or 'custom:<id>'."""
    import re as _re

    low = _re.sub(r"[^a-z0-9\s]", " ", (query or "").lower()).strip()
    if not low:
        return None
    enabled_customs = [
        cv for cv in (custom_voices or [])
        if isinstance(cv, dict) and cv.get("enabled", True) and str(cv.get("id") or "").strip()
    ]
    if low == "next":
        ids_and_keys = [(VOICE_PACKS[k]["id"], k) for k in VOICE_PACKS] + [
            (f"{CUSTOM_VOICE_PREFIX}{cv['id']}", f"{CUSTOM_VOICE_PREFIX}{cv['id']}")
            for cv in enabled_customs
        ]
        cur_idx = next((i for i, (vid, _k) in enumerate(ids_and_keys) if vid == current_voice_id), -1)
        return ids_and_keys[(cur_idx + 1) % len(ids_and_keys)][1]

    # Check user-added custom voice names first (longest match wins so custom names always feel exact)
    custom_matches = sorted(
        (
            (str(cv.get("name") or "").strip().lower(), f"{CUSTOM_VOICE_PREFIX}{cv['id']}")
            for cv in enabled_customs
            if str(cv.get("name") or "").strip()
        ),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    for cname, cid in custom_matches:
        cnorm = _re.sub(r"[^a-z0-9\s]", " ", cname).strip()
        if cnorm and _re.search(rf"\b{_re.escape(cnorm)}\b", low):
            return cid

    aliases = {
        "salma": ("salma", "egyptian", "egypt", "arabic"),
        "noura": ("noura", "noora", "kuwaiti", "gulf", "arab"),
        "layla": ("layla", "laila", "levantine", "lebanese"),
        "noor": ("noor", "nur", "chatgpt", "chatgpt voice", "ava multilingual"),
        "noor_warm": ("noor soft", "soft noor", "gentle", "warm noor", "emma multilingual"),
        "uzma": ("uzma", "urdu", "pakistan", "pakistani", "native urdu"),
        "gul": ("gul", "indian urdu"),
        "siri_us": ("ava", "siri us", "american siri", "siri"),
        "siri_au": ("natasha", "australian", "australia", "aussie", "siri au"),
        "sonia": ("sonia", "british", "uk", "england"),
        "libby": ("libby", "warm british"),
        "emily": ("emily", "irish", "ireland"),
        "clara": ("clara", "canadian", "canada"),
        "neerja": ("neerja", "indian english", "indian"),
        "swara": ("swara", "hindi", "hinglish", "desi"),
        "michelle": ("michelle", "studio", "calm"),
        "emma_fast": ("emma", "bright"),
        "aria": ("aria", "cheerful", "energetic"),
        "jenny": ("jenny", "friendly"),
        "ana": ("ana", "anna", "cute", "young", "youthful", "kid", "girl"),
    }
    # Match longest/most-specific phrases first (e.g. 'indian urdu' before 'urdu', 'noor soft' before 'noor')
    candidates = sorted(
        ((w, key) for key, words in aliases.items() for w in words),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    for w, key in candidates:
        if _re.search(rf"\b{_re.escape(w)}\b", low):
            return key
    for key in VOICE_PACKS:
        if key in low:
            return key
    return None


def format_live_status(config: LumasConfig, memory_turns: int = 0, compact: bool = False) -> str:
    """Build exact live ground-truth snapshot (compact for chat turns, full for get_live_status)."""
    vshort, vlabel, is_custom = get_voice_display(config, config.voice)
    vkey, _vinfo = get_voice_info_by_id(config.voice)
    prov = config.get_active_provider()
    enabled_cv = [cv for cv in (config.custom_voices or []) if isinstance(cv, dict) and cv.get("enabled", True)]
    if compact:
        return (
            f"STATUS: {APP_NAME} v{APP_VERSION} ({MODEL_NAME}, dev={DEVELOPER_NAME}) | "
            f"User={config.user_name} | Voice={vshort} ({'custom' if is_custom else config.voice}) | "
            f"ReplyLang={config.reply_language} | Model={prov.get('primary_model')} | "
            f"Voices={len(VOICE_PACKS)}+{len(enabled_cv)} custom | "
            f"Memory={'ON' if config.keep_memory else 'OFF'} | "
            f"Shazam={'ON' if config.enable_song_recognition else 'OFF'} | "
            f"PC={'ON' if config.enable_pc_control else 'OFF'}, OCR={'ON' if config.enable_screen_ocr else 'OFF'}, "
            f"Shell={'ON' if config.enable_shell else 'OFF'}, Files={'ON' if config.enable_file_tools else 'OFF'}, "
            f"Web={'ON' if config.enable_web_tools else 'OFF'}, Power={'ON' if config.enable_power_control else 'OFF'}"
        )
    on_ds = [DEFAULT_DATA_SOURCES[k]["name"] for k, on in config.data_sources.items() if on and k in DEFAULT_DATA_SOURCES]
    off_ds = [DEFAULT_DATA_SOURCES[k]["name"] for k, on in config.data_sources.items() if not on and k in DEFAULT_DATA_SOURCES]
    custom_ds = [str(c.get("name", "Custom")) for c in (config.custom_data_sources or []) if isinstance(c, dict) and c.get("enabled", True)]
    builtin_names = [info["label"].split("—")[0].strip() for info in VOICE_PACKS.values()]
    cv_names = [f"{cv.get('name', 'Custom')} ({custom_voice_method_badge(str(cv.get('method', '')))})" for cv in enabled_cv]
    all_voices = ", ".join(builtin_names)
    active_extra = ""
    if is_custom:
        cv = get_custom_voice_by_id(config, config.voice)
        if cv:
            active_extra = f", method={cv.get('method')}, model={cv.get('model') or 'default'}, target={cv.get('voice_id') or 'custom'}"
    perms = (
        f"PC Control={'ON' if config.enable_pc_control else 'OFF'}, "
        f"Screen OCR={'ON' if config.enable_screen_ocr else 'OFF'}, "
        f"PowerShell={'ON' if config.enable_shell else 'OFF'}, "
        f"Files={'ON' if config.enable_file_tools else 'OFF'}, "
        f"Web/APIs={'ON' if config.enable_web_tools else 'OFF'}, "
        f"Power Control={'ON' if config.enable_power_control else 'OFF'}, "
        f"Shazam={'ON' if config.enable_song_recognition else 'OFF'}"
    )
    return (
        f"LIVE RUNTIME STATUS (verified directly from settings right now — NEVER contradict this):\n"
        f"- App/Model: {APP_NAME} v{APP_VERSION} ({MODEL_NAME}, released {MODEL_RELEASE_DATE}; previous: {PREVIOUS_MODEL_NAME}, {PREVIOUS_MODEL_DATE})\n"
        f"- Developer: {DEVELOPER_NAME} | User Name: {config.user_name} | Assistant Name: {config.assistant_name}\n"
        f"- Active Voice RIGHT NOW: {vlabel} [id={config.voice}, key={'custom' if is_custom else (vkey or 'custom')}{active_extra}, rate={config.voice_rate}, pitch={config.voice_pitch}, phrase_pause={config.phrase_pause_ms}ms, sentence_pause={config.sentence_pause_ms}ms, auto_route_indic={'ON' if config.auto_route_indic_voice else 'OFF'}]\n"
        f"- Built-in Voices ({len(VOICE_PACKS)}): {all_voices}\n"
        + (f"- Custom Voice Models ({len(cv_names)}): {', '.join(cv_names)}\n" if cv_names else "- Custom Voice Models: none added yet (6 methods available in Settings -> Voice & Preview)\n")
        + f"- Reply Language Lock: {config.reply_language} | Speech Recognition: {config.speech_language}\n"
        f"- Active AI Provider: {prov.get('name')} ({prov.get('base_url')}) | Primary Model: {prov.get('primary_model')} | Fallbacks: {', '.join(prov.get('fallback_models') or []) or 'none'}\n"
        f"- Memory: {'ON' if config.keep_memory else 'OFF'} (max {config.max_history_turns} turns, currently holding {memory_turns} turns)\n"
        f"- Wake Word: {'ON' if config.enable_wake_word else 'OFF'} ({len(config.all_wake_phrases())} phrases) | Barge-In: {'ON' if config.enable_barge_in else 'OFF'} | Pause Tolerance: {config.vad_pause_seconds}s | Mic Sensitivity: {config.vad_sensitivity}\n"
        f"- Shazam Capture Device: {config.audio_input_device} ({config.music_capture_seconds}s window)\n"
        f"- Permissions: {perms}\n"
        f"- Bubble Theme: {BUBBLE_THEMES.get(config.bubble_theme, {}).get('label', config.bubble_theme)} | Auto-Close: {int(config.followup_seconds)}s | Always-on-Top: {'ON' if config.always_on_top else 'OFF'}\n"
        f"- Enabled Data Sources: {', '.join(on_ds) or 'none'}"
        + (f" | Custom APIs: {', '.join(custom_ds)}" if custom_ds else "")
        + (f" | Disabled: {', '.join(off_ds)}" if off_ds else "")
    )
