"""Entrypoint for Lumas Mark AI Floating Voice Assistant & Setup Dashboard."""

from __future__ import annotations

import ctypes
import logging
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtNetwork import QLocalSocket
from PyQt6.QtWidgets import QApplication

from lumas.assistant import IPC_SERVER_NAME, LumasController
from lumas.config import APP_NAME, LOG_PATH, LumasConfig


_MUTEX_HANDLE = None


def _ensure_single_instance() -> bool:
    """Prevent duplicate background Lumas Mark processes on Windows."""
    global _MUTEX_HANDLE
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.windll.kernel32
    _MUTEX_HANDLE = kernel32.CreateMutexW(None, False, "Local\\LumasAIAssistantMutex")
    return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def _notify_running_instance(command: str = "OPEN_SETTINGS") -> None:
    sock = QLocalSocket()
    sock.connectToServer(IPC_SERVER_NAME)
    if sock.waitForConnected(800):
        sock.write(command.encode("utf-8"))
        sock.flush()
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()


def _setup_logging() -> None:
    handlers: list[logging.Handler] = [logging.FileHandler(LOG_PATH, encoding="utf-8")]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def main() -> int:
    _setup_logging()
    args = {a.lower() for a in sys.argv[1:]}
    background_launch = "--background" in args or "--standby" in args

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    if not _ensure_single_instance():
        logging.getLogger(__name__).info("%s is already running — sending wake/settings command.", APP_NAME)
        if not background_launch:
            _notify_running_instance("TOGGLE" if "--toggle" in args else "OPEN_SETTINGS")
        return 0

    config = LumasConfig()
    config.apply_saved_settings()

    controller = LumasController(app, config, background_launch=background_launch)
    controller.start()
    if "--settings" in args:
        controller.open_settings()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
