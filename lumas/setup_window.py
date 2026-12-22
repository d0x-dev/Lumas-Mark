"""Lumas Mark Setup & Settings Control Center (styled after github.com/d0x-dev/Lumas).

Provides:
- First-run OnboardingDialog (asks user's name, picks AI provider/model, previews voice, checks mic).
- Full LumasMarkSetupWindow with grouped left sidebar rail matching d0x-dev/Lumas palette:
  #161615 header · #1e1e1d rail · #252524 surface · #282827 selected · #c4a6ef lavender accent.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import subprocess
import sys
import threading
import webbrowser
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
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
    QDoubleSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from lumas.ai_client import list_provider_models, test_provider_connection
from lumas.config import (
    APP_NAME,
    APP_VERSION,
    BUBBLE_THEMES,
    DATA_DIR,
    DEFAULT_DATA_SOURCES,
    DEVELOPER_NAME,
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
    make_custom_provider,
)
from lumas.extra_tools import test_data_source
from lumas.music_recognizer import list_input_devices

log = logging.getLogger(__name__)

# Exact d0x-dev/Lumas design tokens
PALETTE = {
    "header": "#161615",
    "rail": "#1e1e1d",
    "surface": "#252524",
    "card": "#20201f",
    "selected": "#282827",
    "control": "#2e2e2d",
    "hover": "#363634",
    "edge": "#343433",
    "line": "#30302f",
    "text": "#ededea",
    "secondary": "#c6c6c3",
    "muted": "#a1a19d",
    "accent": "#c4a6ef",
    "accent_strong": "#b081f5",
    "accent_ink": "#201a28",
    "danger": "#f0aaa2",
    "success": "#9bd8b2",
    "warning": "#e6b984",
}

LUMAS_QSS = f"""
QWidget {{
    background: {PALETTE['surface']};
    color: {PALETTE['text']};
    font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
    font-size: 13px;
}}
QDialog, QMainWindow {{
    background: {PALETTE['surface']};
}}
QLabel {{
    background: transparent;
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
    border-radius: 12px;
}}
QFrame#RowDivider {{
    background: {PALETTE['line']};
    max-height: 1px;
    min-height: 1px;
}}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {PALETTE['rail']};
    color: {PALETTE['text']};
    border: 1px solid {PALETTE['edge']};
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: {PALETTE['accent']};
    selection-color: {PALETTE['accent_ink']};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {PALETTE['accent']};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: {PALETTE['rail']};
    color: {PALETTE['text']};
    border: 1px solid {PALETTE['edge']};
    selection-background-color: {PALETTE['selected']};
    selection-color: {PALETTE['accent']};
}}
QPushButton {{
    background: {PALETTE['control']};
    color: {PALETTE['text']};
    border: 1px solid {PALETTE['edge']};
    border-radius: 7px;
    padding: 6px 13px;
    font-weight: 500;
}}
QPushButton:hover {{
    background: {PALETTE['hover']};
    border-color: #555552;
}}
QPushButton:disabled {{
    color: #777773;
    background: #232322;
}}
QPushButton#PrimaryBtn {{
    background: {PALETTE['accent']};
    color: {PALETTE['accent_ink']};
    border: 1px solid {PALETTE['accent']};
    font-weight: 600;
}}
QPushButton#PrimaryBtn:hover {{
    background: {PALETTE['accent_strong']};
    border-color: {PALETTE['accent_strong']};
}}
QPushButton#DangerBtn {{
    color: {PALETTE['danger']};
    border: 1px solid #593532;
    background: #282020;
}}
QPushButton#DangerBtn:hover {{
    background: #382524;
    border-color: {PALETTE['danger']};
}}
QPushButton#NavItem {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 7px 11px;
    text-align: left;
    color: {PALETTE['secondary']};
    font-weight: 400;
}}
QPushButton#NavItem:hover {{
    background: {PALETTE['hover']};
    color: {PALETTE['text']};
}}
QPushButton#NavItem[selected="true"] {{
    background: {PALETTE['selected']};
    border: 1px solid {PALETTE['edge']};
    color: {PALETTE['text']};
    font-weight: 600;
}}
QPushButton#PillBtn {{
    background: transparent;
    color: {PALETTE['muted']};
    border: 1px solid {PALETTE['edge']};
    border-radius: 14px;
    padding: 4px 12px;
    font-size: 12px;
}}
QPushButton#PillBtn:hover {{
    color: {PALETTE['text']};
    background: {PALETTE['control']};
}}
QPushButton#PillBtn[active="true"] {{
    background: {PALETTE['selected']};
    color: {PALETTE['accent']};
    border-color: {PALETTE['accent']};
}}
QListWidget {{
    background: {PALETTE['rail']};
    border: 1px solid {PALETTE['edge']};
    border-radius: 9px;
    padding: 4px;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-radius: 6px;
    color: {PALETTE['secondary']};
}}
QListWidget::item:selected {{
    background: {PALETTE['selected']};
    color: {PALETTE['accent']};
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
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {PALETTE['edge']};
    border-radius: 4px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #5a486d;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {PALETTE['edge']};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {PALETTE['accent']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {PALETTE['text']};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}
QProgressBar {{
    background: {PALETTE['rail']};
    border: 1px solid {PALETTE['edge']};
    border-radius: 6px;
    height: 12px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {PALETTE['accent']};
    border-radius: 5px;
}}
"""


def _load_app_icon() -> QIcon:
    for p in (RESOURCE_DIR / "build" / "icon.ico", RESOURCE_DIR / "build" / "icon.png"):
        if p.exists():
            return QIcon(str(p))
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor(PALETTE["accent"]))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(8, 8, 48, 48)
    painter.end()
    return QIcon(pm)


class ToggleSwitch(QWidget):
    """Exact d0x-dev/Lumas style pill toggle switch (44x25)."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = bool(checked)
        self.setFixedSize(44, 25)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, val: bool, emit: bool = False) -> None:
        val = bool(val)
        if self._checked != val:
            self._checked = val
            self.update()
            if emit:
                self.toggled.emit(self._checked)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked, emit=True)
            event.accept()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if self._checked:
            p.setBrush(QColor(PALETTE["accent"]))
            p.setPen(QPen(QColor(PALETTE["accent"]), 1.0))
            knob_x = self.width() - 21.0
            knob_color = QColor("#1e1e1d")
        else:
            p.setBrush(QColor("#494947"))
            p.setPen(QPen(QColor(PALETTE["edge"]), 1.0))
            knob_x = 4.0
            knob_color = QColor("#b1b1ad")
        p.drawRoundedRect(rect, 12.5, 12.5)
        p.setBrush(knob_color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(knob_x + 8.5, self.height() / 2.0), 8.5, 8.5)
        p.end()


class _AsyncSignals(QObject):
    models_loaded = pyqtSignal(str, list, str)  # (provider_id, models, err)
    test_done = pyqtSignal(str, bool, str)  # (key, ok, message)
    mic_level = pyqtSignal(float)
    preview_finished = pyqtSignal()


def _make_divider() -> QFrame:
    d = QFrame()
    d.setObjectName("RowDivider")
    return d


def _make_card() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("Card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 12, 16, 12)
    lay.setSpacing(10)
    return frame, lay


def _make_setting_row(title: str, description: str, control: QWidget) -> QWidget:
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(2, 6, 2, 6)
    lay.setSpacing(20)
    copy_box = QVBoxLayout()
    copy_box.setSpacing(2)
    t_lbl = QLabel(title)
    t_lbl.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['text']};")
    copy_box.addWidget(t_lbl)
    if description:
        d_lbl = QLabel(description)
        d_lbl.setWordWrap(True)
        d_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        copy_box.addWidget(d_lbl)
    lay.addLayout(copy_box, 1)
    lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return row


def _section_heading(title: str, subtitle: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 12)
    lay.setSpacing(3)
    h = QLabel(title)
    h.setStyleSheet(f"font-size: 20px; font-weight: 650; color: {PALETTE['text']};")
    s = QLabel(subtitle)
    s.setWordWrap(True)
    s.setStyleSheet(f"font-size: 13px; color: {PALETTE['muted']};")
    lay.addWidget(h)
    lay.addWidget(s)
    return w


def _wrap_scroll(inner: QWidget) -> QScrollArea:
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setFrameShape(QFrame.Shape.NoFrame)
    sc.setWidget(inner)
    return sc


def _badge_label(text: str, color: str = "", bg: str = "") -> QLabel:
    lbl = QLabel(text)
    c = color or PALETTE["accent"]
    b = bg or "#302a38"
    lbl.setStyleSheet(
        f"color: {c}; background: {b}; border: 1px solid {PALETTE['edge']}; "
        f"border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
    )
    return lbl


class ProviderEditorDialog(QDialog):
    """Modal editor to configure any AI provider, add custom URL/headers, test, or list models."""

    def __init__(self, provider: Dict[str, Any], is_new: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(("Add Custom Provider" if is_new else f"Configure {provider.get('name', 'Provider')}") + f" — {APP_NAME}")
        self.setWindowIcon(_load_app_icon())
        self.setMinimumWidth(560)
        self.setStyleSheet(LUMAS_QSS)
        self.provider = copy.deepcopy(provider)
        self._sigs = _AsyncSignals()
        self._sigs.models_loaded.connect(self._on_models_loaded)
        self._sigs.test_done.connect(self._on_test_done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QLabel("Add Custom OpenAI-Compatible Provider" if is_new else f"Configure {provider.get('name', '')}")
        hdr.setStyleSheet(f"font-size: 17px; font-weight: 650; color: {PALETTE['text']};")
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
        self.api_key_edit.setPlaceholderText("Paste API key (optional for local Ollama / LM Studio)")
        key_row.addWidget(self.api_key_edit, 1)
        self.show_key_btn = QPushButton("Show")
        self.show_key_btn.setFixedWidth(64)
        self.show_key_btn.clicked.connect(self._toggle_key_visibility)
        key_row.addWidget(self.show_key_btn)
        form.addRow("API Key:", key_row)

        model_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        cur_model = str(self.provider.get("primary_model", ""))
        if cur_model:
            self.model_combo.addItem(cur_model)
        self.model_combo.setCurrentText(cur_model)
        model_row.addWidget(self.model_combo, 1)
        self.list_models_btn = QPushButton("List Models")
        self.list_models_btn.clicked.connect(self._fetch_models)
        model_row.addWidget(self.list_models_btn)
        form.addRow("Primary Model:", model_row)

        self.fallbacks_edit = QLineEdit(", ".join(self.provider.get("fallback_models") or []))
        self.fallbacks_edit.setPlaceholderText("Optional comma-separated fallback model IDs")
        form.addRow("Fallback Models:", self.fallbacks_edit)

        self.headers_edit = QLineEdit(
            json.dumps(self.provider.get("custom_headers") or {}) if self.provider.get("custom_headers") else ""
        )
        self.headers_edit.setPlaceholderText('Optional JSON headers, e.g. {"HTTP-Referer": "https://example.com"}')
        form.addRow("Custom Headers:", self.headers_edit)

        self.enabled_toggle = ToggleSwitch(bool(self.provider.get("enabled", True)))
        form.addRow("Enabled:", self.enabled_toggle)

        lay.addLayout(form)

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
            self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['danger']};")
            return
        self.list_models_btn.setEnabled(False)
        self.status_lbl.setText("Fetching available models...")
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
            self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['danger']};")
            return
        cur = self.model_combo.currentText().strip()
        self.model_combo.clear()
        self.model_combo.addItems(models)
        if cur:
            self.model_combo.setCurrentText(cur)
        self.status_lbl.setText(f"Loaded {len(models)} models from endpoint.")
        self.status_lbl.setStyleSheet(f"font-size: 12px; color: {PALETTE['success']};")

    def _test_conn(self) -> None:
        base = self.base_url_edit.text().strip()
        key = self.api_key_edit.text().strip()
        mdl = self.model_combo.currentText().strip()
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
        color = PALETTE["success"] if ok else PALETTE["danger"]
        self.status_lbl.setText(msg)
        self.status_lbl.setStyleSheet(f"font-size: 12px; color: {color};")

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
        self.provider["primary_model"] = self.model_combo.currentText().strip()
        self.provider["fallback_models"] = [
            m.strip() for m in self.fallbacks_edit.text().split(",") if m.strip()
        ]
        self.provider["custom_headers"] = hdrs
        self.provider["enabled"] = self.enabled_toggle.isChecked()
        self.accept()


class CustomSourceDialog(QDialog):
    """Modal to add/edit a custom HTTP data-source API endpoint."""

    def __init__(self, source: Optional[Dict[str, Any]] = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Custom Data Source API — {APP_NAME}")
        self.setWindowIcon(_load_app_icon())
        self.setMinimumWidth(500)
        self.setStyleSheet(LUMAS_QSS)
        self.source = copy.deepcopy(source) if source else {"name": "", "endpoint": "", "api_key": "", "enabled": True}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QLabel("Add Custom Data Source / Search API")
        hdr.setStyleSheet(f"font-size: 16px; font-weight: 650; color: {PALETTE['text']};")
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
    """First-run wizard: asks user's name, AI provider, voice preview & mic check."""

    def __init__(self, config: LumasConfig, tts: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.tts = tts
        self.setWindowTitle(f"Welcome to {APP_NAME}")
        self.setWindowIcon(_load_app_icon())
        self.setMinimumSize(680, 560)
        self.setStyleSheet(LUMAS_QSS)
        self._sigs = _AsyncSignals()
        self._sigs.models_loaded.connect(self._on_models_loaded)
        self._sigs.test_done.connect(self._on_test_done)
        self._sigs.mic_level.connect(self._on_mic_level)
        self._mic_stream: Optional[sd.InputStream] = None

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
        icon_lbl.setPixmap(_load_app_icon().pixmap(28, 28))
        hl.addWidget(icon_lbl)
        t_lbl = QLabel(f"Welcome to {APP_NAME}")
        t_lbl.setStyleSheet(f"font-size: 16px; font-weight: 650; color: {PALETTE['text']};")
        hl.addWidget(t_lbl)
        hl.addStretch(1)
        self.step_pill = _badge_label("Step 1 of 3")
        hl.addWidget(self.step_pill)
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
        lay.setContentsMargins(36, 32, 36, 20)
        lay.setSpacing(14)

        title = QLabel("Let's personalize your AI voice assistant")
        title.setStyleSheet(f"font-size: 24px; font-weight: 600; color: {PALETTE['text']};")
        lay.addWidget(title)

        sub = QLabel(
            f"{APP_NAME} is built by {DEVELOPER_NAME}. Enter your name so your assistant greets and addresses you naturally — "
            "you can change every provider, voice, data source, and permission anytime inside Lumas Mark Settings."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(f"font-size: 13px; color: {PALETTE['muted']};")
        lay.addWidget(sub)

        card, cl = _make_card()
        lbl = QLabel("What should Lumas call you?")
        lbl.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['text']};")
        cl.addWidget(lbl)
        self.user_name_edit = QLineEdit(self.config.user_name if self.config.user_name != DEVELOPER_NAME else "")
        self.user_name_edit.setPlaceholderText("Enter your name (e.g. Alex, Furqaan, Sarah...)")
        self.user_name_edit.setMinimumHeight(40)
        cl.addWidget(self.user_name_edit)

        lang_row = QHBoxLayout()
        ll = QLabel("Preferred reply language:")
        ll.setStyleSheet(f"color: {PALETTE['secondary']};")
        lang_row.addWidget(ll)
        self.reply_lang_combo = QComboBox()
        self.reply_lang_combo.addItems(REPLY_LANGUAGES)
        self.reply_lang_combo.setCurrentText(self.config.reply_language)
        lang_row.addWidget(self.reply_lang_combo, 1)
        cl.addLayout(lang_row)
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _build_step2_provider(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(36, 26, 36, 16)
        lay.setSpacing(12)

        title = QLabel("Connect your AI Provider")
        title.setStyleSheet(f"font-size: 22px; font-weight: 600; color: {PALETTE['text']};")
        lay.addWidget(title)

        sub = QLabel("Choose any OpenAI-compatible provider or local endpoint (Ollama / LM Studio). Your API key is stored locally only.")
        sub.setWordWrap(True)
        sub.setStyleSheet(f"font-size: 13px; color: {PALETTE['muted']};")
        lay.addWidget(sub)

        card, cl = _make_card()
        form = QFormLayout()
        form.setSpacing(10)

        self.prov_combo = QComboBox()
        for p in PROVIDER_PRESETS:
            self.prov_combo.addItem(f"{p['name']} ({p['category'].title()})", p["id"])
        self.prov_combo.currentIndexChanged.connect(self._on_preset_changed)
        form.addRow("Provider:", self.prov_combo)

        self.ob_base_url = QLineEdit()
        form.addRow("API Base URL:", self.ob_base_url)

        self.ob_api_key = QLineEdit()
        self.ob_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ob_api_key.setPlaceholderText("Paste your API key (leave blank for local Ollama/LM Studio)")
        form.addRow("API Key:", self.ob_api_key)

        mr = QHBoxLayout()
        self.ob_model = QComboBox()
        self.ob_model.setEditable(True)
        mr.addWidget(self.ob_model, 1)
        self.ob_list_btn = QPushButton("List Models")
        self.ob_list_btn.clicked.connect(self._ob_fetch_models)
        mr.addWidget(self.ob_list_btn)
        form.addRow("Model:", mr)

        cl.addLayout(form)

        tr = QHBoxLayout()
        self.ob_test_btn = QPushButton("Test Connection")
        self.ob_test_btn.clicked.connect(self._ob_test)
        tr.addWidget(self.ob_test_btn)
        self.ob_status = QLabel("You can also skip this now and configure later in Settings.")
        self.ob_status.setWordWrap(True)
        self.ob_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        tr.addWidget(self.ob_status, 1)
        cl.addLayout(tr)

        lay.addWidget(card)
        lay.addStretch(1)
        self._on_preset_changed(0)
        return w

    def _build_step3_voice_perms(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(36, 26, 36, 16)
        lay.setSpacing(12)

        title = QLabel("Voice, Microphone & Permissions")
        title.setStyleSheet(f"font-size: 22px; font-weight: 600; color: {PALETTE['text']};")
        lay.addWidget(title)

        card, cl = _make_card()
        vr = QHBoxLayout()
        vl = QLabel("Voice Pack:")
        vl.setStyleSheet(f"font-weight: 600; color: {PALETTE['text']};")
        vr.addWidget(vl)
        self.ob_voice_combo = QComboBox()
        for k, info in VOICE_PACKS.items():
            self.ob_voice_combo.addItem(info["label"], k)
            if info["id"] == self.config.voice:
                self.ob_voice_combo.setCurrentIndex(self.ob_voice_combo.count() - 1)
        vr.addWidget(self.ob_voice_combo, 1)
        prev_btn = QPushButton("▶ Preview")
        prev_btn.clicked.connect(self._ob_preview_voice)
        vr.addWidget(prev_btn)
        cl.addLayout(vr)
        cl.addWidget(_make_divider())

        # Mic permission check
        mr = QHBoxLayout()
        ml = QLabel("Microphone check:")
        ml.setStyleSheet(f"font-weight: 600; color: {PALETTE['text']};")
        mr.addWidget(ml)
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
        self.ob_pc_sw = ToggleSwitch(self.config.enable_pc_control)
        cl.addWidget(_make_setting_row("Desktop Control & OCR", "Allow opening/closing apps, clicking text & reading screen.", self.ob_pc_sw))
        self.ob_autostart_sw = ToggleSwitch(True)
        cl.addWidget(_make_setting_row("Start Automatically with Windows", "Listen silently in standby after reboot.", self.ob_autostart_sw))
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    def _on_preset_changed(self, _idx: int) -> None:
        pid = self.prov_combo.currentData()
        preset = next((p for p in PROVIDER_PRESETS if p["id"] == pid), PROVIDER_PRESETS[0])
        existing = next((p for p in self.config.providers if p.get("id") == pid), None)
        self.ob_base_url.setText((existing or {}).get("base_url") or preset["base_url"])
        self.ob_api_key.setText((existing or {}).get("api_key") or "")
        self.ob_model.clear()
        mdl = (existing or {}).get("primary_model") or preset["default_model"]
        if mdl:
            self.ob_model.addItem(mdl)
            self.ob_model.setCurrentText(mdl)

    def _ob_fetch_models(self) -> None:
        base = self.ob_base_url.text().strip()
        key = self.ob_api_key.text().strip()
        self.ob_list_btn.setEnabled(False)
        self.ob_status.setText("Fetching models...")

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
            self.ob_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['danger']};")
            return
        cur = self.ob_model.currentText().strip()
        self.ob_model.clear()
        self.ob_model.addItems(models)
        if cur:
            self.ob_model.setCurrentText(cur)
        self.ob_status.setText(f"Found {len(models)} models!")
        self.ob_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['success']};")

    def _ob_test(self) -> None:
        base = self.ob_base_url.text().strip()
        key = self.ob_api_key.text().strip()
        mdl = self.ob_model.currentText().strip()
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
            f"font-size: 12px; color: {PALETTE['success'] if ok else PALETTE['danger']};"
        )

    def _ob_preview_voice(self) -> None:
        if not self.tts:
            return
        key = self.ob_voice_combo.currentData()
        info = VOICE_PACKS.get(key)
        if not info:
            return
        name = self.user_name_edit.text().strip() or "there"
        sample = f"Hi {name}! I'm Lumas Mark2, ready to help whenever you call me."
        self.tts.stop()
        threading.Thread(
            target=lambda: self.tts.speak(sample, voice_override=info["id"], rate_override=info["rate"], pitch_override=info["pitch"]),
            daemon=True,
        ).start()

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
        self.next_btn.setText("Save & Start Lumas Mark" if idx == 2 else "Continue")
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
        # Save onboarding choices
        self._stop_mic_meter()
        self.config.user_name = self.user_name_edit.text().strip() or DEVELOPER_NAME
        self.config.reply_language = self.reply_lang_combo.currentText()
        pid = self.prov_combo.currentData()
        for p in self.config.providers:
            if p.get("id") == pid:
                p["base_url"] = self.ob_base_url.text().strip().rstrip("/")
                p["api_key"] = self.ob_api_key.text().strip()
                p["primary_model"] = self.ob_model.currentText().strip()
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


def _open_uri(uri: str) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(uri)  # type: ignore[attr-defined]
        else:
            webbrowser.open(uri)
    except Exception as exc:
        log.warning("Could not open %s: %s", uri, exc)


class LumasMarkSetupWindow(QWidget):
    """Full Lumas Mark Control Center & Setup Dashboard matching d0x-dev/Lumas UI."""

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
        self.resize(1120, 740)
        self.setMinimumSize(880, 600)
        self.setStyleSheet(LUMAS_QSS)

        self._sigs = _AsyncSignals()
        self._sigs.models_loaded.connect(self._on_models_loaded)
        self._sigs.test_done.connect(self._on_test_done)
        self._sigs.mic_level.connect(self._on_mic_level)
        self._sigs.preview_finished.connect(self._on_preview_finished)

        self._nav_buttons: Dict[str, QPushButton] = {}
        self._provider_filter = "all"
        self._mic_stream: Optional[sd.InputStream] = None
        self._draft_providers: List[Dict[str, Any]] = copy.deepcopy(config.providers)
        self._draft_active_pid: str = config.active_provider_id
        self._draft_custom_sources: List[Dict[str, Any]] = copy.deepcopy(config.custom_data_sources)
        self._ds_toggles: Dict[str, ToggleSwitch] = {}
        self._ds_status_lbls: Dict[str, QLabel] = {}
        self._pages: Dict[str, QWidget] = {}

        self._build_shell()
        self._select_page("overview")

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
        title.setStyleSheet(f"font-size: 16px; font-weight: 650; color: {PALETTE['text']};")
        hl.addWidget(title)

        hl.addWidget(_badge_label(f"{MODEL_NAME}"))
        hl.addStretch(1)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter sections...")
        self.search_edit.setFixedWidth(220)
        self.search_edit.textChanged.connect(self._filter_nav)
        hl.addWidget(self.search_edit)
        root.addWidget(header)

        # Body: left rail + right stacked pages
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        rail = QFrame()
        rail.setObjectName("SideRail")
        rail.setFixedWidth(238)
        rl = QVBoxLayout(rail)
        rl.setContentsMargins(10, 14, 10, 12)
        rl.setSpacing(3)

        last_group = ""
        for group, page_id, label in self.NAV_ITEMS:
            if group != last_group:
                if last_group:
                    rl.addSpacing(10)
                g_lbl = QLabel(group)
                g_lbl.setStyleSheet(
                    f"color: {PALETTE['muted']}; font-size: 11.5px; font-weight: 600; padding: 2px 10px;"
                )
                rl.addWidget(g_lbl)
                last_group = group
            btn = QPushButton(label)
            btn.setObjectName("NavItem")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c, pid=page_id: self._select_page(pid))
            rl.addWidget(btn)
            self._nav_buttons[page_id] = btn

        rl.addStretch(1)
        dev_lbl = QLabel(f"Built by {DEVELOPER_NAME}\nv{APP_VERSION}")
        dev_lbl.setStyleSheet(f"color: {PALETTE['muted']}; font-size: 11px; padding: 6px 10px;")
        rl.addWidget(dev_lbl)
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

        self.footer_status = QLabel("Ready — changes apply immediately when saved.")
        self.footer_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        fl.addWidget(self.footer_status, 1)

        show_bubble_btn = QPushButton("Show Bubble (Alt+L)")
        show_bubble_btn.clicked.connect(self.show_bubble_requested.emit)
        fl.addWidget(show_bubble_btn)

        save_btn = QPushButton("Save & Apply")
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

    # ── Page 1: Overview ──────────────────────────────────────────────────
    def _build_overview_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(16)
        lay.addWidget(_section_heading("Overview", f"Your local-first Windows voice assistant, built by {DEVELOPER_NAME}."))

        self.ov_summary_grid = QHBoxLayout()
        self.ov_summary_grid.setSpacing(12)
        self.ov_cards: Dict[str, QLabel] = {}
        for key, label in [
            ("user", "Active User"),
            ("provider", "AI Provider"),
            ("voice", "Default Voice"),
            ("shazam", "Song Recognition"),
        ]:
            card, cl = _make_card()
            t = QLabel(label)
            t.setStyleSheet(f"font-size: 11.5px; color: {PALETTE['muted']}; font-weight: 600;")
            v = QLabel("—")
            v.setWordWrap(True)
            v.setStyleSheet(f"font-size: 15px; color: {PALETTE['text']}; font-weight: 600;")
            cl.addWidget(t)
            cl.addWidget(v)
            self.ov_cards[key] = v
            self.ov_summary_grid.addWidget(card, 1)
        lay.addLayout(self.ov_summary_grid)

        qa_card, qal = _make_card()
        qh = QLabel("Quick Actions")
        qh.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['text']};")
        qal.addWidget(qh)
        qrow = QHBoxLayout()
        qrow.setSpacing(8)
        for text, slot, obj in [
            ("Open Floating Bubble", self.show_bubble_requested.emit, "PrimaryBtn"),
            ("▶ Test Voice", self._preview_current_voice, ""),
            ("🎵 Identify Playing Song", self.identify_song_requested.emit, ""),
            ("Clear Memory", self.clear_memory_requested.emit, ""),
            ("Quit Lumas Mark", self.quit_requested.emit, "DangerBtn"),
        ]:
            b = QPushButton(text)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(slot)
            qrow.addWidget(b)
        qrow.addStretch(1)
        qal.addLayout(qrow)
        lay.addWidget(qa_card)

        tips_card, tl = _make_card()
        th = QLabel("Tips & Shortcuts")
        th.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['text']};")
        tl.addWidget(th)
        tips = QLabel(
            "• Press Alt+L anywhere in Windows to toggle the floating bubble open or hidden.\n"
            "• Say \"Hi Lumas\", \"Lumas\", \"Anyone here\", \"Are you listening\", \"What up Lumas\", or \"How are you doing Lumas\".\n"
            "• While speaking, say \"Stop\", \"Listen\", \"Ruko\", or \"Suno\" to interrupt immediately.\n"
            "• Say \"Look and listen this song\" or \"Shazam this\" to identify playing music.\n"
            "• Say \"Change voice\" to audition all 16 neural female voices out loud.\n"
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
        v_short = next(
            (info["label"].split("—")[0].strip() for info in VOICE_PACKS.values() if info["id"] == self.config.voice),
            self.config.voice,
        )
        self.ov_cards["user"].setText(self.config.user_name)
        self.ov_cards["provider"].setText(f"{p.get('name', '—')}\n{(p.get('primary_model') or 'no model')[:30]}")
        self.ov_cards["voice"].setText(v_short)
        self.ov_cards["shazam"].setText("Enabled" if self.config.enable_song_recognition else "Disabled")

    # ── Page 2: Profile & Identity ────────────────────────────────────────
    def _build_profile_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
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
        cl.addWidget(_make_setting_row("Reply Language Lock", "Lumas always replies in this language unless you ask her to switch.", self.prof_reply_lang))
        cl.addWidget(_make_divider())

        dev_badge = _badge_label(DEVELOPER_NAME)
        cl.addWidget(_make_setting_row("Developer / Creator", "Fixed creator credit for Lumas Mark.", dev_badge))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 3: General & Bubble ──────────────────────────────────────────
    def _build_general_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("General & Bubble", "Startup behavior, auto-close timeout, and bubble appearance."))

        card, cl = _make_card()
        self.gen_autostart = ToggleSwitch(self._is_autostart_fn())
        cl.addWidget(_make_setting_row("Start Automatically with Windows", "Launch silently after PC reboot so wake words keep working.", self.gen_autostart))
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
        cl.addWidget(_make_setting_row("Caption Box Color Theme", "Choose plain solid black, Lumas charcoal, or midnight slate.", self.gen_theme))
        cl.addWidget(_make_divider())

        self.gen_max_h = QSpinBox()
        self.gen_max_h.setRange(140, 460)
        self.gen_max_h.setSuffix(" px")
        self.gen_max_h.setValue(int(self.config.bubble_max_height))
        self.gen_max_h.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Max Reply Box Height", "Long replies scroll smoothly inside this capped height.", self.gen_max_h))
        cl.addWidget(_make_divider())

        cl.addWidget(_make_setting_row("Global Toggle Hotkey", "Press anytime to show or hide Lumas (no repeat spam).", _badge_label("Alt + L")))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    # ── Page 4: AI Providers (d0x-dev/Lumas style) ────────────────────────
    def _build_providers_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("AI Providers", "Connect cloud APIs or local OpenAI-compatible servers. Click Configure to set Base URL, API key, headers & models."))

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
            info.setSpacing(2)
            trow = QHBoxLayout()
            trow.setSpacing(8)
            nm = QLabel(str(prov.get("name") or prov.get("id")))
            nm.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['text']};")
            trow.addWidget(nm)
            if is_active:
                trow.addWidget(_badge_label("ACTIVE", PALETTE["accent_ink"], PALETTE["accent"]))
            elif has_key:
                trow.addWidget(_badge_label("Key saved", PALETTE["success"], "#203028"))
            elif is_local:
                trow.addWidget(_badge_label("Local", PALETTE["secondary"], PALETTE["control"]))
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
                rm_btn.setObjectName("DangerBtn")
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

    # ── Page 5: Models Discovery & Selection ──────────────────────────────
    def _build_models_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("Models", "List all live available models from any configured provider and pick your primary + fallbacks."))

        card, cl = _make_card()
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Provider:"))
        self.mod_prov_combo = QComboBox()
        self.mod_prov_combo.currentIndexChanged.connect(self._on_models_provider_changed)
        prow.addWidget(self.mod_prov_combo, 1)
        self.mod_fetch_btn = QPushButton("List Available Models")
        self.mod_fetch_btn.setObjectName("PrimaryBtn")
        self.mod_fetch_btn.clicked.connect(self._fetch_models_page)
        prow.addWidget(self.mod_fetch_btn)
        cl.addLayout(prow)

        self.mod_search = QLineEdit()
        self.mod_search.setPlaceholderText("Search models (e.g. nemotron, gpt-4o, gemini, llama)...")
        self.mod_search.textChanged.connect(self._filter_models_list)
        cl.addWidget(self.mod_search)

        self.mod_list = QListWidget()
        self.mod_list.setMinimumHeight(250)
        self.mod_list.itemDoubleClicked.connect(lambda _it: self._set_selected_as_primary())
        cl.addWidget(self.mod_list)

        arow = QHBoxLayout()
        set_p = QPushButton("Set as Primary Model")
        set_p.setObjectName("PrimaryBtn")
        set_p.clicked.connect(self._set_selected_as_primary)
        arow.addWidget(set_p)
        add_fb = QPushButton("Add to Fallbacks")
        add_fb.clicked.connect(self._add_selected_as_fallback)
        arow.addWidget(add_fb)
        clr_fb = QPushButton("Clear Fallbacks")
        clr_fb.clicked.connect(lambda: self.mod_fallbacks_edit.clear())
        arow.addWidget(clr_fb)
        arow.addStretch(1)
        cl.addLayout(arow)

        cl.addWidget(_make_divider())
        form = QFormLayout()
        self.mod_primary_edit = QLineEdit()
        self.mod_primary_edit.textEdited.connect(self._sync_model_edits_to_draft)
        form.addRow("Primary Model ID:", self.mod_primary_edit)
        self.mod_fallbacks_edit = QLineEdit()
        self.mod_fallbacks_edit.textEdited.connect(self._sync_model_edits_to_draft)
        form.addRow("Fallback Models:", self.mod_fallbacks_edit)
        cl.addLayout(form)

        self.mod_status = QLabel("Click 'List Available Models' to query GET {base_url}/models live.")
        self.mod_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['muted']};")
        cl.addWidget(self.mod_status)

        lay.addWidget(card)
        lay.addStretch(1)
        self._all_fetched_models: List[str] = []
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
        self.mod_status.setText(f"Listing models from {base}...")

        def _work() -> None:
            try:
                ms = list_provider_models(base, key, hdrs)
                self._sigs.models_loaded.emit(pid, ms, "")
            except Exception as exc:
                self._sigs.models_loaded.emit(pid, [], str(exc))

        threading.Thread(target=_work, daemon=True).start()

    def _on_models_loaded(self, pid: str, models: list, err: str) -> None:
        self.mod_fetch_btn.setEnabled(True)
        if err:
            self.mod_status.setText(f"Error: {err}")
            self.mod_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['danger']};")
            return
        self._all_fetched_models = list(models)
        self._filter_models_list(self.mod_search.text())
        self.mod_status.setText(f"Loaded {len(models)} live models.")
        self.mod_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['success']};")

    def _filter_models_list(self, q: str) -> None:
        ql = q.strip().lower()
        self.mod_list.clear()
        for m in self._all_fetched_models:
            if not ql or ql in m.lower():
                self.mod_list.addItem(QListWidgetItem(m))

    def _set_selected_as_primary(self) -> None:
        it = self.mod_list.currentItem()
        if not it:
            return
        self.mod_primary_edit.setText(it.text())
        self._sync_model_edits_to_draft()
        self._render_providers()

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
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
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
        clr_btn.setObjectName("DangerBtn")
        clr_btn.clicked.connect(self.clear_memory_requested.emit)
        cl.addWidget(_make_setting_row("Reset Active Memory", "Erase the current chat context immediately.", clr_btn))
        lay.addWidget(card)

        inst_card, il = _make_card()
        ih = QLabel("Custom System Instructions")
        ih.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['text']};")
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
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("Voice & Live Preview", "Choose from all 16 neural female voices and audition right inside the app."))

        card, cl = _make_card()
        vrow = QHBoxLayout()
        self.voice_combo = QComboBox()
        for k, info in VOICE_PACKS.items():
            self.voice_combo.addItem(info["label"], k)
            if info["id"] == self.config.voice:
                self.voice_combo.setCurrentIndex(self.voice_combo.count() - 1)
        vrow.addWidget(self.voice_combo, 1)
        self.v_prev_btn = QPushButton("▶ Preview Voice")
        self.v_prev_btn.setObjectName("PrimaryBtn")
        self.v_prev_btn.clicked.connect(self._preview_current_voice)
        vrow.addWidget(self.v_prev_btn)
        stop_btn = QPushButton("■ Stop")
        stop_btn.clicked.connect(lambda: self.tts and self.tts.stop())
        vrow.addWidget(stop_btn)
        cl.addLayout(vrow)

        self.v_sample_edit = QLineEdit(
            f"Hi {self.config.user_name}, take your time — I'm right here whenever you need me."
        )
        self.v_sample_edit.setPlaceholderText("Type any preview sentence...")
        cl.addWidget(self.v_sample_edit)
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
        cl.addWidget(_make_setting_row("Pause Between Phrases", "Subtle breathing pause after commas (default 260 ms).", self.v_phrase_pause))
        cl.addWidget(_make_divider())

        self.v_sent_pause = QSpinBox()
        self.v_sent_pause.setRange(150, 900)
        self.v_sent_pause.setSuffix(" ms")
        self.v_sent_pause.setValue(int(self.config.sentence_pause_ms))
        self.v_sent_pause.setFixedWidth(120)
        cl.addWidget(_make_setting_row("Pause Between Sentences", "Natural pause after completed sentences (default 420 ms).", self.v_sent_pause))
        cl.addWidget(_make_divider())

        self.v_autoroute_sw = ToggleSwitch(self.config.auto_route_indic_voice)
        cl.addWidget(_make_setting_row("Auto-Route Hindi / Urdu Script", "Automatically pick Swara / Uzma for Devanagari or Urdu text when needed.", self.v_autoroute_sw))
        lay.addWidget(card)
        lay.addStretch(1)
        return _wrap_scroll(inner)

    @staticmethod
    def _parse_signed_int(raw: str, default: int) -> int:
        digits = "".join(ch for ch in str(raw) if ch in "+-0123456789")
        try:
            return int(digits)
        except Exception:
            return default

    def _preview_current_voice(self) -> None:
        if not self.tts:
            return
        key = self.voice_combo.currentData() if hasattr(self, "voice_combo") else None
        info = VOICE_PACKS.get(key) if key else None
        vid = info["id"] if info else self.config.voice
        rate = f"{self.v_rate_slider.value():+d}%" if hasattr(self, "v_rate_slider") else self.config.voice_rate
        pitch = f"{self.v_pitch_slider.value():+d}Hz" if hasattr(self, "v_pitch_slider") else self.config.voice_pitch
        sample = self.v_sample_edit.text().strip() if hasattr(self, "v_sample_edit") else f"Hi {self.config.user_name}, I'm ready!"
        self.v_prev_btn.setEnabled(False)
        self.tts.stop()

        def _work() -> None:
            try:
                self.tts.speak(sample, voice_override=vid, rate_override=rate, pitch_override=pitch)
            finally:
                self._sigs.preview_finished.emit()

        threading.Thread(target=_work, daemon=True).start()

    def _on_preview_finished(self) -> None:
        if hasattr(self, "v_prev_btn"):
            self.v_prev_btn.setEnabled(True)

    # ── Page 8: Wake Words & Listening ────────────────────────────────────
    def _build_listening_page(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("Wake Words & Listening", "Hands-free activation, live speech recognition accuracy, and barge-in sensitivity."))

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
        cwh.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['text']};")
        cwl.addWidget(cwh)
        self.lis_custom_wake = QPlainTextEdit("\n".join(self.config.custom_wake_words))
        self.lis_custom_wake.setPlaceholderText("e.g.\nhey assistant\nyo buddy")
        self.lis_custom_wake.setFixedHeight(90)
        cwl.addWidget(self.lis_custom_wake)
        built_in = QLabel(
            f"Built-in: {len(WAKE_PHRASES)} activation phrases (Lumas, Hey Lumas, Anyone here, Are you listening, What up Lumas, How are you doing Lumas, Wake up, Good morning/evening...) "
            f"and {len(SLEEP_PHRASES)} sleep phrases."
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
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("Music Recognition (Shazam)", "Identify any playing song from Stereo Mix system audio or your microphone."))

        card, cl = _make_card()
        self.mus_enable_sw = ToggleSwitch(self.config.enable_song_recognition)
        cl.addWidget(_make_setting_row("Enable Song Recognition", "Allows 'Shazam this' / 'Look and listen this song'.", self.mus_enable_sw))
        cl.addWidget(_make_divider())

        self.mus_device_combo = QComboBox()
        self.mus_device_combo.addItem("Auto (Stereo Mix + Microphone)", "auto")
        for idx, name in list_input_devices():
            tag = " ★ Stereo Mix" if "stereo mix" in name.lower() else ""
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

        test_btn = QPushButton("🎵 Listen & Identify Playing Song Now")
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
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("Data Sources & APIs", "Pre-added silent backend APIs used for live facts, repos, weather & search without opening your browser."))

        # Built-in APIs
        built_card, bcl = _make_card()
        bh = QLabel("Built-in Pre-Added Data Sources")
        bh.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {PALETTE['text']};")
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

        # Optional GitHub token
        gh_card, ghl = _make_card()
        self.ds_gh_token = QLineEdit(self.config.github_token)
        self.ds_gh_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.ds_gh_token.setPlaceholderText("ghp_... (optional — raises GitHub API limit to 5,000 req/hr)")
        self.ds_gh_token.setFixedWidth(300)
        ghl.addWidget(_make_setting_row("GitHub Personal Access Token (Optional)", "Improves rate limits for repository & README lookups.", self.ds_gh_token))
        lay.addWidget(gh_card)

        # Custom Data Sources
        cs_hdr = QHBoxLayout()
        ch = QLabel("Custom Data Source APIs")
        ch.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {PALETTE['text']};")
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
            nm.setStyleSheet(f"font-weight: 600; color: {PALETTE['text']};")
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
            rm.setObjectName("DangerBtn")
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
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("PC Control & Tools", "Enable or restrict which actions Lumas Mark is allowed to perform on your Windows PC."))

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
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("Permissions Center", "Check live microphone, system audio, Windows privacy, hotkey & network permissions."))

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
        sl.addWidget(_badge_label("Detected" if has_stereo else "Mic fallback", PALETTE["success"] if has_stereo else PALETTE["warning"]))
        snd_btn = QPushButton("Open Sound Settings")
        snd_btn.clicked.connect(lambda: _open_uri("ms-settings:sound"))
        sl.addWidget(snd_btn)
        cl.addWidget(_make_setting_row("System Audio / Stereo Mix", "Used for clean Shazam song recognition without room noise.", st_ctrl))
        cl.addWidget(_make_divider())

        cl.addWidget(_make_setting_row("Screen Capture & OCR", "Windows 10/11 OCR & mss screen capture.", _badge_label("Ready", PALETTE["success"])))
        cl.addWidget(_make_divider())
        cl.addWidget(_make_setting_row("Global Hotkey", "Alt+L show/hide toggle registered via Win32 RegisterHotKey.", _badge_label("Alt + L", PALETTE["accent"])))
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
        color = PALETTE["success"] if ok else PALETTE["danger"]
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
        lay.setContentsMargins(32, 26, 32, 28)
        lay.setSpacing(14)
        lay.addWidget(_section_heading("About & Model History", f"{APP_NAME} v{APP_VERSION} · Created by {DEVELOPER_NAME}."))

        card, cl = _make_card()
        m2 = QLabel(f"<b>{MODEL_NAME}</b> — Released {MODEL_RELEASE_DATE} (Current)")
        m2.setStyleSheet(f"font-size: 15px; color: {PALETTE['accent']};")
        cl.addWidget(m2)
        m2d = QLabel(
            "• Salma & Noor natural conversational voice (0.95x speed, 260ms phrase & 420ms sentence pauses)\n"
            "• 16 switchable neural female voices with live in-app preview & voice audition\n"
            "• English lock with on-demand Hindi / Hinglish / Urdu / Arabic switching\n"
            "• Real-time partial transcription (en-IN + en-US fallback, 90Hz filter, 2.2s pause tolerance)\n"
            "• Sensitive English & Hindi barge-in ('stop', 'listen', 'ruko', 'suno')\n"
            "• Shazam song recognition via Stereo Mix & microphone\n"
            "• 32 silent backend tools (GitHub REST API + README, Wikipedia, Bing RSS, Weather, Location, OCR, Win32)\n"
            "• Full Lumas Mark setup UI with multi-provider AI endpoints, live model listing & permissions center"
        )
        m2d.setWordWrap(True)
        m2d.setStyleSheet(f"font-size: 12.5px; color: {PALETTE['secondary']}; line-height: 1.5;")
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

        vkey = self.voice_combo.currentData()
        if vkey in VOICE_PACKS:
            self.config.voice = VOICE_PACKS[vkey]["id"]
        self.config.voice_rate = f"{self.v_rate_slider.value():+d}%"
        self.config.voice_pitch = f"{self.v_pitch_slider.value():+d}Hz"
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
        self.footer_status.setText("Saved & applied live!")
        self.footer_status.setStyleSheet(f"font-size: 12px; color: {PALETTE['success']};")
        self.settings_saved.emit()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_mic_test()
        if self.tts:
            self.tts.stop()
        # Hide rather than quitting the background voice assistant
        event.ignore()
        self.hide()
