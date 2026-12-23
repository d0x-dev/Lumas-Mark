"""Full Windows PC control, app lifecycle, window management, and screen vision for Lumas."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from lumas.extra_tools import (
    EXTRA_OPENAI_TOOLS,
    chat_history,
    clipboard_control,
    curl_request,
    file_tool,
    get_location,
    get_system_stats,
    get_weather,
    github_search,
    set_brightness,
    start_timer,
    web_lookup,
)

log = logging.getLogger(__name__)

try:
    import pyautogui

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.10
except Exception as exc:  # pragma: no cover
    pyautogui = None
    log.warning("pyautogui unavailable: %s", exc)

try:
    import pyperclip
except Exception:  # pragma: no cover
    pyperclip = None

try:
    from PIL import Image, ImageGrab
except Exception:  # pragma: no cover
    Image = None
    ImageGrab = None

try:
    import mss
except Exception:  # pragma: no cover
    mss = None

try:
    # Windows UI Automation (github.com/yinkaisheng/Python-UIAutomation-for-Windows)
    # gives real control names, types and bounds without OCR guessing.
    import uiautomation as uia

    if hasattr(uia, "SetGlobalSearchTimeout"):
        uia.SetGlobalSearchTimeout(0.8)
except Exception as exc:  # pragma: no cover
    uia = None
    log.warning("uiautomation unavailable: %s", exc)


COMMON_APPS: Dict[str, List[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "mspaint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "my computer": ["explorer.exe", "shell:MyComputerFolder"],
    "this pc": ["explorer.exe", "shell:MyComputerFolder"],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "powershell": ["powershell.exe"],
    "terminal": ["wt.exe", "powershell.exe"],
    "windows terminal": ["wt.exe", "powershell.exe"],
    "task manager": ["taskmgr.exe"],
    "control panel": ["control.exe"],
    "settings": ["ms-settings:"],
    "setting": ["ms-settings:"],
    "windows settings": ["ms-settings:"],
    "windows update": ["ms-settings:windowsupdate"],
    "update": ["ms-settings:windowsupdate"],
    "display settings": ["ms-settings:display"],
    "sound settings": ["ms-settings:sound"],
    "bluetooth": ["ms-settings:bluetooth"],
    "wifi": ["ms-settings:network-wifi"],
    "wi-fi": ["ms-settings:network-wifi"],
    "network settings": ["ms-settings:network"],
    "snipping tool": ["ms-screenclip:"],
    "screenshot tool": ["ms-screenclip:"],
    "camera": ["microsoft.windows.camera:"],
    "store": ["ms-windows-store:"],
    "microsoft store": ["ms-windows-store:"],
    "clock": ["ms-clock:"],
    "alarms": ["ms-clock:"],
    "photos": ["ms-photos:"],
    "chrome": ["chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "google chrome": ["chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "edge": ["msedge.exe"],
    "microsoft edge": ["msedge.exe"],
    "browser": ["chrome.exe", "msedge.exe"],
    "vscode": ["code.cmd", "code"],
    "vs code": ["code.cmd", "code"],
    "visual studio code": ["code.cmd", "code"],
    "code": ["code.cmd", "code"],
    "word": ["winword.exe"],
    "excel": ["excel.exe"],
    "powerpoint": ["powerpnt.exe"],
    "spotify": ["spotify:", "Spotify.exe"],
    "discord": ["discord:", "Discord.exe"],
    "telegram": ["tg:", "Telegram.exe"],
    "whatsapp": ["whatsapp:", "WhatsApp.exe"],
    "steam": ["steam://open/main", "steam.exe"],
    "vlc": ["vlc.exe"],
    "obs": ["obs64.exe"],
    "recycle bin": ["explorer.exe", "shell:RecycleBinFolder"],
}

# Friendly alias -> window title & process name hints for close/focus/restore
APP_MATCH_ALIASES: Dict[str, List[str]] = {
    "setting": ["settings", "systemsettings"],
    "settings": ["settings", "systemsettings"],
    "windows update": ["settings", "windows update", "systemsettings"],
    "telegram": ["unigram", "telegram"],
    "unigram": ["unigram", "telegram"],
    "chrome": ["google chrome", "chrome"],
    "google chrome": ["google chrome", "chrome"],
    "edge": ["microsoft edge", "msedge"],
    "browser": ["google chrome", "microsoft edge", "chrome", "msedge"],
    "calc": ["calculator", "calculatorapp"],
    "calculator": ["calculator", "calculatorapp"],
    "file explorer": ["file explorer", "explorer"],
    "explorer": ["file explorer", "explorer"],
    "files": ["file explorer", "explorer"],
    "vscode": ["visual studio code", "code"],
    "vs code": ["visual studio code", "code"],
    "notepad": ["notepad"],
    "paint": ["paint", "mspaint"],
    "photos": ["photos", "microsoft.photos"],
    "terminal": ["windows terminal", "powershell", "command prompt"],
    "cmd": ["command prompt", "cmd"],
    "task manager": ["task manager", "taskmgr"],
}

PROCESS_KILL_MAP: Dict[str, str] = {
    "settings": "SystemSettings.exe",
    "setting": "SystemSettings.exe",
    "windows settings": "SystemSettings.exe",
    "windows update": "SystemSettings.exe",
    "calculator": "CalculatorApp.exe",
    "calc": "CalculatorApp.exe",
    "notepad": "Notepad.exe",
    "paint": "mspaint.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "photos": "PhotosApp.exe",
    "task manager": "Taskmgr.exe",
    "spotify": "Spotify.exe",
    "discord": "Discord.exe",
    "telegram": "Telegram.exe",
    "unigram": "Unigram.exe",
    "vlc": "vlc.exe",
}

COMMON_SITES: Dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "reddit": "https://www.reddit.com",
    "chatgpt": "https://chatgpt.com",
    "netflix": "https://www.netflix.com",
    "instagram": "https://www.instagram.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "whatsapp web": "https://web.whatsapp.com",
    "spotify web": "https://open.spotify.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
}

KNOWN_FOLDERS: Dict[str, Path] = {
    "home": Path.home(),
    "desktop": Path.home() / "Desktop",
    "downloads": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "pictures": Path.home() / "Pictures",
    "music": Path.home() / "Music",
    "videos": Path.home() / "Videos",
}

DANGEROUS_PATTERNS = [
    r"\bformat\s+[a-z]:",
    r"\bdiskpart\b",
    r"\bbcdedit\b",
    r"\bcipher\s+/w",
    r"\bremove-item\b.*['\"]?[a-z]:\\?['\"]?\s*(-recurse|-r)\b",
    r"\bdel\s+/[sqf]+\s+[a-z]:\\$",
    r"\brmdir\s+/s\s+/q\s+[a-z]:\\$",
]

# Win32 constants
WM_CLOSE = 0x0010
SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_MINIMIZE = 6
SW_SHOW = 5
SW_MAXIMIZE = 3
SW_RESTORE = 9
VK_MENU = 0x12
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

user32 = ctypes.windll.user32 if os.name == "nt" else None
kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None

# Native OpenAI tool definitions for Nemotron (100% reliable function calling)
OPENAI_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open a Windows application (or restore & bring it to the front if it is already open or minimized). Supports desktop apps, Start Menu apps, Microsoft Store/UWP apps (e.g. Unigram, Calculator, Settings), and ms-settings URIs (e.g. 'ms-settings:windowsupdate').",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "App name, e.g. 'chrome', 'settings', 'windows update', 'unigram', 'calculator', 'notepad'."}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Close an open or minimized Windows application or window by name (e.g. 'settings', 'chrome', 'notepad', 'calculator', 'unigram', 'file explorer'). Pass 'active' to close the currently focused app.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "App or window title to close."}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focus_window",
            "description": "Restore a minimized or background Windows application window and bring it to the foreground.",
            "parameters": {
                "type": "object",
                "properties": {"title": {"type": "string", "description": "Window title or app name to restore/focus."}},
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "minimize_app",
            "description": "Minimize a specific open window by name, or pass empty string to minimize the current window.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Window title or app name (optional)."}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "maximize_app",
            "description": "Maximize/restore a specific open window by name, or pass empty string to maximize the current window.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Window title or app name (optional)."}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_windows",
            "description": "List all real open and minimized Windows applications on the desktop with their titles and state.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "see_screen",
            "description": "Capture the current live screen (screenshot + full OCR text with exact [x,y] pixel coordinates + open/minimized windows list). Call this whenever the user asks what is on screen or wants to click/tap something visually.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_text",
            "description": "Find visible text on the current screen and click its center. Uses Windows UI Automation control names first (exact buttons, links, tabs, fields), then Windows OCR as fallback. Lumas hides itself briefly so the click hits the real app underneath.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string", "description": "Exact short visible label to click, e.g. 'Check for updates', 'Guest mode', 'Review'."}},
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click",
            "description": "Click exact (x, y) pixel coordinates on the screen (Lumas hides itself briefly so the click hits the real app underneath). For Chrome profile cards, click the big circular avatar BELOW the top name label (e.g. y+90).",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "clicks": {"type": "integer"},
                },
                "required": ["x", "y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text into the currently focused field/application.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "Press a single keyboard key (e.g. 'enter', 'escape', 'space', 'tab', 'backspace').",
            "parameters": {
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "hotkey",
            "description": "Press a keyboard shortcut combination (e.g. ['ctrl', 't'], ['win', 'd'], ['alt', 'tab'], ['alt', 'f4']).",
            "parameters": {
                "type": "object",
                "properties": {"keys": {"type": "array", "items": {"type": "string"}}},
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll",
            "description": "Scroll the active window (negative scrolls down, positive scrolls up).",
            "parameters": {
                "type": "object",
                "properties": {"amount": {"type": "integer"}},
                "required": ["amount"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_url",
            "description": "ONLY use this when the user EXPLICITLY asks to open a website or browser tab visually in Chrome/browser! NEVER use this to look up info or answer questions (use silent `web_lookup` or `curl_request` instead).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Single URL or named site (e.g. 'github.com', 'youtube')."},
                    "urls": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Multiple URLs to open as separate tabs in one shot.",
                    },
                    "browser": {"type": "string", "description": "Optional: 'chrome', 'edge', or 'default'."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "ONLY use this when the user EXPLICITLY asks to search in Chrome/browser/YouTube visually! For finding info, facts, news, prices, or answers, ALWAYS use silent backend `web_lookup` or `curl_request` instead — never pop open the browser!",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "site": {"type": "string", "enum": ["google", "youtube"]},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_path",
            "description": "Open a folder, file, or Windows URI (supports 'downloads', 'desktop', 'documents', 'pictures', 'music', 'videos', full paths, and 'ms-settings:...').",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "media",
            "description": "Control media playback or system volume.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "enum": ["play_pause", "next", "prev", "volume_up", "volume_down", "mute"],
                    }
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_screenshot",
            "description": "Save a PNG screenshot of the current screen to the Desktop.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_info",
            "description": "Get live current date/time, battery percentage & charging status, screen resolution, and active window.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "power_control",
            "description": "Reboot/restart, shut down, sleep, lock Windows, or cancel a pending restart/shutdown. Uses a safe 5-second countdown for reboot/shutdown.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["reboot", "shutdown", "sleep", "lock", "cancel"],
                    }
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Execute a PowerShell command on Windows and return its output. Use for creating files/folders, checking processes/IP/disk space, or any advanced PC task.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    *EXTRA_OPENAI_TOOLS,
]


def get_screen_size() -> Tuple[int, int]:
    if user32:
        try:
            return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
        except Exception:
            pass
    if pyautogui:
        sz = pyautogui.size()
        return int(sz.width), int(sz.height)
    return 1920, 1080


def get_active_window_title() -> str:
    if not user32:
        return ""
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def _site_keyword_from_url(raw: str) -> str:
    """Return a short site word from a URL (amazon.com -> amazon, web.telegram.org -> telegram)."""
    s = (raw or "").strip()
    if not s:
        return ""
    if not re.match(r"^[a-z][a-z0-9+.-]*://", s, re.IGNORECASE):
        s = "https://" + s
    try:
        host = (urllib.parse.urlsplit(s).hostname or "").lower()
    except Exception:
        host = ""
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return ""
    labels = [p for p in host.split(".") if p]
    if len(labels) >= 3 and labels[-2] in {"co", "com", "org", "net", "gov", "ac"}:
        kw = labels[-3]
    elif len(labels) >= 2:
        kw = labels[-2]
    else:
        kw = labels[0] if labels else ""
    return kw if len(kw) >= 3 else ""


_UIA_CLICKABLE_TYPES = {
    "ButtonControl", "CheckBoxControl", "ComboBoxControl", "CustomControl", "DataItemControl",
    "EditControl", "HyperlinkControl", "ImageControl", "ListItemControl", "MenuItemControl",
    "RadioButtonControl", "SliderControl", "SpinnerControl", "SplitButtonControl", "TabItemControl",
    "TextControl", "ThumbControl", "TreeItemControl",
}


def _uia_find_text_control(target_text: str) -> Optional[Tuple[float, str, str, int, int]]:
    """Find a visible control by name with Windows UI Automation (breadth-first, capped).

    Returns (score, name, control_type, center_x, center_y) or None. Only searches
    the foreground window and stops after 700 controls or 1.5 seconds so it never
    stalls the assistant.
    """
    if uia is None or not user32:
        return None
    q = (target_text or "").strip().lower()
    if not q:
        return None
    q_core = re.sub(r"\s+(?:button|btn|link|tab|icon|option|menu|item|field|box)$", "", q).strip()
    q_compact = re.sub(r"[^a-z0-9]", "", q)
    q_words = [w for w in re.split(r"[^a-z0-9]+", q) if len(w) >= 3]
    try:
        hwnd = user32.GetForegroundWindow()
        root = uia.ControlFromHandle(hwnd) if hwnd else None
    except Exception:
        root = None
    if root is None:
        return None
    try:
        sw, sh = get_screen_size()
    except Exception:
        sw, sh = 1920, 1080
    max_area = sw * sh * 0.65
    deadline = time.monotonic() + 1.5
    queue: List[Tuple[Any, int]] = [(root, 0)]
    visited = 0
    best: Optional[Tuple[float, str, str, int, int]] = None
    while queue and visited < 700 and time.monotonic() < deadline:
        ctrl, depth = queue.pop(0)
        visited += 1
        if depth < 7:
            try:
                for child in ctrl.GetChildren():
                    queue.append((child, depth + 1))
            except Exception:
                pass
        if depth == 0:
            continue
        try:
            name = str(ctrl.Name or "").strip()
        except Exception:
            continue
        if not name:
            continue
        low = name.lower()
        score = 0.0
        if low == q or (q_core and low == q_core):
            score = 60.0
        elif q_core and (q_core in low or low in q_core):
            score = 40.0 + (10.0 * min(len(q_core), len(low)) / max(1, len(low)))
        elif q in low:
            score = 40.0 + (10.0 * len(q) / max(1, len(low)))
        elif q_compact and len(q_compact) >= 3:
            ncompact = re.sub(r"[^a-z0-9]", "", low)
            if ncompact and (q_compact in ncompact or (len(ncompact) >= 3 and ncompact in q_compact)):
                score = 35.0
        elif q_words and all(word in low for word in q_words):
            score = 30.0
        if score <= 0:
            continue
        try:
            ctype = ctrl.ControlTypeName
            if ctype not in _UIA_CLICKABLE_TYPES:
                continue
            if not bool(ctrl.IsEnabled):
                continue
            rect = ctrl.BoundingRectangle
            rect_w, rect_h = int(rect.width()), int(rect.height())
            if rect_w <= 0 or rect_h <= 0:
                continue
            if rect_w * rect_h > max_area:
                continue
            cx, cy = int(rect.xcenter()), int(rect.ycenter())
        except Exception:
            continue
        if cx < 0 or cy < 0 or cx >= sw or cy >= sh:
            continue
        if ctype in {
            "ButtonControl", "CheckBoxControl", "HyperlinkControl", "MenuItemControl",
            "RadioButtonControl", "SplitButtonControl", "TabItemControl", "ListItemControl",
            "TreeItemControl", "DataItemControl",
        }:
            score += 15.0
        if best is None or score > best[0]:
            best = (score, name, ctype, cx, cy)
            if score >= 75.0:
                break
    return best


def _is_window_cloaked(hwnd: int) -> bool:
    try:
        dwmapi = ctypes.windll.dwmapi
        cloaked = ctypes.c_int(0)
        hr = dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(hwnd), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _window_area(hwnd: int) -> int:
    try:
        rect = ctypes.wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
    except Exception:
        pass
    return 0


def _get_window_process_name(hwnd: int) -> str:
    """Return executable basename (lowercase, e.g. 'systemsettings.exe') for a window."""
    if not user32 or not kernel32:
        return ""
    try:
        pid = ctypes.wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = ctypes.wintypes.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return Path(buf.value).name.lower()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def _get_window_class(hwnd: int) -> str:
    if not user32:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value
    except Exception:
        return ""


def list_open_windows(include_minimized: bool = True, exclude_lumas: bool = True) -> List[Tuple[int, str]]:
    """Return (hwnd, title) for real desktop windows, INCLUDING minimized apps."""
    if not user32:
        return []
    results: List[Tuple[int, str]] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    skip_titles = {
        "Program Manager",
        "Default IME",
        "MSCTFIME UI",
        "Windows Input Experience",
        "Microsoft Text Input Application",
        "DDE Server Window",
        "Restore pages?",
    }

    def _callback(hwnd, lparam):
        try:
            h = int(hwnd)
            if not user32.IsWindowVisible(h):
                return True
            is_min = bool(user32.IsIconic(h))
            if not is_min and _is_window_cloaked(h):
                return True
            if is_min and not include_minimized:
                return True

            length = user32.GetWindowTextLengthW(h)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(h, buf, length + 1)
            title = buf.value.strip()
            if not title or title in skip_titles:
                return True
            if exclude_lumas and title == "Lumas AI Assistant":
                return True

            # Skip invisible tiny helper windows (unless minimized, since minimized rect is offscreen/tiny)
            if not is_min and _window_area(h) < 4000:
                return True

            results.append((h, title))
        except Exception:
            pass
        return True

    user32.EnumWindows(EnumWindowsProc(_callback), 0)
    return results


def _force_foreground(hwnd: int) -> bool:
    """Reliably restore a minimized window and bring it to front on Windows 10/11."""
    if not user32 or not kernel32:
        return False
    try:
        # Step 1: Un-minimize if iconic
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)

        # Step 2: Brief Alt key tap unlocks SetForegroundWindow from background processes
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)

        # Step 3: Attach thread input temporarily + raise
        fg_hwnd = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
        time.sleep(0.06)
        return user32.GetForegroundWindow() == hwnd or not user32.IsIconic(hwnd)
    except Exception as exc:
        log.debug("_force_foreground warning: %s", exc)
        return False


def _search_terms_for_app(query: str) -> List[str]:
    low = re.sub(r"\s+", " ", query.strip().lower()).strip()
    terms: List[str] = [low]
    if low in APP_MATCH_ALIASES:
        terms.extend(APP_MATCH_ALIASES[low])
    # Singular/plural helper ("setting" <-> "settings", "photo" <-> "photos")
    if low.endswith("s") and len(low) > 4:
        terms.append(low[:-1])
    elif len(low) > 3:
        terms.append(low + "s")
    for tok in low.split():
        if len(tok) >= 3 and tok not in terms:
            terms.append(tok)
        if tok in APP_MATCH_ALIASES:
            terms.extend(APP_MATCH_ALIASES[tok])
    # Deduplicate preserving order
    seen = set()
    return [t for t in terms if t and not (t in seen or seen.add(t))]


def _find_matching_windows(query: str) -> List[Tuple[int, str, str]]:
    """Return list of (hwnd, title, proc_name) matching query (minimized included!)."""
    terms = _search_terms_for_app(query)
    scored: List[Tuple[int, int, str, str]] = []
    for hwnd, title in list_open_windows(include_minimized=True, exclude_lumas=True):
        t_low = title.lower()
        proc = _get_window_process_name(hwnd)
        p_stem = proc.removesuffix(".exe")
        score = 0
        for idx, term in enumerate(terms):
            if term == t_low or term == p_stem:
                score = max(score, 100 - idx)
            elif term in t_low:
                score = max(score, 75 - idx)
            elif term in p_stem and len(term) >= 4:
                score = max(score, 60 - idx)
        if score > 0:
            # Strongly prefer the actual large main app window over tiny popups/dialogs
            area = _window_area(hwnd)
            area_bonus = 20 if area > 200000 else (8 if area > 50000 else 0)
            scored.append((score + area_bonus, area, hwnd, title, proc))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [(h, t, p) for _, _, h, t, p in scored]


def _find_start_menu_shortcut(query: str) -> Optional[Path]:
    q = query.lower().strip()
    roots = [
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("PROGRAMDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    exact: Optional[Path] = None
    partial: Optional[Path] = None
    for root in roots:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            stem = lnk.stem.lower()
            if stem == q:
                exact = lnk
                break
            if q in stem and partial is None:
                partial = lnk
        if exact:
            break
    return exact or partial


def _find_uwp_app_id(query: str) -> Optional[Tuple[str, str]]:
    tokens = [t for t in re.split(r"[\s,/-]+", query.strip()) if len(t) >= 2]
    if not tokens:
        tokens = [query.strip()]
    for candidate in [query.strip(), *sorted(tokens, key=len, reverse=True)]:
        safe_q = candidate.replace("'", "''")
        ps = (
            f"Get-StartApps | Where-Object {{ $_.Name -like '*{safe_q}*' }} "
            "| Select-Object -First 1 -Property Name,AppID | ConvertTo-Json -Compress"
        )
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            out = (res.stdout or "").strip()
            if out.startswith("{"):
                data = json.loads(out)
                if data.get("AppID"):
                    return str(data["Name"]), str(data["AppID"])
        except Exception:
            pass
    return None


def _get_battery_info() -> str:
    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_byte),
            ("BatteryFlag", ctypes.c_byte),
            ("BatteryLifePercent", ctypes.c_byte),
            ("SystemStatusFlag", ctypes.c_byte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    try:
        status = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            pct = int(status.BatteryLifePercent)
            plugged = "charging / plugged in" if status.ACLineStatus == 1 else "on battery"
            return f"{pct}% ({plugged})" if 0 <= pct <= 100 else "unavailable"
    except Exception:
        pass
    return "unavailable"


WINDOWS_OCR_PS = r"""
param([string]$ImgPath)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImgPath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $out = @()
    foreach ($line in $result.Lines) {
        $words = @($line.Words)
        if ($words.Count -gt 0) {
            $first = $words[0].BoundingRect
            $last = $words[$words.Count - 1].BoundingRect
            $cx = [int](($first.X + $last.X + $last.Width) / 2.0)
            $cy = [int](($first.Y + $last.Y + $last.Height) / 2.0)
            $out += [pscustomobject]@{ x = $cx; y = $cy; text = $line.Text }
        }
    }
    $out | ConvertTo-Json -Compress
} finally {
    $stream.Dispose()
}
"""


def run_windows_ocr(image: Any) -> List[Dict[str, Any]]:
    """Run built-in Windows 10/11 OCR locally with UTF-8 output; returns [{x, y, text}]."""
    if os.name != "nt" or image is None:
        return []
    tmp_img = None
    tmp_ps = None
    try:
        fd_i, tmp_img = tempfile.mkstemp(suffix=".png", prefix="lumas_ocr_")
        os.close(fd_i)
        image.save(tmp_img, format="PNG")

        fd_p, tmp_ps = tempfile.mkstemp(suffix=".ps1", prefix="lumas_ocr_")
        os.close(fd_p)
        Path(tmp_ps).write_text(WINDOWS_OCR_PS, encoding="utf-8")

        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", tmp_ps, "-ImgPath", tmp_img],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        raw = (res.stdout or "").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if isinstance(data, dict):
            return [data]
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict) and item.get("text")]
        return []
    except Exception as exc:
        log.debug("Windows OCR failed: %s", exc)
        return []
    finally:
        for p in (tmp_img, tmp_ps):
            if p:
                try:
                    os.remove(p)
                except Exception:
                    pass


def _normalize_key_name(key: str) -> str:
    k = key.strip().lower()
    mapping = {
        "control": "ctrl",
        "windows": "win",
        "super": "win",
        "meta": "win",
        "command": "win",
        "return": "enter",
        "esc": "escape",
        "del": "delete",
        "pgup": "pageup",
        "pgdn": "pagedown",
        "volup": "volumeup",
        "voldown": "volumedown",
        "playpause": "playpause",
        "spacebar": "space",
    }
    return mapping.get(k, k)


def _capture_quick_thumbnail(img: Any) -> Any:
    """Tiny grayscale array signature for fast before/after screen-change verification."""
    try:
        import numpy as np

        small = img.convert("L").resize((160, 90))
        return np.asarray(small, dtype=np.float32)
    except Exception:
        return None


def _screen_diff_percent(before: Any, after: Any) -> float:
    """Return % of pixels (0..100) that visibly changed between two screen frames."""
    try:
        import numpy as np

        if before is None or after is None:
            return 0.0
        delta = np.abs(after - before)
        changed = float(np.mean(delta > 12.0)) * 100.0
        return changed
    except Exception:
        return 0.0


def build_system_prompt(persona: str) -> str:
    w, h = get_screen_size()
    return (
        f"{persona}\n"
        f"Screen: {w}x{h}. Use tools for PC actions, live screen checks, saving files, web/GitHub/weather info, and voice/settings. "
        "Complete requested non-password UI steps (click/type usernames); skip actual passwords. Open a browser only when asked."
    )


class PCController:
    """Executes real Win32 window control, app launch/close, input automation, and vision."""

    def __init__(
        self,
        hide_ui_callback: Optional[Callable[[], None]] = None,
        show_ui_callback: Optional[Callable[[], None]] = None,
        on_timer_done: Optional[Callable[[str], None]] = None,
        config: Any = None,
        on_voice_change: Optional[Callable[[str], str]] = None,
        on_setting_change: Optional[Callable[[str, str], str]] = None,
    ) -> None:
        self._hide_ui = hide_ui_callback
        self._show_ui = show_ui_callback
        self._on_timer_done = on_timer_done
        self.config = config
        self._on_voice_change = on_voice_change
        self._on_setting_change = on_setting_change

    def _run_with_hidden_ui(self, fn: Callable[[], Any]) -> Any:
        if self._hide_ui:
            try:
                self._hide_ui()
                time.sleep(0.15)
            except Exception:
                pass
        try:
            return fn()
        finally:
            if self._show_ui:
                try:
                    self._show_ui()
                except Exception:
                    pass

    def capture_screen_image(self, hide_lumas: bool = True) -> Any:
        def _grab():
            if mss is not None and Image is not None:
                with mss.mss() as sct:
                    monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                    raw = sct.grab(monitor)
                    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            if ImageGrab is not None:
                return ImageGrab.grab().convert("RGB")
            raise RuntimeError("No screenshot backend available.")

        return self._run_with_hidden_ui(_grab) if hide_lumas else _grab()

    def capture_screen_data_url(self, max_width: int = 1440, quality: int = 82) -> Tuple[str, int, int, Any]:
        img = self.capture_screen_image(hide_lumas=True)
        orig_w, orig_h = img.size
        scaled = img
        if orig_w > max_width:
            new_h = int(orig_h * (max_width / orig_w))
            scaled = img.resize((max_width, new_h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        scaled.save(buf, format="JPEG", quality=quality, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}", orig_w, orig_h, img

    def verify_action(
        self,
        action: str,
        args: Dict[str, Any],
        before_thumb: Any = None,
        before_active: str = "",
        timeout_s: float = 2.5,
    ) -> Tuple[bool, str]:
        """Ground-truth check verifying whether the requested PC action ACTUALLY completed."""
        act = (action or "").strip().lower()
        args = args or {}

        # Read-only tools are immediately verified once they return data
        if act in {
            "see_screen", "list_windows", "system_info",
            "get_location", "get_weather", "get_system_stats", "web_lookup",
            "github_search", "curl_request", "identify_song", "chat_history",
            "get_live_status", "list_voices", "set_voice", "set_setting",
        }:
            return True, "Live info read."

        if act == "open_app":
            name = str(args.get("name", "")).strip()
            low = name.lower()
            if low.startswith(("ms-", "steam://")):
                time.sleep(0.9)
                matches = _find_matching_windows("settings") if low.startswith("ms-settings") else list_open_windows(include_minimized=False)
                if matches:
                    return True, f"Verified: '{name}' window is open and visible."
                return False, f"Window for '{name}' did not appear yet."

            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                matches = _find_matching_windows(name)
                if matches:
                    hwnd, title, _ = matches[0]
                    if user32 and user32.IsIconic(hwnd):
                        _force_foreground(hwnd)
                        time.sleep(0.25)
                    if user32 and not user32.IsIconic(hwnd):
                        return True, f"Verified: '{title}' is open and visible on screen."
                time.sleep(0.28)
            return False, f"Could not verify any visible window for '{name}'."

        if act == "close_app":
            name = str(args.get("name", "")).strip()
            low = name.lower()
            if low in {"all", "everything", "all windows", "all apps", "all open windows", "all opened windows"}:
                time.sleep(0.5)
                remaining = [
                    t for _, t in list_open_windows(include_minimized=True, exclude_lumas=True)
                    if "antigravity" not in t.lower() and "ai assistant with wake" not in t.lower()
                ]
                if not remaining:
                    return True, "Verified: all other open windows are completely closed."
                return False, f"Still open ({len(remaining)}): {', '.join(remaining[:5])}."
            if low in {"", "this", "active", "current", "window", "current window", "this window"}:
                time.sleep(0.45)
                new_active = get_active_window_title()
                if new_active != before_active:
                    return True, f"Verified: closed previous window '{before_active}'."
                return False, f"Window '{before_active}' appears to still be active."

            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                remaining = _find_matching_windows(name)
                if not remaining:
                    return True, f"Verified: '{name}' is completely closed (0 matching windows)."
                time.sleep(0.28)
            titles = ", ".join(t for _, t, _ in _find_matching_windows(name)[:3])
            return False, f"'{name}' is STILL open ({titles}). Needs force close or retry."

        if act == "minimize_app":
            name = str(args.get("name", "")).strip()
            time.sleep(0.35)
            if not name or name.lower() in {"this", "current", "active", "window"}:
                cur = get_active_window_title()
                if cur != before_active:
                    return True, f"Verified: minimized '{before_active}'."
                return False, f"'{before_active}' still appears active/visible."
            matches = _find_matching_windows(name)
            if not matches:
                return False, f"Could not find '{name}' to verify minimization."
            hwnd, title, _ = matches[0]
            if user32 and user32.IsIconic(hwnd):
                return True, f"Verified: '{title}' is minimized."
            # Try one more Win32 minimize before reporting failure
            if user32:
                user32.ShowWindow(hwnd, SW_MINIMIZE)
                time.sleep(0.3)
                if user32.IsIconic(hwnd):
                    return True, f"Verified: '{title}' is minimized."
            return False, f"'{title}' is NOT minimized yet."

        if act == "maximize_app":
            name = str(args.get("name", "")).strip()
            time.sleep(0.35)
            matches = _find_matching_windows(name) if name else []
            if not matches and user32:
                wins = list_open_windows(include_minimized=False, exclude_lumas=True)
                if wins:
                    matches = [(wins[0][0], wins[0][1], "")]
            if not matches:
                return False, f"Could not find '{name or 'active window'}' to verify maximize."
            hwnd, title, _ = matches[0]
            if user32 and user32.IsZoomed(hwnd):
                return True, f"Verified: '{title}' is maximized."
            if user32:
                user32.ShowWindow(hwnd, SW_MAXIMIZE)
                time.sleep(0.3)
                if user32.IsZoomed(hwnd):
                    return True, f"Verified: '{title}' is maximized."
            return False, f"'{title}' is NOT maximized yet."

        if act == "focus_window":
            title_q = str(args.get("title", "")).strip()
            deadline = time.monotonic() + 1.8
            while time.monotonic() < deadline:
                matches = _find_matching_windows(title_q)
                if matches:
                    hwnd, title, _ = matches[0]
                    is_min = bool(user32.IsIconic(hwnd)) if user32 else False
                    if not is_min:
                        return True, f"Verified: '{title}' is restored and visible on screen."
                    _force_foreground(hwnd)
                time.sleep(0.25)
            return False, f"Could not verify '{title_q}' is restored and visible."

        if act in {"click", "click_text", "type_text", "press_key", "hotkey"}:
            time.sleep(0.45)
            after_active = get_active_window_title()
            if after_active != before_active and before_active != "":
                return True, f"Verified: screen focus changed to '{after_active}'."
            try:
                after_img = self.capture_screen_image(hide_lumas=True)
                after_thumb = _capture_quick_thumbnail(after_img)
                diff_pct = _screen_diff_percent(before_thumb, after_thumb)
                if diff_pct >= 0.35:
                    return True, f"Verified: screen visibly updated ({diff_pct:.1f}% changed). Active window: '{after_active}'."
                return False, f"No visible change on screen after {act} ({diff_pct:.2f}% changed). Active window: '{after_active}'. The target may have missed or not responded."
            except Exception as exc:
                return False, f"Could not visually verify {act}: {exc}"

        if act == "save_screenshot":
            fname = str(args.get("name", "")).strip()
            desk = KNOWN_FOLDERS["desktop"]
            if fname:
                if not fname.lower().endswith((".png", ".jpg", ".jpeg")):
                    fname += ".png"
                p = desk / fname
                if p.exists() and p.stat().st_size > 1000:
                    return True, f"Verified: saved {p} ({p.stat().st_size // 1024} KB)."
                return False, f"Screenshot file {p} was not found or empty."
            now = time.time()
            recent = sorted(
                (p for p in desk.glob("lumas_screenshot_*.png") if now - p.stat().st_mtime <= 12.0),
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )
            if recent and recent[0].stat().st_size > 1000:
                return True, f"Verified: saved {recent[0]} ({recent[0].stat().st_size // 1024} KB)."
            return False, f"No new screenshot file found on Desktop ({desk})."

        if act == "file_tool":
            faction = str(args.get("action", "list")).strip().lower()
            raw_path = str(args.get("path", "")).strip()
            if faction in {"list", "read", "find"}:
                return True, "File info read."
            if faction in {"write", "append", "create", "save"}:
                from lumas.extra_tools import _resolve_path
                target = _resolve_path(raw_path)
                if not target.exists() or not target.is_file():
                    return False, f"File was NOT saved to disk: {target}"
                sz = target.stat().st_size
                if str(args.get("content", "")) and sz == 0:
                    return False, f"File saved empty (0 bytes): {target}"
                return True, f"Verified: saved {target} ({sz} bytes)."
            return True, f"File action '{faction}' executed."

        if act in {"open_url", "web_search"}:
            expected: List[str] = []
            if act == "open_url":
                raw_urls = args.get("urls")
                if isinstance(raw_urls, list):
                    url_items = [str(u) for u in raw_urls if str(u).strip()]
                elif raw_urls:
                    url_items = [str(raw_urls)]
                else:
                    url_items = [str(args.get("url", ""))]
                for u in url_items:
                    kw = _site_keyword_from_url(u)
                    if kw and kw not in expected:
                        expected.append(kw)
            else:
                site = str(args.get("site", "google")).lower()
                expected = ["youtube" if "youtube" in site else "google"]
            time.sleep(0.7)
            deadline = time.monotonic() + 2.6
            browsers: List[Tuple[int, str, str]] = []
            while True:
                browsers = _find_matching_windows("chrome") + _find_matching_windows("edge")
                if browsers:
                    # Drop the browser-name suffix ("... - Google Chrome") so the site word
                    # "google" never matches the browser's own name by accident.
                    clean_titles = [
                        re.sub(
                            r"\s+-\s+(?:google chrome|microsoft\s*edge|mozilla firefox|brave|opera).*$",
                            "",
                            title,
                            flags=re.IGNORECASE,
                        )
                        for _, title, _ in browsers
                    ]
                    titles = " | ".join(clean_titles).lower()
                    if not expected:
                        return True, f"Verified: browser window '{browsers[0][1]}' is open."
                    matched = [kw for kw in expected if kw in titles]
                    if matched:
                        if len(expected) > 1:
                            return True, (
                                f"Verified: browser window '{browsers[0][1]}' is open with requested site "
                                f"'{matched[0]}' visible ({len(expected)} tabs requested)."
                            )
                        return True, f"Verified: browser window '{browsers[0][1]}' is open."
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.3)
            if browsers:
                return False, (
                    f"Browser window '{browsers[0][1]}' is open, but the requested site "
                    f"({', '.join(expected)}) did not appear in its title yet."
                )
            return False, "No browser window appeared yet."

        if act == "open_path":
            raw = str(args.get("path", "")).strip()
            low = raw.lower()
            if low.startswith("ms-settings"):
                time.sleep(0.8)
                return (bool(_find_matching_windows("settings")), "Checked Settings window.")
            target = KNOWN_FOLDERS.get(low) or Path(os.path.expandvars(os.path.expanduser(raw)))
            if not target.exists():
                return False, f"Path does not exist: {target}"
            return True, f"Verified: opened existing path '{target}'."

        if act == "run_shell":
            return True, "Command output returned — inspect output to verify task succeeded."

        return True, f"Action '{act}' executed."

    def capture_before_snapshot(self) -> Tuple[Any, str]:
        """Take lightweight thumbnail + active window title before mutating UI actions."""
        active = get_active_window_title()
        try:
            img = self.capture_screen_image(hide_lumas=True)
            return _capture_quick_thumbnail(img), active
        except Exception:
            return None, active

    def describe_action(self, action: str, args: Dict[str, Any]) -> str:
        labels = {
            "see_screen": "Looking at your screen...",
            "click_text": f"Clicking '{args.get('text', '')}'...",
            "open_app": f"Opening {args.get('name', 'app')}...",
            "close_app": f"Closing {args.get('name', 'app')}...",
            "minimize_app": f"Minimizing {args.get('name') or 'window'}...",
            "maximize_app": f"Maximizing {args.get('name') or 'window'}...",
            "open_url": f"Opening {args.get('url', 'website')}...",
            "web_search": f"Searching for {args.get('query', '')}...",
            "open_path": f"Opening {args.get('path', 'folder')}...",
            "list_windows": "Checking open windows...",
            "focus_window": f"Switching to {args.get('title', 'window')}...",
            "click": "Clicking on screen...",
            "move_mouse": "Moving mouse...",
            "scroll": "Scrolling...",
            "type_text": "Typing...",
            "press_key": f"Pressing {args.get('key', 'key')}...",
            "hotkey": "Pressing shortcut...",
            "media": f"Media: {args.get('command', '')}...",
            "save_screenshot": "Saving screenshot...",
            "system_info": "Checking system info...",
            "run_shell": "Running command...",
            "power_control": f"Power: {args.get('action', '')}...",
            "get_location": "Checking your location...",
            "get_weather": f"Checking weather{' for ' + str(args.get('city')) if args.get('city') else ''}...",
            "get_system_stats": "Checking PC stats...",
            "set_brightness": f"Setting brightness to {args.get('level', '')}%...",
            "clipboard": "Accessing clipboard...",
            "web_lookup": f"Looking up {args.get('query', '')}...",
            "github_search": f"Searching GitHub for {args.get('repo') or args.get('query', '')}...",
            "curl_request": f"Fetching {args.get('url', 'data')}...",
            "file_tool": f"File: {args.get('action', '')} {args.get('path', '')}...",
            "set_timer": f"Setting {args.get('label', 'timer')}...",
            "identify_song": "Listening to the song (Shazam)...",
            "chat_history": "Checking saved chats...",
            "get_live_status": "Checking live settings...",
            "list_voices": "Listing available voices...",
            "set_voice": f"Switching voice to {args.get('voice', '')}...",
            "set_setting": f"Updating {args.get('key', 'setting')}...",
        }
        return labels.get(action, f"Running {action}...")

    def execute(self, action: str, args: Dict[str, Any]) -> Tuple[str, Optional[str]]:
        act = (action or "").strip().lower()
        args = args or {}
        if self.config is not None:
            if act in {"open_app", "close_app", "minimize_app", "maximize_app", "focus_window", "click", "click_text", "type_text", "press_key", "hotkey", "scroll", "move_mouse"} and not getattr(self.config, "enable_pc_control", True):
                return f"Action '{act}' is disabled in Lumas Mark Settings -> Permissions.", None
            if act == "see_screen" and not getattr(self.config, "enable_screen_ocr", True):
                return "Screen reading & OCR is disabled in Lumas Mark Settings -> Permissions.", None
            if act == "run_shell" and not getattr(self.config, "enable_shell", True):
                return "Shell / PowerShell execution is disabled in Lumas Mark Settings -> Permissions.", None
            if act == "power_control" and not getattr(self.config, "enable_power_control", True):
                return "Power control (reboot/shutdown/sleep/lock) is disabled in Lumas Mark Settings -> Permissions.", None
            if act == "file_tool" and not getattr(self.config, "enable_file_tools", True):
                return "File tools are disabled in Lumas Mark Settings -> Permissions.", None
            if act in {"web_lookup", "github_search", "curl_request"} and not getattr(self.config, "enable_web_tools", True):
                return "Silent web / API tools are disabled in Lumas Mark Settings -> Permissions.", None
            if act == "identify_song" and not getattr(self.config, "enable_song_recognition", True):
                return "Song recognition (Shazam) is disabled in Lumas Mark Settings -> Music Recognition.", None
        try:
            if act == "see_screen":
                data_url, w, h, pil_img = self.capture_screen_data_url()
                active = get_active_window_title()
                wins = []
                for hwnd, title in list_open_windows(include_minimized=True)[:15]:
                    tag = " (minimized)" if user32 and user32.IsIconic(hwnd) else ""
                    wins.append(f"{title}{tag}")
                ocr_lines = run_windows_ocr(pil_img)
                ocr_text = "\n".join(
                    f"[{item.get('x', 0)},{item.get('y', 0)}] {item.get('text', '')}"
                    for item in ocr_lines[:220]
                )
                obs = (
                    f"Captured live screenshot ({w}x{h}). "
                    f"Active window: {active or 'unknown'}. "
                    f"Open windows: {', '.join(wins) if wins else 'none'}."
                )
                if ocr_text:
                    obs += f"\nVisible on-screen text ({len(ocr_lines)} lines) with [x,y] centers:\n{ocr_text[:9000]}"
                else:
                    obs += "\nVisible on-screen text: (OCR returned 0 lines — rely on the live screenshot image)."
                return obs, data_url

            if act == "open_app":
                return self._open_app(str(args.get("name", ""))), None

            if act == "close_app":
                return self._close_app(str(args.get("name", ""))), None

            if act == "minimize_app":
                return self._minimize_app(str(args.get("name", ""))), None

            if act == "maximize_app":
                return self._maximize_app(str(args.get("name", ""))), None

            if act == "focus_window":
                return self._focus_window(str(args.get("title", ""))), None

            if act == "list_windows":
                wins = []
                for hwnd, title in list_open_windows(include_minimized=True):
                    tag = " [minimized]" if user32 and user32.IsIconic(hwnd) else ""
                    wins.append(f"{title}{tag}")
                active = get_active_window_title()
                if not wins:
                    return "No visible desktop windows found.", None
                return f"Active: {active}. Windows: " + " | ".join(wins[:20]), None

            if act == "click_text":
                return self._click_text(str(args.get("text", ""))), None

            if act == "click":
                return self._click(
                    args.get("x"),
                    args.get("y"),
                    str(args.get("button", "left")),
                    int(args.get("clicks", 1)),
                ), None

            if act == "move_mouse":
                if not pyautogui:
                    return "pyautogui is not installed.", None
                x, y = int(args["x"]), int(args["y"])
                pyautogui.moveTo(x, y, duration=0.2)
                return f"Moved mouse to ({x}, {y}).", None

            if act == "scroll":
                if not pyautogui:
                    return "pyautogui is not installed.", None
                amt = int(args.get("amount", -5))
                pyautogui.scroll(amt * 100)
                return f"Scrolled {'up' if amt > 0 else 'down'} ({amt}).", None

            if act == "type_text":
                return self._type_text(
                    str(args.get("text", "")), bool(args.get("press_enter", False))
                ), None

            if act == "press_key":
                if not pyautogui:
                    return "pyautogui is not installed.", None
                key = _normalize_key_name(str(args.get("key", "")))
                pyautogui.press(key)
                return f"Pressed key '{key}'.", None

            if act == "hotkey":
                if not pyautogui:
                    return "pyautogui is not installed.", None
                raw_keys = args.get("keys", [])
                if isinstance(raw_keys, str):
                    keys = [_normalize_key_name(k) for k in re.split(r"[+\s]+", raw_keys) if k]
                else:
                    keys = [_normalize_key_name(str(k)) for k in raw_keys if k]
                if not keys:
                    return "No keys provided.", None
                pyautogui.hotkey(*keys)
                return f"Pressed shortcut {'+'.join(keys)}.", None

            if act == "open_url":
                raw_urls = args.get("urls")
                if not raw_urls:
                    single = str(args.get("url", "")).strip()
                    raw_urls = [single] if single else []
                elif isinstance(raw_urls, str):
                    raw_urls = [raw_urls]
                return self._open_urls(
                    [str(u) for u in raw_urls if str(u).strip()],
                    browser=str(args.get("browser", "chrome")),
                ), None

            if act == "web_search":
                return self._web_search(
                    str(args.get("query", "")), str(args.get("site", "google"))
                ), None

            if act == "open_path":
                return self._open_path(str(args.get("path", ""))), None

            if act == "media":
                return self._media(str(args.get("command", ""))), None

            if act == "save_screenshot":
                return self._save_screenshot(str(args.get("name", ""))), None

            if act == "system_info":
                w, h = get_screen_size()
                now = datetime.now().strftime("%A, %B %d, %Y %I:%M %p")
                bat = _get_battery_info()
                active = get_active_window_title()
                return (
                    f"Time: {now}. Screen: {w}x{h}. Battery: {bat}. "
                    f"Active window: {active or 'none'}."
                ), None

            if act == "power_control":
                return self._power_control(str(args.get("action", ""))), None

            if act == "get_location":
                return get_location(), None

            if act == "get_weather":
                return get_weather(str(args.get("city", ""))), None

            if act == "get_system_stats":
                return get_system_stats(), None

            if act == "set_brightness":
                return set_brightness(int(args.get("level", 70))), None

            if act == "clipboard":
                return clipboard_control(str(args.get("action", "get")), str(args.get("text", ""))), None

            if act == "web_lookup":
                return web_lookup(str(args.get("query", ""))), None

            if act == "github_search":
                return github_search(
                    str(args.get("query", "")),
                    str(args.get("repo", "")),
                ), None

            if act == "curl_request":
                return curl_request(
                    str(args.get("url", "")),
                    str(args.get("method", "GET")),
                    str(args.get("headers", "")),
                    str(args.get("body", "")),
                ), None

            if act == "file_tool":
                return file_tool(
                    str(args.get("action", "list")),
                    str(args.get("path", "desktop")),
                    str(args.get("content", "")),
                ), None

            if act == "chat_history":
                return chat_history(
                    str(args.get("query", "")),
                    int(args.get("limit", 5) or 5),
                ), None

            if act == "set_timer":
                return start_timer(
                    int(args.get("seconds", 60)),
                    str(args.get("label", "Timer")),
                    on_done=self._on_timer_done,
                ), None

            if act == "identify_song":
                from lumas.music_recognizer import recognize_song_live
                pref = str(getattr(self.config, "audio_input_device", "auto")) if self.config else "auto"
                dur = float(getattr(self.config, "music_capture_seconds", 5.5)) if self.config else 5.5
                res = recognize_song_live(device_preference=pref, first_duration_s=dur)
                return res.format_card(), None

            if act == "get_live_status":
                from lumas.config import format_live_status
                if self.config is None:
                    return "Config not attached.", None
                return format_live_status(self.config), None

            if act == "list_voices":
                from lumas.config import VOICE_PACKS, custom_voice_method_badge, get_voice_display
                cur_id = str(getattr(self.config, "voice", "")) if self.config else ""
                cur_name, cur_label, _isc = get_voice_display(self.config, cur_id)
                lines = [f"CURRENTLY ACTIVE VOICE: {cur_label} ({cur_id})", f"ALL {len(VOICE_PACKS)} BUILT-IN VOICES:"]
                for k, info in VOICE_PACKS.items():
                    mark = " [ACTIVE]" if info["id"] == cur_id else ""
                    lines.append(f"- {k}: {info['label']}{mark}")
                customs = [
                    cv for cv in (getattr(self.config, "custom_voices", []) or [])
                    if isinstance(cv, dict) and cv.get("enabled", True) and cv.get("id")
                ]
                if customs:
                    lines.append(f"CUSTOM VOICE MODELS ({len(customs)}):")
                    for cv in customs:
                        fid = f"custom:{cv['id']}"
                        mark = " [ACTIVE]" if fid == cur_id else ""
                        lines.append(f"- {fid}: {cv.get('name')} ({custom_voice_method_badge(str(cv.get('method') or ''))}){mark}")
                return "\n".join(lines), None

            if act == "set_voice":
                target = str(args.get("voice", "")).strip()
                if not target:
                    return "No voice name provided.", None
                if self._on_voice_change is not None:
                    return self._on_voice_change(target), None
                from lumas.config import VOICE_PACKS, get_custom_voice_by_id, resolve_voice_key_from_text
                key = resolve_voice_key_from_text(
                    target,
                    getattr(self.config, "voice", ""),
                    getattr(self.config, "custom_voices", None),
                )
                if not key or self.config is None:
                    return f"Could not find a voice matching '{target}'.", None
                if key.startswith("custom:"):
                    cv = get_custom_voice_by_id(self.config, key)
                    if not cv:
                        return f"Custom voice '{target}' not found.", None
                    self.config.voice = key
                    self.config.save_settings()
                    return f"Switched voice to custom model {cv.get('name')}.", None
                info = VOICE_PACKS[key]
                self.config.voice = info["id"]
                self.config.voice_rate = info["rate"]
                self.config.voice_pitch = info["pitch"]
                self.config.save_settings()
                return f"Switched voice to {info['label']} ({info['id']}).", None

            if act == "set_setting":
                k = str(args.get("key", "")).strip()
                v = str(args.get("value", "")).strip()
                if self._on_setting_change is not None:
                    return self._on_setting_change(k, v), None
                return "Settings handler not attached.", None

            if act == "run_shell":
                return self._run_shell(str(args.get("command", ""))), None

            return f"Unknown action: {action}", None
        except Exception as exc:
            log.exception("PC control action %s failed: %s", action, exc)
            return f"Action '{action}' failed: {exc}", None

    def _open_app(self, name: str) -> str:
        raw = name.strip()
        if not raw:
            return "No application name given."
        low = re.sub(r"\s+", " ", raw.lower()).strip()

        # 0. Support direct Windows URIs (e.g. "ms-settings:windowsupdate")
        if re.match(r"^[a-z][a-z0-9+.-]*:", low) and not re.match(r"^[a-z]:\\", low):
            os.startfile(raw)  # type: ignore[attr-defined]
            return f"Opened {raw}."

        # 1. If already open OR minimized, restore & bring it right to the front!
        matches = _find_matching_windows(raw)
        if matches and low not in {"windows update", "display settings", "sound settings", "bluetooth", "wifi"}:
            hwnd, title, _ = matches[0]
            _force_foreground(hwnd)
            return f"Restored and focused '{title}'."

        # 2. Known common apps / URIs
        lookup_keys = [low, *reversed(low.split())]
        for key in lookup_keys:
            if key in COMMON_APPS:
                for candidate in COMMON_APPS[key]:
                    if candidate.endswith(":") or "://" in candidate or candidate.startswith("shell:") or candidate.startswith("ms-"):
                        try:
                            os.startfile(candidate)  # type: ignore[attr-defined]
                            return f"Opened {raw}."
                        except Exception:
                            continue
                    exe = candidate if os.path.isabs(candidate) else shutil.which(candidate)
                    if exe and os.path.exists(exe):
                        subprocess.Popen([exe], close_fds=True)
                        return f"Opened {raw}."
                target = COMMON_APPS[key][0]
                if not target.endswith(":"):
                    subprocess.Popen(f'start "" "{target}"', shell=True)
                    return f"Opened {raw}."

        # 3. Popular website name
        for key in lookup_keys:
            if key in COMMON_SITES:
                webbrowser.open(COMMON_SITES[key])
                return f"Opened {key} in browser."

        # 4. Microsoft Store / UWP Start Apps (best for Unigram, Calculator, etc.)
        uwp = _find_uwp_app_id(raw)
        if uwp:
            app_name, app_id = uwp
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], close_fds=True)
            time.sleep(0.35)
            self._focus_window(app_name)
            return f"Opened {app_name}."

        # 5. Executable on PATH
        found = shutil.which(raw) or shutil.which(raw + ".exe")
        if found:
            subprocess.Popen([found], close_fds=True)
            return f"Opened {raw}."

        # 6. Start Menu shortcut (.lnk)
        shortcut = _find_start_menu_shortcut(raw)
        if shortcut:
            os.startfile(str(shortcut))  # type: ignore[attr-defined]
            return f"Opened {shortcut.stem}."

        # 7. Last resort: Windows shell start
        subprocess.Popen(f'start "" "{raw}"', shell=True)
        return f"Tried launching {raw}."

    def _close_app(self, name: str) -> str:
        raw = name.strip()
        low = raw.lower()
        if not user32:
            return "Window control unavailable."

        # Close ALL open user windows (keeps Lumas & Antigravity safe unless specifically targeted)
        if low in {"all", "everything", "all windows", "all apps", "all open windows", "all opened windows"}:
            wins = list_open_windows(include_minimized=True, exclude_lumas=True)
            targets = [
                (h, t) for h, t in wins
                if "antigravity" not in t.lower() and "ai assistant with wake" not in t.lower()
            ]
            if not targets:
                return "No other open windows found to close."
            closed_names: List[str] = []
            for hwnd, title in targets:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                closed_names.append(title)
            time.sleep(0.55)
            # Force-close any stubborn remaining windows (except explorer.exe / python / antigravity)
            for hwnd, title in list_open_windows(include_minimized=True, exclude_lumas=True):
                if hwnd in {h for h, _ in targets}:
                    proc = _get_window_process_name(hwnd)
                    if proc and proc not in {"explorer.exe", "applicationframehost.exe", "python.exe", "pythonw.exe"}:
                        subprocess.run(
                            ["taskkill", "/F", "/IM", proc],
                            capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                        )
            return f"Closed {len(closed_names)} windows: {', '.join(closed_names[:8])}."

        # Close currently active non-Lumas window
        if low in {"", "this", "active", "current", "window", "current window", "this window"}:
            wins = list_open_windows(include_minimized=False, exclude_lumas=True)
            if not wins:
                return "No active window found to close."
            hwnd, title = wins[0]
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            return f"Closed '{title}'."

        closed_titles: List[str] = []
        matches = _find_matching_windows(raw)
        for hwnd, title, proc in matches:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            closed_titles.append(title)

        if closed_titles:
            time.sleep(0.45)
            # Check if any matching window stubbornly stayed alive (common for UWP Settings/Calculator)
            still_open = _find_matching_windows(raw)
            if not still_open:
                return f"Closed {', '.join(dict.fromkeys(closed_titles))}."
            # Fallback to taskkill for stubborn process
            kill_exe = None
            for term in _search_terms_for_app(raw):
                if term in PROCESS_KILL_MAP:
                    kill_exe = PROCESS_KILL_MAP[term]
                    break
            if not kill_exe:
                # Use the actual exe name from the stubborn window (avoid killing explorer.exe!)
                for _, _, proc in still_open:
                    if proc and proc not in {"explorer.exe", "applicationframehost.exe", "python.exe", "pythonw.exe"}:
                        kill_exe = proc
                        break
            if kill_exe:
                subprocess.run(
                    ["taskkill", "/F", "/IM", kill_exe],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                return f"Closed {raw}."
            return f"Sent close command to {', '.join(dict.fromkeys(closed_titles))}."

        # No window matched — try process kill map directly (handles hidden/background apps)
        for term in _search_terms_for_app(raw):
            if term in PROCESS_KILL_MAP:
                exe = PROCESS_KILL_MAP[term]
                res = subprocess.run(
                    ["taskkill", "/F", "/IM", exe],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                if res.returncode == 0:
                    return f"Closed {raw}."

        return f"Could not find an open window or app matching '{raw}'."

    def _minimize_app(self, name: str = "") -> str:
        if not user32:
            return "Window control unavailable."
        raw = name.strip()
        if not raw or raw.lower() in {"this", "current", "active", "window"}:
            wins = list_open_windows(include_minimized=False, exclude_lumas=True)
            if not wins:
                return "No active window to minimize."
            hwnd, title = wins[0]
        else:
            matches = _find_matching_windows(raw)
            if not matches:
                return f"Could not find an open window matching '{raw}'."
            hwnd, title, _ = matches[0]
        user32.ShowWindow(hwnd, SW_MINIMIZE)
        return f"Minimized '{title}'."

    def _maximize_app(self, name: str = "") -> str:
        if not user32:
            return "Window control unavailable."
        raw = name.strip()
        if not raw or raw.lower() in {"this", "current", "active", "window"}:
            wins = list_open_windows(include_minimized=False, exclude_lumas=True)
            if not wins:
                return "No active window to maximize."
            hwnd, title = wins[0]
        else:
            matches = _find_matching_windows(raw)
            if not matches:
                return f"Could not find an open window matching '{raw}'."
            hwnd, title, _ = matches[0]
        _force_foreground(hwnd)
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
        return f"Maximized '{title}'."

    def _focus_window(self, title_query: str) -> str:
        if not user32:
            return "Window focus unavailable."
        matches = _find_matching_windows(title_query)
        if not matches:
            return f"No open or minimized window matched '{title_query}'."
        hwnd, title, _ = matches[0]
        _force_foreground(hwnd)
        return f"Restored and focused '{title}'."

    @staticmethod
    def _find_chrome_exe() -> Optional[str]:
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            shutil.which("chrome.exe") or "",
            shutil.which("chrome") or "",
        ]
        for c in candidates:
            if c and os.path.exists(c):
                return c
        return None

    @staticmethod
    def _normalize_url(raw: str) -> str:
        s = raw.strip()
        low = s.lower()
        # Spoken 'telegram.com' means Telegram Web messenger, not a news site.
        if low in {"telegram.com", "www.telegram.com", "telegram", "www.telegram"}:
            return "https://web.telegram.org/"
        if re.match(r"^https?://(?:www\.)?telegram\.com(?:/.*)?$", s, re.IGNORECASE):
            return "https://web.telegram.org/"
        if low in COMMON_SITES:
            return COMMON_SITES[low]
        if re.match(r"^https?://", s, re.IGNORECASE):
            return s
        return "https://" + s

    def _open_urls(self, urls: List[str], browser: str = "chrome") -> str:
        if not urls:
            return "No URL provided."
        normalized = [self._normalize_url(u) for u in urls if u.strip()]
        # Special Windows protocol URIs
        for u in normalized:
            if u.lower().startswith(("ms-", "steam://", "spotify:", "discord:", "tg:", "whatsapp:")):
                os.startfile(u)  # type: ignore[attr-defined]
        web_urls = [
            u for u in normalized
            if not u.lower().startswith(("ms-", "steam://", "spotify:", "discord:", "tg:", "whatsapp:"))
        ]
        if not web_urls:
            return f"Opened {', '.join(normalized)}."

        # Launch directly in Google Chrome when requested or available (never types into wrong apps!)
        chrome_exe = self._find_chrome_exe() if browser.lower() in {"chrome", "google chrome", "default", ""} else None
        if chrome_exe:
            # Reuse existing Chrome window if open; otherwise open cleanly with all requested tabs
            subprocess.Popen([chrome_exe, *web_urls], close_fds=True)
            time.sleep(0.5)
            chrome_wins = _find_matching_windows("chrome")
            if chrome_wins:
                _force_foreground(chrome_wins[0][0])
            return f"Opened {', '.join(web_urls)} directly in Google Chrome."

        edge_exe = shutil.which("msedge.exe")
        if browser.lower() == "edge" and edge_exe:
            subprocess.Popen([edge_exe, *web_urls], close_fds=True)
            return f"Opened {', '.join(web_urls)} in Microsoft Edge."

        for u in web_urls:
            webbrowser.open_new_tab(u)
        return f"Opened {', '.join(web_urls)} in default browser."

    def _open_url(self, url: str) -> str:
        return self._open_urls([url], browser="chrome")

    def _web_search(self, query: str, site: str = "google") -> str:
        q = query.strip()
        if not q:
            return "Empty search query."
        encoded = urllib.parse.quote_plus(q)
        if site.lower() == "youtube":
            url = f"https://www.youtube.com/results?search_query={encoded}"
        else:
            url = f"https://www.google.com/search?q={encoded}"
        webbrowser.open(url)
        return f"Opened {site} search for '{q}'."

    def _open_path(self, path_str: str) -> str:
        raw = path_str.strip().strip('"')
        low = raw.lower()
        # Handle Windows URIs gracefully even if passed to open_path!
        if re.match(r"^[a-z][a-z0-9+.-]*:", low) and not re.match(r"^[a-z]:\\", low):
            os.startfile(raw)  # type: ignore[attr-defined]
            return f"Opened {raw}."
        target = KNOWN_FOLDERS.get(low)
        if target is None:
            target = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not target.exists():
            return f"Path not found: {target}"
        os.startfile(str(target))  # type: ignore[attr-defined]
        return f"Opened {target}."

    def _click_text_uia(self, target_text: str, min_score: float = 0.0) -> Optional[str]:
        """Click a visible control by its UI Automation name (exact matches preferred)."""
        if uia is None or not user32:
            return None
        try:
            found = _uia_find_text_control(target_text)
            if not found:
                return None
            score, name, ctype, cx, cy = found
            if score < min_score:
                return None
            self._click_with_hide(cx, cy, "left", 1)
            return f"Clicked '{name}' at ({cx}, {cy}) using Windows UI Automation ({ctype})."
        except Exception as exc:
            log.debug("UI Automation click failed: %s", exc)
            return None

    def _click_with_hide(self, px: int, py: int, btn: str = "left", clicks: int = 1) -> None:
        def _do():
            pyautogui.click(x=px, y=py, button=btn, clicks=clicks)
            time.sleep(0.08)

        self._run_with_hidden_ui(_do)

    def _click_text(self, target_text: str) -> str:
        if not pyautogui:
            return "pyautogui is not installed."
        q = target_text.strip().lower()
        if not q:
            return "No target text specified."
        # Browsers expose only their toolbar (Close/Minimize/Tab search) to UI Automation,
        # not page content. For browsers use OCR on the page; never click toolbar chrome.
        active = get_active_window_title().lower()
        is_browser = any(
            b in active for b in ("google chrome", "microsoft edge", "mozilla firefox", "brave", "opera")
        )
        # 0. Strong UI Automation match first for normal desktop apps
        if not is_browser:
            uia_clicked = self._click_text_uia(target_text, min_score=60.0)
            if uia_clicked:
                return uia_clicked
        img = self.capture_screen_image(hide_lumas=True)
        lines = run_windows_ocr(img)
        if not lines:
            if not is_browser:
                uia_clicked = self._click_text_uia(target_text)
                if uia_clicked:
                    return uia_clicked
            return "Could not read text on screen via OCR."
        best = None
        # 1. Exact full-line match
        for item in lines:
            t = str(item.get("text", "")).strip().lower()
            if q == t:
                best = item
                break
        # 2. Substring match
        if not best:
            for item in lines:
                t = str(item.get("text", "")).strip().lower()
                if q in t:
                    best = item
                    break
        # 3. Compact alphanumeric match (handles spacing quirks like "SkipAd" vs "Skip Ad")
        if not best:
            q_compact = re.sub(r"[^a-z0-9]", "", q)
            if len(q_compact) >= 3:
                for item in lines:
                    t_compact = re.sub(r"[^a-z0-9]", "", str(item.get("text", "")).lower())
                    if q_compact in t_compact or (len(t_compact) >= 3 and t_compact in q_compact):
                        best = item
                        break
        # 4. Smart keyword match (e.g. "Skip Ad" matches YouTube's newer "Skip" button!)
        if not best:
            filler = {
                "the", "a", "an", "ad", "ads", "button", "btn", "icon", "link", "tab",
                "on", "click", "tap", "com", "org", "net", "www", "http", "https",
                "html", "app", "dev", "ai", "io", "co", "gg",
            }
            keywords = [w for w in re.split(r"[^a-z0-9]+", q) if len(w) >= 3 and w not in filler]
            for kw in keywords:
                for item in lines:
                    t_words = re.split(r"[^a-z0-9]+", str(item.get("text", "")).lower())
                    if kw in t_words:
                        best = item
                        break
                if best:
                    break
        if not best:
            if not is_browser:
                uia_clicked = self._click_text_uia(target_text)
                if uia_clicked:
                    return uia_clicked
            return f"Could not find text '{target_text}' on screen ({len(lines)} lines scanned)."
        x, y = int(best["x"]), int(best["y"])
        self._click_with_hide(x, y, "left", 1)
        return f"Clicked '{best['text']}' at ({x}, {y})."

    def _click(self, x: Any, y: Any, button: str = "left", clicks: int = 1) -> str:
        if not pyautogui:
            return "pyautogui is not installed."
        w, h = get_screen_size()
        px, py = max(0, min(w - 1, int(x))), max(0, min(h - 1, int(y)))
        btn = button.lower() if button.lower() in {"left", "right", "middle"} else "left"
        self._click_with_hide(px, py, btn, max(1, min(3, clicks)))
        return f"Clicked {btn} ({clicks}x) at ({px}, {py})."

    def _type_text(self, text: str, press_enter: bool = False) -> str:
        if not pyautogui:
            return "pyautogui is not installed."
        if not text:
            return "Nothing to type."
        active = get_active_window_title()
        if pyperclip is not None and (not text.isascii() or len(text) > 25):
            pyperclip.copy(text)
            time.sleep(0.05)
            pyautogui.hotkey("ctrl", "v")
        else:
            pyautogui.write(text, interval=0.015)
        if press_enter:
            pyautogui.press("enter")
        return f"Typed text ({len(text)} chars) into active window '{active}'{' and pressed Enter' if press_enter else ''}."

    def _media(self, command: str) -> str:
        if not pyautogui:
            return "pyautogui is not installed."
        cmd = command.strip().lower()
        mapping = {
            "play_pause": "playpause",
            "play": "playpause",
            "pause": "playpause",
            "next": "nexttrack",
            "prev": "prevtrack",
            "previous": "prevtrack",
            "volume_up": "volumeup",
            "up": "volumeup",
            "volume_down": "volumedown",
            "down": "volumedown",
            "mute": "volumemute",
        }
        key = mapping.get(cmd)
        if not key:
            return f"Unknown media command '{command}'."
        reps = 4 if key in ("volumeup", "volumedown") else 1
        for _ in range(reps):
            pyautogui.press(key)
        return f"Executed media command '{cmd}'."

    def _save_screenshot(self, name: str = "") -> str:
        img = self.capture_screen_image(hide_lumas=True)
        fname = name.strip() or f"lumas_screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        if not fname.lower().endswith((".png", ".jpg", ".jpeg")):
            fname += ".png"
        dest = KNOWN_FOLDERS["desktop"] / fname
        img.save(dest)
        return f"Saved screenshot to {dest}."

    def _power_control(self, action: str) -> str:
        act = action.strip().lower()
        if act in {"reboot", "restart"}:
            subprocess.Popen(["shutdown", "/r", "/t", "5", "/c", "Restart requested by Lumas"], creationflags=subprocess.CREATE_NO_WINDOW)
            return "Restarting Windows in 5 seconds. Say 'cancel restart' to abort."
        if act in {"shutdown", "shut down", "power off", "poweroff"}:
            subprocess.Popen(["shutdown", "/s", "/t", "5", "/c", "Shutdown requested by Lumas"], creationflags=subprocess.CREATE_NO_WINDOW)
            return "Shutting down Windows in 5 seconds. Say 'cancel shutdown' to abort."
        if act in {"cancel", "abort", "stop"}:
            res = subprocess.run(["shutdown", "/a"], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if res.returncode == 0:
                return "Cancelled the scheduled restart or shutdown."
            return "There was no scheduled restart or shutdown to cancel."
        if act == "lock":
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"], creationflags=subprocess.CREATE_NO_WINDOW)
            return "Locked your PC."
        if act == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=subprocess.CREATE_NO_WINDOW)
            return "Putting Windows to sleep."
        return f"Unknown power action: {action}"

    def _run_shell(self, command: str) -> str:
        cmd = command.strip()
        if not cmd:
            return "Empty command."
        low = cmd.lower()
        for pat in DANGEROUS_PATTERNS:
            if re.search(pat, low):
                return f"Blocked potentially destructive command for safety: {cmd}"
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        combined = "\n".join(x for x in (out, err) if x)
        if not combined:
            return f"Command completed (exit code {res.returncode})."
        return combined[:1500]
