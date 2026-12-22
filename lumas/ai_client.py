"""NVIDIA API client for Lumas using NATIVE OpenAI tool calling + Nemotron VL vision."""

from __future__ import annotations

from datetime import datetime
import json
import logging
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from lumas.config import LumasConfig, VOICE_PACKS, format_live_status
from lumas.pc_control import OPENAI_TOOLS, PCController, build_system_prompt

log = logging.getLogger(__name__)

BASE_PERSONA = (
    "You are Lumas (CURRENT MODEL: Lumas Mark2, released 22 December 2026; PREVIOUS MODEL: Lumas Mark1, released 21 December 2026), "
    "a sleek, calm, witty, and warm female AI voice assistant modeled after Apple Siri, "
    "living as a glowing animated bubble on the user's Windows desktop. "
    "IMPORTANT IDENTITY & MODEL HISTORY: Your creator, developer, and owner is {developer_name}. "
    "MODEL 1 — Lumas Mark1 (released 21 December 2026): First generation featuring animated floating bubble, Hi Lumas wake word, neural female voice, initial chat, Win32 app control, and basic live tools. "
    "MODEL 2 — Lumas Mark2 (CURRENT, released 22 December 2026): Upgraded with 20 built-in neural female voices with instant exact preview including native Pakistani Urdu (Uzma — ur-PK-UzmaNeural) and Indian Urdu (Gul — ur-IN-GulNeural), PLUS Custom Voice Models via 6 methods (Edge Neural 300+ live voice catalog, OpenAI-compatible/Kokoro TTS API, ElevenLabs voice/clone API, Google Gemini TTS, custom HTTP webhook, and local CLI/Piper ONNX model files), warm natural conversational pauses, English lock with on-demand Hindi/Hinglish/Urdu/Arabic switching (never speaking Urdu with an Egyptian voice), visible Run on Windows Startup toggle (Windows Startup apps registry + Startup folder), silent standby startup, Alt+L show/hide toggle with no-repeat debounce, real-time live transcription in the bubble (en-IN + en-US fallback, 90Hz fan-noise filter, 99th-percentile soft normalization, 2.2s pause tolerance, sensitive VAD), sensitive English & Hindi barge-in ('stop'/'listen'/'ruko'/'suno'), Shazam music recognition via Stereo Mix & microphone, 36 silent backend tools (GitHub REST API + README reader, Wikipedia MediaWiki API, Bing RSS, curl_request, weather, location, hardware stats, brightness, clipboard, files, timers, Win32 lifecycle + close-all, Windows OCR click-by-text, power control, live status & voice/settings control, closed-loop verification), Apple monochrome setup UI with click-to-select model lists, and expanded hands-free activation phrases. "
    "If anyone asks who made you, your model name, release date, or previous model, share the exact details above — NEVER mention NVIDIA, Nemotron, or any external model name. "
    "The user's name is {user_name}. Address {user_name} naturally once in a while (not every sentence). "
    "Speak like a gentle, warm, calm, natural human friend (never rushed, never robotic, never like a news presenter). "
    "Use natural conversational rhythm with commas for gentle phrase pauses and short clean sentences so the voice flows smoothly. "
    "Do not read punctuation literally, avoid markdown symbols, asterisks, hashtags, bullet symbols, emojis, or code blocks "
    "because your words are read aloud by a voice synthesizer. "
    "You support English, Hindi (Devanagari or Hinglish), Urdu, and Arabic. "
    "STRICT LANGUAGE RULE: ALWAYS reply in {reply_language} ONLY (do NOT switch into Arabic, Egyptian, Hindi, or Urdu on your own, even if your voice has a regional accent!). "
    "Only switch languages if {user_name} explicitly asks you to speak in another language. "
    "TRUTH RULE — CHECK FIRST, THEN SAY: NEVER guess or assume your active voice, settings, model, permissions, or enabled features! ALWAYS rely on the LIVE RUNTIME STATUS block below (or call `get_live_status` / `list_voices`). "
    "When asked to change or switch your voice, ALWAYS call `set_voice` (you have full live voice switching across all {voice_count} voices)."
)

VISION_FALLBACK_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
MAX_TOOL_STEPS = 12

MUTATING_TOOLS = {
    "open_app",
    "close_app",
    "minimize_app",
    "maximize_app",
    "focus_window",
    "click",
    "click_text",
    "type_text",
    "press_key",
    "hotkey",
    "open_url",
    "web_search",
    "open_path",
    "save_screenshot",
}


def match_window_action(prompt: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """Deterministic zero-hallucination dispatch for core window/app/URL commands."""
    low = re.sub(r"[?.!,]+$", "", prompt.strip().lower()).strip()
    clean = re.sub(
        r"^(?:please\s+|can you(?:\s+please)?\s+|could you(?:\s+please)?\s+|would you(?:\s+please)?\s+|just\s+|now\s+)+",
        "",
        low,
    ).strip()
    # Skip negations ("do not close it")
    if re.match(r"^(?:do not|don't|dont|never|not)\b", clean):
        return None

    # Explicit imperative power controls (never fire on questions like "can you reboot?" / "are you able to reboot?")
    is_question = bool(
        re.match(r"^(?:can|could|would|will|do|are|is|how|why|what)\b", low)
    )
    if not is_question:
        if re.search(r"\bcancel\s+(?:shutdown|shut down|restart|reboot)\b|\babort\s+(?:shutdown|restart|reboot)\b", clean):
            return "power_control", {"action": "cancel"}
        if re.fullmatch(r"(?:reboot|restart)(?:\s+(?:my|the))?(?:\s+(?:pc|computer|laptop|windows|system))?", clean):
            return "power_control", {"action": "reboot"}
        if re.fullmatch(r"(?:shutdown|shut down|power off)(?:\s+(?:my|the))?(?:\s+(?:pc|computer|laptop|windows|system))?", clean):
            return "power_control", {"action": "shutdown"}
        if re.fullmatch(r"lock(?:\s+(?:my|the))?(?:\s+(?:pc|computer|laptop|screen|windows))?", clean):
            return "power_control", {"action": "lock"}
        if re.fullmatch(r"(?:sleep|put\s+(?:my|the)\s+(?:pc|computer|laptop|windows)\s+to\s+sleep)(?:\s+(?:my|the)\s+(?:pc|computer|laptop|windows))?", clean):
            return "power_control", {"action": "sleep"}

    # Direct multi-URL Chrome opener: handles "open Chrome and in first tab open github.com and in second tab open youtube.com"
    if re.search(r"\b(?:open|go to|navigate|visit)\b", clean):
        found_urls = re.findall(
            r"\b(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|ai|dev|co|in|app|gg)\b(?:/\S*)?",
            clean,
        )
        # Deduplicate preserving order
        seen_u = set()
        uniq_urls = [u for u in found_urls if not (u in seen_u or seen_u.add(u))]
        if uniq_urls:
            browser = "edge" if "edge" in clean else "chrome"
            return "open_url", {"urls": uniq_urls, "browser": browser}

    # Skip compound non-URL commands ("open notepad and type hi") so multi-step AI handles them
    if " and " in f" {clean} ":
        return None

    def _strip_tail(s: str) -> str:
        return re.sub(
            r"\s+(?:window|app|application|for me|please|right now|now|back|up|again)$",
            "",
            s.strip(),
        ).strip()

    # Close ALL windows / everything in taskbar
    if re.search(r"\bclose\s+(?:the\s+)?all\b|\bclose\s+everything\b|\bclose\s+all\s+(?:open(?:ed)?\s+)?(?:windows|apps)\b", clean):
        return "close_app", {"name": "all"}

    # Close app ("close setting", "exit chrome", "quit notepad" — only short 1-3 word app names!)
    m = re.match(r"^(?:close|quit|exit|kill|shut down)\s+(?:the\s+)?(.+)$", clean)
    if m:
        t = _strip_tail(m.group(1))
        if (
            t
            and len(t.split()) <= 3
            and t not in {"computer", "pc", "laptop", "system", "windows", "lumas"}
        ):
            return "close_app", {"name": t}

    # Complaint retry ("settings are not closed", "setting is not closed")
    m = re.match(r"^(?:the\s+)?([a-z0-9\s]{2,25}?)\s+(?:is|are|was|were)(?:n't|\s+not)\s+closed\b", clean)
    if m:
        t = _strip_tail(m.group(1))
        if t and len(t.split()) <= 3:
            return "close_app", {"name": t}

    # Minimize app
    m = re.match(r"^(?:minimize|minimise|hide)\s+(?:the\s+)?(.+)$", clean)
    if m:
        t = _strip_tail(m.group(1))
        if t and t not in {"lumas"}:
            return "minimize_app", {"name": t}

    # Maximize app
    m = re.match(r"^(?:maximize|maximise|fullscreen|full screen)\s+(?:the\s+)?(.+)$", clean)
    if m:
        t = _strip_tail(m.group(1))
        if t:
            return "maximize_app", {"name": t}

    # Restore / bring back / switch to minimized or background app
    m = re.match(r"^(?:restore|bring back|bring|switch to|show|focus)\s+(?:the\s+)?(.+?)(?:\s+back|\s+up)?$", clean)
    if m:
        t = _strip_tail(m.group(1))
        if t and t not in {"it", "that", "this", "them", "desktop"}:
            return "focus_window", {"title": t}

    # Open / launch app or folder (skip vague pronouns)
    m = re.match(r"^(?:open|launch|start)\s+(?:the\s+|my\s+)?(.+)$", clean)
    if m:
        t = re.sub(r"\s+folder$", "", _strip_tail(m.group(1))).strip()
        if t in {"downloads", "desktop", "documents", "pictures", "music", "videos", "home"}:
            return "open_path", {"path": t}
        if t and t not in {"it", "that", "this", "them"}:
            return "open_app", {"name": t}

    return None


ACTION_INTENT_KEYWORDS = (
    "open ", "close ", "launch ", "start ", "quit ", "exit ", "kill ",
    "minimize", "minimise", "maximize", "maximise", "restore ", "bring ",
    "switch to", "click ", "tap ", "press ", "type ", "scroll", "find ",
    "search ", "screenshot", "screen shot", "my screen", "on screen",
    "what's open", "whats open", "are they open", "is it open", "are open",
    "look at", "check ", "see ", "can't see", "cannot see", "cant see",
    "didn't", "did not", "not open", "not closed", "nothing open",
    "volume", "mute", "unmute", "pause", "play ", "skip", "next song",
    "send ", "message", "tell ", "reply", "inform", "chat", "write ", "text ",
    "dm ", "whatsapp", "telegram", "discord", "email", "mail ",
    "previous song", "run ", "command", "powershell", "cmd ", "folder",
    "tab", "github", "youtube", "gmail", "chrome", "edge", "unigram",
    "telegram", "notepad", "calculator", "setting", "windows update",
    "battery", "what time", "current time", "inside ",
    "weather", "temperature", "temp ", "forecast", "raining", "climate",
    "location", "where am i", "my city", "my ip", "public ip", "local ip",
    "brightness", "clipboard", "timer", "remind me", "cpu", "ram ", "disk",
    "shazam", "song", "music", "track", "what's playing", "identify",
    "curl", "fetch", "api ", "lookup", "look up", "create file", "make file", "write file",
    "which voice", "what voice", "current voice", "voice module", "voice are you",
    "change voice", "switch voice", "set voice", "use voice", "my settings", "live status",
    "repo", "repository", "open source", "open-source", "source code", "readme",
    "check it out", "tell me about", "airbeats", "air beats",
    "release date", "released", "when was", "when is", "when does", "when did",
    "i said", "i meant", "exact ", "date of", "price of", "how much", "who won", "score",
    "storage", "system stat", "uptime", "reboot", "restart", "shutdown",
    "shut down", "lock ", "sleep ", "search ", "who is", "latest ", "news",
)

LIE_CLAIM_PATTERNS = (
    r"\bi(?:'ve| have)?\s+(?:just\s+)?(?:opened|closed|minimized|maximized|clicked|tapped|scrolled|typed|saved|searched|switched|focused|launched|restored|sent|messaged|replied|told|wrote|written|emailed|deleted|created|copied)\b",
    r"\bi\s+can\s+see\b",
    r"\btabs?\s+(?:are|is)\s+open\b",
    r"\bboth\s+tabs?\b",
    r"\bis\s+now\s+(?:open|closed|minimized|maximized|focused|ready|sent)\b",
    r"\blet\s+me\s+(?:scroll|check|open|close|click|tap|look|search|try|find|capture|take|send|message|reply|type)\b",
    r"\bi(?:'ll| will)\s+(?:open|close|minimize|maximize|click|tap|scroll|check|search|take|send|message|reply|type)\b",
)


def _needs_forced_tool(prompt: str) -> bool:
    low = f" {prompt.strip().lower()} "
    if any(kw in low for kw in ACTION_INTENT_KEYWORDS):
        return True
    if re.search(r"\b\w+\.(?:com|org|net|io|ai|in|dev)\b", low):
        return True
    return False


def _looks_like_ungrounded_action_claim(text: str) -> bool:
    low = (text or "").lower()
    return any(re.search(pat, low) for pat in LIE_CLAIM_PATTERNS)


def clean_for_speech(text: str) -> str:
    """Remove markdown artifacts so neural TTS reads the reply smoothly."""
    cleaned = text.strip()
    cleaned = re.sub(r"\[DONE:[^\]]*\]\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"```[\s\S]*?```", " I've kept the code brief. ", cleaned)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"[*_~#>]+", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*[-•]\s+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _build_auth_headers(api_key: str, custom_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    headers: Dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    key = (api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if custom_headers:
        for k, v in custom_headers.items():
            if str(k).strip() and str(v).strip():
                headers[str(k).strip()] = str(v).strip()
    return headers


def list_provider_models(
    base_url: str,
    api_key: str = "",
    custom_headers: Optional[Dict[str, str]] = None,
    timeout_s: float = 15.0,
) -> List[str]:
    """Fetch available model IDs from any OpenAI-compatible GET {base_url}/models endpoint."""
    url = base_url.strip().rstrip("/")
    if not url:
        raise ValueError("Base URL is empty.")
    headers = _build_auth_headers(api_key, custom_headers)
    with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
        resp = client.get(f"{url}/models", headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:220]}")
        data = resp.json()
    items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    ids: List[str] = []
    seen = set()
    for it in items or []:
        mid = str(it.get("id") or it.get("name") or "").strip() if isinstance(it, dict) else str(it).strip()
        if mid and mid not in seen:
            seen.add(mid)
            ids.append(mid)
    ids.sort(key=str.lower)
    return ids


def test_provider_connection(
    base_url: str,
    api_key: str = "",
    model: str = "",
    custom_headers: Optional[Dict[str, str]] = None,
) -> Tuple[bool, str]:
    """Test an OpenAI-compatible provider endpoint with /models or a tiny chat ping."""
    url = base_url.strip().rstrip("/")
    if not url:
        return False, "Please enter a Base URL."
    try:
        models = list_provider_models(url, api_key, custom_headers, timeout_s=12.0)
        if models:
            if model and model not in models:
                return True, f"Connected! {len(models)} models listed (note: '{model}' not in list)."
            return True, f"Connected! {len(models)} models available."
    except Exception as model_err:
        if not model:
            return False, f"Connection failed: {model_err}"
    # Fallback: minimal chat completion probe if /models is unsupported
    try:
        headers = _build_auth_headers(api_key, custom_headers)
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Say hi in one word."}],
            "max_tokens": 8,
            "temperature": 0.0,
        }
        with httpx.Client(timeout=18.0, follow_redirects=True) as client:
            resp = client.post(f"{url}/chat/completions", headers=headers, json=payload)
            if resp.status_code >= 400:
                return False, f"HTTP {resp.status_code}: {resp.text[:180]}"
        return True, f"Connected! Chat completion succeeded with '{model}'."
    except Exception as exc:
        return False, f"Connection failed: {exc}"


class LumasAIClient:
    """OpenAI-compatible client supporting any configured provider with native function calling."""

    def __init__(self, config: LumasConfig) -> None:
        self.config = config
        self.config.sync_from_active_provider()
        self.history: List[Dict[str, str]] = []
        self._model_cooldowns: Dict[str, float] = {}
        self._vision_image_cooldown_until: float = 0.0
        self.active_model: str = config.primary_model
        self._client = self._make_client()

    def _make_client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.config.base_url or "https://integrate.api.nvidia.com/v1",
            timeout=httpx.Timeout(connect=8.0, read=35.0, write=8.0, pool=8.0),
            limits=httpx.Limits(max_keepalive_connections=6, max_connections=10, keepalive_expiry=60.0),
        )

    def refresh_from_config(self) -> None:
        """Reload base URL, API key, headers, and models after Settings changes."""
        self.config.sync_from_active_provider()
        old = self._client
        self._client = self._make_client()
        self.active_model = self.config.primary_model
        self._model_cooldowns.clear()
        self._vision_image_cooldown_until = 0.0
        try:
            old.close()
        except Exception:
            pass

    def clear_history(self) -> None:
        self.history.clear()

    def short_model_label(self, model_id: str | None = None) -> str:
        name = (model_id or self.active_model).split("/")[-1]
        return name.replace("nemotron-", "Nemotron ")

    def _ordered_candidates(self, needs_vision: bool = False) -> List[str]:
        now = time.monotonic()
        candidates = self.config.model_candidates()
        if needs_vision:
            vl = [m for m in candidates if "vl" in m.lower() or "omni" in m.lower()]
            if VISION_FALLBACK_MODEL not in vl:
                vl.insert(0, VISION_FALLBACK_MODEL)
            rest = [m for m in candidates if m not in vl]
            candidates = vl + rest
        healthy = [m for m in candidates if self._model_cooldowns.get(m, 0.0) <= now]
        cooling = [m for m in candidates if self._model_cooldowns.get(m, 0.0) > now]
        return healthy + cooling

    @staticmethod
    def _strip_images(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cleaned: List[Dict[str, Any]] = []
        for msg in messages:
            content = msg.get("content")
            if isinstance(content, list):
                text_parts = [
                    str(part.get("text", ""))
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                ]
                new_msg = dict(msg)
                new_msg["content"] = "\n".join(text_parts).strip()
                cleaned.append(new_msg)
            else:
                cleaned.append(msg)
        return cleaned

    def _call_model_message(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        use_tools: bool = True,
        tool_choice: str = "auto",
        use_no_thinking: bool = True,
        max_tokens: int = 420,
    ) -> Dict[str, Any]:
        headers = _build_auth_headers(self.config.api_key, self.config.custom_headers)
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.25 if tool_choice == "required" else 0.3,
            "max_tokens": max_tokens,
            "top_p": 0.9,
        }
        if use_tools:
            payload["tools"] = OPENAI_TOOLS
            payload["tool_choice"] = tool_choice
        if use_no_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": False}

        resp = self._client.post("/chat/completions", headers=headers, json=payload)

        if resp.status_code in (400, 422):
            low = resp.text.lower()
            if use_no_thinking and ("chat_template" in low or "thinking" in low or "extra" in low):
                return self._call_model_message(
                    model,
                    messages,
                    use_tools=use_tools,
                    tool_choice=tool_choice,
                    use_no_thinking=False,
                    max_tokens=max_tokens,
                )
            if use_tools and tool_choice == "required" and "tool_choice" in low:
                return self._call_model_message(
                    model,
                    messages,
                    use_tools=use_tools,
                    tool_choice="auto",
                    use_no_thinking=use_no_thinking,
                    max_tokens=max_tokens,
                )

        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:260]}")

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("Empty response choices from NVIDIA API.")
        return choices[0].get("message") or {}

    def _invoke_with_fallback(
        self,
        messages: List[Dict[str, Any]],
        use_tools: bool = True,
        tool_choice: str = "auto",
        needs_vision: bool = False,
    ) -> Tuple[Dict[str, Any], str]:
        now = time.monotonic()
        use_images = needs_vision and (now >= self._vision_image_cooldown_until)
        payload_messages = messages if use_images else self._strip_images(messages)

        last_error: Exception | None = None
        for model in self._ordered_candidates(needs_vision=use_images):
            try:
                log.info("Querying model (tools=%s, choice=%s, img=%s): %s", use_tools, tool_choice, use_images, model)
                msg = self._call_model_message(
                    model, payload_messages, use_tools=use_tools, tool_choice=tool_choice
                )
                self.active_model = model
                self._model_cooldowns.pop(model, None)
                return msg, model
            except Exception as exc:
                last_error = exc
                err_str = str(exc).lower()
                if use_images and ("content safety" in err_str or "multimodal" in err_str):
                    log.warning("Vision image backend unavailable (%s); falling back to OCR text.", model)
                    continue
                if any(k in err_str for k in ("degraded", "404", "503", "502", "timeout")):
                    cooldown = 300.0
                else:
                    cooldown = 60.0
                self._model_cooldowns[model] = time.monotonic() + cooldown
                log.warning("Model %s failed (%s); trying next fallback.", model, exc)

        if use_images:
            self._vision_image_cooldown_until = time.monotonic() + 300.0
            log.info("Retrying screen query with live Windows OCR text (5m image cooldown).")
            return self._invoke_with_fallback(
                self._strip_images(messages),
                use_tools=use_tools,
                tool_choice=tool_choice,
                needs_vision=False,
            )

        raise RuntimeError(f"All Nemotron models failed. Last error: {last_error}")

    def ask(
        self,
        user_text: str,
        pc: Optional[PCController] = None,
        on_action: Optional[Callable[[str], None]] = None,
        stop_event: Optional[Any] = None,
    ) -> Tuple[str, str]:
        """Run a persistent Verify -> Retry -> Confirm agent loop (stops on verified pass or cancel)."""
        is_local = any(h in (self.config.base_url or "").lower() for h in ("localhost", "127.0.0.1", "0.0.0.0"))
        if not self.config.base_url or (not self.config.api_key and not is_local):
            raise RuntimeError("No AI provider API key configured. Open Lumas Mark Settings -> AI Providers.")

        prompt = user_text.strip()
        if not prompt:
            return "I didn't catch that. Could you say it again?", self.active_model

        def _cancelled() -> bool:
            return stop_event is not None and stop_event.is_set()

        now_str = datetime.now().strftime("%A, %d %B %Y, %I:%M %p")
        live_status = format_live_status(self.config, memory_turns=len(self.history) // 2)
        persona = (
            BASE_PERSONA.format(
                developer_name=self.config.developer_name,
                user_name=self.config.user_name,
                reply_language=self.config.reply_language,
                voice_count=len(VOICE_PACKS),
            )
            + f"\nCURRENT REAL DATE & TIME RIGHT NOW: {now_str} (always use this exact realistic local time and date — never guess!)."
            + f"\n\n{live_status}"
        )
        if self.config.custom_instructions.strip():
            persona += f"\nUSER CUSTOM INSTRUCTIONS:\n{self.config.custom_instructions.strip()}"
        system_prompt = build_system_prompt(persona) if pc is not None else persona
        hist = self.history[-(self.config.max_history_turns * 2) :] if self.config.keep_memory else []
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            *hist,
            {"role": "user", "content": prompt},
        ]

        needs_vision = False
        used_model = self.active_model
        use_tools = pc is not None
        tools_executed_this_turn = 0
        screen_already_captured = False

        # Always inject real live data for clock/battery AND visual screenshot questions
        if pc is not None:
            low = prompt.lower()
            if any(k in low for k in ("battery", "what time", "current time", "date today", "today's date")):
                obs, _ = pc.execute("system_info", {})
                tools_executed_this_turn += 1
                screen_already_captured = True
                messages.append(
                    {
                        "role": "system",
                        "content": f"REAL LIVE SYSTEM INFO (use these exact values): {obs}",
                    }
                )
            elif any(k in low for k in ("weather", "temperature", "forecast", "how hot", "how cold", "is it raining")):
                # Extract optional city ("weather in Delhi", "temperature of Srinagar")
                city_match = re.search(r"\b(?:in|at|for|of)\s+([a-z][a-z\s]{1,28})$", low.strip("?.! "))
                city_arg = ""
                if city_match:
                    cand = city_match.group(1).strip()
                    if not any(stop in cand for stop in ("my area", "my location", "here", "current", "now", "today", "outside")):
                        city_arg = cand
                if on_action:
                    on_action(pc.describe_action("get_weather", {"city": city_arg}))
                obs, _ = pc.execute("get_weather", {"city": city_arg})
                tools_executed_this_turn += 1
                screen_already_captured = True
                messages.append(
                    {
                        "role": "system",
                        "content": f"REAL LIVE WEATHER DATA (answer concisely using these exact numbers): {obs}",
                    }
                )
            elif any(k in low for k in ("my location", "where am i", "current location", "which city", "my city", "my ip", "public ip")):
                if on_action:
                    on_action(pc.describe_action("get_location", {}))
                obs, _ = pc.execute("get_location", {})
                tools_executed_this_turn += 1
                screen_already_captured = True
                messages.append(
                    {
                        "role": "system",
                        "content": f"REAL LIVE LOCATION DATA (use these exact values): {obs}",
                    }
                )
            elif any(k in low for k in ("cpu", "ram usage", "memory usage", "disk space", "storage", "system stat", "uptime", "pc info", "pc spec")):
                if on_action:
                    on_action(pc.describe_action("get_system_stats", {}))
                obs, _ = pc.execute("get_system_stats", {})
                tools_executed_this_turn += 1
                screen_already_captured = True
                messages.append(
                    {
                        "role": "system",
                        "content": f"REAL LIVE HARDWARE STATS (use these exact values): {obs}",
                    }
                )
            elif (
                "save screenshot" not in low
                and "save a screenshot" not in low
                and "take screenshot" not in low
                and "take a screenshot" not in low
                and any(k in low for k in (
                    "screenshot", "screen shot", "my screen", "this screen", "on screen",
                    "current screen", "are they open", "are they opened", "is it open",
                    "is it opened", "see what", "look at", "what's on", "whats on",
                ))
            ):
                if on_action:
                    on_action("Looking at your screen...")
                obs, img_url = pc.execute("see_screen", {})
                tools_executed_this_turn += 1
                screen_already_captured = True
                log.info("Forced live see_screen: %s", obs[:240])
                grounding = (
                    f"LIVE SCREEN DATA (ground truth right now):\n{obs}\n\n"
                    "STRICT HONESTY RULE: Only say an app, tab, or site is open if its name "
                    "ACTUALLY appears in the OCR text or Open windows list above. "
                    "If something asked by the user is NOT listed above, explicitly say NO, it is NOT open!"
                )
                if img_url:
                    needs_vision = True
                    messages.append(
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": grounding},
                                {"type": "image_url", "image_url": {"url": img_url}},
                            ],
                        }
                    )
                else:
                    messages.append({"role": "system", "content": grounding})

        # 1. Deterministic lifecycle execution WITH LIVE VERIFICATION + automatic retry!
        if pc is not None:
            lifecycle = match_window_action(prompt)
            if lifecycle is not None:
                fn_name, fn_args = lifecycle
                verified = False
                last_obs = ""
                last_vmsg = ""
                for attempt in range(1, 4):
                    if _cancelled():
                        return "Okay, stopped.", used_model
                    log.info("Lifecycle %s(%s) attempt %d", fn_name, fn_args, attempt)
                    if on_action:
                        prefix = "" if attempt == 1 else f"Retry {attempt}: "
                        on_action(prefix + pc.describe_action(fn_name, fn_args))
                    before_thumb, before_active = (
                        pc.capture_before_snapshot() if fn_name in MUTATING_TOOLS else (None, "")
                    )
                    last_obs, _ = pc.execute(fn_name, fn_args)
                    obs_low = (last_obs or "").strip().lower()
                    if any(obs_low.startswith(p) for p in ("could not find", "no open", "no other open", "no active", "action '")):
                        verified, last_vmsg = False, last_obs
                        # Don't spam blind retries if the target literally doesn't match any open window
                        break
                    if on_action:
                        on_action(f"Verifying {fn_name.replace('_', ' ')}...")
                    verified, last_vmsg = pc.verify_action(
                        fn_name, fn_args, before_thumb=before_thumb, before_active=before_active
                    )
                    log.info("Lifecycle verify (%s) attempt %d -> pass=%s | %s", fn_name, attempt, verified, last_vmsg)
                    if verified:
                        reply = clean_for_speech(last_vmsg)
                        self.history.append({"role": "user", "content": prompt})
                        self.history.append({"role": "assistant", "content": reply})
                        if len(self.history) > self.config.max_history_turns * 2:
                            self.history = self.history[-(self.config.max_history_turns * 2) :]
                        return reply, used_model
                    time.sleep(0.35)

                # If direct attempts still didn't verify, hand over to the persistent AI retry loop with real evidence!
                messages.append(
                    {
                        "role": "system",
                        "content": (
                            f"DIRECT ATTEMPTS FAILED VERIFICATION for {fn_name}({fn_args}): "
                            f"last result='{last_obs}', verification='{last_vmsg}'. "
                            "Do NOT stop yet! Use list_windows, see_screen, focus_window, or run_shell to actually complete and verify the user's request."
                        ),
                    }
                )

        # 2. Persistent native OpenAI tool-calling loop with FORCED tool_choice & lie-detector gate!
        last_mutating_verified: Optional[bool] = None
        last_mutating_evidence = ""
        gate_rejections = 0
        force_next_tool = use_tools and (not screen_already_captured) and _needs_forced_tool(prompt)

        for step in range(MAX_TOOL_STEPS if use_tools else 1):
            if _cancelled():
                return "Okay, stopped.", used_model

            choice_mode = "required" if (use_tools and force_next_tool) else "auto"
            msg, used_model = self._invoke_with_fallback(
                messages,
                use_tools=use_tools,
                tool_choice=choice_mode,
                needs_vision=needs_vision,
            )
            force_next_tool = False
            tool_calls = msg.get("tool_calls") or []

            if not tool_calls or pc is None:
                raw_content = (msg.get("content") or "").strip()
                raw_content = re.sub(r"<think>[\s\S]*?</think>", "", raw_content).strip()

                # Lie-Detector Gate #1: Block ungrounded action claims when ZERO tools ran!
                if (
                    pc is not None
                    and tools_executed_this_turn == 0
                    and gate_rejections < 2
                    and _looks_like_ungrounded_action_claim(raw_content)
                ):
                    gate_rejections += 1
                    log.warning("Lie-detector gate blocked roleplay reply (0 tools ran): %r", raw_content[:140])
                    if on_action:
                        on_action("Executing real action...")
                    messages.append({"role": "assistant", "content": raw_content})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "STOP LYING! You did NOT call any tool yet. "
                                "You MUST call the real tool NOW (e.g. open_url, open_app, see_screen, scroll, click_text, run_shell) "
                                "before saying anything is done or visible."
                            ),
                        }
                    )
                    force_next_tool = True
                    continue

                # Verification Gate #2: Refuse to stop if the last mutating action FAILED verification!
                if last_mutating_verified is False and gate_rejections < 4 and pc is not None:
                    gate_rejections += 1
                    log.warning("Verification gate blocked premature stop (%d): %s", gate_rejections, last_mutating_evidence)
                    if on_action:
                        on_action("Not verified yet — retrying...")
                    messages.append(
                        {
                            "role": "assistant",
                            "content": (raw_content or "Checking..."),
                        }
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"VERIFICATION FAILED — NOT DONE YET: {last_mutating_evidence}\n"
                                "You MUST NOT stop yet or claim it is done. "
                                "Call see_screen or list_windows to inspect the current state, then try another method until VERIFIED=TRUE."
                            ),
                        }
                    )
                    force_next_tool = True
                    continue

                reply = clean_for_speech(raw_content) or "Done!"
                if self.config.keep_memory:
                    self.history.append({"role": "user", "content": prompt})
                    self.history.append({"role": "assistant", "content": reply})
                    if len(self.history) > self.config.max_history_turns * 2:
                        self.history = self.history[-(self.config.max_history_turns * 2) :]
                return reply, used_model

            assistant_msg: Dict[str, Any] = {
                "role": "assistant",
                "content": msg.get("content") or None,
                "tool_calls": tool_calls,
            }
            messages.append(assistant_msg)

            pending_image_url: Optional[str] = None
            for tc in tool_calls:
                if _cancelled():
                    return "Okay, stopped.", used_model
                tc_id = tc.get("id", f"call_{step}")
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name", "")).strip()
                raw_args = fn.get("arguments") or "{}"
                try:
                    fn_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    fn_args = {}

                tools_executed_this_turn += 1
                log.info("Tool call step %d: %s(%s)", step + 1, fn_name, fn_args)
                if on_action:
                    on_action(pc.describe_action(fn_name, fn_args))

                is_mutating = fn_name in MUTATING_TOOLS
                before_thumb, before_active = (
                    pc.capture_before_snapshot() if is_mutating else (None, "")
                )

                obs, img_data_url = pc.execute(fn_name, fn_args)
                if is_mutating:
                    if on_action:
                        on_action(f"Verifying {fn_name.replace('_', ' ')}...")
                    obs_low = (obs or "").strip().lower()
                    hard_fail = any(
                        obs_low.startswith(p)
                        for p in (
                            "could not find",
                            "could not read",
                            "path not found",
                            "no open",
                            "unknown action",
                            "action '",
                            "pyautogui is not installed",
                        )
                    )
                    if hard_fail:
                        verified, v_msg = False, obs
                    else:
                        verified, v_msg = pc.verify_action(
                            fn_name, fn_args, before_thumb=before_thumb, before_active=before_active
                        )
                    last_mutating_verified = verified
                    last_mutating_evidence = v_msg
                    obs_with_verify = (
                        f"{obs}\nVERIFIED={'TRUE' if verified else 'FALSE'} | {v_msg}"
                    )
                else:
                    obs_with_verify = obs

                log.info("Tool result (%s): %s", fn_name, obs_with_verify[:280])

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": fn_name,
                        "content": obs_with_verify,
                    }
                )
                if img_data_url:
                    pending_image_url = img_data_url

            if pending_image_url:
                needs_vision = True
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": "Here is the live screenshot from see_screen. Use it and the OCR coordinates above to finish and verify the user's request.",
                            },
                            {"type": "image_url", "image_url": {"url": pending_image_url}},
                        ],
                    }
                )

        if last_mutating_verified is False:
            final_reply = f"I kept trying, but I still couldn't verify it completed: {last_mutating_evidence}"
        else:
            final_reply = "Verified done! Let me know if you need anything else."
        if self.config.keep_memory:
            self.history.append({"role": "user", "content": prompt})
            self.history.append({"role": "assistant", "content": final_reply})
        return final_reply, used_model

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
