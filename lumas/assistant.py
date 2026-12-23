"""Main controller wiring wake word, AI client, neural girl voice, bubble UI, tray, and hotkey."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPixmap, QRadialGradient
from PyQt6.QtNetwork import QLocalServer
from PyQt6.QtWidgets import QApplication, QDialog, QMenu, QSystemTrayIcon

from lumas.ai_client import LumasAIClient
from lumas.bubble_window import LumasBubbleWindow
from lumas.config import (
    APP_NAME,
    BUBBLE_THEMES,
    CUSTOM_VOICE_PREFIX,
    DEVELOPER_NAME,
    IS_FROZEN,
    MODEL_NAME,
    MODEL_RELEASE_DATE,
    PREVIOUS_MODEL_DATE,
    PREVIOUS_MODEL_NAME,
    RESOURCE_DIR,
    VOICE_PACKS,
    LumasConfig,
    custom_voice_method_badge,
    format_live_status,
    get_custom_voice_by_id,
    get_voice_display,
    get_voice_info_by_id,
    get_wake_responses,
    resolve_voice_key_from_text,
)
from lumas.extra_tools import set_runtime_config
from lumas.music_recognizer import recognize_song_live
from lumas.pc_control import PCController
from lumas.setup_window import LumasMarkSetupWindow, OnboardingDialog
from lumas.tts_engine import NeuralTTSEngine
from lumas.voice_listener import VoiceListener, is_sleep_phrase

IPC_SERVER_NAME = "LumasMarkControlIPC"
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_REG_NAME = "LumasMark"

log = logging.getLogger(__name__)

# Windows global hotkey constants (Alt+L toggle, Alt+C force quit/kill task)
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_L = 0x4C
VK_C = 0x43
HOTKEY_ID = 0x4C55
HOTKEY_CLOSE_ID = 0x4C56


def _build_tray_icon() -> QIcon:
    for p in (RESOURCE_DIR / "build" / "icon.ico", RESOURCE_DIR / "build" / "icon.png"):
        if p.exists():
            return QIcon(str(p))
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    grad = QRadialGradient(24, 22, 34)
    grad.setColorAt(0.0, QColor(255, 255, 255))
    grad.setColorAt(0.55, QColor(199, 199, 204))
    grad.setColorAt(0.88, QColor(99, 99, 102))
    grad.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawEllipse(6, 6, 52, 52)
    p.end()
    return QIcon(pm)


class WinHotkeyFilter(QAbstractNativeEventFilter):
    """Captures Alt+L (toggle show/hide) and Alt+C (kill/exit app) without admin rights."""

    def __init__(self, on_hotkey, on_kill=None) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey
        self._on_kill = on_kill

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if sys.platform != "win32":
            return False, 0
        try:
            et = bytes(event_type)
            if et in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    log.info("Global hotkey Alt+L pressed.")
                    self._on_hotkey()
                    return True, 0
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_CLOSE_ID and self._on_kill:
                    log.info("Global hotkey Alt+C pressed — killing Lumas Mark completely.")
                    self._on_kill()
                    return True, 0
        except Exception as exc:
            log.debug("Hotkey event error: %s", exc)
        return False, 0


class LumasSignals(QObject):
    wake = pyqtSignal(str)
    command = pyqtSignal(str)
    mic_level = pyqtSignal(float)
    tts_level = pyqtSignal(float)
    status = pyqtSignal(str)
    error = pyqtSignal(str)
    ai_reply = pyqtSignal(str, str)  # (reply_text, model_label)
    ai_failed = pyqtSignal(str)
    action_status = pyqtSignal(str)
    speech_done = pyqtSignal(bool)  # (return_to_listening)
    hide_ui_temp = pyqtSignal(object)  # threading.Event
    show_ui_temp = pyqtSignal(object)  # threading.Event
    timer_alert = pyqtSignal(str)
    hotkey_toggle = pyqtSignal()
    hotkey_kill = pyqtSignal()
    barge_in = pyqtSignal(str)
    partial_text = pyqtSignal(str)
    voice_preview_update = pyqtSignal(str, str)  # (status_text, card_text)
    song_result = pyqtSignal(str, str)  # (card_text, spoken_text)
    sync_config_ui = pyqtSignal()
    autostart_requested = pyqtSignal(bool)


class LumasController:
    """Orchestrates Lumas state transitions on the Qt main thread."""

    def __init__(self, app: QApplication, config: LumasConfig, background_launch: bool = False) -> None:
        self.app = app
        self.config = config
        self._background_launch = background_launch
        self.signals = LumasSignals()

        set_runtime_config(config)

        self.window = LumasBubbleWindow()
        self.ai = LumasAIClient(config)
        self.pc = PCController(
            hide_ui_callback=self._hide_window_for_screenshot,
            show_ui_callback=self._show_window_after_screenshot,
            on_timer_done=lambda msg: self.signals.timer_alert.emit(msg),
            config=config,
            on_voice_change=self._tool_set_voice,
            on_setting_change=self._tool_set_setting,
        )
        self.tts = NeuralTTSEngine(
            config,
            on_level=lambda lvl: self.signals.tts_level.emit(lvl),
        )
        self.listener = VoiceListener(
            config,
            on_wake=lambda trailing: self.signals.wake.emit(trailing),
            on_command=lambda text: self.signals.command.emit(text),
            on_level=lambda lvl: self.signals.mic_level.emit(lvl),
            on_status=lambda msg: self.signals.status.emit(msg),
            on_error=lambda msg: self.signals.error.emit(msg),
            on_barge_in=lambda trailing: self.signals.barge_in.emit(trailing),
            on_partial=lambda text: self.signals.partial_text.emit(text),
        )
        self.setup_window: LumasMarkSetupWindow | None = None
        self._ipc_server: QLocalServer | None = None

        self._active = False
        self._busy = False
        self._muted = False
        self._request_seq = 0
        self._cancel_event = threading.Event()
        self._last_greeting = ""
        self._awaiting_voice_choice = False
        self._last_hotkey_ts = 0.0

        # Auto-sleep timer after conversation goes quiet
        self._followup_timer = QTimer()
        self._followup_timer.setSingleShot(True)
        self._followup_timer.timeout.connect(self.go_to_standby)

        self._connect_signals()
        self._setup_tray()
        self._register_global_hotkey()

    def _connect_signals(self) -> None:
        self.signals.wake.connect(self.on_wake)
        self.signals.command.connect(self.on_command)
        self.signals.mic_level.connect(self._on_mic_level)
        self.signals.tts_level.connect(self._on_tts_level)
        self.signals.status.connect(self._on_status)
        self.signals.error.connect(self._on_error)
        self.signals.ai_reply.connect(self._on_ai_reply)
        self.signals.ai_failed.connect(self._on_ai_failed)
        self.signals.action_status.connect(self._on_action_status)
        self.signals.speech_done.connect(self._on_speech_done)
        self.signals.hide_ui_temp.connect(self._do_hide_temp)
        self.signals.show_ui_temp.connect(self._do_show_temp)
        self.signals.timer_alert.connect(self._on_timer_alert)
        self.signals.hotkey_toggle.connect(self.toggle_hotkey)
        self.signals.hotkey_kill.connect(self.force_quit)
        self.signals.barge_in.connect(self._on_barge_in)
        self.signals.partial_text.connect(self._on_partial_text)
        self.signals.voice_preview_update.connect(self._on_voice_preview_update)
        self.signals.song_result.connect(self._on_song_result)
        self.signals.sync_config_ui.connect(self._sync_ui_from_config)
        self.signals.autostart_requested.connect(self.set_autostart)

        self.window.text_submitted.connect(self.on_command)
        self.window.sleep_requested.connect(self.go_to_standby)
        self.window.mute_toggled.connect(self.toggle_mute)
        self.window.wake_requested.connect(lambda: self.on_wake(""))
        self.window.user_activity.connect(self._reset_followup_timer)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(_build_tray_icon(), self.app)
        self.tray.setToolTip(f"{APP_NAME} — Say \"Hi, Lumas\" or press Alt+L")

        menu = QMenu()

        settings_action = QAction(f"Open {APP_NAME} Settings...", menu)
        f = settings_action.font()
        f.setBold(True)
        settings_action.setFont(f)
        settings_action.triggered.connect(self.open_settings)
        menu.addAction(settings_action)

        menu.addSeparator()

        wake_action = QAction("Toggle Bubble (Alt+L)", menu)
        wake_action.triggered.connect(self.toggle_hotkey)
        menu.addAction(wake_action)

        sleep_action = QAction("Hide / Standby (Esc)", menu)
        sleep_action.triggered.connect(self.go_to_standby)
        menu.addAction(sleep_action)

        self.tray_mute_action = QAction("Mute Microphone", menu)
        self.tray_mute_action.setCheckable(True)
        self.tray_mute_action.triggered.connect(self.toggle_mute)
        menu.addAction(self.tray_mute_action)

        menu.addSeparator()

        # Neural Voice Pack submenu (built-in + user-added custom voice models)
        self._voice_menu = menu.addMenu("Voice Pack (Built-in & Custom)")
        self._voice_actions = {}
        self._rebuild_voice_menu()

        clear_action = QAction("Clear Conversation Memory", menu)
        clear_action.triggered.connect(self.clear_memory)
        menu.addAction(clear_action)

        center_action = QAction("Re-center Bubble", menu)
        center_action.triggered.connect(self.window.center_on_screen)
        menu.addAction(center_action)

        self.autostart_action = QAction("Run on Windows Startup", menu)
        self.autostart_action.setCheckable(True)
        self.autostart_action.setChecked(self._is_autostart_enabled())
        self.autostart_action.triggered.connect(self.toggle_autostart)
        menu.addAction(self.autostart_action)

        menu.addSeparator()

        quit_action = QAction("Quit Lumas Mark (Alt+C)", menu)
        quit_action.triggered.connect(self.force_quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self._active:
                self.go_to_standby()
            else:
                self.on_wake("")

    def _register_global_hotkey(self) -> None:
        if sys.platform != "win32":
            return
        try:
            ok_l = ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, MOD_ALT | MOD_NOREPEAT, VK_L)
            ok_c = ctypes.windll.user32.RegisterHotKey(None, HOTKEY_CLOSE_ID, MOD_ALT | MOD_NOREPEAT, VK_C)
            if ok_l or ok_c:
                self._hotkey_filter = WinHotkeyFilter(
                    lambda: self.signals.hotkey_toggle.emit(),
                    on_kill=lambda: self.signals.hotkey_kill.emit(),
                )
                self.app.installNativeEventFilter(self._hotkey_filter)
            if ok_l:
                log.info("Registered global hotkey Alt+L (toggle show/hide)")
            else:
                log.warning("Could not register global hotkey Alt+L (may be in use).")
            if ok_c:
                log.info("Registered global hotkey Alt+C (kill/quit Lumas Mark)")
            else:
                log.warning("Could not register global hotkey Alt+C (may be in use).")
        except Exception as exc:
            log.warning("Hotkey registration failed: %s", exc)

    def _start_ipc_server(self) -> None:
        QLocalServer.removeServer(IPC_SERVER_NAME)
        srv = QLocalServer(self.app)
        if srv.listen(IPC_SERVER_NAME):
            srv.newConnection.connect(self._handle_ipc_connection)
            self._ipc_server = srv
            log.info("IPC control server listening (%s)", IPC_SERVER_NAME)

    def _handle_ipc_connection(self) -> None:
        if not self._ipc_server:
            return
        sock = self._ipc_server.nextPendingConnection()
        if not sock:
            return
        sock.waitForReadyRead(300)
        cmd = bytes(sock.readAll()).decode("utf-8", errors="ignore").strip().upper()
        sock.disconnectFromServer()
        if cmd == "TOGGLE":
            self.toggle_hotkey()
        else:
            self.open_settings()

    def _rebuild_voice_menu(self) -> None:
        if not hasattr(self, "_voice_menu"):
            return
        self._voice_menu.clear()
        voice_group = QActionGroup(self._voice_menu)
        voice_group.setExclusive(True)
        self._voice_actions = {}
        for key, info in VOICE_PACKS.items():
            act = QAction(info["label"], self._voice_menu)
            act.setCheckable(True)
            act.setChecked(self.config.voice == info["id"])
            act.triggered.connect(lambda _c, k=key: self.select_voice(k))
            voice_group.addAction(act)
            self._voice_menu.addAction(act)
            self._voice_actions[key] = act
        customs = [
            cv for cv in (self.config.custom_voices or [])
            if isinstance(cv, dict) and cv.get("enabled", True) and cv.get("id")
        ]
        if customs:
            self._voice_menu.addSeparator()
            for cv in customs:
                fid = f"{CUSTOM_VOICE_PREFIX}{cv['id']}"
                badge = custom_voice_method_badge(str(cv.get("method") or ""))
                act = QAction(f"[Custom] {cv.get('name', 'Custom')} — {badge}", self._voice_menu)
                act.setCheckable(True)
                act.setChecked(self.config.voice == fid)
                act.triggered.connect(lambda _c, k=fid: self.select_voice(k))
                voice_group.addAction(act)
                self._voice_menu.addAction(act)
                self._voice_actions[fid] = act

    def _apply_live_config(self) -> None:
        set_runtime_config(self.config)
        self.ai.refresh_from_config()
        theme = BUBBLE_THEMES.get(self.config.bubble_theme, BUBBLE_THEMES["solid_black"])
        self.window.apply_appearance(
            theme,
            max_height=self.config.bubble_max_height,
            always_on_top=self.config.always_on_top,
            assistant_name=self.config.assistant_name,
        )
        self._rebuild_voice_menu()
        auto_on = self._is_autostart_enabled()
        self.autostart_action.setChecked(auto_on)
        if self.setup_window is not None:
            self.setup_window.sync_autostart(auto_on)
        self.tray.setToolTip(f"{APP_NAME} — Alt+L toggle · Alt+C quit")

    def open_settings(self) -> None:
        """Open the full Lumas Mark dashboard & settings window."""
        if self.setup_window is None:
            self.setup_window = LumasMarkSetupWindow(
                self.config,
                tts=self.tts,
                is_autostart_fn=self._is_autostart_enabled,
            )
            self.setup_window.settings_saved.connect(self._on_settings_saved)
            self.setup_window.show_bubble_requested.connect(lambda: self.on_wake(""))
            self.setup_window.identify_song_requested.connect(self.identify_current_song)
            self.setup_window.clear_memory_requested.connect(self.clear_memory)
            self.setup_window.autostart_toggled.connect(self.set_autostart)
            self.setup_window.quit_requested.connect(self.shutdown)
        self.setup_window.show()
        self.setup_window.raise_()
        self.setup_window.activateWindow()

    def _on_settings_saved(self) -> None:
        self._apply_live_config()
        log.info("Applied updated Lumas Mark settings live (user=%s, provider=%s, model=%s).", self.config.user_name, self.config.active_provider_id, self.config.primary_model)

    def start(self) -> None:
        self._start_ipc_server()
        self._apply_live_config()
        self.window.set_model_badge(self.ai.short_model_label())

        # First-run onboarding wizard (asks user's name, provider, voice, mic check!)
        first_run = not self.config.setup_completed
        if first_run:
            dlg = OnboardingDialog(self.config, tts=self.tts)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self._apply_live_config()
                if getattr(dlg, "want_autostart", False):
                    self.set_autostart(True)
            else:
                self._apply_live_config()

        # Start listener silently in standby
        self._active = False
        self._busy = False
        self.window._is_active_visible = False
        self.window.orb.set_target_scale(0.0)
        self.window.set_state("standby", f"Say \"Hi, {self.config.assistant_name}\"")
        self.window.hide()
        self.listener.set_mode("standby")
        self.listener.start()
        log.info("%s started (background=%s, user=%s).", APP_NAME, self._background_launch, self.config.user_name)

        if first_run:
            # Pop the bubble + black box right after completing first-run setup!
            QTimer.singleShot(450, lambda: self.on_wake(""))
        elif not self._background_launch:
            QTimer.singleShot(250, self.open_settings)

    def _on_partial_text(self, text: str) -> None:
        """Show live real-time transcription inside the bubble while Furqaan is speaking."""
        if self._active and not self._busy and not self.tts.is_speaking:
            self.window.set_state("listening", "Hearing you...")
            self.window.set_user_text(text)
            self._reset_followup_timer()

    def _on_song_result(self, card_text: str, spoken_text: str) -> None:
        self._active = True
        self.window.show_active_bubble()
        self.window.set_reply_text(card_text)
        self.window.set_state("speaking", "Song identified" if card_text.startswith("🎵") else "No match")
        self._speak_async(spoken_text, return_to_listening=True)

    def identify_current_song(self) -> None:
        """Listen via Stereo Mix / mic and identify the playing song using Shazam."""
        if not self.config.enable_song_recognition:
            self._active = True
            self.window.show_active_bubble()
            msg = f"Song recognition is turned off. Open {APP_NAME} Settings -> Music (Shazam) to enable it."
            self.window.set_reply_text(msg)
            self._speak_async(msg, return_to_listening=True)
            return
        self._followup_timer.stop()
        self._cancel_event.set()
        cancel_ev = threading.Event()
        self._cancel_event = cancel_ev
        self._request_seq += 1
        seq = self._request_seq
        self._active = True
        self._busy = True

        self.tts.stop()
        self.listener.pause(allow_barge_in=False)
        self.window.show_active_bubble()
        self.window.set_state("listening", "Listening to the song...")
        self.window.set_reply_text("Listening to the song with Shazam... (press Esc to cancel)")

        def _worker() -> None:
            result = recognize_song_live(
                on_status=lambda msg: self.signals.action_status.emit(msg),
                on_level=lambda lvl: self.signals.tts_level.emit(lvl),
                stop_event=cancel_ev,
                device_preference=self.config.audio_input_device,
                first_duration_s=self.config.music_capture_seconds,
            )
            if seq != self._request_seq or cancel_ev.is_set():
                return
            self.signals.song_result.emit(result.format_card(), result.format_spoken())

        threading.Thread(target=_worker, name="LumasShazamWorker", daemon=True).start()

    def _on_voice_preview_update(self, status_text: str, card_text: str) -> None:
        if self._active:
            self.window.set_state("speaking", status_text)
            self.window.set_reply_text(card_text)

    def _sync_ui_from_config(self) -> None:
        self._apply_live_config()
        if self.setup_window is not None:
            self.setup_window.sync_from_config()

    def _tool_set_voice(self, target: str) -> str:
        key = resolve_voice_key_from_text(target, self.config.voice, self.config.custom_voices)
        if not key:
            names = [v["label"].split("—")[0].strip() for v in VOICE_PACKS.values()]
            names.extend(
                str(cv.get("name"))
                for cv in (self.config.custom_voices or [])
                if isinstance(cv, dict) and cv.get("enabled", True) and cv.get("name")
            )
            return f"Could not find a voice matching '{target}'. Available voices: {', '.join(names)}."
        if key.startswith(CUSTOM_VOICE_PREFIX):
            cv = get_custom_voice_by_id(self.config, key)
            if not cv:
                return f"Custom voice '{target}' not found."
            self.config.voice = key
            self.config.voice_rate = str(cv.get("rate") or "+0%")
            self.config.voice_pitch = str(cv.get("pitch") or "+0Hz")
            self.config.save_settings()
            log.info("AI tool switched to custom voice %s (%s)", cv.get("name"), cv.get("method"))
            self.signals.sync_config_ui.emit()
            return f"VERIFIED: Switched voice to custom model {cv.get('name')} ({custom_voice_method_badge(str(cv.get('method') or ''))})."
        info = VOICE_PACKS[key]
        self.config.voice = info["id"]
        self.config.voice_rate = info["rate"]
        self.config.voice_pitch = info["pitch"]
        self.config.save_settings()
        log.info("AI tool switched voice to %s (%s)", key, info["id"])
        self.signals.sync_config_ui.emit()
        return f"VERIFIED: Switched voice to {info['label']} ({info['id']})."

    def _tool_set_setting(self, key: str, value: str) -> str:
        k = (key or "").strip().lower()
        v = (value or "").strip()
        truthy = v.lower() in {"1", "true", "yes", "on", "enable", "enabled"}
        if k == "reply_language":
            chosen = v.title()
            if chosen == "Egyptian":
                chosen = "Egyptian Arabic"
            self.config.reply_language = chosen
            if chosen == "Urdu" and not self.config.voice.startswith("ur-"):
                cv_active = get_custom_voice_by_id(self.config, self.config.voice)
                is_custom_non_edge = cv_active is not None and str(cv_active.get("method") or "") != "edge_neural"
                if not is_custom_non_edge and (cv_active is None or str(cv_active.get("voice_id") or "").startswith("ar-")):
                    uzma = VOICE_PACKS["uzma"]
                    self.config.voice = uzma["id"]
                    self.config.voice_rate = uzma["rate"]
                    self.config.voice_pitch = uzma["pitch"]
        elif k in {"run_on_startup", "autostart"}:
            self.signals.autostart_requested.emit(truthy)
            return f"VERIFIED: Set Run on Windows Startup to {'ON' if truthy else 'OFF'}."
        elif k == "speech_language":
            self.config.speech_language = v
        elif k == "keep_memory":
            self.config.keep_memory = truthy
        elif k == "enable_song_recognition":
            self.config.enable_song_recognition = truthy
        elif k == "enable_barge_in":
            self.config.enable_barge_in = truthy
        elif k == "enable_wake_word":
            self.config.enable_wake_word = truthy
        elif k == "voice_rate":
            self.config.voice_rate = v
        elif k == "voice_pitch":
            self.config.voice_pitch = v
        elif k == "bubble_theme":
            self.config.bubble_theme = v if v in BUBBLE_THEMES else "solid_black"
        elif k == "followup_seconds":
            self.config.followup_seconds = max(10.0, min(300.0, float(v)))
        elif k == "vad_pause_seconds":
            self.config.vad_pause_seconds = max(0.8, min(5.0, float(v)))
        elif k == "vad_sensitivity" and v.lower() in {"low", "normal", "high", "ultra"}:
            self.config.vad_sensitivity = v.lower()
        else:
            return f"Unknown setting '{key}'."
        self.config.save_settings()
        self.signals.sync_config_ui.emit()
        return f"VERIFIED: Updated {k} to {getattr(self.config, k)}."

    def _resolve_voice_key(self, query: str) -> str | None:
        return resolve_voice_key_from_text(query, self.config.voice, self.config.custom_voices)

    def _try_handle_voice_command(self, clean: str) -> bool:
        low = re.sub(r"[?.!,]+$", "", clean.lower()).strip()

        # 0. Identity, model history & release-date answers (Developer is always Furqaan)
        if re.search(
            r"\b(?:who\s+(?:made|created|built|developed|designed|owns|invented)\s+you|who\s+is\s+your\s+(?:creator|maker|developer|owner|boss|father))\b",
            low,
        ):
            dev = DEVELOPER_NAME
            reply = (
                f"I was created by {dev}! I'm currently {MODEL_NAME}, released on {MODEL_RELEASE_DATE} — "
                f"upgraded from {PREVIOUS_MODEL_NAME}, which {dev} built on {PREVIOUS_MODEL_DATE}. "
                f"I run on Windows with voice, vision, screen reading, Shazam song recognition, live weather, location, silent backend GitHub and web tools, multi-provider AI setup, and full system control."
            )
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        if re.search(
            r"\b(?:previous\s+model|old\s+model|first\s+model|mark\s*1|model\s+history|all\s+models|version\s+history|what\s+changed|changelog|difference\s+between)\b",
            low,
        ):
            dev = DEVELOPER_NAME
            reply = (
                f"Here's my full model history, built by {dev}. "
                f"My first model was {PREVIOUS_MODEL_NAME}, released on {PREVIOUS_MODEL_DATE} — featuring the animated floating bubble, Hi Lumas wake word, neural female voice, initial chat, Win32 app control, and basic live tools. "
                f"My current model is {MODEL_NAME}, released on {MODEL_RELEASE_DATE} — adding the warm Salma and Noor conversational voice module at 0.95x speed with natural pauses, English lock with on-demand Hindi, Urdu, Hinglish, and Arabic switching, {len(VOICE_PACKS)} switchable voices with live preview including native Pakistani Urdu voice Uzma and Indian Urdu voice Gul, visible Run on Windows Startup controls, silent standby startup, Alt plus L show-hide toggle, real-time live transcription with en-IN accuracy and fan-noise cleanup, 2.2 second pause tolerance, sensitive barge-in, Shazam song recognition with Stereo Mix, silent backend GitHub REST API and Wikipedia search tools, multi-provider AI setup dashboard, and expanded hands-free activation phrases."
            )
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        if re.search(
            r"\b(?:when\s+were\s+you\s+(?:made|created|built|born|released)|your\s+(?:birthday|creation\s+date|birth\s+date|release\s+date)|how\s+old\s+are\s+you)\b",
            low,
        ):
            dev = DEVELOPER_NAME
            reply = (
                f"I'm {MODEL_NAME}, released by {dev} on {MODEL_RELEASE_DATE}. "
                f"My first model, {PREVIOUS_MODEL_NAME}, was created by {dev} on {PREVIOUS_MODEL_DATE}."
            )
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        if re.search(
            r"\b(?:what(?:'s|\s+is)\s+your\s+(?:model|version)|which\s+model|what\s+model\s+(?:are\s+you|do\s+you\s+use)|your\s+model\s+name|current\s+model)\b",
            low,
        ):
            dev = DEVELOPER_NAME
            reply = (
                f"I'm running on {MODEL_NAME}, released on {MODEL_RELEASE_DATE} by {dev}. "
                f"My previous model was {PREVIOUS_MODEL_NAME}, released on {PREVIOUS_MODEL_DATE}."
            )
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        # 0a. Shazam music recognition ("look and listen this song", "what song is this", "shazam this")
        if re.search(
            r"\b(?:shazam|identify\s+(?:this\s+|the\s+)?(?:song|music|track)|recognize\s+(?:this\s+|the\s+)?(?:song|music|track)|"
            r"recognise\s+(?:this\s+|the\s+)?(?:song|music|track)|what\s+(?:song|music|track)\s+is\s+(?:this|playing)|"
            r"which\s+(?:song|music|track)\s+is\s+(?:this|playing)|what'?s\s+playing|find\s+(?:this|the)\s+(?:song|music|track)|"
            r"name\s+(?:this|the)\s+(?:song|music|track)|listen\s+(?:to\s+)?(?:this|the)\s+(?:song|music|track))\b",
            low,
        ):
            self.identify_current_song()
            return True

        # 0b. Explicit language switching ("speak in Hindi", "talk in English", "change language to Urdu")
        lang_match = re.search(
            r"\b(?:speak|talk|reply|answer|respond|switch|change\s+language)\s+(?:in|to|into|back\s+to)\s+(english|hindi|hinglish|urdu|arabic|egyptian)\b",
            low,
        )
        if not lang_match and low in {"english only", "only english", "hindi only", "urdu only", "arabic only"}:
            lang_match = re.match(r"^(english|hindi|hinglish|urdu|arabic)\s+only$", low) or re.match(r"^only\s+(english)$", low)
        if lang_match:
            chosen = lang_match.group(1).capitalize()
            if chosen == "Egyptian":
                chosen = "Egyptian Arabic"
            self.config.reply_language = chosen
            switched_urdu_voice = False
            if chosen == "Urdu" and not self.config.voice.startswith("ur-"):
                cv_active = get_custom_voice_by_id(self.config, self.config.voice)
                is_custom_non_edge = cv_active is not None and str(cv_active.get("method") or "") != "edge_neural"
                if not is_custom_non_edge and (cv_active is None or str(cv_active.get("voice_id") or "").startswith("ar-")):
                    uzma = VOICE_PACKS["uzma"]
                    self.config.voice = uzma["id"]
                    self.config.voice_rate = uzma["rate"]
                    self.config.voice_pitch = uzma["pitch"]
                    if "uzma" in self._voice_actions:
                        self._voice_actions["uzma"].setChecked(True)
                    switched_urdu_voice = True
            self.config.save_settings()
            self.signals.sync_config_ui.emit()
            log.info("Switched reply language to %s (voice=%s)", chosen, self.config.voice)
            if chosen == "Hindi":
                reply = f"ठीक है {self.config.user_name}, अब मैं हिंदी में बात करूँगी।"
            elif chosen == "Urdu":
                if switched_urdu_voice:
                    reply = f"ٹھیک ہے {self.config.user_name}، اب میں عظمیٰ کی خالص اردو آواز میں بات کروں گی۔"
                else:
                    reply = f"ٹھیک ہے {self.config.user_name}، اب میں اردو میں بات کروں گی۔"
            elif chosen in {"Arabic", "Egyptian Arabic"}:
                reply = f"تمام يا {self.config.user_name}، هتكلم معاك بالعربي دلوقتي."
            elif chosen == "Hinglish":
                reply = f"Theek hai {self.config.user_name}, ab main Hinglish mein baat karungi."
            else:
                reply = f"Got it, {self.config.user_name}. I'll speak in English only now."
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        # 1a-lang. Specific language voice query ("which voice do you have for Hindi/Urdu/Arabic/English?")
        lang_voice_q = re.search(
            r"\b(?:which|what)\s+voices?\b.*\b(?:for|in)\s+(hindi|hinglish|urdu|arabic|egyptian|english|british|australian|indian)\b",
            low,
        )
        if lang_voice_q:
            target_l = lang_voice_q.group(1)
            lang_answers = {
                "hindi": "For Hindi and Hinglish, I have Swara (hi-IN-SwaraNeural) plus Noor multilingual. Say 'use Swara' to switch!",
                "hinglish": "For Hinglish and Hindi, Swara (hi-IN-SwaraNeural) works best. Say 'use Swara' to switch!",
                "urdu": "For Urdu, I have native Pakistani Urdu voice Uzma (ur-PK-UzmaNeural) and Indian Urdu voice Gul (ur-IN-GulNeural). Say 'use Uzma' or 'use Gul'!",
                "arabic": "For Arabic, I have Salma (Egyptian), Noura (Gulf Kuwaiti), and Layla (Levantine).",
                "egyptian": "For Egyptian Arabic, I have Salma (ar-EG-SalmaNeural). Say 'use Salma' to switch!",
                "english": "For English, I have Noor, Noor Soft, Ava, Natasha, Sonia, Libby, Emily, Clara, Neerja, Michelle, Emma, Aria, Jenny, and Ana.",
                "british": "For British English, I have Sonia and Libby.",
                "australian": "For Australian English, I have Natasha.",
                "indian": "For Indian accents, I have Neerja (English), Swara (Hindi/Hinglish), and Gul (Urdu/English).",
            }
            reply = lang_answers[target_l]
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        # 1. Live active-voice query ("which voice module you are", "what voice are you using", "current voice")
        if re.search(
            r"\b(?:which|what|whose)\s+(?:voice|accent)(?:\s+(?:module|pack|model|id))?\b|\bcurrent\s+voice\b|\bmy\s+voice\s+setting\b",
            low,
        ) and not re.search(r"\b(?:change|switch|set|use|pick|choose|select)\b", low):
            _vshort, vdesc, is_custom = get_voice_display(self.config, self.config.voice)
            total_v = len(VOICE_PACKS) + sum(1 for cv in (self.config.custom_voices or []) if isinstance(cv, dict) and cv.get("enabled", True))
            tag = "custom voice model" if is_custom else f"({self.config.voice})"
            reply = (
                f"I'm currently using {vdesc} {tag} at speed {self.config.voice_rate} "
                f"and pitch {self.config.voice_pitch}. You have {total_v} voices available — say 'change voice' to hear them, or 'use' plus any name."
            )
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        # 1z. Full live help / settings status check ("help", "what can you do", "check status", "my settings")
        if re.fullmatch(
            r"(?:help|commands|all commands|list commands|what can you do|show help|help menu|check status|my status|live status|my settings|show settings|current settings|what are my settings)",
            low,
        ):
            vname, _vd, _isc = get_voice_display(self.config, self.config.voice)
            prov = self.config.get_active_provider()
            on_count = sum(1 for v in self.config.data_sources.values() if v)
            reply = (
                f"Here's your live status: I'm {MODEL_NAME}, speaking with {vname} in {self.config.reply_language}, "
                f"connected to {prov.get('name')} ({prov.get('primary_model')}). "
                f"Memory is {'on' if self.config.keep_memory else 'off'}, Shazam is {'on' if self.config.enable_song_recognition else 'off'}, "
                f"PC control is {'on' if self.config.enable_pc_control else 'off'}, and {on_count} backend data APIs are enabled. "
                f"You can ask me to switch voices, identify playing songs, open or close apps, read your screen, search GitHub or the web silently, check weather or location, run commands, manage files, set timers, or reboot Windows."
            )
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        # 1a. Capability question about changing voice ("are you able to change your voice?", "can you change voice?")
        if re.search(
            r"\b(?:can\s+you|are\s+you\s+able\s+to|could\s+you|do\s+you\s+have)\s+(?:change|switch|other|different|more)\s+(?:your\s+|the\s+)?voices?\b",
            low,
        ):
            names = [info["label"].split("—")[0].strip() for info in VOICE_PACKS.values()]
            custom_names = [
                str(cv.get("name"))
                for cv in (self.config.custom_voices or [])
                if isinstance(cv, dict) and cv.get("enabled", True) and cv.get("name")
            ]
            names.extend(custom_names)
            cur_label, _cd, _isc = get_voice_display(self.config, self.config.voice)
            reply = (
                f"Yes, I can! I'm currently using {cur_label}, and I have {len(names)} voices — "
                f"{', '.join(names)}. You can also add custom voice models in Settings under Voice & Preview via Edge ID, OpenAI API, ElevenLabs, Gemini TTS, HTTP, or local CLI."
            )
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return True

        # 1b. Request to hear/list/change voices ("change voice", "hear all voices", "show voices")
        if re.search(
            r"\b(?:change|switch|show|list|hear|preview|test|play|try|check)\s+(?:my\s+|your\s+|the\s+)?(?:all\s+|every\s+|available\s+)?voices?\b",
            low,
        ) and not re.search(r"\b(?:to|into)\s+\w+", low):
            self.preview_all_voices()
            return True
        if low in {"voices", "voice list", "available voices", "all voices"}:
            self.preview_all_voices()
            return True

        # 2. Explicit switch to a specific voice ("change voice to sonia", "use british voice", "next voice")
        if re.search(r"\b(?:change|switch|set|use|pick|choose|select)\b", low) and (
            "voice" in low or "accent" in low or self._resolve_voice_key(low) is not None
        ):
            if re.search(r"\b(?:next|another|different)\s+voice\b", low):
                key = self._resolve_voice_key("next")
                if key:
                    self.select_voice(key)
                    return True
            if "voice" in low or "accent" in low or re.search(r"\b(?:switch|use|select|pick)\s+(?:to\s+)?(?:salma|noura|noora|layla|noor|nur|uzma|gul|ava|natasha|michelle|emma|aria|sonia|libby|emily|clara|neerja|swara|jenny|ana|anna)\b", low):
                key = self._resolve_voice_key(low)
                if key:
                    self.select_voice(key)
                    return True

        # 3. Bare voice name right after previewing ("Natasha", "Sonia", "Swara", etc.)
        if self._awaiting_voice_choice and len(low.split()) <= 3:
            key = self._resolve_voice_key(low)
            if key:
                self.select_voice(key)
                return True

        return False

    def preview_all_voices(self) -> None:
        """Fast gapless audition of all voices using 3-voice lookahead prefetch & skip-on-timeout."""
        self._followup_timer.stop()
        self._cancel_event.set()
        cancel_ev = threading.Event()
        self._cancel_event = cancel_ev
        self._request_seq += 1
        seq = self._request_seq
        self._awaiting_voice_choice = True
        self._active = True
        self._busy = True

        self.tts.stop()
        self.listener.pause(allow_barge_in=True, spoken_text="")
        self.window.show_active_bubble()
        self.window.set_state("speaking", "Auditioning voices... (say 'stop' anytime)")

        user_n = self.config.user_name
        items = list(VOICE_PACKS.items())
        names_summary = ", ".join(info["label"].split("—")[0].strip() for _, info in items)

        # Short crisp 1-sentence samples = 1 websocket per voice (2x faster & prevents Edge 1006 stalls)
        entries = []
        for key, info in items:
            short_name = info["label"].split("—")[0].strip()
            if key == "swara":
                sample = f"नमस्ते {user_n}, मैं स्वरा हूँ।"
            elif key == "uzma":
                sample = f"السلام علیکم {user_n}، میں عظمیٰ ہوں۔"
            elif key == "gul":
                sample = f"Salam {user_n}, I am Gul."
            else:
                sample = f"Hi {user_n}, I'm {short_name}."
            entries.append((key, info, sample))

        def _on_start(idx: int, total: int, _key: str, info: dict) -> None:
            if cancel_ev.is_set() or seq != self._request_seq:
                return
            short_name = info["label"].split("—")[0].strip()
            status = f"Voice {idx}/{total}: {short_name}"
            card = f"{idx}/{total} — {info['label']}\nSay 'use {short_name}' to select."
            self.signals.voice_preview_update.emit(status, card)

        def _on_skip(idx: int, total: int, _key: str, info: dict, _err: str) -> None:
            if cancel_ev.is_set() or seq != self._request_seq:
                return
            short_name = info["label"].split("—")[0].strip()
            status = f"Voice {idx}/{total}: {short_name} (skipped)"
            card = f"{idx}/{total} — {info['label']}\nSkipped (service busy) — moving to next voice..."
            self.signals.voice_preview_update.emit(status, card)

        def _worker() -> None:
            try:
                self.tts.audition_voices(
                    entries,
                    on_voice_start=_on_start,
                    on_voice_skip=_on_skip,
                    cancel_event=cancel_ev,
                )
                if cancel_ev.is_set() or seq != self._request_seq:
                    return
                self.signals.voice_preview_update.emit(
                    "Pick a voice",
                    f"Available voices: {names_summary}.\nSay 'use <name>' anytime (e.g. 'use Uzma' or 'use Natasha').",
                )
                self.tts.speak(f"Which voice do you like, {user_n}? Say use followed by its name.")
            except Exception as exc:
                log.exception("Voice audition error: %s", exc)
            finally:
                if seq == self._request_seq and not cancel_ev.is_set():
                    self.signals.speech_done.emit(True)

        threading.Thread(target=_worker, name="LumasVoicePreview", daemon=True).start()

    def select_voice(self, voice_key: str) -> None:
        if voice_key.startswith(CUSTOM_VOICE_PREFIX):
            cv = get_custom_voice_by_id(self.config, voice_key)
            if not cv:
                return
            self._awaiting_voice_choice = False
            self._cancel_event.set()
            self._request_seq += 1
            self.tts.stop()
            self.config.voice = voice_key
            self.config.voice_rate = str(cv.get("rate") or "+0%")
            self.config.voice_pitch = str(cv.get("pitch") or "+0Hz")
            self.config.save_settings()
            if voice_key in self._voice_actions:
                self._voice_actions[voice_key].setChecked(True)
            if self.setup_window is not None:
                self.setup_window.sync_from_config()
            log.info("Switched to custom voice %s (%s)", cv.get("name"), cv.get("method"))
            self._active = True
            self.window.show_active_bubble()
            reply = f"Hey {self.config.user_name}! I'm now using your custom voice {cv.get('name')}."
            self.window.set_reply_text(reply)
            self._speak_async(reply, return_to_listening=True)
            return

        info = VOICE_PACKS.get(voice_key)
        if not info:
            return
        self._awaiting_voice_choice = False
        self._cancel_event.set()
        self._request_seq += 1
        self.tts.stop()
        self.config.voice = info["id"]
        self.config.voice_rate = info["rate"]
        self.config.voice_pitch = info["pitch"]
        self.config.save_settings()
        if voice_key in self._voice_actions:
            self._voice_actions[voice_key].setChecked(True)
        if self.setup_window is not None:
            self.setup_window.sync_from_config()
        log.info("Switched voice to %s", info["id"])

        self._active = True
        self.window.show_active_bubble()
        short_name = info["label"].split("—")[0].strip()
        if voice_key == "swara" and self.config.reply_language == "Hindi":
            reply = f"नमस्ते {self.config.user_name}! अब मैं स्वरा की आवाज़ में बोल रही हूँ।"
        elif voice_key == "uzma":
            reply = f"السلام علیکم {self.config.user_name}، اب میں عظمیٰ کی خالص اردو آواز میں بات کر رہی ہوں۔"
        elif voice_key == "gul" and self.config.reply_language == "Urdu":
            reply = f"السلام علیکم {self.config.user_name}، اب میں گل کی آواز میں بول رہی ہوں۔"
        elif voice_key in {"noor", "noor_warm"}:
            reply = f"Hi {self.config.user_name}, I'm {short_name} now. Calm, warm, and ready whenever you are."
        else:
            reply = f"Hey {self.config.user_name}! I'm now using the {short_name} voice. How do I sound?"
        self.window.set_reply_text(reply)
        self._speak_async(reply, return_to_listening=True)

    @staticmethod
    def _startup_shortcut_path() -> Path:
        appdata = os.environ.get("APPDATA", "")
        return Path(appdata) / r"Microsoft\Windows\Start Menu\Programs\Startup\Lumas Mark.lnk"

    @staticmethod
    def _legacy_startup_shortcut_path() -> Path:
        appdata = os.environ.get("APPDATA", "")
        return Path(appdata) / r"Microsoft\Windows\Start Menu\Programs\Startup\Lumas AI Assistant.lnk"

    @staticmethod
    def _startup_launch_command() -> tuple[Path, str, Path, str]:
        if IS_FROZEN:
            target = Path(sys.executable).resolve()
            args_str = "--background"
            workdir = target.parent
            reg_cmd = f'"{target}" --background'
        else:
            base = Path(__file__).resolve().parent.parent
            venv_pyw = base / ".venv" / "Scripts" / "pythonw.exe"
            target = venv_pyw if venv_pyw.exists() else Path(sys.executable).resolve()
            main_py = base / "main.py"
            args_str = f'"{main_py}" --background'
            workdir = base
            reg_cmd = f'"{target}" "{main_py}" --background'
        return target, args_str, workdir, reg_cmd

    @staticmethod
    def _is_autostart_reg_enabled() -> bool:
        if sys.platform != "win32":
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, STARTUP_REG_NAME)
                return bool(str(val or "").strip())
        except OSError:
            return False
        except Exception:
            return False

    def _is_autostart_enabled(self) -> bool:
        return (
            self._is_autostart_reg_enabled()
            or self._startup_shortcut_path().exists()
            or self._legacy_startup_shortcut_path().exists()
        )

    def set_autostart(self, enabled: bool) -> None:
        lnk = self._startup_shortcut_path()
        legacy = self._legacy_startup_shortcut_path()
        actual = False
        if not enabled:
            if sys.platform == "win32":
                try:
                    import winreg

                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                        try:
                            winreg.DeleteValue(key, STARTUP_REG_NAME)
                        except FileNotFoundError:
                            pass
                except OSError:
                    pass
                except Exception as exc:
                    log.warning("Could not remove startup registry entry: %s", exc)
            for p in (lnk, legacy):
                try:
                    if p.exists():
                        p.unlink()
                except Exception as exc:
                    log.warning("Could not remove startup shortcut %s: %s", p, exc)
            actual = self._is_autostart_enabled()
            self.autostart_action.setChecked(actual)
            if self.setup_window is not None:
                self.setup_window.sync_autostart(actual)
            self.tray.showMessage(APP_NAME, "Run on Windows Startup disabled.", QSystemTrayIcon.MessageIcon.Information, 2500)
            return

        target, args_str, workdir, reg_cmd = self._startup_launch_command()
        reg_ok = False
        if sys.platform == "win32":
            try:
                import winreg

                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, STARTUP_REG_NAME, 0, winreg.REG_SZ, reg_cmd)
                reg_ok = True
            except Exception as exc:
                log.warning("Could not write startup registry entry: %s", exc)

        # Also maintain Startup folder shortcut & remove any legacy pre-v2 link
        try:
            lnk.parent.mkdir(parents=True, exist_ok=True)
            if legacy.exists():
                legacy.unlink()
            esc = lambda s: str(s).replace("'", "''")
            ps = (
                f"$wsh = New-Object -ComObject WScript.Shell; "
                f"$sc = $wsh.CreateShortcut('{esc(lnk)}'); "
                f"$sc.TargetPath = '{esc(target)}'; "
                f"$sc.Arguments = '{esc(args_str)}'; "
                f"$sc.WorkingDirectory = '{esc(workdir)}'; "
                f"$sc.Description = '{esc(APP_NAME)} Floating Voice Assistant'; "
                f"$sc.Save()"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        except Exception as exc:
            log.warning("Could not create startup shortcut: %s", exc)

        actual = reg_ok or lnk.exists()
        self.autostart_action.setChecked(actual)
        if self.setup_window is not None:
            self.setup_window.sync_autostart(actual)
        if actual:
            self.tray.showMessage(APP_NAME, "Run on Windows Startup enabled!", QSystemTrayIcon.MessageIcon.Information, 2500)

    def toggle_autostart(self) -> None:
        self.set_autostart(not self._is_autostart_enabled())

    def clear_memory(self) -> None:
        self.ai.clear_history()
        self.window.set_user_text("")
        self.window.set_reply_text("Current chat memory cleared! Saved older chats are still in memory.")

    def toggle_mute(self) -> None:
        self._muted = not self._muted
        self.listener.set_muted(self._muted)
        self.window.set_muted(self._muted)
        self.tray_mute_action.setChecked(self._muted)
        if self._muted:
            self.window.set_state("standby", "Mic muted")
        elif self._active and not self._busy:
            self.window.set_state("listening", "Listening...")

    def toggle_hotkey(self) -> None:
        """Toggle Lumas open/hidden on Alt+L with debounce so it never spams."""
        now = time.monotonic()
        if now - self._last_hotkey_ts < 0.35:
            return
        self._last_hotkey_ts = now
        if self._active or self.window.isVisible():
            log.info("Alt+L pressed while open — hiding Lumas to standby.")
            self.go_to_standby()
        else:
            log.info("Alt+L pressed while hidden — waking Lumas.")
            self.on_wake("")

    def _pick_siri_greeting(self, group: str = "default") -> str:
        source = get_wake_responses(group, self.config.user_name)
        pool = [g for g in source if g != self._last_greeting] or list(source)
        chosen = random.choice(pool)
        self._last_greeting = chosen
        return chosen

    def on_wake(self, trailing_command: str = "") -> None:
        """Called ONLY from standby (or Alt+L toggle) to wake Lumas."""
        group = getattr(self.listener, "last_wake_group", "default")
        self.listener.last_wake_group = "default"
        self._followup_timer.stop()
        self._cancel_event.set()
        self._request_seq += 1
        self.tts.stop()

        # Every fresh wake starts a new chat; the old chat is saved in memory.
        self.ai.start_new_chat()

        self._active = True
        self._busy = False
        self.listener.set_mode("active")
        self.window.show_active_bubble()
        self.tts.play_wake_chime()

        if trailing_command.strip():
            self.on_command(trailing_command.strip())
            return

        greeting = self._pick_siri_greeting(group)
        self.window.set_user_text("")
        self.window.set_reply_text(greeting)
        self.window.set_state("speaking", "Listening...")
        self._speak_async(greeting, return_to_listening=True)

    def on_command(self, text: str) -> None:
        """Handle a spoken or typed user message."""
        clean = text.strip()
        if not clean:
            return

        self._followup_timer.stop()

        if is_sleep_phrase(clean):
            self.window.set_user_text(clean)
            self.window.set_reply_text("Okay, I'll be right here when you say Hi Lumas!")
            self._speak_async("Okay! Just say Hi Lumas whenever you need me.", return_to_listening=False)
            return

        if self._try_handle_voice_command(clean):
            self.window.set_user_text(clean)
            return

        if not self._active:
            # Typed message while in standby also starts a fresh chat.
            self.ai.start_new_chat()

        self._active = True
        self._busy = True
        self._cancel_event.set()
        cancel_ev = threading.Event()
        self._cancel_event = cancel_ev
        self._request_seq += 1
        seq = self._request_seq

        self.tts.stop()
        self.listener.pause()
        self.listener.set_mode("active")

        self.window.show_active_bubble()
        self.window.set_user_text(clean)
        self.window.set_reply_text("Working & verifying...")
        self.window.set_state("thinking", "Working...")

        def _worker() -> None:
            try:
                reply, model_used = self.ai.ask(
                    clean,
                    pc=self.pc,
                    on_action=lambda msg: self.signals.action_status.emit(msg),
                    stop_event=cancel_ev,
                )
                if seq != self._request_seq or cancel_ev.is_set():
                    return
                self.signals.ai_reply.emit(reply, self.ai.short_model_label(model_used))
            except Exception as exc:
                log.exception("AI error: %s", exc)
                if seq != self._request_seq or cancel_ev.is_set():
                    return
                self.signals.ai_failed.emit(str(exc))

        threading.Thread(target=_worker, name="LumasAIWorker", daemon=True).start()

    def _on_timer_alert(self, msg: str) -> None:
        self._active = True
        self._followup_timer.stop()
        self.window.show_active_bubble()
        self.window.set_user_text("")
        self.window.set_reply_text(msg)
        self.tts.play_wake_chime()
        self.tray.showMessage("Lumas Timer", msg, QSystemTrayIcon.MessageIcon.Information, 5000)
        self._speak_async(msg, return_to_listening=True)

    def _on_action_status(self, msg: str) -> None:
        if self._active:
            self.window.set_state("thinking", msg)
            self.window.set_reply_text(msg)

    def _hide_window_for_screenshot(self) -> None:
        ev = threading.Event()
        self.signals.hide_ui_temp.emit(ev)
        ev.wait(timeout=0.5)

    def _show_window_after_screenshot(self) -> None:
        ev = threading.Event()
        self.signals.show_ui_temp.emit(ev)
        ev.wait(timeout=0.5)

    def _do_hide_temp(self, ev: threading.Event) -> None:
        try:
            self.window.setWindowOpacity(0.0)
            self.app.processEvents()
        finally:
            ev.set()

    def _do_show_temp(self, ev: threading.Event) -> None:
        try:
            self.window.setWindowOpacity(1.0)
            self.app.processEvents()
        finally:
            ev.set()

    def _on_ai_reply(self, reply: str, model_label: str) -> None:
        self.window.set_model_badge(model_label)
        self.window.set_reply_text(reply)
        self.window.set_state("speaking", "Speaking...")
        self._speak_async(reply, return_to_listening=True)

    def _on_ai_failed(self, err_msg: str) -> None:
        self._busy = False
        self.window.set_state("error", "API issue")
        friendly = f"Sorry, I had trouble reaching your AI provider just now. Open {APP_NAME} Settings to verify your key or model."
        self.window.set_reply_text(f"{friendly}\n({err_msg[:110]})")
        self._speak_async(friendly, return_to_listening=True)

    def _on_barge_in(self, trailing_command: str = "") -> None:
        """Stop speaking immediately when user says 'stop' or 'listen' and listen to them."""
        log.info("Interrupting speech via barge-in! trailing=%r", trailing_command)
        self._followup_timer.stop()
        self._cancel_event.set()
        self._request_seq += 1
        self.tts.stop()
        self._busy = False
        self._active = True
        self.window.show_active_bubble()
        self.listener.set_mode("active")
        self.listener.resume(tail_guard=0.18)
        if trailing_command.strip():
            self.on_command(trailing_command.strip())
            return
        self.window.set_state("listening", "Listening...")
        ack = random.choice(["Mm-hmm? Go ahead.", f"I'm listening, {self.config.user_name}.", "Uh-huh?", "Yes?"])
        self.window.set_reply_text(ack)
        self._followup_timer.start(int(self.config.followup_seconds * 1000))

    def _speak_async(self, text: str, return_to_listening: bool) -> None:
        self._busy = True
        seq = self._request_seq
        # Keep mic watching specifically for 'stop' / 'listen' barge-in while speaking!
        self.listener.pause(allow_barge_in=True, spoken_text=text)
        self.window.set_state("speaking", "Speaking... (say 'stop' or 'listen')")

        def _run() -> None:
            self.tts.speak(text)
            if seq == self._request_seq:
                self.signals.speech_done.emit(return_to_listening)

        threading.Thread(target=_run, name="LumasTTSWorker", daemon=True).start()

    def _reset_followup_timer(self) -> None:
        if self._active and not self._busy:
            self._followup_timer.start(int(self.config.followup_seconds * 1000))

    def _on_speech_done(self, return_to_listening: bool) -> None:
        self._busy = False
        if not return_to_listening:
            self.go_to_standby()
            return
        if self._active:
            self.listener.resume(tail_guard=0.28)
            self.listener.set_mode("active")
            self.window.set_state("listening", "Listening..." if not self._muted else "Mic muted")
            self._followup_timer.start(int(self.config.followup_seconds * 1000))
        else:
            self.listener.resume(tail_guard=0.25)
            self.listener.set_mode("standby")

    def go_to_standby(self) -> None:
        log.info("Returning to standby (listening for 'Hi, Lumas').")
        self._followup_timer.stop()
        self._cancel_event.set()
        self._request_seq += 1
        self._busy = False
        self._active = False
        # Save the finished chat to memory before closing the bubble.
        self.ai.end_chat()
        self.tts.stop()
        self.tts.play_sleep_chime()
        self.listener.set_mode("standby")
        self.listener.resume(tail_guard=0.25)
        self.window.show_standby_mode(show_mini_dot=self.config.standby_dot)

    def _on_mic_level(self, level: float) -> None:
        if self._active and not self._busy and not self.tts.is_speaking:
            self.window.set_level(level)
            if level > 0.22:
                self._reset_followup_timer()

    def _on_tts_level(self, level: float) -> None:
        if self._active:
            self.window.set_level(level)

    def _on_status(self, msg: str) -> None:
        log.info("Status: %s", msg)
        if not self._active:
            self.tray.setToolTip(f"Lumas AI — {msg}")

    def _on_error(self, msg: str) -> None:
        log.warning("Listener error: %s", msg)
        if self._active:
            self.window.set_state("error", "Mic notice")
            self.window.set_reply_text(msg)

    def force_quit(self) -> None:
        """Immediately stop and terminate the entire Lumas Mark process (Alt+C)."""
        self.shutdown(force_kill=True)

    def shutdown(self, force_kill: bool = False) -> None:
        log.info("Shutting down Lumas (force_kill=%s)...", force_kill)
        try:
            self._followup_timer.stop()
            self._cancel_event.set()
            self._request_seq += 1
            self.tts.stop()
            self.listener.stop()
            self.ai.end_chat()
            self.ai.close()
            if self._ipc_server is not None:
                self._ipc_server.close()
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
                ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_CLOSE_ID)
            except Exception:
                pass
        try:
            if self.setup_window is not None:
                self.setup_window.hide()
            self.window.hide()
            self.tray.hide()
        except Exception:
            pass
        self.app.quit()
        if force_kill:
            # Guarantee process disappears from Task Manager even if a blocked thread ignores quit
            def _hard_exit() -> None:
                time.sleep(0.5)
                os._exit(0)

            threading.Thread(target=_hard_exit, name="LumasForceExit", daemon=True).start()
