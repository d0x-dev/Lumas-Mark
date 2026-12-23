"""Live web & Windows utility tools for Lumas (weather, location, stats, files, brightness, timers, clipboard)."""

from __future__ import annotations

import ctypes
import html as html_lib
import json
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

log = logging.getLogger(__name__)

_LOC_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_HTTP_TIMEOUT = httpx.Timeout(connect=6.0, read=12.0, write=6.0, pool=6.0)
_RUNTIME_CONFIG: Any = None


def set_runtime_config(config: Any) -> None:
    """Attach live LumasConfig so data-source toggles, GitHub token & custom APIs apply immediately."""
    global _RUNTIME_CONFIG
    _RUNTIME_CONFIG = config


def _source_enabled(source_id: str) -> bool:
    if _RUNTIME_CONFIG is None:
        return True
    try:
        return bool(_RUNTIME_CONFIG.is_data_source_enabled(source_id))
    except Exception:
        return True


def _gh_headers() -> Dict[str, str]:
    hdrs = dict(_GH_HEADERS)
    if _RUNTIME_CONFIG is not None:
        tok = str(getattr(_RUNTIME_CONFIG, "github_token", "") or "").strip()
        if tok:
            hdrs["Authorization"] = f"Bearer {tok}"
    return hdrs


def test_data_source(endpoint: str, api_key: str = "", query: str = "Lumas") -> tuple[bool, str]:
    """Quickly test a data source URL template or HTTP endpoint from the Settings UI."""
    raw = (endpoint or "").strip()
    if not raw:
        return False, "Endpoint URL is empty."
    url = raw.replace("{query}", urllib.parse.quote_plus(query)) if "{query}" in raw else raw
    hdrs = {"User-Agent": _WIKI_UA}
    if api_key.strip():
        hdrs["Authorization"] = f"Bearer {api_key.strip()}"
    try:
        with httpx.Client(timeout=httpx.Timeout(connect=6.0, read=10.0, write=6.0, pool=6.0), follow_redirects=True) as client:
            r = client.get(url, headers=hdrs)
            ok = 200 <= r.status_code < 400
            return ok, f"HTTP {r.status_code} ({len(r.text)} bytes)"
    except Exception as exc:
        return False, f"Failed: {exc}"

EXTRA_OPENAI_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_location",
            "description": "Get the user's current real physical location (city, region, country, postal code, latitude/longitude, timezone, public IP).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get real live weather and temperature (Celsius & Fahrenheit, feels-like, condition, humidity, wind, today's high/low). Leave 'city' empty to automatically use the user's current location.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "Optional city name (e.g. 'Srinagar', 'Delhi', 'London'). Leave empty for current location.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_stats",
            "description": "Get full real Windows PC hardware stats: CPU %, RAM used/total, disk space per drive, battery %, OS version, hostname, local IP, and uptime.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_brightness",
            "description": "Set Windows laptop screen brightness percentage (0 to 100).",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Brightness percentage 0-100."}
                },
                "required": ["level"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clipboard",
            "description": "Read the current Windows clipboard text or copy new text to the clipboard.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["get", "set"]},
                    "text": {"type": "string", "description": "Text to copy when action is 'set'."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_lookup",
            "description": "PRIMARY silent backend search & fetch tool (uses HTTP/curl in the background — NEVER opens the user's browser!). ALWAYS use this to look up facts, news, answers, prices, docs, or read any webpage URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search topic or full URL (https://...)."}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "github_search",
            "description": "Search GitHub repositories via the official GitHub REST API and fetch exact repo details (stars, language, description, topics, latest release, homepage, and README summary). ALWAYS use this when the user asks about a GitHub repository, open-source project, app, library, or source code! Handles spaced speech-to-text names (e.g. 'Air Beats' -> 'AirBeats').",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Repository or project name/keywords (e.g. 'AirBeats', 'Air Beats music app')."},
                    "repo": {"type": "string", "description": "Optional exact 'owner/repo' (e.g. 'd0x-dev/AirBeats') or GitHub URL to inspect directly with its README."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "curl_request",
            "description": "Silent backend HTTP/curl request (GET/POST/PUT/DELETE) to fetch any API JSON, webpage, RSS feed, or backend data directly without opening the browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL starting with http:// or https://."},
                    "method": {"type": "string", "enum": ["GET", "POST", "PUT", "DELETE"], "description": "HTTP method (default GET)."},
                    "headers": {"type": "string", "description": "Optional JSON object string of headers."},
                    "body": {"type": "string", "description": "Optional request body string (e.g. JSON payload)."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "file_tool",
            "description": "List files, find files by name, read a text file, create/write a text file, or append text inside Desktop, Downloads, Documents, or any Windows path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "find", "read", "write", "append"]},
                    "path": {"type": "string", "description": "Folder shortcut ('desktop', 'downloads', 'documents') or file/folder path."},
                    "content": {"type": "string", "description": "Text content for write/append, or search pattern for find."},
                },
                "required": ["action", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_timer",
            "description": "Start a countdown timer that alerts the user out loud when finished.",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {"type": "integer", "description": "Duration in seconds (e.g. 60 for 1 minute, 300 for 5 minutes)."},
                    "label": {"type": "string", "description": "Short reminder label."},
                },
                "required": ["seconds"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "identify_song",
            "description": "Listen to the currently playing song using Shazam audio fingerprinting (via system audio / microphone) and return full song details: title, artist, album, release year, genre, label, ISRC, lyrics preview, and Shazam URL.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_live_status",
            "description": "Check live verified Lumas Mark runtime state BEFORE answering any question about your current voice, model, AI provider, language, memory, permissions, data sources, Shazam, or settings.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_voices",
            "description": "List all built-in and user-added custom voice models and show which voice is currently active.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_voice",
            "description": "Switch Lumas's active speaking voice live and save it to settings. Supports built-in names ('Uzma', 'Swara', 'Salma', 'Noor', 'Sonia', 'Ava', 'Natasha', 'Libby', 'Emily', 'Clara', 'Neerja', 'Gul', 'Michelle', 'Emma', 'Aria', 'Jenny', 'Ana', 'Noura', 'Layla'), user-added custom voice model names, accents ('urdu', 'pakistani', 'british', 'hindi', 'egyptian', 'australian', 'indian'), or 'next'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "voice": {"type": "string", "description": "Voice name, key, accent, or 'next'."}
                },
                "required": ["voice"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_setting",
            "description": "Change a live Lumas Mark setting and save it immediately (e.g. reply_language, keep_memory, enable_song_recognition, enable_barge_in, enable_wake_word, voice_rate, voice_pitch, bubble_theme, followup_seconds, vad_pause_seconds).",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "enum": [
                            "reply_language", "speech_language", "keep_memory",
                            "enable_song_recognition", "enable_barge_in", "enable_wake_word",
                            "voice_rate", "voice_pitch", "bubble_theme",
                            "followup_seconds", "vad_pause_seconds", "vad_sensitivity",
                        ],
                    },
                    "value": {"type": "string", "description": "New value (e.g. 'true', 'false', 'Hindi', 'English', '-5%', 'solid_black')."},
                },
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "chat_history",
            "description": "Search and read saved past voice chats (memory). Use this when the user asks what was done or said earlier, refers to an old chat/session, or wants a reminder of previous work.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words to search in old chats. Leave empty to list the most recent saved chats."},
                    "limit": {"type": "integer", "description": "How many chats or matches to return (default 5)."},
                },
            },
        },
    },
]

WMO_CODES: Dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Light rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Light snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light rain showers",
    81: "Moderate rain showers",
    82: "Heavy rain showers",
    85: "Light snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Severe thunderstorm with hail",
}

KNOWN_FOLDERS = {
    "home": Path.home(),
    "desktop": Path.home() / "Desktop",
    "downloads": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "pictures": Path.home() / "Pictures",
    "music": Path.home() / "Music",
    "videos": Path.home() / "Videos",
}


def fetch_location_dict() -> Dict[str, Any]:
    """Return real IP geolocation dict (cached 10 minutes)."""
    if not _source_enabled("ip_geo"):
        raise RuntimeError("IP Geolocation data source is disabled in Lumas Mark Settings.")
    now = time.monotonic()
    if _LOC_CACHE["data"] and now - _LOC_CACHE["ts"] < 600:
        return dict(_LOC_CACHE["data"])

    providers = [
        ("https://ipwho.is/", "ipwhois"),
        ("http://ip-api.com/json/", "ipapi"),
        ("https://ipapi.co/json/", "ipapico"),
    ]
    with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
        for url, kind in providers:
            try:
                r = client.get(url)
                if r.status_code != 200:
                    continue
                d = r.json()
                if kind == "ipwhois" and d.get("success", True) and d.get("latitude") is not None:
                    data = {
                        "city": d.get("city", ""),
                        "region": d.get("region", ""),
                        "country": d.get("country", ""),
                        "postal": d.get("postal", ""),
                        "lat": float(d["latitude"]),
                        "lon": float(d["longitude"]),
                        "timezone": (d.get("timezone") or {}).get("id", ""),
                        "ip": d.get("ip", ""),
                        "isp": (d.get("connection") or {}).get("isp", ""),
                    }
                    _LOC_CACHE["data"] = data
                    _LOC_CACHE["ts"] = now
                    return dict(data)
                if kind == "ipapi" and d.get("status") == "success":
                    data = {
                        "city": d.get("city", ""),
                        "region": d.get("regionName", ""),
                        "country": d.get("country", ""),
                        "postal": d.get("zip", ""),
                        "lat": float(d["lat"]),
                        "lon": float(d["lon"]),
                        "timezone": d.get("timezone", ""),
                        "ip": d.get("query", ""),
                        "isp": d.get("isp", ""),
                    }
                    _LOC_CACHE["data"] = data
                    _LOC_CACHE["ts"] = now
                    return dict(data)
                if kind == "ipapico" and d.get("latitude") is not None:
                    data = {
                        "city": d.get("city", ""),
                        "region": d.get("region", ""),
                        "country": d.get("country_name", ""),
                        "postal": d.get("postal", ""),
                        "lat": float(d["latitude"]),
                        "lon": float(d["longitude"]),
                        "timezone": d.get("timezone", ""),
                        "ip": d.get("ip", ""),
                        "isp": d.get("org", ""),
                    }
                    _LOC_CACHE["data"] = data
                    _LOC_CACHE["ts"] = now
                    return dict(data)
            except Exception as exc:
                log.debug("Location provider %s failed: %s", kind, exc)
    raise RuntimeError("Could not determine current location right now.")


def get_location() -> str:
    d = fetch_location_dict()
    parts = [p for p in (d.get("city"), d.get("region"), d.get("country")) if p]
    place = ", ".join(parts) or "Unknown location"
    return (
        f"Location: {place} (postal: {d.get('postal') or 'n/a'}). "
        f"Coordinates: {d['lat']:.4f}, {d['lon']:.4f}. "
        f"Timezone: {d.get('timezone') or 'n/a'}. "
        f"Public IP: {d.get('ip') or 'n/a'} ({d.get('isp') or 'n/a'})."
    )


def get_weather(city: str = "") -> str:
    if not _source_enabled("open_meteo"):
        return "Open-Meteo weather data source is disabled in Lumas Mark Settings."
    city_q = city.strip()
    with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
        if city_q:
            # Geocode requested city using Open-Meteo (free, no key!)
            g = client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city_q, "count": 1, "language": "en", "format": "json"},
            )
            results = (g.json().get("results") or []) if g.status_code == 200 else []
            if not results:
                return f"Could not find weather location '{city_q}'."
            res0 = results[0]
            lat, lon = float(res0["latitude"]), float(res0["longitude"])
            label_parts = [p for p in (res0.get("name"), res0.get("admin1"), res0.get("country")) if p]
            place = ", ".join(label_parts)
        else:
            loc = fetch_location_dict()
            lat, lon = loc["lat"], loc["lon"]
            label_parts = [p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p]
            place = ", ".join(label_parts) or f"{lat:.2f},{lon:.2f}"

        w = client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min",
                "timezone": "auto",
                "forecast_days": 1,
            },
        )
        if w.status_code != 200:
            return f"Weather API returned HTTP {w.status_code}."
        data = w.json()
        cur = data.get("current") or {}
        daily = data.get("daily") or {}
        temp_c = float(cur.get("temperature_2m", 0.0))
        feels_c = float(cur.get("apparent_temperature", temp_c))
        temp_f = temp_c * 9.0 / 5.0 + 32.0
        cond = WMO_CODES.get(int(cur.get("weather_code", -1)), "Unknown")
        hum = cur.get("relative_humidity_2m", "n/a")
        wind = cur.get("wind_speed_10m", "n/a")
        hi = (daily.get("temperature_2m_max") or [None])[0]
        lo = (daily.get("temperature_2m_min") or [None])[0]
        hl = f" Today's range: low {lo}°C, high {hi}°C." if (hi is not None and lo is not None) else ""
        return (
            f"Weather in {place}: {temp_c:.1f}°C ({temp_f:.0f}°F), {cond}, "
            f"feels like {feels_c:.1f}°C. Humidity: {hum}%. Wind: {wind} km/h.{hl}"
        )


def get_system_stats() -> str:
    hostname = socket.gethostname()
    try:
        local_ip = socket.gethostbyname(hostname)
    except Exception:
        local_ip = "unknown"

    os_str = f"{platform.system()} {platform.release()} (build {platform.version()})"

    # RAM via Win32 GlobalMemoryStatusEx
    ram_str = "unavailable"
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            tot_gb = m.ullTotalPhys / (1024 ** 3)
            used_gb = (m.ullTotalPhys - m.ullAvailPhys) / (1024 ** 3)
            ram_str = f"{used_gb:.1f}/{tot_gb:.1f} GB ({m.dwMemoryLoad}%)"
    except Exception:
        pass

    # Disk space on C:\
    disk_str = "unavailable"
    try:
        du = shutil.disk_usage("C:\\")
        disk_str = f"{du.free / (1024**3):.1f} GB free of {du.total / (1024**3):.1f} GB on C:"
    except Exception:
        pass

    # CPU % & uptime via PowerShell
    cpu_str = "n/a"
    uptime_str = "n/a"
    try:
        ps = (
            "$c = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average; "
            "$b = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime; "
            "$u = (Get-Date) - $b; "
            "\"{0}|{1}h {2}m\" -f [int]$c, [int]$u.TotalHours, $u.Minutes"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        raw = (res.stdout or "").strip()
        if "|" in raw:
            cpu_str, uptime_str = raw.split("|", 1)
            cpu_str = f"{cpu_str.strip()}%"
    except Exception:
        pass

    return (
        f"OS: {os_str}. Host: {hostname} (Local IP: {local_ip}). "
        f"CPU: {cpu_str}. RAM: {ram_str}. Disk: {disk_str}. Uptime: {uptime_str}."
    )


def set_brightness(level: int) -> str:
    lvl = max(0, min(100, int(level)))
    ps = (
        f"$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop; "
        f"Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={lvl}}}"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=6,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if res.returncode == 0:
        return f"Set screen brightness to {lvl}%."
    return f"Could not adjust brightness (external monitors may not support WMI): {(res.stderr or '').strip()[:180]}"


def clipboard_control(action: str, text: str = "") -> str:
    import pyperclip

    act = action.strip().lower()
    if act == "set":
        pyperclip.copy(text)
        return f"Copied to clipboard ({len(text)} chars)."
    if act == "get":
        val = pyperclip.paste()
        if not val:
            return "Clipboard is empty."
        return f"Clipboard contents: {val[:1200]}"
    return f"Unknown clipboard action: {action}"


_WIKI_UA = "LumasAssistant/1.0 (https://github.com/local/lumas; contact: local@example.com) httpx/0.28"
_WEB_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_GH_HEADERS = {
    "User-Agent": "LumasAssistant/1.0 (https://github.com/local/lumas)",
    "Accept": "application/vnd.github+json",
}

_SEARCH_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "about",
    "what", "who", "when", "where", "which", "how", "can", "you", "your",
    "tell", "check", "out", "find", "search", "lookup", "look", "show",
    "give", "info", "information", "details", "more", "some", "any",
    "app", "apps", "application", "music", "player", "audio", "song", "songs",
    "open", "source", "opensource", "github", "gitlab", "codeberg",
    "repo", "repos", "repository", "project", "code", "free", "download",
    "android", "ios", "windows", "mac", "macos", "linux", "desktop", "mobile",
    "store", "web", "client", "official", "streaming", "stream", "online",
    "best", "new", "latest", "version", "release", "software", "tool", "tools",
}

_COMMON_SHORT_WORDS = {
    "air", "app", "one", "pro", "top", "box", "hub", "kit", "lab", "max",
    "bit", "net", "pay", "run", "fly", "go", "get", "set", "key", "day",
    "sky", "sun", "art", "fun", "red", "blue", "win", "all", "big", "now",
    "beat", "beats", "play", "tune", "wave", "flow", "note", "core", "live",
}


def _extract_core_tokens(query: str) -> tuple[list[str], list[str]]:
    """Return (distinctive_tokens, compact_joined_tokens) for strict relevance checks."""
    raw_words = re.findall(r"[a-z0-9]+", query.lower())
    meaningful = [w for w in raw_words if len(w) >= 3 and w not in _SEARCH_STOPWORDS]
    # Build joined candidates for adjacent non-stopword pairs (e.g. "air" + "beats" -> "airbeats")
    joined: list[str] = []
    filtered_seq = [w for w in raw_words if w not in _SEARCH_STOPWORDS and len(w) >= 2]
    for i in range(len(filtered_seq) - 1):
        pair = filtered_seq[i] + filtered_seq[i + 1]
        if len(pair) >= 5 and pair not in joined:
            joined.append(pair)
    # Also join consecutive words even if one is short (e.g. "i" + "tune" -> "itune")
    for i in range(len(raw_words) - 1):
        if raw_words[i] not in _SEARCH_STOPWORDS or raw_words[i + 1] not in _SEARCH_STOPWORDS:
            pair = raw_words[i] + raw_words[i + 1]
            if len(pair) >= 6 and pair not in joined and raw_words[i] not in {"open", "source", "github"} and raw_words[i + 1] not in {"open", "source", "github"}:
                joined.append(pair)
    return meaningful, joined


def _strip_markdown_noise(md: str, limit: int = 1600) -> str:
    """Turn README markdown into compact readable plain text for the LLM."""
    text = re.sub(r"<!--[\s\S]*?-->", " ", md)
    text = re.sub(r"!\[[^\]]*\]\([^\)]*\)", " ", text)  # images/badges
    text = re.sub(r"\[([^\]]+)\]\([^\)]*\)", r"\1", text)  # links -> label
    text = re.sub(r"<[^>]+>", " ", text)  # inline HTML
    text = re.sub(r"```[\s\S]*?```", " ", text)  # code blocks
    text = re.sub(r"[#*_`>|~]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


_LAST_GITHUB_REPO: str = ""


def _fetch_github_repo_detail(client: httpx.Client, full_name: str, include_readme: bool = True) -> str:
    """Fetch full metadata, latest release, and README preview for a single owner/repo."""
    import base64
    global _LAST_GITHUB_REPO

    r = client.get(f"https://api.github.com/repos/{full_name}", headers=_gh_headers())
    if r.status_code != 200:
        return f"GitHub repo '{full_name}' returned HTTP {r.status_code}."
    d = r.json()
    resolved = str(d.get("full_name") or full_name).strip()
    if "/" in resolved:
        _LAST_GITHUB_REPO = resolved
    topics = ", ".join((d.get("topics") or [])[:10])
    lic = (d.get("license") or {}).get("spdx_id") or "none"
    lines = [
        f"Repo: {d.get('full_name')} ({d.get('html_url')})",
        f"Description: {d.get('description') or 'none'}",
        f"Language: {d.get('language') or 'n/a'} | Stars: {d.get('stargazers_count', 0)} | Forks: {d.get('forks_count', 0)} | Open issues: {d.get('open_issues_count', 0)}",
        f"License: {lic} | Updated: {str(d.get('updated_at') or '')[:10]}",
    ]
    if d.get("homepage"):
        lines.append(f"Homepage: {d['homepage']}")
    if topics:
        lines.append(f"Topics: {topics}")

    # Latest release tag/date (best-effort)
    try:
        rel = client.get(f"https://api.github.com/repos/{full_name}/releases/latest", headers=_gh_headers())
        if rel.status_code == 200:
            rd = rel.json()
            tag = rd.get("tag_name") or rd.get("name") or ""
            pub = str(rd.get("published_at") or "")[:10]
            if tag:
                lines.append(f"Latest release: {tag} ({pub})")
    except Exception:
        pass

    if include_readme:
        try:
            rm = client.get(f"https://api.github.com/repos/{full_name}/readme", headers=_gh_headers())
            if rm.status_code == 200:
                content_b64 = rm.json().get("content", "")
                if content_b64:
                    raw_md = base64.b64decode(content_b64).decode("utf-8", errors="replace")
                    cleaned = _strip_markdown_noise(raw_md, limit=1600)
                    if cleaned:
                        lines.append(f"README summary: {cleaned}")
        except Exception:
            pass

    return "\n".join(lines)


def _github_query_variants(query: str) -> list[str]:
    """Generate smart GitHub search queries without mangling hyphenated usernames (like d0x-dev)."""
    clean = re.sub(r'["\'`]', " ", query)
    clean = re.sub(
        r"\b(?:github|gitlab|open[- ]source|repo|repository|check(?: it)? out|tell me(?: about)?|on|in|for|the|a|an)\b",
        " ",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(r"\s+", " ", clean).strip()
    words = clean.split()
    variants: list[str] = []

    def _add(v: str) -> None:
        v = v.strip()
        if v and v.lower() not in {x.lower() for x in variants}:
            variants.append(v)

    # 1. Exact clean query first ("AirBeats d0x-dev")
    _add(clean)
    # 2. If 2 words (like "AirBeats d0x-dev"), also try owner/repo slugs BOTH ways!
    if len(words) == 2:
        _add(f"{words[1]}/{words[0]}")
        _add(f"{words[0]}/{words[1]}")
        # Also search each distinctive word cleanly (handles "AirBeats d0x-dev" -> "AirBeats")
        for w in words:
            if len(w) >= 4 and "-" not in w:
                _add(w)
    # 3. Prefer joined compound name ONLY for non-hyphenated STT-split words (e.g. "Air Beats" -> "AirBeats")
    if 2 <= len(words) <= 3 and not any("-" in w or any(ch.isdigit() for ch in w) for w in words):
        _add("".join(words))
    _, joined = _extract_core_tokens(query)
    for j in joined[:2]:
        if not any("-" in w for w in words):
            _add(j)
    # 4. First distinctive word alone as reliable safety net
    for w in words:
        if len(w) >= 4 and w.lower() not in _COMMON_SHORT_WORDS:
            _add(w)
    return variants


def github_search(query: str = "", repo: str = "", quiet_empty: bool = False) -> str:
    """Search GitHub repositories and fetch full metadata + README summary."""
    global _LAST_GITHUB_REPO
    target_repo = (repo or "").strip()
    q = (query or "").strip()

    # Detect GitHub URL or bare owner/repo passed in either field
    for candidate in (target_repo, q):
        m_url = re.search(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", candidate, re.IGNORECASE)
        if m_url:
            target_repo = m_url.group(1).rstrip("/").removesuffix(".git")
            break
    if not target_repo and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", q):
        target_repo = q

    with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
        if target_repo:
            try:
                return "[GitHub repository]\n" + _fetch_github_repo_detail(client, target_repo, include_readme=True)
            except Exception as exc:
                return f"GitHub lookup failed for '{target_repo}': {exc}"

        if not q:
            if _LAST_GITHUB_REPO:
                return "[GitHub repository]\n" + _fetch_github_repo_detail(client, _LAST_GITHUB_REPO, include_readme=True)
            return "Empty GitHub search query."

        # Direct fast hit when follow-up mentions the last repo we just opened/fetched (e.g. 'AirBeats d0x-dev')
        if _LAST_GITHUB_REPO:
            owner_l, rname_l = _LAST_GITHUB_REPO.lower().split("/", 1)
            q_low = q.lower()
            if rname_l in q_low or (owner_l in q_low and any(k in q_low for k in ("detail", "issue", "fork", "star", "release", "info"))):
                try:
                    detail = _fetch_github_repo_detail(client, _LAST_GITHUB_REPO, include_readme=True)
                    if not detail.startswith("GitHub repo '"):
                        return "[GitHub repository]\n" + detail
                except Exception:
                    pass

        variants = _github_query_variants(q)
        seen_names: set[str] = set()
        candidates: list[dict[str, Any]] = []
        core_tokens, joined_tokens = _extract_core_tokens(q)
        raw_parts = [re.sub(r"[^a-z0-9-]", "", w.lower()) for w in q.split() if len(w) >= 3]
        must_tokens = set(joined_tokens) | {t for t in core_tokens if t not in _COMMON_SHORT_WORDS} | set(raw_parts)

        for v in variants:
            try:
                if "/" in v and " " not in v:
                    detail = _fetch_github_repo_detail(client, v, include_readme=True)
                    if detail.startswith("Repo: "):
                        return "[GitHub repository]\n" + detail
                    continue
                r = client.get(
                    "https://api.github.com/search/repositories",
                    params={"q": v, "per_page": 6, "sort": "stars", "order": "desc"},
                    headers=_gh_headers(),
                )
                if r.status_code != 200:
                    continue
                items = r.json().get("items") or []
                for it in items:
                    fn = str(it.get("full_name") or "")
                    if not fn or fn.lower() in seen_names:
                        continue
                    blob = f"{fn} {it.get('description') or ''} {' '.join(it.get('topics') or [])}".lower()
                    if must_tokens and not any(tok in blob for tok in must_tokens):
                        repo_only = fn.split("/")[-1].lower()
                        if v.replace(" ", "").lower() not in repo_only:
                            continue
                    seen_names.add(fn.lower())
                    candidates.append(it)
                if len(candidates) >= 5:
                    break
            except Exception as exc:
                log.debug("GitHub search variant '%s' failed: %s", v, exc)

        if not candidates:
            if quiet_empty:
                return ""
            return f"No matching GitHub repositories found for '{q}' (tried: {', '.join(variants)})."

        # Score: exact repo-name match + stars
        def _score(it: dict[str, Any]) -> tuple[int, int]:
            repo_name = str(it.get("name") or "").lower().replace("-", "").replace("_", "")
            exact = 2 if any(j == repo_name for j in joined_tokens) else 0
            if not exact and any(t == repo_name for t in core_tokens):
                exact = 2
            elif not exact and any(j in repo_name for j in joined_tokens):
                exact = 1
            return (exact, int(it.get("stargazers_count") or 0))

        candidates.sort(key=_score, reverse=True)
        lines = ["[GitHub repositories]"]
        for it in candidates[:5]:
            desc = (it.get("description") or "").strip()[:180]
            lines.append(
                f"- {it['full_name']} (★{it.get('stargazers_count', 0)}, {it.get('language') or 'n/a'}): "
                f"{desc} — {it.get('html_url')}"
            )

        # Auto-fetch full details + README for the #1 best-matching repo!
        top_name = str(candidates[0]["full_name"])
        try:
            detail = _fetch_github_repo_detail(client, top_name, include_readme=True)
            lines.append("\n[Top repo details]\n" + detail)
        except Exception as exc:
            log.debug("Top GitHub repo detail fetch failed for %s: %s", top_name, exc)

        return "\n".join(lines)[:3600]


def _is_github_like_query(q: str) -> bool:
    low = q.lower()
    return any(
        kw in low
        for kw in (
            "github", "open source", "open-source", "repo", "repository",
            "source code", "readme", "apk", "airbeats", "air beats",
        )
    )


def web_lookup(query: str) -> str:
    """Silent backend web search & fetch (GitHub API + Wikipedia + Bing RSS + DDG + direct URL)."""
    q = query.strip()
    if not q:
        return "Empty lookup query."

    # 0a. Direct GitHub repo URL -> use official GitHub API + README (much richer than HTML!)
    if re.search(r"github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", q, re.IGNORECASE):
        return github_search(repo=q)

    core_tokens, joined_tokens = _extract_core_tokens(q)
    distinctive = set(joined_tokens) | {t for t in core_tokens if t not in _COMMON_SHORT_WORDS}
    sections: List[str] = []
    tried_github = False

    # 0b. GitHub / open-source / repo queries -> hit GitHub REST API FIRST!
    if _source_enabled("github") and _is_github_like_query(q):
        tried_github = True
        gh_res = github_search(q, quiet_empty=True)
        if gh_res:
            sections.append(gh_res)

    with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
        # 0c. Direct non-GitHub URL reader
        if re.match(r"^https?://", q, re.IGNORECASE):
            r = client.get(q, headers={"User-Agent": _WEB_UA})
            body = r.text
            body = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", body, flags=re.IGNORECASE)
            txt = html_lib.unescape(re.sub(r"<[^>]+>", " ", body))
            txt = re.sub(r"\s+", " ", txt).strip()
            return f"Fetched {q} (HTTP {r.status_code}): {txt[:2200]}"

        # 1. Wikipedia MediaWiki Search API (strict relevance check — never return unrelated pages!)
        if _source_enabled("wikipedia"):
            try:
                sr = client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={"action": "query", "list": "search", "srsearch": q, "srlimit": 3, "format": "json"},
                    headers={"User-Agent": _WIKI_UA},
                )
                if sr.status_code == 200:
                    hits = sr.json().get("query", {}).get("search") or []
                    relevant_hits = []
                    for h in hits:
                        title_low = str(h.get("title", "")).lower()
                        snip_clean = html_lib.unescape(re.sub(r"<[^>]+>", "", str(h.get("snippet", "")))).lower()
                        blob = f"{title_low} {snip_clean}"
                        if distinctive:
                            if any(tok in blob for tok in distinctive):
                                relevant_hits.append(h)
                        elif core_tokens:
                            if sum(1 for tok in core_tokens if tok in blob) >= min(2, len(core_tokens)):
                                relevant_hits.append(h)
                        else:
                            relevant_hits.append(h)

                    if relevant_hits:
                        top_title = relevant_hits[0]["title"]
                        er = client.get(
                            "https://en.wikipedia.org/w/api.php",
                            params={
                                "action": "query",
                                "prop": "extracts",
                                "explaintext": 1,
                                "titles": top_title,
                                "format": "json",
                            },
                            headers={"User-Agent": _WIKI_UA},
                        )
                        if er.status_code == 200:
                            pages = er.json().get("query", {}).get("pages") or {}
                            full_text = next(iter(pages.values()), {}).get("extract", "").strip()
                            if full_text:
                                intro = full_text[:1000]
                                q_words = [
                                    w for w in re.findall(r"[a-z0-9]+", q.lower())
                                    if len(w) >= 4 and w not in set(re.findall(r"[a-z0-9]+", top_title.lower()))
                                ]
                                matched_sents = []
                                if q_words:
                                    for para in full_text[900:].split("\n"):
                                        p_low = para.lower()
                                        if any(kw in p_low for kw in q_words):
                                            p_clean = para.strip()
                                            if len(p_clean) > 40:
                                                matched_sents.append(p_clean[:420])
                                                if len(matched_sents) >= 3:
                                                    break
                                chunk = intro
                                if matched_sents:
                                    chunk += "\n[Relevant details]\n" + "\n".join(matched_sents)
                                sections.append(f"[Wikipedia: {top_title}]\n{chunk}")
                        snips = []
                        for h in relevant_hits[:3]:
                            st = re.sub(r"<[^>]+>", "", str(h.get("snippet", "")))
                            st = html_lib.unescape(re.sub(r"\s+", " ", st)).strip()
                            if st:
                                snips.append(f"- {h['title']}: {st}")
                        if snips:
                            sections.append("[Wikipedia search snippets]\n" + "\n".join(snips))
            except Exception as exc:
                log.debug("Wikipedia API lookup failed: %s", exc)

        # 2. Bing RSS live web search (strict relevance filter — drop Air India / WhatsApp Web junk!)
        if _source_enabled("bing_rss"):
            try:
                rb = client.get(
                    "https://www.bing.com/search",
                    params={"q": q, "format": "rss"},
                    headers={"User-Agent": _WEB_UA},
                )
                if rb.status_code == 200 and "<item>" in rb.text:
                    items = re.findall(r"<item>([\s\S]*?)</item>", rb.text)
                    b_lines = []
                    for item in items[:8]:
                        tm = re.search(r"<title>([\s\S]*?)</title>", item)
                        dm = re.search(r"<description>([\s\S]*?)</description>", item)
                        lm = re.search(r"<link>([\s\S]*?)</link>", item)
                        title = html_lib.unescape(tm.group(1)).strip() if tm else ""
                        desc = html_lib.unescape(re.sub(r"<[^>]+>", "", dm.group(1))).strip() if dm else ""
                        link = html_lib.unescape(lm.group(1)).strip() if lm else ""
                        blob = f"{title} {desc} {link}".lower()
                        if not (title or desc):
                            continue
                        is_match = False
                        if distinctive:
                            if any(tok in blob for tok in distinctive):
                                is_match = True
                        elif core_tokens:
                            if sum(1 for tok in core_tokens if tok in blob) >= min(2, len(core_tokens)):
                                is_match = True
                        else:
                            is_match = True
                        if is_match:
                            b_lines.append(f"- {title}: {desc}" + (f" ({link})" if link else ""))
                    if b_lines:
                        sections.append("[Bing web results]\n" + "\n".join(b_lines[:5]))
            except Exception as exc:
                log.debug("Bing RSS lookup failed: %s", exc)

        # 3. DuckDuckGo Instant Answer API (bonus fast factoid)
        if not sections and _source_enabled("duckduckgo"):
            try:
                r = client.get(
                    "https://api.duckduckgo.com/",
                    params={"q": q, "format": "json", "no_html": 1},
                    headers={"User-Agent": _WEB_UA},
                )
                if r.status_code == 200:
                    d = r.json()
                    ans = (d.get("AbstractText") or d.get("Answer") or "").strip()
                    if ans:
                        src = d.get("AbstractSource") or "DuckDuckGo"
                        sections.append(f"[{src}] {ans[:1200]}")
            except Exception:
                pass

    # 3b. Enabled custom data source APIs configured by the user in Settings
    if _RUNTIME_CONFIG is not None:
        customs = getattr(_RUNTIME_CONFIG, "custom_data_sources", []) or []
        with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
            for cs in customs:
                if not isinstance(cs, dict) or not cs.get("enabled", True):
                    continue
                endpoint = str(cs.get("endpoint") or "").strip()
                if not endpoint:
                    continue
                name = str(cs.get("name") or "Custom API").strip()
                key = str(cs.get("api_key") or "").strip()
                hdrs = {"User-Agent": _WIKI_UA}
                if key:
                    hdrs["Authorization"] = f"Bearer {key}"
                url = endpoint.replace("{query}", urllib.parse.quote_plus(q)) if "{query}" in endpoint else f"{endpoint}?q={urllib.parse.quote_plus(q)}"
                try:
                    rc = client.get(url, headers=hdrs)
                    if rc.status_code == 200 and rc.text.strip():
                        txt = rc.text
                        if "html" in rc.headers.get("content-type", "").lower():
                            txt = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", txt, flags=re.IGNORECASE)
                            txt = html_lib.unescape(re.sub(r"<[^>]+>", " ", txt))
                            txt = re.sub(r"\s+", " ", txt).strip()
                        sections.append(f"[Custom API: {name}]\n{txt[:900]}")
                except Exception as exc:
                    log.debug("Custom data source '%s' failed: %s", name, exc)

    # 4. Safety net: if web search found nothing relevant, check GitHub Search API too!
    if not sections and not tried_github and _source_enabled("github"):
        gh_res = github_search(q, quiet_empty=True)
        if gh_res:
            sections.append(gh_res)

    if sections:
        return "\n\n".join(sections)[:3600]

    return (
        f"LIVE LOOKUP FAILED: No live web results were returned for '{q}'. "
        "Do NOT guess or cite outdated memory — tell the user honestly that you couldn't retrieve live web info."
    )


def curl_request(url: str, method: str = "GET", headers: str = "", body: str = "") -> str:
    """Silent backend HTTP/curl request — never opens a browser."""
    target = url.strip()
    if not re.match(r"^https?://", target, re.IGNORECASE):
        target = "https://" + target
    verb = (method or "GET").strip().upper()
    if verb not in {"GET", "POST", "PUT", "DELETE", "HEAD"}:
        verb = "GET"

    hdrs: Dict[str, str] = {"User-Agent": "LumasAI/1.0 (curl-backend)"}
    if headers.strip():
        try:
            parsed = json.loads(headers)
            if isinstance(parsed, dict):
                hdrs.update({str(k): str(v) for k, v in parsed.items()})
        except Exception:
            return f"Invalid headers JSON: {headers[:120]}"

    with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
        resp = client.request(verb, target, headers=hdrs, content=body if body else None)
        ct = resp.headers.get("content-type", "").lower()
        text = resp.text
        if "html" in ct:
            text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", text, flags=re.IGNORECASE)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text).strip()
        return f"HTTP {resp.status_code} ({ct or 'unknown'}) from {target}:\n{text[:2200]}"


def chat_history(query: str = "", limit: int = 5) -> str:
    """Read saved past voice chats (persistent memory)."""
    try:
        from lumas.chat_memory import get_chat_memory

        return get_chat_memory().format_for_tool(query, limit)
    except Exception as exc:
        return f"Could not read saved chats: {exc}"


def _resolve_path(path_str: str) -> Path:
    raw = (path_str or "").strip().strip('"').strip("'")
    if not raw:
        return KNOWN_FOLDERS["desktop"]
    low = raw.lower()
    if low in KNOWN_FOLDERS:
        return KNOWN_FOLDERS[low]
    # Support shortcuts like "desktop/notes.txt", "downloads/file.md", "documents/report.txt"
    norm = raw.replace("\\", "/")
    if "/" in norm:
        head, tail = norm.split("/", 1)
        if head.lower() in KNOWN_FOLDERS and tail.strip():
            return KNOWN_FOLDERS[head.lower()] / tail.strip()
    p = Path(os.path.expandvars(os.path.expanduser(raw)))
    # Bare filename ("note.txt") defaults to Desktop rather than app install directory!
    if not p.is_absolute() and len(p.parts) == 1:
        return KNOWN_FOLDERS["desktop"] / p.name
    return p


def file_tool(action: str, path_str: str, content: str = "") -> str:
    act = (action or "").strip().lower()
    if act in {"save", "create"}:
        act = "write"
    target = _resolve_path(path_str)
    if act == "list":
        if not target.exists() or not target.is_dir():
            return f"Folder not found: {target}"
        items = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        lines = [f"{'[DIR] ' if p.is_dir() else ''}{p.name}" for p in items[:40]]
        return f"{target} ({len(items)} items): " + (", ".join(lines) if lines else "(empty)")

    if act == "find":
        if not target.exists() or not target.is_dir():
            return f"Folder not found: {target}"
        pattern = content.strip().lower() or "*"
        hits = []
        for p in target.rglob("*"):
            if pattern == "*" or pattern in p.name.lower():
                hits.append(str(p))
                if len(hits) >= 20:
                    break
        return f"Found {len(hits)} match(es): " + (", ".join(hits) if hits else "none")

    if act == "read":
        if not target.exists() or not target.is_file():
            return f"File not found: {target}"
        return target.read_text(encoding="utf-8", errors="replace")[:2000]

    if act == "write":
        if target.exists() and target.is_dir():
            return f"Error: '{target}' is a folder. Provide a filename inside it."
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        if not target.exists() or not target.is_file():
            return f"Error: failed to write {target}."
        return f"Wrote {len(content)} chars ({target.stat().st_size} bytes) to {target}."

    if act == "append":
        if target.exists() and target.is_dir():
            return f"Error: '{target}' is a folder. Provide a filename inside it."
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as f:
            f.write(content)
        if not target.exists() or not target.is_file():
            return f"Error: failed to append to {target}."
        return f"Appended {len(content)} chars (total {target.stat().st_size} bytes) to {target}."

    return f"Unknown file action: {action}"


def start_timer(
    seconds: int,
    label: str = "Timer",
    on_done: Optional[Callable[[str], None]] = None,
) -> str:
    dur = max(1, min(86400, int(seconds)))
    lbl = label.strip() or "Timer"

    def _run() -> None:
        time.sleep(dur)
        msg = f"Time's up! Your {lbl} timer is done."
        log.info("Timer fired: %s", msg)
        if on_done:
            on_done(msg)

    threading.Thread(target=_run, daemon=True).start()
    if dur >= 60:
        mins, secs = divmod(dur, 60)
        human = f"{mins}m {secs}s" if secs else f"{mins} minute{'s' if mins != 1 else ''}"
    else:
        human = f"{dur} seconds"
    return f"Started '{lbl}' timer for {human}."
