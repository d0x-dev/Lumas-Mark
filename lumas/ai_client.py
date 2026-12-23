"""NVIDIA API client for Lumas using NATIVE OpenAI tool calling + Nemotron VL vision."""

from __future__ import annotations

from datetime import datetime
import json
import logging
import re
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from lumas.chat_memory import get_chat_memory
from lumas.config import LumasConfig, VOICE_PACKS, format_live_status
from lumas.pc_control import OPENAI_TOOLS, PCController, build_system_prompt

log = logging.getLogger(__name__)

BASE_PERSONA = (
    "You are Lumas ({model_info}, made by {developer_name}), a helpful Windows voice assistant for {user_name}. "
    "Reply naturally in {reply_language} in plain text (no markdown or emojis). "
    "Be honest: only report actions or screen details verified by tools."
)

VISION_FALLBACK_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
MAX_TOOL_STEPS = 18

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
    "file_tool",
    "clipboard",
    "set_brightness",
}


_OPEN_URL_RE = re.compile(
    r"\b(?:https?://)?(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|ai|dev|co|in|app|gg)\b(?:/\S*)?"
)

_NON_URL_ACTION_WORDS = (
    "click", "tap", "type", "write", "fill", "submit", "press", "scroll",
    "save", "close", "delete", "copy", "paste", "download", "upload",
    "sign in", "login", "log in", "play", "pause", "watch", "zoom",
    "refresh", "reload", "bookmark", "drag", "select",
)

_SEARCH_QUERY_CUT_RE = re.compile(
    r"\b(?:after\s+that|afterwards?|then|next|"
    r"open\s+(?:the\s+)?(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+)\s+)?tab|"
    r"(?:in|on|inside)\s+(?:the\s+)?(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+)\s+)?tab|"
    r"and\s+(?:open|go|inside|in|on))\b",
    re.IGNORECASE,
)


def _site_search_url(domain: str, query: str) -> str:
    """Turn 'amazon.com + search sunglasses' into a real search URL."""
    raw = re.sub(r"^https?://", "", domain.strip(), flags=re.IGNORECASE)
    host = raw.split("/")[0].lower()
    bare = host[4:] if host.startswith("www.") else host
    q = urllib.parse.quote_plus(query.strip())
    if "amazon." in bare:
        return f"https://www.{bare}/s?k={q}"
    if "youtube." in bare or bare == "youtu.be":
        return f"https://{host}/results?search_query={q}"
    if "google." in bare:
        return f"https://{host}/search?q={q}"
    if "bing." in bare:
        return f"https://{host}/search?q={q}"
    if "flipkart." in bare:
        return f"https://{host}/search?q={q}"
    return domain


def _extract_search_query(segment: str) -> str:
    m = re.search(
        r"\b(?:search(?:\s+for)?|look\s+up|look\s+for|find)\s+(?:the\s+|a\s+|an\s+)?(.+)$",
        segment,
        re.IGNORECASE,
    )
    if not m:
        return ""
    q = m.group(1)
    cut = _SEARCH_QUERY_CUT_RE.search(q)
    if cut:
        q = q[: cut.start()]
    q = re.sub(r"[^a-z0-9\s'-]", " ", q.lower())
    q = re.sub(r"\s+", " ", q).strip()
    q = re.sub(r"\b(?:on|in|at|for|please|now|tab|website|site)\b.*$", "", q).strip()
    return q[:80] if len(q) >= 2 else ""


def _tail_clause(segment: str) -> str:
    """Keep only text after the last tab/then/after-that marker."""
    last_end = 0
    for m in _SEARCH_QUERY_CUT_RE.finditer(segment):
        last_end = m.end()
    return segment[last_end:] if last_end else segment


def _plan_browser_urls(clean: str) -> List[str]:
    """Keep URL order and add real search URLs for site + 'search for' requests."""
    matches = list(_OPEN_URL_RE.finditer(clean))
    queries_by_domain: Dict[str, str] = {}
    prev_end = 0
    for i, match in enumerate(matches):
        dom = match.group(0).strip()
        after = clean[match.end() : matches[i + 1].start() if i + 1 < len(matches) else len(clean)]
        before = clean[prev_end : match.start()]
        prev_end = match.end()
        query = _extract_search_query(after) or _extract_search_query(_tail_clause(before))
        if query and dom not in queries_by_domain:
            queries_by_domain[dom] = query
    planned: List[str] = []
    seen = set()
    for match in matches:
        dom = match.group(0).strip()
        if not dom or dom in seen:
            continue
        seen.add(dom)
        planned.append(_site_search_url(dom, queries_by_domain[dom]) if dom in queries_by_domain else dom)
    return planned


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

    # Direct browser planner: handles multi-tab requests such as
    # "in first tab open google.com, in second tab amazon.com search for sunglasses, third tab youtube.com".
    # Commands with other actions (click/type/watch/sign in...) go to the AI tool loop instead.
    if re.search(r"\b(?:open|go to|navigate|visit)\b", clean):
        has_other_action = any(
            re.search(rf"\b{re.escape(word)}\b", clean) for word in _NON_URL_ACTION_WORDS
        )
        if not has_other_action:
            planned_urls = _plan_browser_urls(clean)
            if planned_urls:
                browser = "edge" if "edge" in clean else "chrome"
                return "open_url", {"urls": planned_urls, "browser": browser}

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

    # Restore / bring back / switch to minimized or background app (skip voice/language switches!)
    m = re.match(r"^(?:restore|bring back|bring|switch to|show|focus)\s+(?:the\s+)?(.+?)(?:\s+back|\s+up)?$", clean)
    if m:
        t = _strip_tail(m.group(1))
        voice_or_lang_words = (
            "voice", "accent", "hindi", "urdu", "english", "arabic", "hinglish",
            "ava", "a v a", "noor", "swara", "uzma", "gul", "salma", "sonia",
            "natasha", "libby", "emily", "clara", "neerja", "michelle", "emma",
            "aria", "jenny", "ana", "noura", "layla", "custom",
        )
        if t and t not in {"it", "that", "this", "them", "desktop"} and not any(w == t or t.startswith(w + " ") for w in voice_or_lang_words):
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


_EXPLICIT_DATA_PHRASES = (
    "my screen", "this screen", "current screen", "on screen", "see screen",
    "check screen", "read screen", "login screen", "what do you see", "can you see",
    "what's on my screen", "whats on my screen", "on my display", "on my laptop screen",
    "are they open", "is it open", "what is open", "what's open", "whats open",
    "screenshot", "screen shot", "save screenshot", "take screenshot",
    "save file", "save a file", "create file", "create a file", "make file", "make a file",
    "write file", "write a file", "read file", "list files", "save note", "save this note",
    "save to desktop", "save on desktop", "save to downloads", "save to documents",
    "run command", "run powershell", "powershell",
    "weather", "temperature", "forecast", "my location", "where am i", "my ip", "public ip",
    "battery", "cpu usage", "ram usage", "disk space", "storage space", "system stats",
    "github repo", "github repository", "open source repo", "open-source repo",
    "which voice", "what voice", "current voice", "change voice", "switch voice", "set voice",
    "my settings", "live status", "shazam", "what song", "identify song", "what's playing",
    "curl ", "http://", "https://", "set timer", "remind me", "set brightness",
)

_IMPERATIVE_ACTION_RE = re.compile(
    r"^(?:please\s+|just\s+|now\s+|can you(?:\s+please)?\s+|could you(?:\s+please)?\s+)?"
    r"(?:open|close|quit|exit|kill|launch|minimize|minimise|maximize|maximise|restore|"
    r"focus|switch to|click|tap|press|type|scroll|save|create|delete|reboot|restart|"
    r"shutdown|shut down|lock|sleep|mute|unmute|pause|skip|volume|sign in|log in)\b"
)

LIE_CLAIM_PATTERNS = (
    r"\bi(?:'ve| have)?\s+(?:just\s+)?(?:opened|closed|minimized|maximized|clicked|tapped|scrolled|typed|saved|searched|switched|focused|launched|restored|deleted|created|copied)\b",
    r"\bi\s+(?:can|can't|cannot|don't|do not)\s+see\b",
    r"\bno\s+login\b",
    r"\b(?:file|screenshot|note)\s+(?:is\s+|has been\s+)?saved\b",
    r"\bsaved\s+(?:to|on|as|in)\b",
    r"\btabs?\s+(?:are|is)\s+open\b",
    r"\bis\s+now\s+(?:open|closed|minimized|maximized|focused|saved)\b",
)


def _wants_ui_action(prompt: str) -> bool:
    """Return True when the user commands a real UI/desktop mutation (click, type, save, open, etc.)."""
    low = f" {(prompt or '').strip().lower()} "
    return any(
        k in low
        for k in (
            " click ", " tap ", " press ", " type ", " write ", " fill ", " enter ",
            " scroll ", " submit ", " open ", " close ", " minimize", " maximize",
            " save ", " create file", " make file", " write file", " delete ",
            " sign in", " log in", " login ",
        )
    )


def _looks_like_ui_refusal(text: str) -> bool:
    """Detect lazy refusals / handoffs like 'Click Sign in yourself' or 'I cannot enter your username'."""
    low = (text or "").lower()
    return bool(
        re.search(
            r"\b(?:i\s+cannot\s+(?:enter|click|tap|type|fill|press|open|save|do|log|sign)|"
            r"i\s+can'?t\s+(?:enter|click|tap|type|fill|press|open|save|do|log|sign)|"
            r"click\s+.{1,25}\s+yourself|"
            r"type\s+.{1,30}\s+manually|"
            r"enter\s+.{1,30}\s+manually|"
            r"do\s+(?:it|this|that)\s+yourself)\b",
            low,
        )
    )


def _wants_live_screen(prompt: str) -> bool:
    """Return True when the user asks to inspect/read what is currently on screen."""
    low = (prompt or "").strip().lower()
    if any(p in low for p in ("save screenshot", "save a screenshot", "take screenshot", "take a screenshot")):
        return False
    return any(
        k in low
        for k in (
            "screenshot", "screen shot", "my screen", "this screen", "on screen",
            "current screen", "see screen", "check screen", "read screen", "see current",
            "what do you see", "can you see", "do you see", "on my display",
            "on my laptop screen", "login screen", "sign in", "signin", "log in",
            "are they open", "are they opened", "is it open", "is it opened",
            "what is open", "what's open", "whats open",
            "see what", "look at", "what's on", "whats on", "show me what",
        )
    )


def _needs_forced_tool(prompt: str) -> bool:
    """Only force tool_choice='required' for unambiguous PC/file/screen/live-data commands."""
    raw = (prompt or "").strip().lower()
    if not raw:
        return False
    if _IMPERATIVE_ACTION_RE.match(raw):
        return True
    if any(p in raw for p in _EXPLICIT_DATA_PHRASES):
        return True
    if re.search(r"\b[a-z0-9-]+\.(?:com|org|net|io|ai|in|dev)\b", raw):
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
        self.chat_memory = get_chat_memory()
        self.chat_actions: List[str] = []
        self._chat_session_id: str = ""
        self._model_cooldowns: Dict[str, float] = {}
        self._vision_image_cooldown_until: float = 0.0
        self._last_github_repo: str = ""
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
        """Reset the active chat context without deleting saved older chats."""
        self.history.clear()
        self.chat_actions.clear()
        self._last_github_repo = ""
        self.chat_memory.discard_current()
        self._chat_session_id = self.chat_memory.start_session()

    def start_new_chat(self) -> str:
        """Save the old chat in memory and open a fresh chat session."""
        self.chat_memory.end_session()
        self.history.clear()
        self.chat_actions.clear()
        self._last_github_repo = ""
        self._chat_session_id = self.chat_memory.start_session()
        log.info(
            "New chat started (id=%s); saved chats in memory: %d",
            self._chat_session_id,
            self.chat_memory.saved_count(),
        )
        return self._chat_session_id

    def end_chat(self) -> None:
        """Finish and save the active chat (called on standby / shutdown)."""
        try:
            self.chat_memory.end_session()
        except Exception as exc:
            log.warning("Could not save active chat: %s", exc)
        self._chat_session_id = ""

    @staticmethod
    def _format_action(
        fn_name: str,
        fn_args: Dict[str, Any],
        obs: str,
        verified: Optional[bool],
    ) -> str:
        stamp = datetime.now().strftime("%H:%M")
        try:
            args_short = json.dumps(fn_args or {}, ensure_ascii=False, default=str)[:110]
        except Exception:
            args_short = str(fn_args)[:110]
        status = ""
        if verified is True:
            status = "VERIFIED: "
        elif verified is False:
            status = "FAILED: "
        obs_short = " ".join(str(obs or "").split())[:170]
        return f"[{stamp}] {fn_name}({args_short}) -> {status}{obs_short}".strip()

    def _note_action(
        self,
        turn_actions: List[str],
        fn_name: str,
        fn_args: Dict[str, Any],
        obs: str,
        verified: Optional[bool],
    ) -> None:
        try:
            entry = self._format_action(fn_name, fn_args, obs, verified)
        except Exception:
            return
        if not entry:
            return
        self.chat_actions.append(entry)
        if len(self.chat_actions) > 40:
            self.chat_actions = self.chat_actions[-40:]
        turn_actions.append(entry)

    def _remember_turn(self, prompt: str, reply: str, actions: Optional[List[str]] = None) -> None:
        """Store a finished turn in the live history and in saved chat memory."""
        if self.config.keep_memory:
            self.history.append({"role": "user", "content": prompt})
            self.history.append({"role": "assistant", "content": reply})
            if len(self.history) > self.config.max_history_turns * 2:
                self.history = self.history[-(self.config.max_history_turns * 2) :]
        try:
            self.chat_memory.add_turn(prompt, reply, actions)
        except Exception as exc:
            log.warning("Could not save chat turn: %s", exc)

    def short_model_label(self, model_id: str | None = None) -> str:
        name = (model_id or self.active_model).split("/")[-1]
        return name.replace("nemotron-", "Nemotron ")

    def _ordered_candidates(self, needs_vision: bool = False) -> List[str]:
        now = time.monotonic()
        candidates = self.config.model_candidates()
        if needs_vision:
            vl = [m for m in candidates if any(t in m.lower() for t in ("vl", "omni", "vision", "gpt-4o", "gemini", "claude"))]
            if "nvidia.com" in (self.config.base_url or "").lower() and VISION_FALLBACK_MODEL not in vl:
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
        max_tokens: int = 750,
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
            # Brief 10s cooldown only — never lock out live vision for 5 minutes!
            self._vision_image_cooldown_until = time.monotonic() + 10.0
            log.info("Vision image call failed across models; answering with live Windows OCR text.")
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

        if self.chat_memory.current is None:
            self._chat_session_id = self.chat_memory.start_session()
        turn_actions: List[str] = []

        def _cancelled() -> bool:
            return stop_event is not None and stop_event.is_set()

        now_str = datetime.now().strftime("%A, %d %B %Y, %I:%M %p")
        live_status = format_live_status(self.config, memory_turns=len(self.history) // 2, compact=True)
        persona = (
            BASE_PERSONA.format(
                model_info="Lumas Mark2",
                developer_name=self.config.developer_name,
                user_name=self.config.user_name,
                reply_language=self.config.reply_language,
            )
            + f"\nNOW: {now_str}\n{live_status}"
        )
        if self._last_github_repo:
            persona += f"\nLAST_REPO: {self._last_github_repo}"
        if self.config.custom_instructions.strip():
            persona += f"\nUSER CUSTOM INSTRUCTIONS:\n{self.config.custom_instructions.strip()}"
        if self.chat_actions:
            persona += (
                "\nACTIONS ALREADY DONE IN THIS CHAT (real tool results — do NOT repeat them or claim they were not done):\n"
                + "\n".join(self.chat_actions[-25:])
            )
        if not self.history and self.config.keep_memory:
            try:
                prev_chats = self.chat_memory.recent_summary()
            except Exception:
                prev_chats = ""
            if prev_chats:
                persona += (
                    "\nPREVIOUS SAVED CHATS (older voice chats in memory; recall them if the user asks):\n"
                    + prev_chats
                )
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
                self._note_action(turn_actions, "system_info", {}, obs, None)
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
                self._note_action(turn_actions, "get_weather", {"city": city_arg}, obs, None)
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
                self._note_action(turn_actions, "get_location", {}, obs, None)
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
                self._note_action(turn_actions, "get_system_stats", {}, obs, None)
                tools_executed_this_turn += 1
                screen_already_captured = True
                messages.append(
                    {
                        "role": "system",
                        "content": f"REAL LIVE HARDWARE STATS (use these exact values): {obs}",
                    }
                )
            elif _wants_live_screen(prompt):
                if on_action:
                    on_action("Looking at your live screen...")
                obs, img_url = pc.execute("see_screen", {})
                self._note_action(turn_actions, "see_screen", {}, obs, None)
                tools_executed_this_turn += 1
                screen_already_captured = True
                log.info("Live see_screen captured: %s", obs[:260])
                grounding = (
                    f"LIVE SCREEN RIGHT NOW:\n{obs}\n\n"
                    "Describe strictly what you actually see in the image and text above. "
                    "Do NOT guess or deny elements that are clearly visible in the screenshot."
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
                        self._note_action(turn_actions, fn_name, fn_args, last_obs, True)
                        self._remember_turn(prompt, reply, turn_actions)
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
        mutating_tools_run = 0
        gate_rejections = 0
        wants_action = _wants_ui_action(prompt)
        needs_tool_cmd = _needs_forced_tool(prompt)
        force_next_tool = use_tools and needs_tool_cmd and ((not screen_already_captured) or wants_action)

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
                if "<think>" in raw_content:
                    raw_content = raw_content.split("<think>", 1)[0].strip()

                # Lie-Detector Gate #1: Only block ungrounded action claims when the user actually requested an action!
                if (
                    pc is not None
                    and needs_tool_cmd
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
                                "You have NOT called a tool yet. Call the required real tool now "
                                "(see_screen, file_tool, save_screenshot, open_app, open_url, click_text, run_shell, etc.) "
                                "before claiming anything is done, saved, or visible."
                            ),
                        }
                    )
                    force_next_tool = True
                    continue

                # Refusal Gate #3: Never refuse to click buttons or type non-password text (like usernames)!
                if (
                    pc is not None
                    and wants_action
                    and mutating_tools_run == 0
                    and gate_rejections < 2
                    and _looks_like_ui_refusal(raw_content)
                ):
                    gate_rejections += 1
                    log.warning("Refusal gate blocked lazy UI handoff: %r", raw_content[:140])
                    if on_action:
                        on_action("Performing requested action...")
                    messages.append({"role": "assistant", "content": raw_content})
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Do NOT tell the user to do it themselves. Execute every requested non-password UI step NOW "
                                "(e.g. focus_window('Chrome'), click_text('Sign in'), wait/see_screen, then type_text the username). "
                                "Skip only actual passwords if you shouldn't type them."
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

                reply = clean_for_speech(raw_content)
                if not reply:
                    # Never emit a fake "Done!" when a model returned empty/thinking-only text!
                    log.warning("Model %s returned empty content (choice=%s); retrying without tools.", used_model, choice_mode)
                    try:
                        retry_msg, used_model = self._invoke_with_fallback(
                            self._strip_images(messages),
                            use_tools=False,
                            tool_choice="auto",
                            needs_vision=False,
                        )
                        retry_raw = re.sub(r"<think>[\s\S]*?</think>", "", (retry_msg.get("content") or "")).strip()
                        if "<think>" in retry_raw:
                            retry_raw = retry_raw.split("<think>", 1)[0].strip()
                        reply = clean_for_speech(retry_raw)
                    except Exception as exc:
                        log.warning("Empty-reply retry failed: %s", exc)
                if not reply:
                    reply = "Sorry, I got an empty response from the AI model just now. Could you say that again?"
                self._remember_turn(prompt, reply, turn_actions)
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
                if is_mutating:
                    mutating_tools_run += 1
                before_thumb, before_active = (
                    pc.capture_before_snapshot() if is_mutating else (None, "")
                )

                obs, img_data_url = pc.execute(fn_name, fn_args)
                if fn_name == "github_search":
                    m_repo = re.search(r"(?:Repo:\s*|github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", obs or "")
                    if m_repo:
                        self._last_github_repo = m_repo.group(1).rstrip(".,)")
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
                            "folder not found",
                            "file not found",
                            "unknown file action",
                            "no open",
                            "unknown action",
                            "action '",
                            "pyautogui is not installed",
                            "error:",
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

                self._note_action(
                    turn_actions,
                    fn_name,
                    fn_args,
                    obs,
                    (verified if is_mutating else None),
                )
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
            final_reply = "I couldn't finish all steps in one turn. Try asking one step at a time."
        self._remember_turn(prompt, final_reply, turn_actions)
        return final_reply, used_model

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
