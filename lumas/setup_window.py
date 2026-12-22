"""Lumas Mark Setup & Settings Control Center — Pure Apple Monochrome Edition.

Strict palette: White (#FFFFFF / #F5F5F7), Silver (#D1D1D6 / #AEAEB2 / #8E8E93 / #48484A),
and Black (#000000 / #0E0E10 / #161618 / #1C1C1E / #2C2C2E) ONLY.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import sys
import threading
import webbrowser
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from lumas.ai_client import list_provider_models, test_provider_connection
from lumas.config import (
    APP_NAME,
    APP_VERSION,
    BUBBLE_THEMES,
    CUSTOM_VOICE_METHODS,
    CUSTOM_VOICE_PREFIX,
    DATA_DIR,
    DEFAULT_DATA_SOURCES,
    DEVELOPER_NAME,
    GEMINI_TTS_VOICES,
    GITHUB_REPO_URL,
    LOG_PATH,
    MODEL_NAME,
    MODEL_RELEASE_DATE,
    PREVIOUS_MODEL_DATE,
    PREVIOUS_MODEL_NAME,
    PROVIDER_PRESETS,
    REPLY_LANGUAGES,
    RESOURCE_DIR,
    SLEEP_PHRASES,
    SPEECH_LANGUAGES,
    VOICE_PACKS,
    WAKE_PHRASES,
    LumasConfig,
    custom_voice_method_badge,
    get_custom_voice_by_id,
    get_voice_display,
    make_custom_provider,
    make_custom_voice,
)
from lumas.extra_tools import test_data_source
from lumas.music_recognizer import list_input_devices
from lumas.tts_engine import list_all_edge_voices, list_elevenlabs_voices

log = logging.getLogger(__name__)

# Pure Apple Monochrome Design Tokens (ONLY Black, White, and Silver)
PALETTE = {
    "black": "#000000",
    "header": "#0c0c0e",
    "rail": "#0c0c0e",
    "surface": "#000000",
    "card": "#141416",
    "elevated": "#1c1c1e",
    "selected": "#242426",
    "control": "#1c1c1e",
    "hover": "#2c2c2e",
    "edge": "#262629",
    "edge_strong": "#3a3a3c",
    "line": "#222225",
    "white": "#ffffff",
    "text": "#f5f5f7",
    "secondary": "#d1d1d6",
    "muted": "#8e8e93",
    "dim": "#636366",
    "silver": "#c7c7cc",
    "silver_hover": "#e5e5ea",
    "ink_dark": "#000000",
}

APPLE_QSS = f"""
/* Keep generic containers 100% transparent so NO ugly shade boxes appear inside cards! */
QWidget {{
    background: transparent;
    color: {PALETTE['text']};
    font-family: 'Segoe UI Variable', 'SF Pro Display', 'Segoe UI', sans-serif;
    font-size: 13px;
}}
QDialog, QMainWindow, QWidget#RootShell, QWidget#PageSurface {{
    background: {PALETTE['surface']};
}}
QLabel {{
    background: transparent;
    border: none;
}}
QFrame#HeaderBar {{
    background: {PALETTE['header']};
    border-bottom: 1px solid {PALETTE['line']};
}}
QFrame#FooterBar {{
    background: {PALETTE['header']};
    border-top: 1px solid {PALETTE['line']};
}}
QFrame#SideRail {{
    background: {PALETTE['rail']};
    border-right: 1px solid {PALETTE['line']};
}}
QFrame#Card {{
    background: {PALETTE['card']};
    border: 1px solid {PALETTE['edge']};
    border-radius: 14px;
}}
QFrame#RowDivider {{
    background: {PALETTE['line']};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {PALETTE['elevated']};
    color: {PALETTE['text']};
    border: 1px solid {PALETTE['edge_strong']};
    border-radius: 9px;
    padding: 7px 12px;
    min-height: 20px;
    selection-background-color: {PALETTE['white']};
    selection-color: {PALETTE['ink_dark']};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {PALETTE['silver']};
    background: #222224;
}}
QComboBox::drop-down {{
    border: none;
    background: transparent;
    width: 26px;
}}
QComboBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {PALETTE['silver']};
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background: #141416;
    color: {PALETTE['text']};
    border: 1px solid {PALETTE['edge_strong']};
    border-radius: 10px;
    padding: 5px;
    outline: 0;
    selection-background-color: #2c2c2e;
    selection-color: {PALETTE['white']};
}}
QComboBox QAbstractItemView::item {{
    padding: 7px 10px;
    border-radius: 6px;
    min-height: 22px;
}}
QComboBox QAbstractItemView::item:hover {{
    background: #242426;
    color: {PALETTE['white']};
}}
QSpinBox, QDoubleSpinBox {{
    padding-right: 28px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 24px;
    background: transparent;
    border: none;
    border-left: 1px solid {PALETTE['edge']};
    border-top-right-radius: 8px;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 24px;
    background: transparent;
    border: none;
    border-left: 1px solid {PALETTE['edge']};
    border-bottom-right-radius: 8px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background: #2c2c2e;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-bottom: 4px solid {PALETTE['silver']};
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 4px solid {PALETTE['silver']};
}}
QPushButton {{
    background: {PALETTE['control']};
    color: {PALETTE['text']};
    border: 1px solid {PALETTE['edge_strong']};
    border-radius: 9px;
    padding: 7px 14px;
    font-weight: 500;
}}
QPushButton:hover {{
    background: {PALETTE['hover']};
    border-color: {PALETTE['muted']};
    color: {PALETTE['white']};
}}
QPushButton:pressed {{
    background: #3a3a3c;
}}
QPushButton:disabled {{
    color: {PALETTE['dim']};
    background: #141416;
    border-color: {PALETTE['line']};
}}
QPushButton#PrimaryBtn {{
    background: {PALETTE['white']};
    color: {PALETTE['ink_dark']};
    border: 1px solid {PALETTE['white']};
    border-radius: 9px;
    font-weight: 600;
}}
QPushButton#PrimaryBtn:hover {{
    background: {PALETTE['silver_hover']};
    border-color: {PALETTE['silver_hover']};
    color: {PALETTE['ink_dark']};
}}
QPushButton#PrimaryBtn:pressed {{
    background: {PALETTE['silver']};
    border-color: {PALETTE['silver']};
}}
QPushButton#PrimaryBtn:disabled {{
    background: #3a3a3c;
    color: #8e8e93;
    border-color: #3a3a3c;
}}
QPushButton#GhostDangerBtn {{
    color: {PALETTE['secondary']};
    border: 1px solid {PALETTE['edge_strong']};
    background: #141416;
}}
QPushButton#GhostDangerBtn:hover {{
    background: {PALETTE['hover']};
    border-color: {PALETTE['silver']};
    color: {PALETTE['white']};
}}
QPushButton#NavItem {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 6px 11px;
    text-align: left;
    color: {PALETTE['muted']};
    font-weight: 500;
    font-size: 13px;
}}
QPushButton#NavItem:hover {{
    background: #1c1c1e;
    color: {PALETTE['text']};
}}
QPushButton#NavItem[selected="true"] {{
    background: {PALETTE['selected']};
    border: 1px solid {PALETTE['edge_strong']};
    color: {PALETTE['white']};
    font-weight: 600;
}}
QPushButton#PillBtn {{
    background: transparent;
    color: {PALETTE['muted']};
    border: 1px solid {PALETTE['edge_strong']};
    border-radius: 14px;
    padding: 5px 13px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#PillBtn:hover {{
    color: {PALETTE['white']};
    background: {PALETTE['elevated']};
}}
QPushButton#PillBtn[active="true"] {{
    background: {PALETTE['white']};
    color: {PALETTE['ink_dark']};
    border-color: {PALETTE['white']};
    font-weight: 600;
}}
QListWidget {{
    background: #101012;
    border: 1px solid {PALETTE['edge_strong']};
    border-radius: 10px;
    padding: 4px;
    outline: 0;
}}
QListWidget::item {{
    padding: 7px 10px;
    border-radius: 7px;
    color: {PALETTE['secondary']};
}}
QListWidget::item:hover {{
    background: #1c1c1e;
    color: {PALETTE['white']};
}}
QListWidget::item:selected {{
    background: {PALETTE['white']};
    color: {PALETTE['ink_dark']};
    font-weight: 600;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px 1px 2px 1px;
}}
QScrollBar::handle:vertical {{
    background: #3a3a3c;
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: {PALETTE['muted']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: #3a3a3c;
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {PALETTE['white']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {PALETTE['white']};
    border: 1px solid #8e8e93;
    width: 16px;
    height: 16px;
    margin: -7px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background: {PALETTE['silver_hover']};
}}
QProgressBar {{
    background: {PALETTE['elevated']};
    border: 1px solid {PALETTE['edge_strong']};
    border-radius: 5px;
    height: 10px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {PALETTE['white']};
    border-radius: 4px;
}}
"""


def _esc_amp(text: str) -> str:
    """Escape '&' as '&&' for Qt QPushButton labels so Qt never hides '&' as a mnemonic."""
    return str(text).replace("&", "&&")


def _load_app_icon() -> QIcon:
    for p in (RESOURCE_DIR / "build" / "icon.ico", RESOURCE_DIR / "build" / "icon.png"):
        if p.exists():
            return QIcon(str(p))
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor("#f5f5f7"))
    painter.setPen(QPen(QColor("#48484a"), 2))
    painter.drawEllipse(8, 8, 48, 48)
    painter.end()
    return QIcon(pm)


class ToggleSwitch(QWidget):
    """Animated Apple-style pill toggle switch in pure White, Black & Silver (50x28)."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = bool(checked)
        self._pos = 1.0 if self._checked else 0.0
        self.setFixedSize(50, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QTimer(self)
        self._anim.setInterval(12)
        self._anim.timeout.connect(self._step)

    def _step(self) -> None:
        target = 1.0 if self._checked else 0.0
        diff = target - self._pos
        if abs(diff) < 0.03:
            self._pos = target
            self._anim.stop()
        else:
            self._pos += diff * 0.34
        self.update()

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, val: bool, emit: bool = False) -> None:
        val = bool(val)
        if self._checked != val:
            self._checked = val
            self._anim.start()
            if emit:
                self.toggled.emit(self._checked)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked, emit=True)
            event.accept()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        t = self._pos
        # Track blends smoothly from dark obsidian-silver (#2c2c2e) -> pure Apple white (#f5f5f7)
        tr = int(44 + (245 - 44) * t)
        tg = int(44 + (245 - 44) * t)
        tb = int(46 + (247 - 46) * t)
        br = int(72 + (255 - 72) * t)
        bg = int(72 + (255 - 72) * t)
        bb = int(74 + (255 - 74) * t)

        rect = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        p.setBrush(QColor(tr, tg, tb))
        p.setPen(QPen(QColor(br, bg, bb), 1.0))
        p.drawRoundedRect(rect, 13.25, 13.25)

        # Thumb slides smoothly from x=3 -> x=25, blending silver (#d1d1d6) -> pure black (#0e0e10)
        knob_d = 22.0
        knob_x = 3.0 + (self.width() - knob_d - 6.0) * t
        knob_y = (self.height() - knob_d) / 2.0
        kv = int(209 + (14 - 209) * t)
        # Subtle shadow ring
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 48))
        p.drawEllipse(QRectF(knob_x, knob_y + 1.0, knob_d, knob_d))
        p.setBrush(QColor(kv, kv, min(255, kv + 2)))
        p.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))
        p.end()


class _AsyncSignals(QObject):
    models_loaded = pyqtSignal(str, list, str)  # (provider_id, models, err)
    test_done = pyqtSignal(str, bool, str)  # (key, ok, message)
    mic_level = pyqtSignal(float)
    preview_status = pyqtSignal(str, str, bool)  # (target, msg, is_done)


def _make_divider() -> QFrame:
    d = QFrame()
    d.setObjectName("RowDivider")
    return d


def _make_card() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("Card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(22, 16, 22, 16)
    lay.setSpacing(10)
    return frame, lay


def _make_setting_row(title: str, description: str, control: QWidget) -> QWidget:
    row = QWidget()
    row.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    lay = QHBoxLayout(row)
    lay.setContentsMargins(2, 10, 2, 10)
    lay.setSpacing(24)
    copy_box = QVBoxLayout()
    copy_box.setSpacing(3)
    t_lbl = QLabel(title)
    t_lbl.setStyleSheet(f"font-size: 13.5px; font-weight: 600; color: {PALETTE['text']};")
    copy_box.addWidget(t_lbl)
    if description:
        d_lbl = QLabel(description)
        d_lbl.setWordWrap(True)
        d_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']}; line-height: 1.4;")
        copy_box.addWidget(d_lbl)
    lay.addLayout(copy_box, 1)
    lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return row


def _section_heading(title: str, subtitle: str) -> QWidget:
    w = QWidget()
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 14)
    lay.setSpacing(4)
    h = QLabel(title)
    h.setStyleSheet(f"font-size: 24px; font-weight: 650; color: {PALETTE['white']}; letter-spacing: -0.4px;")
    s = QLabel(subtitle)
    s.setWordWrap(True)
    s.setStyleSheet(f"font-size: 13px; color: {PALETTE['muted']};")
    lay.addWidget(h)
    lay.addWidget(s)
    return w


def _wrap_scroll(inner: QWidget) -> QScrollArea:
    inner.setObjectName("PageSurface")
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setFrameShape(QFrame.Shape.NoFrame)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sc.setWidget(inner)
    return sc


def _badge_label(text: str, inverted: bool = False) -> QLabel:
    """Crisp compact monochrome pill badge (never stretches vertically)."""
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setFixedHeight(24)
    if inverted:
        lbl.setStyleSheet(
            f"color: {PALETTE['ink_dark']}; background: {PALETTE['white']}; "
            f"border: 1px solid {PALETTE['white']}; border-radius: 12px; "
            f"padding: 0px 10px; font-size: 11px; font-weight: 700;"
        )
    else:
        lbl.setStyleSheet(
            f"color: {PALETTE['secondary']}; background: {PALETTE['elevated']}; "
            f"border: 1px solid {PALETTE['edge_strong']}; border-radius: 12px; "
            f"padding: 0px 10px; font-size: 11px; font-weight: 600;"
        )
    return lbl


def _voice_sample_for(key: Optional[str], user_name: str) -> str:
    info = VOICE_PACKS.get(key or "")
    nm = (user_name or "there").strip() or "there"
    if info and info.get("sample"):
        return info["sample"].format(name=nm)
    return f"Hello {nm}, I am ready whenever you need me."


def _open_uri(uri: str) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(uri)  # type: ignore[attr-defined]
        else:
            webbrowser.open(uri)
    except Exception as exc:
        log.warning("Could not open %s: %s", uri, exc)


class ProviderEditorDialog(QDialog):
    """Modal editor with live searchable model list (single-click to pick, zero typing)."""

    def __init__(self, provider: Dict[str, Any], is_new: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(("Add Custom Provider" if is_new else f"Configure {provider.get('name', 'Provider')}") + f" — {APP_NAME}")
        self.setWindowIcon(_load_app_icon())
        self.setObjectName("RootShell")
        self.setMinimumSize(620, 580)
        self.setStyleSheet(APPLE_QSS)
        self.provider = copy.deepcopy(provider)
        self._all_models: List[str] = []
        self._sigs = _AsyncSignals()
        self._sigs.models_loaded.connect(self._on_models_loaded)
        self._sigs.test_done.connect(self._on_test_done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(12)

        hdr = QLabel("Add Custom OpenAI-Compatible Provider" if is_new else f"Configure {provider.get('name', '')}")
        hdr.setStyleSheet(f"font-size: 18px; font-weight: 650; color: {PALETTE['white']};")
        lay.addWidget(hdr)

        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit(str(self.provider.get("name", "")))
        form.addRow("Provider Name:", self.name_edit)

        self.base_url_edit = QLineEdit(str(self.provider.get("base_url", "")))
        self.base_url_edit.setPlaceholderText("https://api.openai.com/v1")
        form.addRow("API Base URL:", self.base_url_edit)

        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit(str(self.provider.get("api_key", "")))
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Paste API key (optional for Ollama / LM Studio)")
        key_row.addWidget(self.api_key_edit, 1)
        self.show_key_btn = QPushButton("Show")
        self.show_key_btn.setFixedWidth(64)
        self.show_key_btn.clicked.connect(self._toggle_key_visibility)
        key_row.addWidget(self.show_key_btn)
        form.addRow("API Key:", key_row)

        model_row = QHBoxLayout()
        self.model_edit = QLineEdit(str(self.provider.get("primary_model", "")))
        self.model_edit.setPlaceholderText("Click 'List Models' and select below")
        model_row.addWidget(self.model_edit, 1)
        self.list_models_btn = QPushButton("List Models")
        self.list_models_btn.setObjectName("PrimaryBtn")
        self.list_models_btn.clicked.connect(self._fetch_models)
        model_row.addWidget(self.list_models_btn)
        form.addRow("Selected Model:", model_row)

        lay.addLayout(form)

        # Inline searchable list of ALL models (single-click selects immediately!)
        list_card, lc = _make_card()
        lh = QHBoxLayout()
        self.model_count_lbl = QLabel("Available Models")
        self.model_count_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {PALETTE['secondary']};")
        lh.addWidget(self.model_count_lbl)
        lh.addStretch(1)
        self.model_filter = QLineEdit()
        self.model_filter.setPlaceholderText("Filter models...")
        self.model_filter.setFixedWidth(210)
        self.model_filter.textChanged.connect(self._filter_list)
        lh.addWidget(self.model_filter)
        lc.addLayout(lh)

        self.model_list = QListWidget()
        self.model_list.setMinimumHeight(140)
        self.model_list.itemClicked.connect(lambda it: self.model_edit.setText(it.text()))
        lc.addWidget(self.model_list)
        lay.addWidget(list_card, 1)

        extra = QFormLayout()
        extra.setSpacing(8)
        self.fallbacks_edit = QLineEdit(", ".join(self.provider.get("fallback_models") or []))
        self.fallbacks_edit.setPlaceholderText("Optional comma-separated fallback model IDs")
        extra.addRow("Fallback Models:", self.fallbacks_edit)

        self.headers_edit = QLineEdit(
            json.dumps(self.provider.get("custom_headers") or {}) if self.provider.get("custom_headers") else ""
        )
        self.headers_edit.setPlaceholderText('Optional JSON headers, e.g. {"HTTP-Referer": "https://example.com"}')
        extra.addRow("Custom Headers:", self.headers_edit)

        self.enabled_toggle = ToggleSwitch(bool(self.provider.get("enabled", True)))
        extra.addRow("Enabled:", self.enabled_toggle)
        lay.addLayout(extra)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        lay.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        self.test_btn = QPushButton("Test Connection")
        self.test_btn.clicked.connect(self._test_conn)
        btn_row.addWidget(self.test_btn)
        btn_row.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = QPushButton("Save Provider")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._accept_save)
        btn_row.addWidget(save_btn)
        lay.addLayout(btn_row)

        # Auto-load models if key or local server is already set
        base = self.base_url_edit.text().strip().lower()
        if self.api_key_edit.text().strip() or any(h in base for h in ("localhost", "127.0.0.1")):
            QTimer.singleShot(120, self._fetch_models)

    def _toggle_key_visibility(self) -> None:
        if self.api_key_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.show_key_btn.setText("Hide")
        else:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.show_key_btn.setText("Show")

    def _parse_headers(self) -> Dict[str, str]:
        raw = self.headers_edit.text().strip()
        if not raw:
            return {}
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Headers must be a JSON object.")
        return {str(k): str(v) for k, v in data.items()}

    def _fetch_models(self) -> None:
        base = self.base_url_edit.text().strip()
        key = self.api_key_edit.text().strip()
        try:
            hdrs = self._parse_headers()
        except Exception as exc:
            self.status_lbl.setText(f"Invalid headers JSON: {exc}")
            return
        self.list_models_btn.setEnabled(False)
        self.status_lbl.setText("Fetching all available models...")
        self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")

        def _work() -> None:
            try:
                ms = list_provider_models(base, key, hdrs)
                self._sigs.models_loaded.emit("dlg", ms, "")
            except Exception as exc:
                self._sigs.models_loaded.emit("dlg", [], str(exc))

        threading.Thread(target=_work, daemon=True).start()

    def _on_models_loaded(self, _pid: str, models: list, err: str) -> None:
        self.list_models_btn.setEnabled(True)
        if err:
            self.status_lbl.setText(f"Could not list models: {err}")
            self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['secondary']};")
            return
        self._all_models = list(models)
        self._filter_list(self.model_filter.text())
        self.model_count_lbl.setText(f"Available Models ({len(models)}) — click to select")
        self.status_lbl.setText(f"Loaded {len(models)} models. Click any model in the list to select it.")
        self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['text']};")

    def _filter_list(self, q: str) -> None:
        ql = q.strip().lower()
        cur = self.model_edit.text().strip()
        self.model_list.clear()
        for m in self._all_models:
            if not ql or ql in m.lower():
                item = QListWidgetItem(m)
                self.model_list.addItem(item)
                if m == cur:
                    self.model_list.setCurrentItem(item)

    def _test_conn(self) -> None:
        base = self.base_url_edit.text().strip()
        key = self.api_key_edit.text().strip()
        mdl = self.model_edit.text().strip()
        try:
            hdrs = self._parse_headers()
        except Exception as exc:
            self.status_lbl.setText(f"Invalid headers JSON: {exc}")
            return
        self.test_btn.setEnabled(False)
        self.status_lbl.setText("Testing connection...")
        self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")

        def _work() -> None:
            ok, msg = test_provider_connection(base, key, mdl, hdrs)
            self._sigs.test_done.emit("dlg", ok, msg)

        threading.Thread(target=_work, daemon=True).start()

    def _on_test_done(self, _k: str, ok: bool, msg: str) -> None:
        self.test_btn.setEnabled(True)
        self.status_lbl.setText(msg)
        self.status_lbl.setStyleSheet(
            f"font-size: 12px; color: {PALETTE['white'] if ok else PALETTE['secondary']};"
        )

    def _accept_save(self) -> None:
        base = self.base_url_edit.text().strip().rstrip("/")
        if not base:
            QMessageBox.warning(self, APP_NAME, "Please enter an API Base URL.")
            return
        try:
            hdrs = self._parse_headers()
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Custom headers must be valid JSON: {exc}")
            return
        self.provider["name"] = self.name_edit.text().strip() or "Custom Provider"
        self.provider["base_url"] = base
        self.provider["api_key"] = self.api_key_edit.text().strip()
        self.provider["primary_model"] = self.model_edit.text().strip()
        self.provider["fallback_models"] = [
            m.strip() for m in self.fallbacks_edit.text().split(",") if m.strip()
        ]
        self.provider["custom_headers"] = hdrs
        self.provider["enabled"] = self.enabled_toggle.isChecked()
        self.accept()


class _VoiceModalSignals(QObject):
    voices_loaded = pyqtSignal(str, list, str)  # (kind, items, err)
    preview_done = pyqtSignal(bool, str)


class CustomVoiceEditorDialog(QDialog):
    """Apple monochrome modal to add/edit custom voice models using 6 methods (like custom AI models)."""

    def __init__(
        self,
        voice: Optional[Dict[str, Any]] = None,
        tts: Any = None,
        user_name: str = DEVELOPER_NAME,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.tts = tts
        self._user_name = (user_name or DEVELOPER_NAME).strip() or DEVELOPER_NAME
        self._is_new = voice is None
        self.voice: Dict[str, Any] = copy.deepcopy(voice) if voice else make_custom_voice("edge_neural", "")
        self._method = str(self.voice.get("method") or "edge_neural")
        if self._method not in {m["id"] for m in CUSTOM_VOICE_METHODS}:
            self._method = "edge_neural"
        self._edge_catalog: List[Dict[str, str]] = []
        self._el_catalog: List[Dict[str, str]] = []
        self._sigs = _VoiceModalSignals()
        self._sigs.voices_loaded.connect(self._on_voices_loaded)
        self._sigs.preview_done.connect(self._on_preview_done)

        title_base = "Add Custom Voice Model" if self._is_new else f"Configure {self.voice.get('name', 'Voice')}"
        self.setWindowTitle(f"{title_base} — {APP_NAME}")
        self.setWindowIcon(_load_app_icon())
        self.setObjectName("RootShell")
        self.setMinimumSize(690, 650)
        self.setStyleSheet(APPLE_QSS)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)

        hdr = QLabel(title_base)
        hdr.setStyleSheet(f"font-size: 18px; font-weight: 650; color: {PALETTE['white']};")
        lay.addWidget(hdr)

        # Common fields: Display Name + Method pills
        top_form = QFormLayout()
        top_form.setSpacing(8)
        self.name_edit = QLineEdit(str(self.voice.get("name", "")))
        self.name_edit.setPlaceholderText("e.g. Asad Urdu, Gemini Kore, My ElevenLabs Clone, Piper Local")
        top_form.addRow("Display Name:", self.name_edit)
        lay.addLayout(top_form)

        pill_row = QHBoxLayout()
        pill_row.setSpacing(6)
        self._method_btns: Dict[str, QPushButton] = {}
        for meta in CUSTOM_VOICE_METHODS:
            b = QPushButton(_esc_amp(meta["badge"]))
            b.setObjectName("PillBtn")
            b.setProperty("active", "true" if meta["id"] == self._method else "false")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, mid=meta["id"]: self._select_method(mid))
            pill_row.addWidget(b)
            self._method_btns[meta["id"]] = b
        pill_row.addStretch(1)
        lay.addLayout(pill_row)

        self.method_desc_lbl = QLabel("")
        self.method_desc_lbl.setWordWrap(True)
        self.method_desc_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        lay.addWidget(self.method_desc_lbl)

        # Stacked forms for all 6 methods
        card, cl = _make_card()
        self.method_stack = QStackedWidget()
        self._method_indices: Dict[str, int] = {}
        builders = [
            ("edge_neural", self._build_edge_form),
            ("openai_tts", self._build_openai_form),
            ("elevenlabs", self._build_elevenlabs_form),
            ("gemini_tts", self._build_gemini_form),
            ("custom_http", self._build_http_form),
            ("local_cmd", self._build_local_cmd_form),
        ]
        for idx, (mid, fn) in enumerate(builders):
            self._method_indices[mid] = idx
            self.method_stack.addWidget(fn())
        cl.addWidget(self.method_stack)
        lay.addWidget(card, 1)

        # Shared sample preview & status bar
        prev_card, pcl = _make_card()
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.sample_edit = QLineEdit(
            str(self.voice.get("sample") or f"Hello {self._user_name}, this is my custom voice model.")
        )
        self.sample_edit.setPlaceholderText("Sample text to preview this custom voice...")
        prow.addWidget(self.sample_edit, 1)
        self.prev_btn = QPushButton("▸ Preview Voice")
        self.prev_btn.setObjectName("PrimaryBtn")
        self.prev_btn.clicked.connect(self._preview_draft)
        prow.addWidget(self.prev_btn)
        stop_btn = QPushButton("■ Stop")
        stop_btn.clicked.connect(lambda: (self.tts and self.tts.stop(), self.status_lbl.setText("Stopped.")))
        prow.addWidget(stop_btn)
        pcl.addLayout(prow)

        self.status_lbl = QLabel("Test your voice right here before saving — zero silent fallback.")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        pcl.addWidget(self.status_lbl)
        lay.addWidget(prev_card)

        # Bottom controls
        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.enabled_sw = ToggleSwitch(bool(self.voice.get("enabled", True)))
        en_lbl = QLabel("Enabled")
        en_lbl.setStyleSheet(f"font-size: 12.5px; color: {PALETTE['secondary']};")
        btns.addWidget(self.enabled_sw)
        btns.addWidget(en_lbl)
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)
        save_btn = QPushButton("Save Voice Model")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._accept_save)
        btns.addWidget(save_btn)
        lay.addLayout(btns)

        self._select_method(self._method)

    def _make_key_row(self, initial: str, placeholder: str) -> tuple[QWidget, QLineEdit]:
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(6)
        edit = QLineEdit(initial)
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setPlaceholderText(placeholder)
        btn = QPushButton("Show")
        btn.setFixedWidth(60)
        def _toggle():
            if edit.echoMode() == QLineEdit.EchoMode.Password:
                edit.setEchoMode(QLineEdit.EchoMode.Normal)
                btn.setText("Hide")
            else:
                edit.setEchoMode(QLineEdit.EchoMode.Password)
                btn.setText("Show")
        btn.clicked.connect(_toggle)
        wl.addWidget(edit, 1)
        wl.addWidget(btn)
        return wrap, edit

    # ── Method 1: Edge Neural Voice ID ────────────────────────────────────
    def _build_edge_form(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        vrow = QHBoxLayout()
        self.edge_vid_edit = QLineEdit(
            str(self.voice.get("voice_id") or "") if self._method == "edge_neural" else ""
        )
        self.edge_vid_edit.setPlaceholderText("e.g. ur-PK-AsadNeural, en-GB-MaisieNeural, hi-IN-MadhurNeural")
        vrow.addWidget(self.edge_vid_edit, 1)
        self.edge_fetch_btn = QPushButton("List All Edge Voices")
        self.edge_fetch_btn.setObjectName("PrimaryBtn")
        self.edge_fetch_btn.clicked.connect(self._fetch_edge_catalog)
        vrow.addWidget(self.edge_fetch_btn)
        form.addRow("Edge Voice ID:", vrow)

        rp = QHBoxLayout()
        self.edge_rate_edit = QLineEdit(str(self.voice.get("rate") or "+0%"))
        self.edge_rate_edit.setFixedWidth(90)
        self.edge_pitch_edit = QLineEdit(str(self.voice.get("pitch") or "+0Hz"))
        self.edge_pitch_edit.setFixedWidth(90)
        rp.addWidget(QLabel("Rate:"))
        rp.addWidget(self.edge_rate_edit)
        rp.addSpacing(16)
        rp.addWidget(QLabel("Pitch:"))
        rp.addWidget(self.edge_pitch_edit)
        rp.addStretch(1)
        form.addRow("Tuning:", rp)
        lay.addLayout(form)

        self.edge_filter = QLineEdit()
        self.edge_filter.setPlaceholderText("Filter 300+ voices (e.g. ur-, hi-, en-GB, Female, Male, Asad)...")
        self.edge_filter.textChanged.connect(self._filter_edge_list)
        lay.addWidget(self.edge_filter)

        self.edge_list = QListWidget()
        self.edge_list.setMinimumHeight(175)
        self.edge_list.itemClicked.connect(self._on_edge_item_clicked)
        lay.addWidget(self.edge_list, 1)
        return w

    # ── Method 2: OpenAI-Compatible TTS API ───────────────────────────────
    def _build_openai_form(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        presets = QHBoxLayout()
        presets.setSpacing(6)
        plbl = QLabel("Quick Presets:")
        plbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        presets.addWidget(plbl)
        for label, burl, mdl, vid in [
            ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini-tts", "nova"),
            ("Kokoro Local", "http://localhost:8880/v1", "kokoro", "af_sky"),
            ("Groq PlayAI", "https://api.groq.com/openai/v1", "playai-tts", "Celeste-PlayAI"),
        ]:
            pb = QPushButton(label)
            pb.clicked.connect(
                lambda _c, u=burl, m=mdl, v=vid: (
                    self.oa_base_edit.setText(u),
                    self.oa_model_edit.setText(m),
                    self.oa_voice_edit.setText(v),
                )
            )
            presets.addWidget(pb)
        presets.addStretch(1)
        lay.addLayout(presets)

        form = QFormLayout()
        form.setSpacing(8)
        self.oa_base_edit = QLineEdit(
            str(self.voice.get("base_url") or "https://api.openai.com/v1") if self._method == "openai_tts" else "https://api.openai.com/v1"
        )
        form.addRow("API Base URL:", self.oa_base_edit)
        kw, self.oa_key_edit = self._make_key_row(
            str(self.voice.get("api_key") or "") if self._method == "openai_tts" else "",
            "Optional for local servers like Kokoro / AllTalk",
        )
        form.addRow("API Key:", kw)
        self.oa_model_edit = QLineEdit(
            str(self.voice.get("model") or "tts-1") if self._method == "openai_tts" else "tts-1"
        )
        form.addRow("Model ID:", self.oa_model_edit)
        self.oa_voice_edit = QLineEdit(
            str(self.voice.get("voice_id") or "nova") if self._method == "openai_tts" else "nova"
        )
        form.addRow("Voice Name:", self.oa_voice_edit)
        self.oa_speed_spin = QDoubleSpinBox()
        self.oa_speed_spin.setRange(0.5, 2.0)
        self.oa_speed_spin.setSingleStep(0.05)
        self.oa_speed_spin.setValue(float(self.voice.get("speed") or 1.0))
        self.oa_speed_spin.setFixedWidth(110)
        form.addRow("Speed:", self.oa_speed_spin)
        self.oa_inst_edit = QLineEdit(
            str(self.voice.get("instructions") or "") if self._method == "openai_tts" else ""
        )
        self.oa_inst_edit.setPlaceholderText("Optional tone prompt (e.g. Speak warmly and softly)")
        form.addRow("Instructions:", self.oa_inst_edit)
        self.oa_hdrs_edit = QLineEdit(
            json.dumps(self.voice.get("custom_headers") or {}) if (self._method == "openai_tts" and self.voice.get("custom_headers")) else ""
        )
        self.oa_hdrs_edit.setPlaceholderText('Optional JSON headers, e.g. {"X-Title": "Lumas"}')
        form.addRow("Custom Headers:", self.oa_hdrs_edit)
        lay.addLayout(form)
        lay.addStretch(1)
        return w

    # ── Method 3: ElevenLabs Voice / Clone ────────────────────────────────
    def _build_elevenlabs_form(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        kw, self.el_key_edit = self._make_key_row(
            str(self.voice.get("api_key") or "") if self._method == "elevenlabs" else "",
            "xi-api-key from ElevenLabs dashboard",
        )
        form.addRow("API Key:", kw)

        vrow = QHBoxLayout()
        self.el_vid_edit = QLineEdit(
            str(self.voice.get("voice_id") or "") if self._method == "elevenlabs" else ""
        )
        self.el_vid_edit.setPlaceholderText("Paste Voice ID or click 'Fetch My Voices'")
        vrow.addWidget(self.el_vid_edit, 1)
        self.el_fetch_btn = QPushButton("Fetch My Voices")
        self.el_fetch_btn.setObjectName("PrimaryBtn")
        self.el_fetch_btn.clicked.connect(self._fetch_el_catalog)
        vrow.addWidget(self.el_fetch_btn)
        form.addRow("Voice ID:", vrow)

        self.el_model_combo = QComboBox()
        self.el_model_combo.setEditable(True)
        self.el_model_combo.addItems([
            "eleven_multilingual_v2",
            "eleven_flash_v2_5",
            "eleven_turbo_v2_5",
            "eleven_monolingual_v1",
        ])
        self.el_model_combo.setCurrentText(
            str(self.voice.get("model") or "eleven_multilingual_v2") if self._method == "elevenlabs" else "eleven_multilingual_v2"
        )
        form.addRow("Model ID:", self.el_model_combo)

        st_row = QHBoxLayout()
        self.el_stab_spin = QDoubleSpinBox()
        self.el_stab_spin.setRange(0.0, 1.0)
        self.el_stab_spin.setSingleStep(0.05)
        self.el_stab_spin.setValue(float(self.voice.get("stability", 0.5)))
        self.el_stab_spin.setFixedWidth(90)
        self.el_sim_spin = QDoubleSpinBox()
        self.el_sim_spin.setRange(0.0, 1.0)
        self.el_sim_spin.setSingleStep(0.05)
        self.el_sim_spin.setValue(float(self.voice.get("similarity", 0.75)))
        self.el_sim_spin.setFixedWidth(90)
        st_row.addWidget(QLabel("Stability:"))
        st_row.addWidget(self.el_stab_spin)
        st_row.addSpacing(14)
        st_row.addWidget(QLabel("Similarity:"))
        st_row.addWidget(self.el_sim_spin)
        st_row.addStretch(1)
        form.addRow("Voice Settings:", st_row)

        self.el_base_edit = QLineEdit(
            str(self.voice.get("base_url") or "https://api.elevenlabs.io/v1") if self._method == "elevenlabs" else "https://api.elevenlabs.io/v1"
        )
        form.addRow("Base URL:", self.el_base_edit)
        lay.addLayout(form)

        self.el_list = QListWidget()
        self.el_list.setMinimumHeight(105)
        self.el_list.itemClicked.connect(self._on_el_item_clicked)
        lay.addWidget(self.el_list, 1)
        return w

    # ── Method 4: Google Gemini TTS ───────────────────────────────────────
    def _build_gemini_form(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(9)
        kw, self.gm_key_edit = self._make_key_row(
            str(self.voice.get("api_key") or "") if self._method == "gemini_tts" else "",
            "AIza... key from Google AI Studio",
        )
        form.addRow("Gemini API Key:", kw)

        self.gm_model_combo = QComboBox()
        self.gm_model_combo.setEditable(True)
        self.gm_model_combo.addItems([
            "gemini-2.5-flash-preview-tts",
            "gemini-2.5-pro-preview-tts",
        ])
        self.gm_model_combo.setCurrentText(
            str(self.voice.get("model") or "gemini-2.5-flash-preview-tts") if self._method == "gemini_tts" else "gemini-2.5-flash-preview-tts"
        )
        form.addRow("Model ID:", self.gm_model_combo)

        self.gm_voice_combo = QComboBox()
        self.gm_voice_combo.setEditable(True)
        self.gm_voice_combo.addItems(GEMINI_TTS_VOICES)
        self.gm_voice_combo.setCurrentText(
            str(self.voice.get("voice_id") or "Kore") if self._method == "gemini_tts" else "Kore"
        )
        form.addRow("Voice Name:", self.gm_voice_combo)

        self.gm_inst_edit = QLineEdit(
            str(self.voice.get("instructions") or "") if self._method == "gemini_tts" else ""
        )
        self.gm_inst_edit.setPlaceholderText("e.g. Say warmly and gently in natural conversational Urdu")
        form.addRow("Style Prompt:", self.gm_inst_edit)

        self.gm_base_edit = QLineEdit(
            str(self.voice.get("base_url") or "https://generativelanguage.googleapis.com/v1beta")
            if self._method == "gemini_tts"
            else "https://generativelanguage.googleapis.com/v1beta"
        )
        form.addRow("Base URL:", self.gm_base_edit)
        lay.addLayout(form)

        note = QLabel(
            "Uses Google Gemini generateContent with responseModalities=['AUDIO'] and decodes 24kHz PCM natively."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        lay.addWidget(note)
        lay.addStretch(1)
        return w

    # ── Method 5: Custom HTTP / REST Webhook ──────────────────────────────
    def _build_http_form(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        self.ht_verb_combo = QComboBox()
        self.ht_verb_combo.addItems(["POST", "GET", "PUT"])
        self.ht_verb_combo.setCurrentText(str(self.voice.get("http_method") or "POST"))
        self.ht_verb_combo.setFixedWidth(110)
        form.addRow("HTTP Method:", self.ht_verb_combo)

        self.ht_url_edit = QLineEdit(
            str(self.voice.get("base_url") or "") if self._method == "custom_http" else ""
        )
        self.ht_url_edit.setPlaceholderText("https://my-tts.example.com/speak  (supports {text}, {voice}, {model})")
        form.addRow("Endpoint URL:", self.ht_url_edit)

        kw, self.ht_key_edit = self._make_key_row(
            str(self.voice.get("api_key") or "") if self._method == "custom_http" else "",
            "Optional Bearer token",
        )
        form.addRow("API Key:", kw)

        self.ht_voice_edit = QLineEdit(
            str(self.voice.get("voice_id") or "") if self._method == "custom_http" else ""
        )
        self.ht_voice_edit.setPlaceholderText("Optional voice parameter substituted into {{voice}}")
        form.addRow("Voice Param:", self.ht_voice_edit)

        self.ht_hdrs_edit = QLineEdit(
            json.dumps(self.voice.get("custom_headers") or {}) if (self._method == "custom_http" and self.voice.get("custom_headers")) else ""
        )
        self.ht_hdrs_edit.setPlaceholderText('Optional JSON headers, e.g. {"x-api-key": "abc"}')
        form.addRow("Headers JSON:", self.ht_hdrs_edit)
        lay.addLayout(form)

        bl = QLabel("JSON Body Template (for POST/PUT — use {{text}}, {{voice}}, {{model}}):")
        bl.setStyleSheet(f"font-size: 12px; color: {PALETTE['secondary']};")
        lay.addWidget(bl)
        self.ht_body_edit = QPlainTextEdit(
            str(self.voice.get("body_template") or '{\n  "text": "{{text}}",\n  "voice": "{{voice}}"\n}')
            if self._method == "custom_http"
            else '{\n  "text": "{{text}}",\n  "voice": "{{voice}}"\n}'
        )
        self.ht_body_edit.setMinimumHeight(88)
        lay.addWidget(self.ht_body_edit, 1)
        return w

    # ── Method 6: Local CLI / ONNX Model File ─────────────────────────────
    def _build_local_cmd_form(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        presets = QHBoxLayout()
        presets.setSpacing(6)
        plbl = QLabel("Quick Presets:")
        plbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        presets.addWidget(plbl)
        p_piper = QPushButton("Piper ONNX")
        p_piper.clicked.connect(
            lambda: self.lc_cmd_edit.setText('piper.exe --model "{model}" --output_file "{output}"')
        )
        presets.addWidget(p_piper)
        p_sapi = QPushButton("PowerShell SAPI")
        p_sapi.clicked.connect(
            lambda: self.lc_cmd_edit.setText(
                'powershell -NoProfile -Command "Add-Type -AssemblyName System.Speech; '
                '$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; '
                '$s.SetOutputToWaveFile(\'{output}\'); $s.Speak(\'{text}\'); $s.Dispose()"'
            )
        )
        presets.addWidget(p_sapi)
        presets.addStretch(1)
        lay.addLayout(presets)

        form = QFormLayout()
        form.setSpacing(9)
        mrow = QHBoxLayout()
        self.lc_model_edit = QLineEdit(
            str(self.voice.get("model_path") or "") if self._method == "local_cmd" else ""
        )
        self.lc_model_edit.setPlaceholderText("Optional path to .onnx / .pth / .pt / .bin voice model")
        mrow.addWidget(self.lc_model_edit, 1)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_local_model)
        mrow.addWidget(browse_btn)
        form.addRow("Model File:", mrow)

        self.lc_voice_edit = QLineEdit(
            str(self.voice.get("voice_id") or "") if self._method == "local_cmd" else ""
        )
        self.lc_voice_edit.setPlaceholderText("Optional {voice} flag/speaker name")
        form.addRow("Voice Arg:", self.lc_voice_edit)
        lay.addLayout(form)

        cl = QLabel("Command Template (tokens: {text}, {output}, {model}, {voice}):")
        cl.setStyleSheet(f"font-size: 12px; color: {PALETTE['secondary']};")
        lay.addWidget(cl)
        self.lc_cmd_edit = QLineEdit(
            str(self.voice.get("command_template") or 'piper.exe --model "{model}" --output_file "{output}"')
            if self._method == "local_cmd"
            else 'piper.exe --model "{model}" --output_file "{output}"'
        )
        lay.addWidget(self.lc_cmd_edit)

        note = QLabel(
            "Runs safely with shell=False. If {text} is omitted (like Piper), spoken text is piped via stdin and WAV/MP3 is read from {output}."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        lay.addWidget(note)
        lay.addStretch(1)
        return w

    def _select_method(self, mid: str) -> None:
        self._method = mid
        for k, b in self._method_btns.items():
            b.setProperty("active", "true" if k == mid else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self.method_stack.setCurrentIndex(self._method_indices[mid])
        meta = next((m for m in CUSTOM_VOICE_METHODS if m["id"] == mid), None)
        self.method_desc_lbl.setText(meta["summary"] if meta else "")

    def _browse_local_model(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Local Voice Model File",
            "",
            "Voice Models (*.onnx *.pth *.pt *.bin *.safetensors);;All Files (*.*)",
        )
        if path:
            self.lc_model_edit.setText(path)
            if not self.name_edit.text().strip():
                self.name_edit.setText(os.path.splitext(os.path.basename(path))[0])

    def _fetch_edge_catalog(self) -> None:
        self.edge_fetch_btn.setEnabled(False)
        self.status_lbl.setText("Loading all Microsoft Edge neural voices...")
        def _w():
            try:
                vs = list_all_edge_voices()
                self._sigs.voices_loaded.emit("edge", vs, "")
            except Exception as exc:
                self._sigs.voices_loaded.emit("edge", [], str(exc))
        threading.Thread(target=_w, daemon=True).start()

    def _fetch_el_catalog(self) -> None:
        key = self.el_key_edit.text().strip()
        base = self.el_base_edit.text().strip()
        self.el_fetch_btn.setEnabled(False)
        self.status_lbl.setText("Fetching voices from ElevenLabs...")
        def _w():
            try:
                vs = list_elevenlabs_voices(key, base)
                self._sigs.voices_loaded.emit("elevenlabs", vs, "")
            except Exception as exc:
                self._sigs.voices_loaded.emit("elevenlabs", [], str(exc))
        threading.Thread(target=_w, daemon=True).start()

    def _on_voices_loaded(self, kind: str, items: list, err: str) -> None:
        if kind == "edge":
            self.edge_fetch_btn.setEnabled(True)
            if err:
                self.status_lbl.setText(f"Could not list Edge voices: {err}")
                return
            self._edge_catalog = list(items)
            self._filter_edge_list(self.edge_filter.text())
            self.status_lbl.setText(f"Loaded {len(items)} Edge neural voices — click any row to select.")
        elif kind == "elevenlabs":
            self.el_fetch_btn.setEnabled(True)
            if err:
                self.status_lbl.setText(f"Could not fetch ElevenLabs voices: {err}")
                return
            self._el_catalog = list(items)
            self.el_list.clear()
            for v in items:
                it = QListWidgetItem(v["label"])
                it.setData(Qt.ItemDataRole.UserRole, v)
                self.el_list.addItem(it)
            self.status_lbl.setText(f"Loaded {len(items)} ElevenLabs voices — click any row to select.")

    def _filter_edge_list(self, q: str) -> None:
        ql = q.strip().lower()
        self.edge_list.clear()
        for v in self._edge_catalog:
            if not ql or ql in v["label"].lower():
                it = QListWidgetItem(v["label"])
                it.setData(Qt.ItemDataRole.UserRole, v)
                self.edge_list.addItem(it)

    def _on_edge_item_clicked(self, item: QListWidgetItem) -> None:
        v = item.data(Qt.ItemDataRole.UserRole) or {}
        vid = str(v.get("id") or "")
        self.edge_vid_edit.setText(vid)
        if not self.name_edit.text().strip() and vid:
            short = vid.split("-")[-1].replace("Neural", "")
            self.name_edit.setText(f"{short} ({v.get('locale', '')})")

    def _on_el_item_clicked(self, item: QListWidgetItem) -> None:
        v = item.data(Qt.ItemDataRole.UserRole) or {}
        self.el_vid_edit.setText(str(v.get("id") or ""))
        if not self.name_edit.text().strip() and v.get("name"):
            self.name_edit.setText(str(v["name"]))

    def _build_draft(self, validate: bool = True) -> Optional[Dict[str, Any]]:
        m = self._method
        existing_id = str(self.voice.get("id") or "")
        name = self.name_edit.text().strip()
        sample = self.sample_edit.text().strip()
        enabled = self.enabled_sw.isChecked()

        def _parse_hdrs(raw: str) -> Dict[str, str]:
            s = raw.strip()
            if not s:
                return {}
            data = json.loads(s)
            if not isinstance(data, dict):
                raise ValueError("Headers must be a JSON object.")
            return {str(k): str(v) for k, v in data.items()}

        try:
            if m == "edge_neural":
                vid = self.edge_vid_edit.text().strip()
                if validate and not vid:
                    raise ValueError("Please enter or select an Edge Neural Voice ID.")
                return make_custom_voice(
                    m, name or vid or "Edge Voice",
                    voice_id=vid,
                    rate=self.edge_rate_edit.text().strip() or "+0%",
                    pitch=self.edge_pitch_edit.text().strip() or "+0Hz",
                    sample=sample, enabled=enabled, existing_id=existing_id,
                )
            if m == "openai_tts":
                base = self.oa_base_edit.text().strip()
                if validate and not base:
                    raise ValueError("Please enter an API Base URL.")
                return make_custom_voice(
                    m, name or self.oa_voice_edit.text().strip() or "OpenAI Voice",
                    base_url=base,
                    api_key=self.oa_key_edit.text().strip(),
                    model=self.oa_model_edit.text().strip() or "tts-1",
                    voice_id=self.oa_voice_edit.text().strip() or "nova",
                    speed=self.oa_speed_spin.value(),
                    instructions=self.oa_inst_edit.text().strip(),
                    custom_headers=_parse_hdrs(self.oa_hdrs_edit.text()),
                    sample=sample, enabled=enabled, existing_id=existing_id,
                )
            if m == "elevenlabs":
                key = self.el_key_edit.text().strip()
                vid = self.el_vid_edit.text().strip()
                if validate and (not key or not vid):
                    raise ValueError("Please enter both your ElevenLabs API Key and Voice ID.")
                return make_custom_voice(
                    m, name or "ElevenLabs Voice",
                    base_url=self.el_base_edit.text().strip() or "https://api.elevenlabs.io/v1",
                    api_key=key,
                    voice_id=vid,
                    model=self.el_model_combo.currentText().strip() or "eleven_multilingual_v2",
                    stability=self.el_stab_spin.value(),
                    similarity=self.el_sim_spin.value(),
                    sample=sample, enabled=enabled, existing_id=existing_id,
                )
            if m == "gemini_tts":
                key = self.gm_key_edit.text().strip()
                vid = self.gm_voice_combo.currentText().strip() or "Kore"
                if validate and not key:
                    raise ValueError("Please enter your Google Gemini API Key.")
                return make_custom_voice(
                    m, name or f"Gemini {vid}",
                    base_url=self.gm_base_edit.text().strip() or "https://generativelanguage.googleapis.com/v1beta",
                    api_key=key,
                    model=self.gm_model_combo.currentText().strip() or "gemini-2.5-flash-preview-tts",
                    voice_id=vid,
                    instructions=self.gm_inst_edit.text().strip(),
                    sample=sample, enabled=enabled, existing_id=existing_id,
                )
            if m == "custom_http":
                url = self.ht_url_edit.text().strip()
                body_tpl = self.ht_body_edit.toPlainText().strip()
                if validate and not url:
                    raise ValueError("Please enter an Endpoint URL.")
                if body_tpl and self.ht_verb_combo.currentText() != "GET":
                    json.loads(body_tpl)
                return make_custom_voice(
                    m, name or "Custom HTTP Voice",
                    base_url=url,
                    api_key=self.ht_key_edit.text().strip(),
                    voice_id=self.ht_voice_edit.text().strip(),
                    http_method=self.ht_verb_combo.currentText(),
                    body_template=body_tpl,
                    custom_headers=_parse_hdrs(self.ht_hdrs_edit.text()),
                    sample=sample, enabled=enabled, existing_id=existing_id,
                )
            if m == "local_cmd":
                cmd = self.lc_cmd_edit.text().strip()
                if validate and not cmd:
                    raise ValueError("Please enter a CLI command template.")
                return make_custom_voice(
                    m, name or "Local CLI Voice",
                    command_template=cmd,
                    model_path=self.lc_model_edit.text().strip(),
                    voice_id=self.lc_voice_edit.text().strip(),
                    sample=sample, enabled=enabled, existing_id=existing_id,
                )
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return None
        return None

    def _preview_draft(self) -> None:
        if not self.tts:
            self.status_lbl.setText("Audio engine is unavailable in this preview context.")
            return
        draft = self._build_draft(validate=True)
        if not draft:
            return
        sample = self.sample_edit.text().strip() or f"Hello {self._user_name}, testing my custom voice."
        self.status_lbl.setText(f"Synthesizing {draft['name']} ({custom_voice_method_badge(draft['method'])})...")
        def _run():
            err_box: List[str] = []
            self.tts.speak(
                sample,
                rate_override=draft.get("rate", "+0%"),
                pitch_override=draft.get("pitch", "+0Hz"),
                allow_fallback=False,
                on_error=lambda e: err_box.append(e),
                custom_voice_override=draft,
            )
            if err_box:
                self._sigs.preview_done.emit(False, err_box[0])
            else:
                self._sigs.preview_done.emit(True, f"Played {draft['name']} cleanly!")
        threading.Thread(target=_run, daemon=True).start()

    def _on_preview_done(self, ok: bool, msg: str) -> None:
        self.status_lbl.setText(msg)
        self.status_lbl.setStyleSheet(
            f"font-size: 12px; color: {PALETTE['white'] if ok else PALETTE['secondary']};"
        )

    def _accept_save(self) -> None:
        draft = self._build_draft(validate=True)
        if not draft:
            return
        self.voice = draft
        self.accept()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.tts:
            self.tts.stop()
        super().closeEvent(event)


class CustomSourceDialog(QDialog):
    """Modal to add/edit a custom HTTP data-source API endpoint."""

    def __init__(self, source: Optional[Dict[str, Any]] = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Custom Data Source API — {APP_NAME}")
        self.setWindowIcon(_load_app_icon())
        self.setObjectName("RootShell")
        self.setMinimumWidth(520)
        self.setStyleSheet(APPLE_QSS)
        self.source = copy.deepcopy(source) if source else {"name": "", "endpoint": "", "api_key": "", "enabled": True}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(12)

        hdr = QLabel("Add Custom Data Source / Search API")
        hdr.setStyleSheet(f"font-size: 17px; font-weight: 650; color: {PALETTE['white']};")
        lay.addWidget(hdr)

        form = QFormLayout()
        form.setSpacing(10)
        self.name_edit = QLineEdit(str(self.source.get("name", "")))
        self.name_edit.setPlaceholderText("e.g. NewsAPI, StackExchange, My Backend")
        form.addRow("Source Name:", self.name_edit)

        self.url_edit = QLineEdit(str(self.source.get("endpoint", "")))
        self.url_edit.setPlaceholderText("https://api.example.com/search?q={query}")
        form.addRow("Endpoint URL:", self.url_edit)

        self.key_edit = QLineEdit(str(self.source.get("api_key", "")))
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Optional Bearer API key")
        form.addRow("API Key (optional):", self.key_edit)

        self.enabled_sw = ToggleSwitch(bool(self.source.get("enabled", True)))
        form.addRow("Enabled:", self.enabled_sw)
        lay.addLayout(form)

        note = QLabel("Tip: Include {query} in the endpoint URL where the search query should be inserted.")
        note.setWordWrap(True)
        note.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        lay.addWidget(note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        c_btn = QPushButton("Cancel")
        c_btn.clicked.connect(self.reject)
        btns.addWidget(c_btn)
        s_btn = QPushButton("Save Source")
        s_btn.setObjectName("PrimaryBtn")
        s_btn.clicked.connect(self._save)
        btns.addWidget(s_btn)
        lay.addLayout(btns)

    def _save(self) -> None:
        if not self.name_edit.text().strip() or not self.url_edit.text().strip():
            QMessageBox.warning(self, APP_NAME, "Please provide both a name and endpoint URL.")
            return
        self.source["name"] = self.name_edit.text().strip()
        self.source["endpoint"] = self.url_edit.text().strip()
        self.source["api_key"] = self.key_edit.text().strip()
        self.source["enabled"] = self.enabled_sw.isChecked()
        self.accept()


class OnboardingDialog(QDialog):
    """Apple-styled monochrome first-run setup wizard (Name -> Provider + Model List -> Voice & Perms)."""

    def __init__(self, config: LumasConfig, tts: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.tts = tts
        self.setWindowTitle(f"Welcome to {APP_NAME}")
        self.setWindowIcon(_load_app_icon())
        self.setObjectName("RootShell")
        self.setMinimumSize(720, 620)
        self.setStyleSheet(APPLE_QSS)
        self._sigs = _AsyncSignals()
        self._sigs.models_loaded.connect(self._on_models_loaded)
        self._sigs.test_done.connect(self._on_test_done)
        self._sigs.mic_level.connect(self._on_mic_level)
        self._sigs.preview_status.connect(self._on_preview_status)
        self._mic_stream: Optional[sd.InputStream] = None
        self._ob_all_models: List[str] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header = QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(62)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(22, 0, 22, 0)
        hl.setSpacing(10)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(_load_app_icon().pixmap(26, 26))
        hl.addWidget(icon_lbl)
        t_lbl = QLabel(f"Welcome to {APP_NAME}")
        t_lbl.setStyleSheet(f"font-size: 16px; font-weight: 650; color: {PALETTE['white']};")
        hl.addWidget(t_lbl)
        hl.addStretch(1)
        self.step_pill = _badge_label("Step 1 of 3")
        hl.addWidget(self.step_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(header)

        # Pages
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_step1_identity())
        self.stack.addWidget(self._build_step2_provider())
        self.stack.addWidget(self._build_step3_voice_perms())
        root.addWidget(self.stack, 1)

        # Footer
        footer = QFrame()
        footer.setObjectName("FooterBar")
        footer.setFixedHeight(62)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(22, 0, 22, 0)
        dev_note = QLabel(f"{MODEL_NAME} · Created by {DEVELOPER_NAME}")
        dev_note.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        fl.addWidget(dev_note)
        fl.addStretch(1)
        self.back_btn = QPushButton("Back")
        self.back_btn.clicked.connect(self._prev_step)
        self.back_btn.setVisible(False)
        fl.addWidget(self.back_btn)
        self.next_btn = QPushButton("Continue")
        self.next_btn.setObjectName("PrimaryBtn")
        self.next_btn.clicked.connect(self._next_step)
        fl.addWidget(self.next_btn)
        root.addWidget(footer)

    def _build_step1_identity(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(40, 34, 40, 24)
        lay.setSpacing(16)

        title = QLabel("Personalize your assistant")
        title.setStyleSheet(f"font-size: 26px; font-weight: 650; color: {PALETTE['white']};")
        lay.addWidget(title)

        sub = QLabel(
            f"{APP_NAME} is built by {DEVELOPER_NAME}. Enter your name so your assistant addresses you naturally — "
            "you can change providers, voices, data sources, and permissions anytime inside Settings."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(f"font-size: 13.5px; color: {PALETTE['muted']};")
        lay.addWidget(sub)

        card, cl = _make_card()
        lbl = QLabel("What should Lumas call you?")
        lbl.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['white']};")
        cl.addWidget(lbl)
        self.user_name_edit = QLineEdit(self.config.user_name if self.config.user_name != DEVELOPER_NAME else "")
        self.user_name_edit.setPlaceholderText("Enter your name (e.g. Furqaan, Alex, Sarah...)")
        self.user_name_edit.setMinimumHeight(42)
        cl.addWidget(self.user_name_edit)

        cl.addWidget(_make_divider())
        lang_row = QHBoxLayout()
        ll = QLabel("Preferred reply language")
        ll.setStyleSheet(f"font-weight: 600; color: {PALETTE['text']};")
        lang_row.addWidget(ll)
        lang_row.addStretch(1)
        self.reply_lang_combo = QComboBox()
        self.reply_lang_combo.addItems(REPLY_LANGUAGES)
        self.reply_lang_combo.setCurrentText(self.config.reply_language)
        self.reply_lang_combo.currentTextChanged.connect(self._on_ob_lang_changed)
        self.reply_lang_combo.setFixedWidth(220)
        lang_row.addWidget(self.reply_lang_combo)
        cl.addLayout(lang_row)
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _build_step2_provider(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(36, 22, 36, 14)
        lay.setSpacing(10)

        title = QLabel("Connect your AI Provider")
        title.setStyleSheet(f"font-size: 22px; font-weight: 650; color: {PALETTE['white']};")
        lay.addWidget(title)

        card, cl = _make_card()
        form = QFormLayout()
        form.setSpacing(9)

        self.prov_combo = QComboBox()
        for p in PROVIDER_PRESETS:
            self.prov_combo.addItem(f"{p['name']} ({p['category'].title()})", p["id"])
        self.prov_combo.currentIndexChanged.connect(self._on_preset_changed)
        form.addRow("Provider:", self.prov_combo)

        self.ob_base_url = QLineEdit()
        form.addRow("API Base URL:", self.ob_base_url)

        self.ob_api_key = QLineEdit()
        self.ob_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ob_api_key.setPlaceholderText("Paste API key (blank for Ollama / LM Studio)")
        form.addRow("API Key:", self.ob_api_key)

        mr = QHBoxLayout()
        self.ob_model_edit = QLineEdit()
        self.ob_model_edit.setPlaceholderText("Select a model from the list below")
        mr.addWidget(self.ob_model_edit, 1)
        self.ob_list_btn = QPushButton("List Models")
        self.ob_list_btn.setObjectName("PrimaryBtn")
        self.ob_list_btn.clicked.connect(self._ob_fetch_models)
        mr.addWidget(self.ob_list_btn)
        form.addRow("Selected Model:", mr)
        cl.addLayout(form)

        # Always-visible searchable list of ALL available models — click to pick!
        lh = QHBoxLayout()
        self.ob_models_hdr = QLabel("Available Models — click 'List Models' to load all")
        self.ob_models_hdr.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {PALETTE['secondary']};")
        lh.addWidget(self.ob_models_hdr)
        lh.addStretch(1)
        self.ob_model_filter = QLineEdit()
        self.ob_model_filter.setPlaceholderText("Search models...")
        self.ob_model_filter.setFixedWidth(190)
        self.ob_model_filter.textChanged.connect(self._ob_filter_models)
        lh.addWidget(self.ob_model_filter)
        cl.addLayout(lh)

        self.ob_model_list = QListWidget()
        self.ob_model_list.setMinimumHeight(145)
        self.ob_model_list.itemClicked.connect(lambda it: self.ob_model_edit.setText(it.text()))
        cl.addWidget(self.ob_model_list)

        tr = QHBoxLayout()
        self.ob_test_btn = QPushButton("Test Connection")
        self.ob_test_btn.clicked.connect(self._ob_test)
        tr.addWidget(self.ob_test_btn)
        self.ob_status = QLabel("Skip anytime and configure later in Settings.")
        self.ob_status.setWordWrap(True)
        self.ob_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        tr.addWidget(self.ob_status, 1)
        cl.addLayout(tr)

        lay.addWidget(card, 1)
        self._on_preset_changed(0)
        return w

    def _build_step3_voice_perms(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(36, 26, 36, 16)
        lay.setSpacing(12)

        title = QLabel("Voice, Microphone & Permissions")
        title.setStyleSheet(f"font-size: 22px; font-weight: 650; color: {PALETTE['white']};")
        lay.addWidget(title)

        card, cl = _make_card()
        vr = QHBoxLayout()
        vl = QLabel("Voice Pack")
        vl.setStyleSheet(f"font-weight: 600; color: {PALETTE['white']};")
        vr.addWidget(vl)
        vr.addSpacing(8)
        self.ob_voice_combo = QComboBox()
        for k, info in VOICE_PACKS.items():
            self.ob_voice_combo.addItem(info["label"], k)
            if info["id"] == self.config.voice:
                self.ob_voice_combo.setCurrentIndex(self.ob_voice_combo.count() - 1)
        vr.addWidget(self.ob_voice_combo, 1)
        self.ob_prev_btn = QPushButton("▸ Preview")
        self.ob_prev_btn.setObjectName("PrimaryBtn")
        self.ob_prev_btn.clicked.connect(self._ob_preview_voice)
        vr.addWidget(self.ob_prev_btn)
        ob_stop_btn = QPushButton("■")
        ob_stop_btn.setFixedWidth(36)
        ob_stop_btn.setToolTip("Stop preview")
        ob_stop_btn.clicked.connect(lambda: self.tts and self.tts.stop())
        vr.addWidget(ob_stop_btn)
        cl.addLayout(vr)

        self.ob_voice_status = QLabel("Select any voice and click Preview — plays exact voice instantly without fallback.")
        self.ob_voice_status.setWordWrap(True)
        self.ob_voice_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        cl.addWidget(self.ob_voice_status)
        cl.addWidget(_make_divider())

        mr = QHBoxLayout()
        ml = QLabel("Microphone Level")
        ml.setStyleSheet(f"font-weight: 600; color: {PALETTE['white']};")
        mr.addWidget(ml)
        mr.addSpacing(8)
        self.ob_mic_bar = QProgressBar()
        self.ob_mic_bar.setRange(0, 100)
        mr.addWidget(self.ob_mic_bar, 1)
        win_mic_btn = QPushButton("Windows Mic Settings")
        win_mic_btn.clicked.connect(lambda: _open_uri("ms-settings:privacy-microphone"))
        mr.addWidget(win_mic_btn)
        cl.addLayout(mr)

        cl.addWidget(_make_divider())
        self.ob_song_sw = ToggleSwitch(self.config.enable_song_recognition)
        cl.addWidget(_make_setting_row("Song Recognition (Shazam)", "Identify playing music via Stereo Mix or microphone.", self.ob_song_sw))
        cl.addWidget(_make_divider())
        self.ob_pc_sw = ToggleSwitch(self.config.enable_pc_control)
        cl.addWidget(_make_setting_row("Desktop Control & OCR", "Allow opening/closing apps, clicking text & reading screen.", self.ob_pc_sw))
        cl.addWidget(_make_divider())
        self.ob_autostart_sw = ToggleSwitch(True)
        cl.addWidget(_make_setting_row("Run on Windows Startup", "Register in Windows Startup apps to listen silently in standby after reboot.", self.ob_autostart_sw))
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _on_ob_lang_changed(self, lang: str) -> None:
        if lang == "Urdu" and hasattr(self, "ob_voice_combo"):
            idx = self.ob_voice_combo.findData("uzma")
            if idx >= 0:
                self.ob_voice_combo.setCurrentIndex(idx)

    def _on_preset_changed(self, _idx: int) -> None:
        pid = self.prov_combo.currentData()
        preset = next((p for p in PROVIDER_PRESETS if p["id"] == pid), PROVIDER_PRESETS[0])
        existing = next((p for p in self.config.providers if p.get("id") == pid), None)
        self.ob_base_url.setText((existing or {}).get("base_url") or preset["base_url"])
        self.ob_api_key.setText((existing or {}).get("api_key") or "")
        mdl = (existing or {}).get("primary_model") or preset["default_model"]
        self.ob_model_edit.setText(mdl)
        self._ob_all_models = []
        self.ob_model_list.clear()
        self.ob_models_hdr.setText("Available Models — click 'List Models' to load all")

    def _ob_fetch_models(self) -> None:
        base = self.ob_base_url.text().strip()
        key = self.ob_api_key.text().strip()
        self.ob_list_btn.setEnabled(False)
        self.ob_status.setText("Fetching all available models...")

        def _w() -> None:
            try:
                ms = list_provider_models(base, key)
                self._sigs.models_loaded.emit("ob", ms, "")
            except Exception as exc:
                self._sigs.models_loaded.emit("ob", [], str(exc))

        threading.Thread(target=_w, daemon=True).start()

    def _on_models_loaded(self, _pid: str, models: list, err: str) -> None:
        self.ob_list_btn.setEnabled(True)
        if err:
            self.ob_status.setText(f"Could not fetch models: {err}")
            self.ob_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['secondary']};")
            return
        self._ob_all_models = list(models)
        self._ob_filter_models(self.ob_model_filter.text())
        self.ob_models_hdr.setText(f"Available Models ({len(models)}) — click to select")
        self.ob_status.setText(f"Loaded {len(models)} models! Click any row to select without typing.")
        self.ob_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['white']};")

    def _ob_filter_models(self, q: str) -> None:
        ql = q.strip().lower()
        cur = self.ob_model_edit.text().strip()
        self.ob_model_list.clear()
        for m in self._ob_all_models:
            if not ql or ql in m.lower():
                item = QListWidgetItem(m)
                self.ob_model_list.addItem(item)
                if m == cur:
                    self.ob_model_list.setCurrentItem(item)

    def _ob_test(self) -> None:
        base = self.ob_base_url.text().strip()
        key = self.ob_api_key.text().strip()
        mdl = self.ob_model_edit.text().strip()
        self.ob_test_btn.setEnabled(False)
        self.ob_status.setText("Testing...")

        def _w() -> None:
            ok, msg = test_provider_connection(base, key, mdl)
            self._sigs.test_done.emit("ob", ok, msg)

        threading.Thread(target=_w, daemon=True).start()

    def _on_test_done(self, _k: str, ok: bool, msg: str) -> None:
        self.ob_test_btn.setEnabled(True)
        self.ob_status.setText(msg)
        self.ob_status.setStyleSheet(
            f"font-size: 12px; color: {PALETTE['white'] if ok else PALETTE['secondary']};"
        )

    def _ob_preview_voice(self) -> None:
        if not self.tts:
            return
        key = self.ob_voice_combo.currentData()
        info = VOICE_PACKS.get(key)
        if not info:
            return
        name = self.user_name_edit.text().strip() or "there"
        short_name = info["label"].split("—")[0].strip()
        sample = _voice_sample_for(key, name)
        self.ob_voice_status.setText(f"Playing {short_name} ({info['id']})...")

        def _run() -> None:
            err_box: List[str] = []
            self.tts.speak(
                sample,
                voice_override=info["id"],
                rate_override=info["rate"],
                pitch_override=info["pitch"],
                allow_fallback=False,
                on_error=lambda e: err_box.append(e),
            )
            if err_box:
                self._sigs.preview_status.emit("ob", err_box[0], True)
            else:
                self._sigs.preview_status.emit("ob", f"Previewed {short_name} ({info['id']}).", True)

        threading.Thread(target=_run, daemon=True).start()

    def _on_preview_status(self, target: str, msg: str, _done: bool) -> None:
        if target == "ob" and hasattr(self, "ob_voice_status"):
            self.ob_voice_status.setText(msg)

    def _start_mic_meter(self) -> None:
        self._stop_mic_meter()
        try:
            def _cb(indata, frames, ti, st):
                rms = float(np.sqrt(np.mean(np.square(indata[:, 0])) + 1e-12))
                self._sigs.mic_level.emit(min(1.0, rms * 18.0))

            self._mic_stream = sd.InputStream(samplerate=16000, channels=1, dtype="float32", callback=_cb)
            self._mic_stream.start()
        except Exception as exc:
            log.debug("Onboarding mic meter skipped: %s", exc)

    def _stop_mic_meter(self) -> None:
        if self._mic_stream is not None:
            try:
                self._mic_stream.stop()
                self._mic_stream.close()
            except Exception:
                pass
            self._mic_stream = None

    def _on_mic_level(self, lvl: float) -> None:
        self.ob_mic_bar.setValue(int(lvl * 100))

    def _update_step_ui(self) -> None:
        idx = self.stack.currentIndex()
        self.step_pill.setText(f"Step {idx + 1} of 3")
        self.back_btn.setVisible(idx > 0)
        self.next_btn.setText(_esc_amp("Save & Start Lumas Mark") if idx == 2 else "Continue")
        if idx == 2:
            self._start_mic_meter()
        else:
            self._stop_mic_meter()

    def _prev_step(self) -> None:
        self.stack.setCurrentIndex(max(0, self.stack.currentIndex() - 1))
        self._update_step_ui()

    def _next_step(self) -> None:
        idx = self.stack.currentIndex()
        if idx == 0:
            entered = self.user_name_edit.text().strip()
            if not entered:
                QMessageBox.information(self, APP_NAME, "Please enter your name so Lumas knows what to call you.")
                return
            self.stack.setCurrentIndex(1)
            self._update_step_ui()
            return
        if idx == 1:
            self.stack.setCurrentIndex(2)
            self._update_step_ui()
            return
        self._stop_mic_meter()
        self.config.user_name = self.user_name_edit.text().strip() or DEVELOPER_NAME
        self.config.reply_language = self.reply_lang_combo.currentText()
        pid = self.prov_combo.currentData()
        for p in self.config.providers:
            if p.get("id") == pid:
                p["base_url"] = self.ob_base_url.text().strip().rstrip("/")
                p["api_key"] = self.ob_api_key.text().strip()
                p["primary_model"] = self.ob_model_edit.text().strip()
                p["enabled"] = True
        self.config.set_active_provider(pid)
        vkey = self.ob_voice_combo.currentData()
        if vkey in VOICE_PACKS:
            vinfo = VOICE_PACKS[vkey]
            self.config.voice = vinfo["id"]
            self.config.voice_rate = vinfo["rate"]
            self.config.voice_pitch = vinfo["pitch"]
        self.config.enable_song_recognition = self.ob_song_sw.isChecked()
        self.config.enable_pc_control = self.ob_pc_sw.isChecked()
        self.config.setup_completed = True
        self.config.save_settings()
        self.want_autostart = self.ob_autostart_sw.isChecked()
        self.accept()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_mic_meter()
        if self.tts:
            self.tts.stop()
        super().closeEvent(event)


class LumasMarkSetupWindow(QWidget):
    """Pure Apple monochrome Lumas Mark Settings & Control Center."""

    settings_saved = pyqtSignal()
    show_bubble_requested = pyqtSignal()
    identify_song_requested = pyqtSignal()
    clear_memory_requested = pyqtSignal()
    autostart_toggled = pyqtSignal(bool)
    quit_requested = pyqtSignal()

    NAV_ITEMS = [
        ("Core", "overview", "Overview"),
        ("Core", "profile", "Profile & Identity"),
        ("Core", "general", "General & Bubble"),
        ("AI & Models", "providers", "AI Providers"),
        ("AI & Models", "models", "Models"),
        ("AI & Models", "memory", "Context & Memory"),
        ("Voice & Audio", "voice", "Voice & Preview"),
        ("Voice & Audio", "listening", "Wake & Listening"),
        ("Voice & Audio", "music", "Music (Shazam)"),
        ("Data & Tools", "datasources", "Data Sources & APIs"),
        ("Data & Tools", "tools", "PC Control & Tools"),
        ("System", "permissions", "Permissions"),
        ("System", "about", "About & History"),
    ]

    def __init__(
        self,
        config: LumasConfig,
        tts: Any = None,
        is_autostart_fn: Optional[Callable[[], bool]] = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.tts = tts
        self._is_autostart_fn = is_autostart_fn or (lambda: False)
        self.setWindowTitle(f"{APP_NAME} — Setup & Settings")
        self.setWindowIcon(_load_app_icon())
        self.setObjectName("RootShell")
        self.resize(1140, 760)
        self.setMinimumSize(920, 640)
        self.setStyleSheet(APPLE_QSS)

        self._sigs = _AsyncSignals()
        self._sigs.models_loaded.connect(self._on_models_loaded)
        self._sigs.test_done.connect(self._on_test_done)
        self._sigs.mic_level.connect(self._on_mic_level)
        self._sigs.preview_status.connect(self._on_preview_status)

        self._nav_buttons: Dict[str, QPushButton] = {}
        self._provider_filter = "all"
        self._mic_stream: Optional[sd.InputStream] = None
        self._draft_providers: List[Dict[str, Any]] = copy.deepcopy(config.providers)
        self._draft_active_pid: str = config.active_provider_id
        self._draft_custom_sources: List[Dict[str, Any]] = copy.deepcopy(config.custom_data_sources)
        self._draft_custom_voices: List[Dict[str, Any]] = copy.deepcopy(config.custom_voices)
        self._ds_toggles: Dict[str, ToggleSwitch] = {}
        self._ds_status_lbls: Dict[str, QLabel] = {}
        self._pages: Dict[str, QWidget] = {}
        self._auto_fetched_pids: set[str] = set()
        self._all_fetched_models: List[str] = []
        self._syncing_autostart = False

        self._build_shell()
        self._select_page("overview")

    def sync_autostart(self, enabled: bool) -> None:
        """Keep all Run on Windows Startup toggles synced across Overview, General & Permissions."""
        self._syncing_autostart = True
        try:
            for attr in ("ov_autostart_sw", "gen_autostart", "perm_autostart_sw"):
                sw = getattr(self, attr, None)
                if sw is not None and sw.isChecked() != enabled:
                    sw.setChecked(enabled)
            if hasattr(self, "ov_autostart_lbl"):
                self.ov_autostart_lbl.setText(
                    "Enabled — starts silently in standby after reboot (visible in Task Manager → Startup apps)."
                    if enabled
                    else "Disabled — turn on to launch automatically when you sign in to Windows."
                )
        finally:
            self._syncing_autostart = False

    def _on_autostart_switch_changed(self, checked: bool) -> None:
        if self._syncing_autostart:
            return
        self.sync_autostart(checked)
        self.autostart_toggled.emit(checked)
        if hasattr(self, "footer_status"):
            self.footer_status.setText(
                "Run on Windows Startup enabled." if checked else "Run on Windows Startup disabled."
            )
            self.footer_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['white']};")

    def sync_from_config(self) -> None:
        """Keep open Settings window controls synced whenever voice/settings change by voice command."""
        self._draft_custom_voices = copy.deepcopy(self.config.custom_voices)
        self._rebuild_voice_combo()
        if hasattr(self, "custom_voices_container"):
            self._render_custom_voices()
        if hasattr(self, "v_rate_slider"):
            rv = self._parse_signed_int(self.config.voice_rate, -5)
            self.v_rate_slider.setValue(rv)
            self.v_rate_lbl.setText(f"{rv:+d}%")
        if hasattr(self, "v_pitch_slider"):
            pv = self._parse_signed_int(self.config.voice_pitch, 0)
            self.v_pitch_slider.setValue(pv)
            self.v_pitch_lbl.setText(f"{pv:+d}Hz")
        if hasattr(self, "prof_reply_lang"):
            self.prof_reply_lang.setCurrentText(self.config.reply_language)
        if hasattr(self, "mem_keep_sw"):
            self.mem_keep_sw.setChecked(self.config.keep_memory)
        if hasattr(self, "mus_enable_sw"):
            self.mus_enable_sw.setChecked(self.config.enable_song_recognition)
        if hasattr(self, "lis_barge_sw"):
            self.lis_barge_sw.setChecked(self.config.enable_barge_in)
        if hasattr(self, "lis_wake_sw"):
            self.lis_wake_sw.setChecked(self.config.enable_wake_word)
        self.sync_autostart(self._is_autostart_fn())
        if hasattr(self, "ov_cards"):
            self._refresh_overview_cards()

    def _build_shell(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(60)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 0, 18, 0)
        hl.setSpacing(12)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(_load_app_icon().pixmap(26, 26))
        hl.addWidget(icon_lbl)

        title = QLabel(APP_NAME)
        title.setStyleSheet(f"font-size: 16px; font-weight: 650; color: {PALETTE['white']};")
        hl.addWidget(title)

        hl.addWidget(_badge_label(MODEL_NAME), 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addStretch(1)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter sections...")
        self.search_edit.setFixedWidth(220)
        self.search_edit.textChanged.connect(self._filter_nav)
        hl.addWidget(self.search_edit)
        root.addWidget(header)

        # Body: scrollable left rail + right pages
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        rail = QFrame()
        rail.setObjectName("SideRail")
        rail.setFixedWidth(244)
        rail_outer = QVBoxLayout(rail)
        rail_outer.setContentsMargins(0, 0, 0, 0)
        rail_outer.setSpacing(0)

        nav_inner = QWidget()
        nav_inner.setStyleSheet("background: transparent;")
        rl = QVBoxLayout(nav_inner)
        rl.setContentsMargins(10, 12, 10, 8)
        rl.setSpacing(2)

        last_group = ""
        for group, page_id, label in self.NAV_ITEMS:
            if group != last_group:
                if last_group:
                    rl.addSpacing(8)
                g_lbl = QLabel(group.upper())
                g_lbl.setStyleSheet(
                    f"color: {PALETTE['dim']}; font-size: 10.5px; font-weight: 700; "
                    f"letter-spacing: 0.6px; padding: 3px 10px 2px 10px;"
                )
                rl.addWidget(g_lbl)
                last_group = group
            btn = QPushButton(_esc_amp(label))
            btn.setObjectName("NavItem")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c, pid=page_id: self._select_page(pid))
            rl.addWidget(btn)
            self._nav_buttons[page_id] = btn
        rl.addStretch(1)

        rail_scroll = _wrap_scroll(nav_inner)
        nav_inner.setObjectName("NavInner")
        nav_inner.setStyleSheet("background: transparent;")
        rail_outer.addWidget(rail_scroll, 1)

        rail_footer = QFrame()
        rail_footer.setStyleSheet(f"background: transparent; border-top: 1px solid {PALETTE['line']};")
        rfl = QVBoxLayout(rail_footer)
        rfl.setContentsMargins(16, 10, 16, 10)
        dev_lbl = QLabel(f"Built by {DEVELOPER_NAME}  ·  v{APP_VERSION}")
        dev_lbl.setStyleSheet(f"color: {PALETTE['muted']}; font-size: 11px;")
        rfl.addWidget(dev_lbl)
        rail_outer.addWidget(rail_footer)
        body.addWidget(rail)

        self.stack = QStackedWidget()
        builders = {
            "overview": self._build_overview_page,
            "profile": self._build_profile_page,
            "general": self._build_general_page,
            "providers": self._build_providers_page,
            "models": self._build_models_page,
            "memory": self._build_memory_page,
            "voice": self._build_voice_page,
            "listening": self._build_listening_page,
            "music": self._build_music_page,
            "datasources": self._build_datasources_page,
            "tools": self._build_tools_page,
            "permissions": self._build_permissions_page,
            "about": self._build_about_page,
        }
        for pid, builder in builders.items():
            page = builder()
            self._pages[pid] = page
            self.stack.addWidget(page)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        # Sticky footer action bar
        footer = QFrame()
        footer.setObjectName("FooterBar")
        footer.setFixedHeight(60)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 0, 20, 0)
        fl.setSpacing(10)

        self.footer_status = QLabel("Ready — changes apply live when saved.")
        self.footer_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        fl.addWidget(self.footer_status, 1)

        show_bubble_btn = QPushButton("Show Bubble (Alt+L)")
        show_bubble_btn.clicked.connect(self.show_bubble_requested.emit)
        fl.addWidget(show_bubble_btn)

        save_btn = QPushButton(_esc_amp("Save & Apply"))
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self.save_and_apply)
        fl.addWidget(save_btn)
        root.addWidget(footer)

    def _filter_nav(self, q: str) -> None:
        ql = q.strip().lower()
        for _g, pid, label in self.NAV_ITEMS:
            self._nav_buttons[pid].setVisible(not ql or ql in label.lower() or ql in pid.lower())

    def _select_page(self, page_id: str) -> None:
        if page_id != "permissions":
            self._stop_mic_test()
        for pid, btn in self._nav_buttons.items():
            btn.setProperty("selected", "true" if pid == page_id else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.stack.setCurrentWidget(self._pages[page_id])
        if page_id == "overview":
            self._refresh_overview_cards()
        elif page_id == "models":
            self._refresh_models_provider_combo()
            p = self._current_models_provider()
            if p:
                pid = str(p.get("id") or "")
                base = str(p.get("base_url") or "").lower()
                can_auto = bool(str(p.get("api_key") or "").strip()) or any(h in base for h in ("localhost", "127.0.0.1"))
                if can_auto and pid not in self._auto_fetched_pids:
                    self._auto_fetched_pids.add(pid)
                    self._fetch_models_page()

    # ── Page 1: Overview ──────────────────────────────────────────────────
    def _build_overview_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Overview", f"Local-first Windows voice assistant, built by {DEVELOPER_NAME}."))

        self.ov_summary_grid = QHBoxLayout()
        self.ov_summary_grid.setSpacing(12)
        self.ov_cards: Dict[str, QLabel] = {}
        for key, label in [
            ("user", "ACTIVE USER"),
            ("provider", "AI PROVIDER"),
            ("voice", "DEFAULT VOICE"),
            ("shazam", "SONG RECOGNITION"),
        ]:
            card, cl = _make_card()
            t = QLabel(label)
            t.setStyleSheet(f"font-size: 10.5px; color: {PALETTE['muted']}; font-weight: 700; letter-spacing: 0.5px;")
            v = QLabel("—")
            v.setWordWrap(True)
            v.setStyleSheet(f"font-size: 14px; color: {PALETTE['white']}; font-weight: 600;")
            cl.addWidget(t)
            cl.addWidget(v)
            cl.addStretch(1)
            self.ov_cards[key] = v
            self.ov_summary_grid.addWidget(card, 1)
        lay.addLayout(self.ov_summary_grid)

        qa_card, qal = _make_card()
        qh = QLabel("Quick Actions")
        qh.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['white']};")
        qal.addWidget(qh)
        qrow = QHBoxLayout()
        qrow.setSpacing(8)
        for text, slot, obj in [
            ("Open Floating Bubble", self.show_bubble_requested.emit, "PrimaryBtn"),
            ("▸ Test Saved Voice", self._preview_saved_voice, ""),
            ("♪ Identify Song", self.identify_song_requested.emit, ""),
            ("Clear Memory", self.clear_memory_requested.emit, ""),
            ("Quit Lumas Mark", self.quit_requested.emit, "GhostDangerBtn"),
        ]:
            b = QPushButton(text)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(slot)
            qrow.addWidget(b)
        qrow.addStretch(1)
        qal.addLayout(qrow)
        lay.addWidget(qa_card)

        auto_on = self._is_autostart_fn()
        st_card, stl = _make_card()
        self.ov_autostart_sw = ToggleSwitch(auto_on)
        self.ov_autostart_sw.toggled.connect(self._on_autostart_switch_changed)
        ov_ctrl = QWidget()
        ocl = QHBoxLayout(ov_ctrl)
        ocl.setContentsMargins(0, 0, 0, 0)
        ocl.setSpacing(10)
        win_st_btn = QPushButton("Open Startup Apps")
        win_st_btn.clicked.connect(lambda: _open_uri("ms-settings:startupapps"))
        ocl.addWidget(win_st_btn)
        ocl.addWidget(self.ov_autostart_sw)
        stl.addWidget(
            _make_setting_row(
                "Run on Windows Startup",
                "Launch silently in standby on boot so wake words keep working right after reboot.",
                ov_ctrl,
            )
        )
        self.ov_autostart_lbl = QLabel("")
        self.ov_autostart_lbl.setWordWrap(True)
        self.ov_autostart_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        stl.addWidget(self.ov_autostart_lbl)
        lay.addWidget(st_card)
        self.sync_autostart(auto_on)

        tips_card, tl = _make_card()
        th = QLabel("Tips & Shortcuts")
        th.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['white']};")
        tl.addWidget(th)
        tips = QLabel(
            "• Press Alt+L anywhere in Windows to toggle the floating bubble open or hidden.\n"
            "• Press Alt+C anywhere in Windows to completely close and kill Lumas Mark.\n"
            "• Say \"Hi Lumas\", \"Lumas\", \"Anyone here\", \"Are you listening\", \"What up Lumas\", or \"How are you doing Lumas\".\n"
            "• While speaking, say \"Stop\", \"Listen\", \"Ruko\", or \"Suno\" to interrupt immediately.\n"
            "• Say \"Look and listen this song\" or \"Shazam this\" to identify playing music.\n"
            "• Ask about any GitHub repo or web fact — Lumas uses silent backend APIs without opening your browser."
        )
        tips.setWordWrap(True)
        tips.setStyleSheet(f"font-size: 13px; color: {PALETTE['secondary']}; line-height: 1.55;")
        tl.addWidget(tips)
        lay.addWidget(tips_card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    def _refresh_overview_cards(self) -> None:
        p = next((x for x in self._draft_providers if x.get("id") == self._draft_active_pid), self.config.get_active_provider())
        v_short, _v_full, _is_c = get_voice_display(self.config, self.config.voice)
        mdl = str(p.get("primary_model") or "No model")
        self.ov_cards["user"].setText(self.config.user_name)
        self.ov_cards["provider"].setText(f"{p.get('name', '—')}\n{mdl}")
        self.ov_cards["voice"].setText(v_short)
        self.ov_cards["shazam"].setText("Enabled" if self.config.enable_song_recognition else "Disabled")
        self.sync_autostart(self._is_autostart_fn())

    # ── Page 2: Profile & Identity ────────────────────────────────────────
    def _build_profile_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Profile & Identity", "Configure your name, assistant name, and language lock."))

        card, cl = _make_card()
        self.prof_user_name = QLineEdit(self.config.user_name)
        self.prof_user_name.setFixedWidth(280)
        cl.addWidget(_make_setting_row("Your Name", "Lumas addresses you by this name in greetings and chats.", self.prof_user_name))
        cl.addWidget(_make_divider())

        self.prof_assistant_name = QLineEdit(self.config.assistant_name)
        self.prof_assistant_name.setFixedWidth(280)
        cl.addWidget(_make_setting_row("Assistant Name", "Header label shown in the floating bubble box.", self.prof_assistant_name))
        cl.addWidget(_make_divider())

        self.prof_reply_lang = QComboBox()
        self.prof_reply_lang.addItems(REPLY_LANGUAGES)
        self.prof_reply_lang.setCurrentText(self.config.reply_language)
        self.prof_reply_lang.setFixedWidth(280)
        cl.addWidget(_make_setting_row("Reply Language Lock", "Lumas always replies in this language unless asked to switch. Selecting Urdu auto-switches to Uzma (ur-PK-UzmaNeural).", self.prof_reply_lang))
        cl.addWidget(_make_divider())

        cl.addWidget(_make_setting_row("Developer / Creator", "Fixed creator credit for Lumas Mark.", _badge_label(DEVELOPER_NAME)))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 3: General & Bubble ──────────────────────────────────────────
    def _build_general_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("General & Bubble", "Startup behavior, auto-close timeout, and bubble appearance."))

        card, cl = _make_card()
        self.gen_autostart = ToggleSwitch(self._is_autostart_fn())
        self.gen_autostart.toggled.connect(self._on_autostart_switch_changed)
        cl.addWidget(_make_setting_row("Run on Windows Startup", "Register in Windows Startup apps (Task Manager) and Startup folder to listen silently after reboot.", self.gen_autostart))
        cl.addWidget(_make_divider())

        self.gen_silent_start = ToggleSwitch(self.config.start_silently)
        cl.addWidget(_make_setting_row("Start Silently in Standby", "Keep listening with mic on startup without popping open a window.", self.gen_silent_start))
        cl.addWidget(_make_divider())

        self.gen_ontop = ToggleSwitch(self.config.always_on_top)
        cl.addWidget(_make_setting_row("Always on Top", "Keep the animated bubble floating above all apps.", self.gen_ontop))
        cl.addWidget(_make_divider())

        self.gen_standby_dot = ToggleSwitch(self.config.standby_dot)
        cl.addWidget(_make_setting_row("Smooth Shrink on Standby", "Fade out smoothly when hiding back to standby.", self.gen_standby_dot))
        cl.addWidget(_make_divider())

        self.gen_timeout = QSpinBox()
        self.gen_timeout.setRange(10, 300)
        self.gen_timeout.setSuffix(" s")
        self.gen_timeout.setValue(int(self.config.followup_seconds))
        self.gen_timeout.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Inactivity Auto-Close", "Hide bubble automatically after silence (default 30 seconds).", self.gen_timeout))
        cl.addWidget(_make_divider())

        self.gen_theme = QComboBox()
        for k, td in BUBBLE_THEMES.items():
            self.gen_theme.addItem(td["label"], k)
            if k == self.config.bubble_theme:
                self.gen_theme.setCurrentIndex(self.gen_theme.count() - 1)
        self.gen_theme.setFixedWidth(220)
        cl.addWidget(_make_setting_row("Caption Box Color Theme", "Monochrome Apple finishes: Pure Black, Obsidian Silver, or Graphite.", self.gen_theme))
        cl.addWidget(_make_divider())

        self.gen_max_h = QSpinBox()
        self.gen_max_h.setRange(140, 460)
        self.gen_max_h.setSuffix(" px")
        self.gen_max_h.setValue(int(self.config.bubble_max_height))
        self.gen_max_h.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Max Reply Box Height", "Long replies scroll smoothly inside this capped height.", self.gen_max_h))
        cl.addWidget(_make_divider())

        cl.addWidget(_make_setting_row("Global Hotkeys", "Alt+L shows/hides the bubble. Alt+C completely closes and kills Lumas Mark.", _badge_label("Alt+L  ·  Alt+C")))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 4: AI Providers ──────────────────────────────────────────────
    def _build_providers_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("AI Providers", "Connect cloud APIs or local OpenAI-compatible servers. Click Configure to edit Base URL, key & model list."))

        top = QHBoxLayout()
        top.setSpacing(8)
        self._prov_filter_btns: Dict[str, QPushButton] = {}
        for fid, flabel in [("all", "All"), ("connected", "Connected"), ("cloud", "Cloud"), ("local", "Local"), ("custom", "Custom")]:
            b = QPushButton(flabel)
            b.setObjectName("PillBtn")
            b.setProperty("active", "true" if fid == "all" else "false")
            b.clicked.connect(lambda _c, k=fid: self._set_provider_filter(k))
            top.addWidget(b)
            self._prov_filter_btns[fid] = b
        top.addStretch(1)
        add_btn = QPushButton("+ Add Custom Provider")
        add_btn.setObjectName("PrimaryBtn")
        add_btn.clicked.connect(self._add_custom_provider)
        top.addWidget(add_btn)
        lay.addLayout(top)

        self.providers_container = QVBoxLayout()
        self.providers_container.setSpacing(10)
        lay.addLayout(self.providers_container)
        lay.addStretch(1)
        self._render_providers()
        return _wrap_scroll(inner)

    def _set_provider_filter(self, f: str) -> None:
        self._provider_filter = f
        for k, b in self._prov_filter_btns.items():
            b.setProperty("active", "true" if k == f else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self._render_providers()

    def _render_providers(self) -> None:
        while self.providers_container.count():
            item = self.providers_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for prov in self._draft_providers:
            cat = str(prov.get("category") or "custom")
            has_key = bool(str(prov.get("api_key") or "").strip())
            is_local = cat == "local"
            is_active = prov.get("id") == self._draft_active_pid
            is_connected = is_active or has_key or (is_local and prov.get("enabled"))

            if self._provider_filter == "connected" and not is_connected:
                continue
            if self._provider_filter in {"cloud", "local", "custom"} and cat != self._provider_filter:
                continue

            card, _cl = _make_card()
            row = QHBoxLayout()
            row.setSpacing(14)
            _cl.addLayout(row)

            info = QVBoxLayout()
            info.setSpacing(3)
            trow = QHBoxLayout()
            trow.setSpacing(8)
            nm = QLabel(str(prov.get("name") or prov.get("id")))
            nm.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['white']};")
            trow.addWidget(nm)
            if is_active:
                trow.addWidget(_badge_label("ACTIVE", inverted=True))
            elif has_key:
                trow.addWidget(_badge_label("Key Saved"))
            elif is_local:
                trow.addWidget(_badge_label("Local"))
            trow.addStretch(1)
            info.addLayout(trow)

            sub = QLabel(f"{prov.get('primary_model') or 'No model selected'}  ·  {prov.get('base_url') or ''}")
            sub.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
            info.addWidget(sub)
            row.addLayout(info, 1)

            if not is_active:
                use_btn = QPushButton("Use Active")
                use_btn.clicked.connect(lambda _c, pid=prov["id"]: self._activate_provider(pid))
                row.addWidget(use_btn)

            cfg_btn = QPushButton("Configure")
            cfg_btn.clicked.connect(lambda _c, p=prov: self._edit_provider(p))
            row.addWidget(cfg_btn)

            if str(prov.get("id", "")).startswith("custom-"):
                rm_btn = QPushButton("Remove")
                rm_btn.setObjectName("GhostDangerBtn")
                rm_btn.clicked.connect(lambda _c, pid=prov["id"]: self._remove_provider(pid))
                row.addWidget(rm_btn)

            self.providers_container.addWidget(card)

    def _activate_provider(self, pid: str) -> None:
        self._draft_active_pid = pid
        for p in self._draft_providers:
            if p.get("id") == pid:
                p["enabled"] = True
        self._render_providers()
        self._refresh_models_provider_combo()
        self.footer_status.setText("Active provider switched — click Save & Apply to persist.")

    def _edit_provider(self, prov: Dict[str, Any]) -> None:
        dlg = ProviderEditorDialog(prov, is_new=False, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            for i, item in enumerate(self._draft_providers):
                if item.get("id") == prov.get("id"):
                    self._draft_providers[i] = dlg.provider
                    break
            self._render_providers()
            self._refresh_models_provider_combo()

    def _add_custom_provider(self) -> None:
        stub = make_custom_provider("Custom Provider", "https://api.example.com/v1")
        dlg = ProviderEditorDialog(stub, is_new=True, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._draft_providers.append(dlg.provider)
            self._draft_active_pid = dlg.provider["id"]
            self._render_providers()
            self._refresh_models_provider_combo()

    def _remove_provider(self, pid: str) -> None:
        self._draft_providers = [p for p in self._draft_providers if p.get("id") != pid]
        if self._draft_active_pid == pid and self._draft_providers:
            self._draft_active_pid = self._draft_providers[0]["id"]
        self._render_providers()

    # ── Page 5: Models Discovery & Click-to-Select List ───────────────────
    def _build_models_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Models", "All available models load directly into the list — click any model to select without typing."))

        card, cl = _make_card()
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Provider:"))
        self.mod_prov_combo = QComboBox()
        self.mod_prov_combo.currentIndexChanged.connect(self._on_models_provider_changed)
        prow.addWidget(self.mod_prov_combo, 1)
        self.mod_fetch_btn = QPushButton("List All Models")
        self.mod_fetch_btn.setObjectName("PrimaryBtn")
        self.mod_fetch_btn.clicked.connect(self._fetch_models_page)
        prow.addWidget(self.mod_fetch_btn)
        cl.addLayout(prow)

        self.mod_search = QLineEdit()
        self.mod_search.setPlaceholderText("Filter models (e.g. nemotron, gemma, llama, gpt, gemini)...")
        self.mod_search.textChanged.connect(self._filter_models_list)
        cl.addWidget(self.mod_search)

        self.mod_list = QListWidget()
        self.mod_list.setMinimumHeight(290)
        # Single-click immediately selects the model as Primary — zero typing required!
        self.mod_list.itemClicked.connect(self._on_model_item_clicked)
        cl.addWidget(self.mod_list)

        arow = QHBoxLayout()
        add_fb = QPushButton("Add Selected to Fallbacks")
        add_fb.clicked.connect(self._add_selected_as_fallback)
        arow.addWidget(add_fb)
        clr_fb = QPushButton("Clear Fallbacks")
        clr_fb.clicked.connect(lambda: (self.mod_fallbacks_edit.clear(), self._sync_model_edits_to_draft()))
        arow.addWidget(clr_fb)
        arow.addStretch(1)
        self.mod_count_badge = _badge_label("0 models")
        arow.addWidget(self.mod_count_badge)
        cl.addLayout(arow)

        cl.addWidget(_make_divider())
        form = QFormLayout()
        self.mod_primary_edit = QLineEdit()
        self.mod_primary_edit.textEdited.connect(self._sync_model_edits_to_draft)
        form.addRow("Primary Model:", self.mod_primary_edit)
        self.mod_fallbacks_edit = QLineEdit()
        self.mod_fallbacks_edit.textEdited.connect(self._sync_model_edits_to_draft)
        form.addRow("Fallback Models:", self.mod_fallbacks_edit)
        cl.addLayout(form)

        self.mod_status = QLabel("Models load automatically when opening this tab, or click 'List All Models'.")
        self.mod_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        cl.addWidget(self.mod_status)

        lay.addWidget(card)
        lay.addStretch(1)
        self._refresh_models_provider_combo()
        return _wrap_scroll(inner)

    def _refresh_models_provider_combo(self) -> None:
        if not hasattr(self, "mod_prov_combo"):
            return
        self.mod_prov_combo.blockSignals(True)
        self.mod_prov_combo.clear()
        sel = 0
        for i, p in enumerate(self._draft_providers):
            self.mod_prov_combo.addItem(f"{p.get('name')} ({p.get('base_url')})", p.get("id"))
            if p.get("id") == self._draft_active_pid:
                sel = i
        self.mod_prov_combo.setCurrentIndex(sel)
        self.mod_prov_combo.blockSignals(False)
        self._on_models_provider_changed(sel)

    def _current_models_provider(self) -> Optional[Dict[str, Any]]:
        pid = self.mod_prov_combo.currentData()
        return next((p for p in self._draft_providers if p.get("id") == pid), None)

    def _on_models_provider_changed(self, _idx: int) -> None:
        p = self._current_models_provider()
        if not p:
            return
        self.mod_primary_edit.setText(str(p.get("primary_model") or ""))
        self.mod_fallbacks_edit.setText(", ".join(p.get("fallback_models") or []))

    def _sync_model_edits_to_draft(self) -> None:
        p = self._current_models_provider()
        if not p:
            return
        p["primary_model"] = self.mod_primary_edit.text().strip()
        p["fallback_models"] = [m.strip() for m in self.mod_fallbacks_edit.text().split(",") if m.strip()]

    def _fetch_models_page(self) -> None:
        p = self._current_models_provider()
        if not p:
            return
        pid = str(p["id"])
        base = str(p.get("base_url") or "")
        key = str(p.get("api_key") or "")
        hdrs = p.get("custom_headers") or {}
        self.mod_fetch_btn.setEnabled(False)
        self.mod_status.setText(f"Loading all models from {base}...")

        def _work() -> None:
            try:
                ms = list_provider_models(base, key, hdrs)
                self._sigs.models_loaded.emit(pid, ms, "")
            except Exception as exc:
                self._sigs.models_loaded.emit(pid, [], str(exc))

        threading.Thread(target=_work, daemon=True).start()

    def _on_models_loaded(self, _pid: str, models: list, err: str) -> None:
        self.mod_fetch_btn.setEnabled(True)
        if err:
            self.mod_status.setText(f"Could not load models: {err}")
            self.mod_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['secondary']};")
            return
        self._all_fetched_models = list(models)
        self._filter_models_list(self.mod_search.text())
        self.mod_count_badge.setText(f"{len(models)} models")
        self.mod_status.setText(f"Showing {len(models)} live models — click any model to set it as Primary.")
        self.mod_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['white']};")

    def _filter_models_list(self, q: str) -> None:
        ql = q.strip().lower()
        cur = self.mod_primary_edit.text().strip()
        self.mod_list.clear()
        shown = 0
        for m in self._all_fetched_models:
            if not ql or ql in m.lower():
                item = QListWidgetItem(m)
                self.mod_list.addItem(item)
                if m == cur:
                    self.mod_list.setCurrentItem(item)
                shown += 1
        if hasattr(self, "mod_count_badge") and self._all_fetched_models:
            self.mod_count_badge.setText(f"{shown}/{len(self._all_fetched_models)} models")

    def _on_model_item_clicked(self, item: QListWidgetItem) -> None:
        self.mod_primary_edit.setText(item.text())
        self._sync_model_edits_to_draft()
        self._render_providers()
        self.mod_status.setText(f"Selected: {item.text()} — click Save & Apply to save.")
        self.mod_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['white']};")

    def _add_selected_as_fallback(self) -> None:
        it = self.mod_list.currentItem()
        if not it:
            return
        cur = [m.strip() for m in self.mod_fallbacks_edit.text().split(",") if m.strip()]
        if it.text() not in cur:
            cur.append(it.text())
            self.mod_fallbacks_edit.setText(", ".join(cur))
            self._sync_model_edits_to_draft()

    # ── Page 6: Context & Memory ──────────────────────────────────────────
    def _build_memory_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Context & Memory", "Control conversation memory retention and custom assistant instructions."))

        card, cl = _make_card()
        self.mem_keep_sw = ToggleSwitch(self.config.keep_memory)
        cl.addWidget(_make_setting_row("Keep Conversation Memory", "Remember previous turns for natural follow-up questions.", self.mem_keep_sw))
        cl.addWidget(_make_divider())

        self.mem_turns_spin = QSpinBox()
        self.mem_turns_spin.setRange(2, 40)
        self.mem_turns_spin.setSuffix(" turns")
        self.mem_turns_spin.setValue(int(self.config.max_history_turns))
        self.mem_turns_spin.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Max History Turns", "How many user/assistant exchanges to retain in memory.", self.mem_turns_spin))
        cl.addWidget(_make_divider())

        clr_btn = QPushButton("Clear Conversation Memory")
        clr_btn.setObjectName("GhostDangerBtn")
        clr_btn.clicked.connect(self.clear_memory_requested.emit)
        cl.addWidget(_make_setting_row("Reset Active Memory", "Erase the current chat context immediately.", clr_btn))
        lay.addWidget(card)

        inst_card, il = _make_card()
        ih = QLabel("Custom System Instructions")
        ih.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['white']};")
        il.addWidget(ih)
        self.mem_instructions = QPlainTextEdit(self.config.custom_instructions)
        self.mem_instructions.setPlaceholderText("Optional extra rules, tone, preferences, or context for Lumas...")
        self.mem_instructions.setMinimumHeight(130)
        il.addWidget(self.mem_instructions)
        lay.addWidget(inst_card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 7: Voice & Live Preview ──────────────────────────────────────
    def _build_voice_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Voice & Live Preview", f"{len(VOICE_PACKS)} built-in neural voices + add custom voice models via 6 methods (Edge ID, OpenAI API, ElevenLabs, Gemini TTS, HTTP, Local CLI)."))

        card, cl = _make_card()
        vrow = QHBoxLayout()
        self.voice_combo = QComboBox()
        self._rebuild_voice_combo()
        self.voice_combo.currentIndexChanged.connect(self._on_voice_combo_changed)
        vrow.addWidget(self.voice_combo, 1)

        self.v_prev_btn = QPushButton("▸ Preview Voice")
        self.v_prev_btn.setObjectName("PrimaryBtn")
        self.v_prev_btn.clicked.connect(self._preview_current_voice)
        vrow.addWidget(self.v_prev_btn)

        stop_btn = QPushButton("■ Stop")
        stop_btn.clicked.connect(lambda: (self.tts and self.tts.stop(), self.v_status_lbl.setText("Stopped.")))
        vrow.addWidget(stop_btn)
        cl.addLayout(vrow)

        self.v_sample_edit = QLineEdit(_voice_sample_for(self.voice_combo.currentData(), self.config.user_name))
        self.v_sample_edit.setPlaceholderText("Type any custom preview sentence...")
        cl.addWidget(self.v_sample_edit)

        self.v_status_lbl = QLabel("Switch voices and click Preview — each voice plays its true audio with no silent fallback.")
        self.v_status_lbl.setWordWrap(True)
        self.v_status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        cl.addWidget(self.v_status_lbl)
        cl.addWidget(_make_divider())

        # Speaking rate
        rate_val = self._parse_signed_int(self.config.voice_rate, -5)
        self.v_rate_slider = QSlider(Qt.Orientation.Horizontal)
        self.v_rate_slider.setRange(-30, 30)
        self.v_rate_slider.setValue(rate_val)
        self.v_rate_lbl = QLabel(f"{rate_val:+d}%")
        self.v_rate_lbl.setFixedWidth(52)
        self.v_rate_slider.valueChanged.connect(lambda v: self.v_rate_lbl.setText(f"{v:+d}%"))
        rw = QWidget()
        rl = QHBoxLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.v_rate_slider, 1)
        rl.addWidget(self.v_rate_lbl)
        rw.setFixedWidth(260)
        cl.addWidget(_make_setting_row("Speaking Speed", "Default -5% (0.95x natural conversational speed).", rw))
        cl.addWidget(_make_divider())

        # Pitch
        pitch_val = self._parse_signed_int(self.config.voice_pitch, 0)
        self.v_pitch_slider = QSlider(Qt.Orientation.Horizontal)
        self.v_pitch_slider.setRange(-20, 20)
        self.v_pitch_slider.setValue(pitch_val)
        self.v_pitch_lbl = QLabel(f"{pitch_val:+d}Hz")
        self.v_pitch_lbl.setFixedWidth(56)
        self.v_pitch_slider.valueChanged.connect(lambda v: self.v_pitch_lbl.setText(f"{v:+d}Hz"))
        pw = QWidget()
        pl = QHBoxLayout(pw)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.v_pitch_slider, 1)
        pl.addWidget(self.v_pitch_lbl)
        pw.setFixedWidth(260)
        cl.addWidget(_make_setting_row("Voice Pitch", "Default +0Hz for natural pitch stability.", pw))
        cl.addWidget(_make_divider())

        self.v_phrase_pause = QSpinBox()
        self.v_phrase_pause.setRange(80, 700)
        self.v_phrase_pause.setSuffix(" ms")
        self.v_phrase_pause.setValue(int(self.config.phrase_pause_ms))
        self.v_phrase_pause.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Pause Between Phrases", "Subtle breathing pause after commas (default 220 ms).", self.v_phrase_pause))
        cl.addWidget(_make_divider())

        self.v_sent_pause = QSpinBox()
        self.v_sent_pause.setRange(150, 900)
        self.v_sent_pause.setSuffix(" ms")
        self.v_sent_pause.setValue(int(self.config.sentence_pause_ms))
        self.v_sent_pause.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Pause Between Sentences", "Natural pause after completed sentences (default 360 ms).", self.v_sent_pause))
        cl.addWidget(_make_divider())

        self.v_autoroute_sw = ToggleSwitch(self.config.auto_route_indic_voice)
        cl.addWidget(_make_setting_row("Auto-Route Hindi / Urdu Script", "Automatically pick Swara / Uzma for Devanagari or Urdu text during live replies.", self.v_autoroute_sw))
        lay.addWidget(card)

        cv_hdr = QHBoxLayout()
        cvh_box = QVBoxLayout()
        cvh_box.setSpacing(2)
        cvh = QLabel("Custom Voice Models")
        cvh.setStyleSheet(f"font-size: 16px; font-weight: 600; color: {PALETTE['white']};")
        cvs = QLabel("Add any voice via Edge Neural ID, OpenAI-compatible API, ElevenLabs, Google Gemini TTS, HTTP Webhook, or Local CLI / ONNX.")
        cvs.setWordWrap(True)
        cvs.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        cvh_box.addWidget(cvh)
        cvh_box.addWidget(cvs)
        cv_hdr.addLayout(cvh_box, 1)
        add_cv_btn = QPushButton("+ Add Custom Voice")
        add_cv_btn.setObjectName("PrimaryBtn")
        add_cv_btn.clicked.connect(self._add_custom_voice)
        cv_hdr.addWidget(add_cv_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(cv_hdr)

        self.custom_voices_container = QVBoxLayout()
        self.custom_voices_container.setSpacing(10)
        lay.addLayout(self.custom_voices_container)
        self._render_custom_voices()

        lay.addStretch(1)
        return _wrap_scroll(inner)

    def _rebuild_voice_combo(self) -> None:
        if not hasattr(self, "voice_combo"):
            return
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        sel_idx = 0
        for k, info in VOICE_PACKS.items():
            self.voice_combo.addItem(info["label"], k)
            if info["id"] == self.config.voice:
                sel_idx = self.voice_combo.count() - 1
        for cv in self._draft_custom_voices:
            if not isinstance(cv, dict) or not cv.get("id"):
                continue
            vid = f"{CUSTOM_VOICE_PREFIX}{cv['id']}"
            badge = custom_voice_method_badge(str(cv.get("method") or ""))
            tag = "" if cv.get("enabled", True) else " (Disabled)"
            self.voice_combo.addItem(f"[Custom] {cv.get('name', 'Custom')} — {badge}{tag}", vid)
            if vid == self.config.voice:
                sel_idx = self.voice_combo.count() - 1
        self.voice_combo.setCurrentIndex(sel_idx)
        self.voice_combo.blockSignals(False)

    def _render_custom_voices(self) -> None:
        while self.custom_voices_container.count():
            item = self.custom_voices_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not self._draft_custom_voices:
            empty_card, ecl = _make_card()
            el = QLabel(
                "No custom voice models yet. Click '+ Add Custom Voice' to add any Edge Neural ID (300+ live catalog), "
                "OpenAI / Kokoro TTS server, ElevenLabs clone, Google Gemini TTS, custom HTTP webhook, or local Piper ONNX model."
            )
            el.setWordWrap(True)
            el.setStyleSheet(f"font-size: 12.5px; color: {PALETTE['muted']};")
            ecl.addWidget(el)
            self.custom_voices_container.addWidget(empty_card)
            return

        for cv in self._draft_custom_voices:
            cid = str(cv.get("id") or "")
            full_id = f"{CUSTOM_VOICE_PREFIX}{cid}"
            is_active = self.config.voice == full_id
            badge = custom_voice_method_badge(str(cv.get("method") or ""))
            card, cl = _make_card()
            row = QHBoxLayout()
            row.setSpacing(12)
            info_box = QVBoxLayout()
            info_box.setSpacing(3)
            trow = QHBoxLayout()
            trow.setSpacing(8)
            nm = QLabel(str(cv.get("name") or "Custom Voice"))
            nm.setStyleSheet(f"font-size: 14.5px; font-weight: 600; color: {PALETTE['white']};")
            trow.addWidget(nm)
            trow.addWidget(_badge_label(badge))
            if is_active:
                trow.addWidget(_badge_label("ACTIVE", inverted=True))
            elif not cv.get("enabled", True):
                trow.addWidget(_badge_label("Disabled"))
            trow.addStretch(1)
            info_box.addLayout(trow)

            detail_parts = [p for p in (cv.get("voice_id"), cv.get("model"), cv.get("base_url") or cv.get("model_path")) if p]
            sub = QLabel("  ·  ".join(str(p) for p in detail_parts[:3]) or str(cv.get("method") or ""))
            sub.setWordWrap(True)
            sub.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
            info_box.addWidget(sub)
            row.addLayout(info_box, 1)

            test_btn = QPushButton("▸ Test")
            test_btn.clicked.connect(lambda _c, c=cv: self._preview_custom_voice_item(c))
            row.addWidget(test_btn)
            if not is_active:
                use_btn = QPushButton("Use Active")
                use_btn.clicked.connect(lambda _c, fid=full_id: self._activate_custom_voice(fid))
                row.addWidget(use_btn)
            cfg_btn = QPushButton("Configure")
            cfg_btn.clicked.connect(lambda _c, c=cv: self._edit_custom_voice(c))
            row.addWidget(cfg_btn)
            rm_btn = QPushButton("Remove")
            rm_btn.setObjectName("GhostDangerBtn")
            rm_btn.clicked.connect(lambda _c, target_id=cid: self._remove_custom_voice(target_id))
            row.addWidget(rm_btn)
            cl.addLayout(row)
            self.custom_voices_container.addWidget(card)

    def _persist_custom_voices_now(self) -> None:
        self.config.custom_voices = copy.deepcopy(self._draft_custom_voices)
        self.config.save_settings()
        self._rebuild_voice_combo()
        self._render_custom_voices()
        if hasattr(self, "ov_cards"):
            self._refresh_overview_cards()
        self.settings_saved.emit()

    def _add_custom_voice(self) -> None:
        dlg = CustomVoiceEditorDialog(tts=self.tts, user_name=self.config.user_name, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._draft_custom_voices.append(dlg.voice)
            self._persist_custom_voices_now()
            self.footer_status.setText(f"Added custom voice '{dlg.voice.get('name')}' — click Use Active or Save & Apply.")

    def _edit_custom_voice(self, cv: Dict[str, Any]) -> None:
        dlg = CustomVoiceEditorDialog(voice=cv, tts=self.tts, user_name=self.config.user_name, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            for i, item in enumerate(self._draft_custom_voices):
                if item.get("id") == cv.get("id"):
                    self._draft_custom_voices[i] = dlg.voice
                    break
            self._persist_custom_voices_now()
            self.footer_status.setText(f"Updated custom voice '{dlg.voice.get('name')}'.")

    def _activate_custom_voice(self, full_id: str) -> None:
        self.config.voice = full_id
        self._persist_custom_voices_now()
        vshort, _vf, _isc = get_voice_display(self.config, full_id)
        self.v_status_lbl.setText(f"Active voice switched to custom model: {vshort}.")
        self.footer_status.setText(f"Active voice: {vshort}")

    def _remove_custom_voice(self, cid: str) -> None:
        self._draft_custom_voices = [c for c in self._draft_custom_voices if c.get("id") != cid]
        if self.config.voice == f"{CUSTOM_VOICE_PREFIX}{cid}":
            self.config.voice = VOICE_PACKS["noor"]["id"]
        self._persist_custom_voices_now()
        self.footer_status.setText("Removed custom voice model.")

    def _preview_custom_voice_item(self, cv: Dict[str, Any]) -> None:
        if not self.tts:
            return
        sample = str(cv.get("sample") or f"Hello {self.config.user_name}, this is {cv.get('name', 'your custom voice')}.")
        self.v_status_lbl.setText(f"Testing {cv.get('name', 'Custom')} ({custom_voice_method_badge(str(cv.get('method') or ''))})...")
        def _w():
            err_box: List[str] = []
            self.tts.speak(
                sample,
                rate_override=str(cv.get("rate") or "+0%"),
                pitch_override=str(cv.get("pitch") or "+0Hz"),
                allow_fallback=False,
                on_error=lambda e: err_box.append(e),
                custom_voice_override=cv,
            )
            if err_box:
                self._sigs.preview_status.emit("voice", err_box[0], True)
            else:
                self._sigs.preview_status.emit("voice", f"Played {cv.get('name', 'Custom')}.", True)
        threading.Thread(target=_w, daemon=True).start()

    def _on_voice_combo_changed(self, _idx: int) -> None:
        key = str(self.voice_combo.currentData() or "")
        if key.startswith(CUSTOM_VOICE_PREFIX):
            cv = next((c for c in self._draft_custom_voices if f"{CUSTOM_VOICE_PREFIX}{c.get('id')}" == key), None)
            if cv:
                self.v_sample_edit.setText(
                    str(cv.get("sample") or f"Hello {self.config.user_name}, this is {cv.get('name', 'my custom voice')}.")
                )
                self.v_rate_slider.setValue(self._parse_signed_int(str(cv.get("rate") or "+0%"), 0))
                self.v_pitch_slider.setValue(self._parse_signed_int(str(cv.get("pitch") or "+0Hz"), 0))
            return
        info = VOICE_PACKS.get(key)
        if not info:
            return
        self.v_sample_edit.setText(_voice_sample_for(key, self.config.user_name))
        self.v_rate_slider.setValue(self._parse_signed_int(info["rate"], 0))
        self.v_pitch_slider.setValue(self._parse_signed_int(info["pitch"], 0))

    @staticmethod
    def _parse_signed_int(raw: str, default: int) -> int:
        digits = "".join(ch for ch in str(raw) if ch in "+-0123456789")
        try:
            return int(digits)
        except Exception:
            return default

    def _preview_saved_voice(self) -> None:
        """Overview quick action: preview the CURRENT saved voice (built-in or custom) immediately."""
        if not self.tts:
            return
        cv = get_custom_voice_by_id(self.config, self.config.voice)
        if cv is not None:
            self._preview_custom_voice_item(cv)
            return
        key = next((k for k, v in VOICE_PACKS.items() if v["id"] == self.config.voice), None)
        sample = _voice_sample_for(key, self.config.user_name)
        vid = self.config.voice
        rate = self.config.voice_rate
        pitch = self.config.voice_pitch

        def _work() -> None:
            self.tts.speak(
                sample, voice_override=vid, rate_override=rate, pitch_override=pitch, allow_fallback=False
            )

        threading.Thread(target=_work, daemon=True).start()

    def _preview_current_voice(self) -> None:
        """Voice page preview: plays exact selected voice (built-in or custom) & cancels older preview."""
        if not self.tts:
            return
        key = str(self.voice_combo.currentData() or "")
        if key.startswith(CUSTOM_VOICE_PREFIX):
            cv = next((c for c in self._draft_custom_voices if f"{CUSTOM_VOICE_PREFIX}{c.get('id')}" == key), None)
            if cv:
                self._preview_custom_voice_item(cv)
                return
        info = VOICE_PACKS.get(key)
        vid = info["id"] if info else self.config.voice
        short_name = info["label"].split("—")[0].strip() if info else vid
        rate = f"{self.v_rate_slider.value():+d}%"
        pitch = f"{self.v_pitch_slider.value():+d}Hz"
        sample = self.v_sample_edit.text().strip() or _voice_sample_for(key, self.config.user_name)
        self.v_status_lbl.setText(f"Loading {short_name} ({vid})...")
        self.v_status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['secondary']};")

        def _work() -> None:
            err_box: List[str] = []
            self.tts.speak(
                sample,
                voice_override=vid,
                rate_override=rate,
                pitch_override=pitch,
                allow_fallback=False,
                on_error=lambda e: err_box.append(e),
            )
            if err_box:
                self._sigs.preview_status.emit("voice", err_box[0], True)
            else:
                self._sigs.preview_status.emit("voice", f"Played {short_name} ({vid}).", True)

        threading.Thread(target=_work, daemon=True).start()

    def _on_preview_status(self, target: str, msg: str, _done: bool) -> None:
        if target == "voice" and hasattr(self, "v_status_lbl"):
            self.v_status_lbl.setText(msg)
            self.v_status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['white'] if msg.startswith('Played') else PALETTE['secondary']};")

    # ── Page 8: Wake Words & Listening ────────────────────────────────────
    def _build_listening_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Wake Words & Listening", "Hands-free activation, live transcription accuracy, and barge-in sensitivity."))

        card, cl = _make_card()
        self.lis_wake_sw = ToggleSwitch(self.config.enable_wake_word)
        cl.addWidget(_make_setting_row("Hands-Free Wake Listening", "Activate when you say any wake phrase while in standby.", self.lis_wake_sw))
        cl.addWidget(_make_divider())

        self.lis_barge_sw = ToggleSwitch(self.config.enable_barge_in)
        cl.addWidget(_make_setting_row("Voice Barge-In ('stop' / 'listen' / 'ruko' / 'suno')", "Interrupt Lumas immediately while she is speaking.", self.lis_barge_sw))
        cl.addWidget(_make_divider())

        self.lis_lang_combo = QComboBox()
        for item in SPEECH_LANGUAGES:
            self.lis_lang_combo.addItem(item["label"], item["code"])
            if item["code"].lower() == self.config.speech_language.lower():
                self.lis_lang_combo.setCurrentIndex(self.lis_lang_combo.count() - 1)
        self.lis_lang_combo.setFixedWidth(280)
        cl.addWidget(_make_setting_row("Speech Recognition Language", "Primary transcription locale (en-US fallback runs automatically).", self.lis_lang_combo))
        cl.addWidget(_make_divider())

        self.lis_pause_spin = QDoubleSpinBox()
        self.lis_pause_spin.setRange(0.8, 5.0)
        self.lis_pause_spin.setSingleStep(0.2)
        self.lis_pause_spin.setSuffix(" s")
        self.lis_pause_spin.setValue(float(self.config.vad_pause_seconds))
        self.lis_pause_spin.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Active Pause Tolerance", "Wait this long after you stop talking before sending (default 2.2 s).", self.lis_pause_spin))
        cl.addWidget(_make_divider())

        self.lis_sens_combo = QComboBox()
        for s in ("low", "normal", "high", "ultra"):
            self.lis_sens_combo.addItem(s.capitalize(), s)
        idx = self.lis_sens_combo.findData(self.config.vad_sensitivity.lower())
        if idx >= 0:
            self.lis_sens_combo.setCurrentIndex(idx)
        self.lis_sens_combo.setFixedWidth(150)
        cl.addWidget(_make_setting_row("Microphone Sensitivity", "Higher values pick up quieter laptop microphones.", self.lis_sens_combo))
        lay.addWidget(card)

        cw_card, cwl = _make_card()
        cwh = QLabel("Custom Wake Words (one per line)")
        cwh.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['white']};")
        cwl.addWidget(cwh)
        self.lis_custom_wake = QPlainTextEdit("\n".join(self.config.custom_wake_words))
        self.lis_custom_wake.setPlaceholderText("e.g.\nhey assistant\nyo buddy")
        self.lis_custom_wake.setFixedHeight(90)
        cwl.addWidget(self.lis_custom_wake)
        built_in = QLabel(
            f"Built-in: {len(WAKE_PHRASES)} activation phrases and {len(SLEEP_PHRASES)} sleep phrases."
        )
        built_in.setWordWrap(True)
        built_in.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        cwl.addWidget(built_in)
        lay.addWidget(cw_card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 9: Music Recognition (Shazam) ────────────────────────────────
    def _build_music_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Music Recognition (Shazam)", "Identify any playing song from Stereo Mix system audio or your microphone."))

        card, cl = _make_card()
        self.mus_enable_sw = ToggleSwitch(self.config.enable_song_recognition)
        cl.addWidget(_make_setting_row("Enable Song Recognition", "Allows 'Shazam this' / 'Look and listen this song'.", self.mus_enable_sw))
        cl.addWidget(_make_divider())

        self.mus_device_combo = QComboBox()
        self.mus_device_combo.addItem("Auto (Stereo Mix + Microphone)", "auto")
        for idx, name in list_input_devices():
            tag = "  ★ Stereo Mix" if "stereo mix" in name.lower() else ""
            self.mus_device_combo.addItem(f"[{idx}] {name}{tag}", name)
        cur_dev = self.config.audio_input_device
        found_i = self.mus_device_combo.findData(cur_dev)
        if found_i >= 0:
            self.mus_device_combo.setCurrentIndex(found_i)
        self.mus_device_combo.setFixedWidth(300)
        cl.addWidget(_make_setting_row("Audio Capture Device", "Auto mode records Stereo Mix & Mic simultaneously and picks the clearest signal.", self.mus_device_combo))
        cl.addWidget(_make_divider())

        self.mus_dur_spin = QDoubleSpinBox()
        self.mus_dur_spin.setRange(4.0, 12.0)
        self.mus_dur_spin.setSingleStep(0.5)
        self.mus_dur_spin.setSuffix(" s")
        self.mus_dur_spin.setValue(float(self.config.music_capture_seconds))
        self.mus_dur_spin.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Initial Listen Window", "Progressive fingerprinting starts here and extends if needed.", self.mus_dur_spin))
        cl.addWidget(_make_divider())

        test_btn = QPushButton("♪ Listen & Identify Song".replace("&", "&&"))
        test_btn.setObjectName("PrimaryBtn")
        test_btn.clicked.connect(self.identify_song_requested.emit)
        cl.addWidget(_make_setting_row("Live Test", "Opens the bubble and fingerprints currently playing music.", test_btn))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 10: Data Sources & APIs ──────────────────────────────────────
    def _build_datasources_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Data Sources & APIs", "Pre-added silent backend APIs used for live facts, repos, weather & search without opening Chrome."))

        built_card, bcl = _make_card()
        bh = QLabel("Built-in Pre-Added Data Sources")
        bh.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['white']};")
        bcl.addWidget(bh)

        for i, (sid, meta) in enumerate(DEFAULT_DATA_SOURCES.items()):
            if i > 0:
                bcl.addWidget(_make_divider())
            ctrl = QWidget()
            cl = QHBoxLayout(ctrl)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(8)
            st_lbl = QLabel("")
            st_lbl.setStyleSheet(f"font-size: 11px; color: {PALETTE['muted']};")
            self._ds_status_lbls[sid] = st_lbl
            cl.addWidget(st_lbl)
            tbtn = QPushButton("Test")
            tbtn.clicked.connect(lambda _c, k=sid, ep=meta["endpoint"]: self._test_ds(k, ep))
            cl.addWidget(tbtn)
            sw = ToggleSwitch(self.config.is_data_source_enabled(sid))
            self._ds_toggles[sid] = sw
            cl.addWidget(sw)
            bcl.addWidget(_make_setting_row(meta["name"], f"{meta['description']}\n{meta['endpoint']}", ctrl))
        lay.addWidget(built_card)

        gh_card, ghl = _make_card()
        self.ds_gh_token = QLineEdit(self.config.github_token)
        self.ds_gh_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ds_gh_token.setPlaceholderText("ghp_... (optional — raises GitHub API limit)")
        self.ds_gh_token.setFixedWidth(300)
        ghl.addWidget(_make_setting_row("GitHub Personal Access Token (Optional)", "Improves rate limits for repository & README lookups.", self.ds_gh_token))
        lay.addWidget(gh_card)

        cs_hdr = QHBoxLayout()
        ch = QLabel("Custom Data Source APIs")
        ch.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['white']};")
        cs_hdr.addWidget(ch)
        cs_hdr.addStretch(1)
        add_cs = QPushButton("+ Add Custom API")
        add_cs.setObjectName("PrimaryBtn")
        add_cs.clicked.connect(self._add_custom_ds)
        cs_hdr.addWidget(add_cs)
        lay.addLayout(cs_hdr)

        self.custom_ds_container = QVBoxLayout()
        self.custom_ds_container.setSpacing(8)
        lay.addLayout(self.custom_ds_container)
        self._render_custom_ds()
        lay.addStretch(1)
        return _wrap_scroll(inner)

    def _render_custom_ds(self) -> None:
        while self.custom_ds_container.count():
            item = self.custom_ds_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not self._draft_custom_sources:
            empty = QLabel("No custom APIs added yet. Click '+ Add Custom API' to connect NewsAPI, StackExchange, or your own backend.")
            empty.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']}; padding: 4px 2px;")
            self.custom_ds_container.addWidget(empty)
            return
        for idx, cs in enumerate(self._draft_custom_sources):
            card, cl = _make_card()
            row = QHBoxLayout()
            info = QVBoxLayout()
            nm = QLabel(str(cs.get("name", "Custom API")))
            nm.setStyleSheet(f"font-weight: 600; color: {PALETTE['white']};")
            ep = QLabel(str(cs.get("endpoint", "")))
            ep.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
            info.addWidget(nm)
            info.addWidget(ep)
            row.addLayout(info, 1)
            sw = ToggleSwitch(bool(cs.get("enabled", True)))
            sw.toggled.connect(lambda val, i=idx: self._draft_custom_sources[i].__setitem__("enabled", val))
            row.addWidget(sw)
            tbtn = QPushButton("Test")
            tbtn.clicked.connect(lambda _c, c=cs, i=idx: self._test_ds(f"cs-{i}", str(c.get("endpoint", "")), str(c.get("api_key", ""))))
            row.addWidget(tbtn)
            rm = QPushButton("Remove")
            rm.setObjectName("GhostDangerBtn")
            rm.clicked.connect(lambda _c, i=idx: (self._draft_custom_sources.pop(i), self._render_custom_ds()))
            row.addWidget(rm)
            cl.addLayout(row)
            self.custom_ds_container.addWidget(card)

    def _add_custom_ds(self) -> None:
        dlg = CustomSourceDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._draft_custom_sources.append(dlg.source)
            self._render_custom_ds()

    def _test_ds(self, key: str, endpoint: str, api_key: str = "") -> None:
        if key in self._ds_status_lbls:
            self._ds_status_lbls[key].setText("Testing...")

        def _work() -> None:
            ok, msg = test_data_source(endpoint, api_key=api_key)
            self._sigs.test_done.emit(f"ds:{key}", ok, msg)

        threading.Thread(target=_work, daemon=True).start()

    # ── Page 11: PC Control & Tools ───────────────────────────────────────
    def _build_tools_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("PC Control & Tools", "Enable or restrict what actions Lumas Mark can perform on Windows."))

        card, cl = _make_card()
        self.tool_pc_sw = ToggleSwitch(self.config.enable_pc_control)
        cl.addWidget(_make_setting_row("App & Window Automation", "Open, close, minimize, maximize, restore apps, click text & type.", self.tool_pc_sw))
        cl.addWidget(_make_divider())
        self.tool_ocr_sw = ToggleSwitch(self.config.enable_screen_ocr)
        cl.addWidget(_make_setting_row("Screen Reading & Windows OCR", "Capture screenshots and extract clickable text coordinates.", self.tool_ocr_sw))
        cl.addWidget(_make_divider())
        self.tool_shell_sw = ToggleSwitch(self.config.enable_shell)
        cl.addWidget(_make_setting_row("PowerShell / Shell Commands", "Allow running Windows shell commands when needed.", self.tool_shell_sw))
        cl.addWidget(_make_divider())
        self.tool_file_sw = ToggleSwitch(self.config.enable_file_tools)
        cl.addWidget(_make_setting_row("File Tools", "List, find, read, create & append files on Desktop/Downloads/Documents.", self.tool_file_sw))
        cl.addWidget(_make_divider())
        self.tool_web_sw = ToggleSwitch(self.config.enable_web_tools)
        cl.addWidget(_make_setting_row("Silent Backend Web / API Tools", "Use curl_request, web_lookup & github_search without opening Chrome.", self.tool_web_sw))
        cl.addWidget(_make_divider())
        self.tool_power_sw = ToggleSwitch(self.config.enable_power_control)
        cl.addWidget(_make_setting_row("Power Control (Reboot / Shutdown / Sleep / Lock)", "5-second cancellable countdown for Windows power commands.", self.tool_power_sw))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 12: Permissions ──────────────────────────────────────────────
    def _build_permissions_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Permissions Center", "Check live microphone, system audio, privacy, hotkey & network permissions."))

        card, cl = _make_card()
        mic_ctrl = QWidget()
        ml = QHBoxLayout(mic_ctrl)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(8)
        self.perm_mic_bar = QProgressBar()
        self.perm_mic_bar.setRange(0, 100)
        self.perm_mic_bar.setFixedWidth(130)
        ml.addWidget(self.perm_mic_bar)
        self.perm_mic_test_btn = QPushButton("Test Mic")
        self.perm_mic_test_btn.clicked.connect(self._toggle_mic_test)
        ml.addWidget(self.perm_mic_test_btn)
        win_mic = QPushButton("Open Mic Privacy")
        win_mic.clicked.connect(lambda: _open_uri("ms-settings:privacy-microphone"))
        ml.addWidget(win_mic)
        cl.addWidget(_make_setting_row("Microphone Access", "Required for wake word listening, live transcription & barge-in.", mic_ctrl))
        cl.addWidget(_make_divider())

        devices = list_input_devices()
        has_stereo = any("stereo mix" in n.lower() for _i, n in devices)
        st_ctrl = QWidget()
        sl = QHBoxLayout(st_ctrl)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(8)
        sl.addWidget(_badge_label("Detected" if has_stereo else "Mic fallback", inverted=has_stereo))
        snd_btn = QPushButton("Open Sound Settings")
        snd_btn.clicked.connect(lambda: _open_uri("ms-settings:sound"))
        sl.addWidget(snd_btn)
        cl.addWidget(_make_setting_row("System Audio / Stereo Mix", "Used for clean Shazam song recognition without room noise.", st_ctrl))
        cl.addWidget(_make_divider())

        cl.addWidget(_make_setting_row("Screen Capture & OCR", "Windows 10/11 OCR & mss screen capture.", _badge_label("Ready", inverted=True)))
        cl.addWidget(_make_divider())

        perm_st_ctrl = QWidget()
        psl = QHBoxLayout(perm_st_ctrl)
        psl.setContentsMargins(0, 0, 0, 0)
        psl.setSpacing(8)
        perm_st_btn = QPushButton("Open Startup Apps")
        perm_st_btn.clicked.connect(lambda: _open_uri("ms-settings:startupapps"))
        psl.addWidget(perm_st_btn)
        self.perm_autostart_sw = ToggleSwitch(self._is_autostart_fn())
        self.perm_autostart_sw.toggled.connect(self._on_autostart_switch_changed)
        psl.addWidget(self.perm_autostart_sw)
        cl.addWidget(_make_setting_row("Run on Windows Startup", "Writes HKCU Run entry + Startup shortcut so Lumas Mark appears in Task Manager → Startup apps.", perm_st_ctrl))
        cl.addWidget(_make_divider())
        cl.addWidget(_make_setting_row("Global Hotkeys", "Alt+L toggles show/hide. Alt+C completely kills the process via Win32 RegisterHotKey.", _badge_label("Alt+L  ·  Alt+C")))
        cl.addWidget(_make_divider())

        net_ctrl = QWidget()
        nl = QHBoxLayout(net_ctrl)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(8)
        self.perm_net_lbl = QLabel("")
        self.perm_net_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        nl.addWidget(self.perm_net_lbl)
        net_btn = QPushButton("Check AI Endpoint")
        net_btn.clicked.connect(self._check_network_endpoint)
        nl.addWidget(net_btn)
        cl.addWidget(_make_setting_row("Network & Active AI API", "Verify connectivity to your active AI provider right now.", net_ctrl))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    def _toggle_mic_test(self) -> None:
        if self._mic_stream is not None:
            self._stop_mic_test()
            return
        try:
            def _cb(indata, frames, ti, st):
                rms = float(np.sqrt(np.mean(np.square(indata[:, 0])) + 1e-12))
                self._sigs.mic_level.emit(min(1.0, rms * 20.0))

            self._mic_stream = sd.InputStream(samplerate=16000, channels=1, dtype="float32", callback=_cb)
            self._mic_stream.start()
            self.perm_mic_test_btn.setText("Stop Test")
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Could not open microphone: {exc}")

    def _stop_mic_test(self) -> None:
        if self._mic_stream is not None:
            try:
                self._mic_stream.stop()
                self._mic_stream.close()
            except Exception:
                pass
            self._mic_stream = None
        if hasattr(self, "perm_mic_test_btn"):
            self.perm_mic_test_btn.setText("Test Mic")
        if hasattr(self, "perm_mic_bar"):
            self.perm_mic_bar.setValue(0)

    def _on_mic_level(self, lvl: float) -> None:
        if hasattr(self, "perm_mic_bar"):
            self.perm_mic_bar.setValue(int(lvl * 100))

    def _check_network_endpoint(self) -> None:
        p = next((x for x in self._draft_providers if x.get("id") == self._draft_active_pid), self.config.get_active_provider())
        self.perm_net_lbl.setText("Checking...")

        def _work() -> None:
            ok, msg = test_provider_connection(
                str(p.get("base_url") or ""),
                str(p.get("api_key") or ""),
                str(p.get("primary_model") or ""),
                p.get("custom_headers") or {},
            )
            self._sigs.test_done.emit("net", ok, msg)

        threading.Thread(target=_work, daemon=True).start()

    def _on_test_done(self, key: str, ok: bool, msg: str) -> None:
        color = PALETTE["white"] if ok else PALETTE["secondary"]
        if key == "net":
            self.perm_net_lbl.setText(msg)
            self.perm_net_lbl.setStyleSheet(f"font-size: 12px; color: {color};")
        elif key.startswith("ds:"):
            dk = key[3:]
            if dk in self._ds_status_lbls:
                self._ds_status_lbls[dk].setText(msg)
                self._ds_status_lbls[dk].setStyleSheet(f"font-size: 11px; color: {color};")
            else:
                self.footer_status.setText(f"Data source test: {msg}")

    # ── Page 13: About & Model History ────────────────────────────────────
    def _build_about_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 32)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("About & Model History", f"{APP_NAME} v{APP_VERSION} · Created by {DEVELOPER_NAME}."))

        card, cl = _make_card()
        m2 = QLabel(f"<b>{MODEL_NAME}</b> — Released {MODEL_RELEASE_DATE} (Current)")
        m2.setStyleSheet(f"font-size: 15px; color: {PALETTE['white']};")
        cl.addWidget(m2)
        m2d = QLabel(
            "• Pure Apple-styled monochrome Black, White & Silver interface with animated pill toggles\n"
            "• Live status & tool verification (checks active voice, provider, model & settings before speaking)\n"
            "• Low-latency warm-loop neural TTS with instant cancellation & exact voice preview (20 built-in voices)\n"
            "• Custom Voice Models (6 methods: Edge Neural 300+ catalog, OpenAI/Kokoro API, ElevenLabs, Gemini TTS, Custom HTTP, Local CLI/ONNX)\n"
            "• Native Pakistani Urdu (Uzma — ur-PK-UzmaNeural) & Indian Urdu (Gul) — never Egyptian Arabic for Urdu\n"
            "• Visible Run on Windows Startup toggle on Overview, General & Permissions (Task Manager + Startup folder)\n"
            "• Auto-loading click-to-select model lists across Onboarding, Provider Editor & Models page\n"
            "• English lock with on-demand Hindi / Hinglish / Urdu / Arabic switching\n"
            "• Real-time partial transcription, sensitive English/Hindi barge-in & Shazam song recognition\n"
            "• 36 silent backend tools (GitHub REST API + README, Wikipedia, Bing RSS, Weather, OCR, Win32, Live Voice/Settings)"
        )
        m2d.setWordWrap(True)
        m2d.setStyleSheet(f"font-size: 12.5px; color: {PALETTE['secondary']}; line-height: 1.55;")
        cl.addWidget(m2d)
        cl.addWidget(_make_divider())

        m1 = QLabel(f"<b>{PREVIOUS_MODEL_NAME}</b> — Released {PREVIOUS_MODEL_DATE} (Previous)")
        m1.setStyleSheet(f"font-size: 14px; color: {PALETTE['text']};")
        cl.addWidget(m1)
        m1d = QLabel(
            "• Animated floating plasma orb bubble with 'Hi Lumas' wake word\n"
            "• Neural female voice output, initial chat, Win32 app control & basic live tools"
        )
        m1d.setWordWrap(True)
        m1d.setStyleSheet(f"font-size: 12.5px; color: {PALETTE['muted']};")
        cl.addWidget(m1d)
        cl.addWidget(_make_divider())

        brow = QHBoxLayout()
        gh_btn = QPushButton("Open GitHub Repo")
        gh_btn.clicked.connect(lambda: webbrowser.open(GITHUB_REPO_URL))
        brow.addWidget(gh_btn)
        data_btn = QPushButton("Open Settings Folder")
        data_btn.clicked.connect(lambda: _open_uri(str(DATA_DIR)))
        brow.addWidget(data_btn)
        log_btn = QPushButton("Open Log File")
        log_btn.clicked.connect(lambda: _open_uri(str(LOG_PATH)))
        brow.addWidget(log_btn)
        brow.addStretch(1)
        cl.addLayout(brow)
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Save & Apply ──────────────────────────────────────────────────────
    def save_and_apply(self) -> None:
        self._sync_model_edits_to_draft()
        self.config.providers = copy.deepcopy(self._draft_providers)
        self.config.set_active_provider(self._draft_active_pid)

        self.config.user_name = self.prof_user_name.text().strip() or DEVELOPER_NAME
        self.config.assistant_name = self.prof_assistant_name.text().strip() or "Lumas"
        self.config.reply_language = self.prof_reply_lang.currentText()

        self.config.start_silently = self.gen_silent_start.isChecked()
        self.config.always_on_top = self.gen_ontop.isChecked()
        self.config.standby_dot = self.gen_standby_dot.isChecked()
        self.config.followup_seconds = float(self.gen_timeout.value())
        self.config.bubble_theme = str(self.gen_theme.currentData() or "solid_black")
        self.config.bubble_max_height = int(self.gen_max_h.value())

        self.config.keep_memory = self.mem_keep_sw.isChecked()
        self.config.max_history_turns = int(self.mem_turns_spin.value())
        self.config.custom_instructions = self.mem_instructions.toPlainText().strip()

        self.config.custom_voices = copy.deepcopy(self._draft_custom_voices)
        vkey = str(self.voice_combo.currentData() or "")
        if vkey.startswith(CUSTOM_VOICE_PREFIX):
            self.config.voice = vkey
        elif vkey in VOICE_PACKS:
            self.config.voice = VOICE_PACKS[vkey]["id"]
        self.config.voice_rate = f"{self.v_rate_slider.value():+d}%"
        self.config.voice_pitch = f"{self.v_pitch_slider.value():+d}Hz"
        cv_active = get_custom_voice_by_id(self.config, self.config.voice)
        is_custom_non_edge = cv_active is not None and str(cv_active.get("method") or "") != "edge_neural"
        if self.config.reply_language == "Urdu" and not is_custom_non_edge and not self.config.voice.startswith("ur-"):
            if cv_active is None or str(cv_active.get("voice_id") or "").startswith("ar-"):
                uzma = VOICE_PACKS["uzma"]
                self.config.voice = uzma["id"]
                self.config.voice_rate = uzma["rate"]
                self.config.voice_pitch = uzma["pitch"]
                idx = self.voice_combo.findData("uzma")
                if idx >= 0:
                    self.voice_combo.blockSignals(True)
                    self.voice_combo.setCurrentIndex(idx)
                    self.voice_combo.blockSignals(False)
                self.v_rate_slider.setValue(self._parse_signed_int(uzma["rate"], -4))
                self.v_pitch_slider.setValue(self._parse_signed_int(uzma["pitch"], 0))
        self._render_custom_voices()
        self.config.phrase_pause_ms = int(self.v_phrase_pause.value())
        self.config.sentence_pause_ms = int(self.v_sent_pause.value())
        self.config.auto_route_indic_voice = self.v_autoroute_sw.isChecked()

        self.config.enable_wake_word = self.lis_wake_sw.isChecked()
        self.config.enable_barge_in = self.lis_barge_sw.isChecked()
        self.config.speech_language = str(self.lis_lang_combo.currentData() or "en-IN")
        self.config.vad_pause_seconds = float(self.lis_pause_spin.value())
        self.config.vad_sensitivity = str(self.lis_sens_combo.currentData() or "high")
        self.config.custom_wake_words = [
            w.strip() for w in self.lis_custom_wake.toPlainText().splitlines() if w.strip()
        ]

        self.config.enable_song_recognition = self.mus_enable_sw.isChecked()
        self.config.audio_input_device = str(self.mus_device_combo.currentData() or "auto")
        self.config.music_capture_seconds = float(self.mus_dur_spin.value())

        self.config.enable_pc_control = self.tool_pc_sw.isChecked()
        self.config.enable_screen_ocr = self.tool_ocr_sw.isChecked()
        self.config.enable_shell = self.tool_shell_sw.isChecked()
        self.config.enable_file_tools = self.tool_file_sw.isChecked()
        self.config.enable_web_tools = self.tool_web_sw.isChecked()
        self.config.enable_power_control = self.tool_power_sw.isChecked()

        for sid, sw in self._ds_toggles.items():
            self.config.data_sources[sid] = sw.isChecked()
        self.config.custom_data_sources = copy.deepcopy(self._draft_custom_sources)
        self.config.github_token = self.ds_gh_token.text().strip()

        self.config.setup_completed = True
        self.config.save_settings()

        want_auto = self.gen_autostart.isChecked()
        if want_auto != self._is_autostart_fn():
            self.autostart_toggled.emit(want_auto)

        self._refresh_overview_cards()
        self.footer_status.setText("Saved & applied live.")
        self.footer_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['white']};")
        self.settings_saved.emit()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_mic_test()
        if self.tts:
            self.tts.stop()
        event.ignore()
        self.hide()
