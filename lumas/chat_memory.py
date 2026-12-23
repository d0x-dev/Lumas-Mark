"""Persistent voice-chat sessions for Lumas Mark.

Each fresh voice session starts a new chat. Every turn (and the verified
actions done in that chat) is saved to DATA_DIR/chats.json, so old chats
survive restarts and can be recalled by the assistant.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from lumas.config import DATA_DIR

log = logging.getLogger(__name__)

CHATS_PATH = DATA_DIR / "chats.json"
MAX_SAVED_SESSIONS = 80
MAX_TURNS_PER_SESSION = 80
MAX_TEXT_CHARS = 4000


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean_text(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
    return str(value or "").strip()[:limit]


def _shorten(value: Any, limit: int = 220) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."


class ChatMemory:
    """Thread-safe store of saved chats plus the active chat session."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else CHATS_PATH
        self._lock = threading.RLock()
        self.sessions: List[Dict[str, Any]] = []
        self.current: Optional[Dict[str, Any]] = None
        self._load()

    # ── storage ──────────────────────────────────────────────────────────
    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("Could not load saved chats: %s", exc)
            return
        items = data.get("sessions") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return
        sessions: List[Dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            turns = [t for t in (item.get("turns") or []) if isinstance(t, dict)]
            if not turns:
                continue
            sessions.append(
                {
                    "id": str(item.get("id") or uuid.uuid4().hex[:12]),
                    "started": str(item.get("started") or ""),
                    "ended": str(item.get("ended") or ""),
                    "turns": turns[-MAX_TURNS_PER_SESSION:],
                }
            )
        self.sessions = sessions[-MAX_SAVED_SESSIONS:]

    def _save_locked(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = list(self.sessions)
            if self.current and self.current.get("turns"):
                payload.append(self.current)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except Exception as exc:
            log.warning("Could not save chats: %s", exc)

    # ── session control ──────────────────────────────────────────────────
    def _finalize_locked(self) -> None:
        cur = self.current
        if cur and cur.get("turns"):
            if not cur.get("ended"):
                cur["ended"] = _now()
            cur["turns"] = cur["turns"][-MAX_TURNS_PER_SESSION:]
            self.sessions.append(cur)
            self.sessions = self.sessions[-MAX_SAVED_SESSIONS:]
        self.current = None
        self._save_locked()

    def start_session(self) -> str:
        """Close the old chat (if any), save it, and open a fresh chat."""
        with self._lock:
            self._finalize_locked()
            self.current = {
                "id": uuid.uuid4().hex[:12],
                "started": _now(),
                "ended": "",
                "turns": [],
            }
            self._save_locked()
            return str(self.current["id"])

    def end_session(self) -> None:
        """Finish the active chat and save it in memory."""
        with self._lock:
            self._finalize_locked()

    def discard_current(self) -> None:
        """Forget the active chat without saving it (old saved chats stay)."""
        with self._lock:
            self.current = None
            self._save_locked()

    def add_turn(
        self,
        user_text: str,
        assistant_text: str,
        actions: Optional[List[str]] = None,
    ) -> None:
        with self._lock:
            if self.current is None:
                self.current = {
                    "id": uuid.uuid4().hex[:12],
                    "started": _now(),
                    "ended": "",
                    "turns": [],
                }
            turn: Dict[str, Any] = {
                "time": _now(),
                "user": _clean_text(user_text),
                "assistant": _clean_text(assistant_text),
            }
            if actions:
                turn["actions"] = [str(a)[:320] for a in actions[-16:]]
            self.current["turns"].append(turn)
            self.current["turns"] = self.current["turns"][-MAX_TURNS_PER_SESSION:]
            self._save_locked()

    # ── views ────────────────────────────────────────────────────────────
    def _all_sessions_locked(self) -> List[Dict[str, Any]]:
        items = list(self.sessions)
        if self.current and self.current.get("turns"):
            items.append(self.current)
        return items

    def saved_count(self) -> int:
        with self._lock:
            return len(self.sessions)

    def recent_summary(
        self,
        max_sessions: int = 3,
        turns_per_session: int = 2,
        max_chars: int = 1100,
    ) -> str:
        """Compact text of the most recent saved chats for the system prompt."""
        with self._lock:
            sessions = self.sessions[-max_sessions:]
        if not sessions:
            return ""
        blocks: List[str] = []
        for sess in reversed(sessions):
            turns = sess.get("turns") or []
            stamp = str(sess.get("started") or "")[:16]
            lines = [f"[Chat {stamp} - {len(turns)} turns]"]
            for turn in turns[-turns_per_session:]:
                lines.append("User: " + _shorten(turn.get("user", ""), 150))
                lines.append("Lumas: " + _shorten(turn.get("assistant", ""), 200))
            blocks.append("\n".join(lines))
        out_blocks: List[str] = []
        total = 0
        for block in blocks:
            if out_blocks and total + len(block) > max_chars:
                break
            out_blocks.append(block)
            total += len(block) + 2
        out_blocks.reverse()
        return "\n".join(out_blocks)

    def search(self, query: str = "", limit: int = 5) -> str:
        """Return recent chats (empty query) or matching saved turns."""
        try:
            limit = max(1, min(20, int(limit or 5)))
        except Exception:
            limit = 5
        q = (query or "").strip()
        tokens = [w for w in re.split(r"[^a-z0-9]+", q.lower()) if len(w) >= 2]
        with self._lock:
            sessions = list(reversed(self._all_sessions_locked()))
        if not sessions:
            return "No saved chats yet. Chats are saved automatically when a voice session ends."

        if not tokens:
            lines: List[str] = []
            for sess in sessions[:limit]:
                stamp = str(sess.get("started") or "")[:16]
                turns = sess.get("turns") or []
                lines.append(f"Chat {stamp} ({len(turns)} turns):")
                for turn in turns[-6:]:
                    clock = str(turn.get("time") or "")[11:16]
                    lines.append(f"  [{clock}] User: {_shorten(turn.get('user', ''), 160)}")
                    lines.append(f"  [{clock}] Lumas: {_shorten(turn.get('assistant', ''), 220)}")
            return "\n".join(lines)[:3200]

        hits: List[tuple[int, str, Dict[str, Any]]] = []
        exact = q.lower()
        for sess in sessions:
            stamp = str(sess.get("started") or "")[:16]
            for turn in reversed(sess.get("turns") or []):
                hay = " ".join(
                    [
                        str(turn.get("user") or ""),
                        str(turn.get("assistant") or ""),
                        " ".join(turn.get("actions") or []),
                    ]
                ).lower()
                score = sum(1 for tok in tokens if tok in hay)
                if score <= 0:
                    continue
                if exact in hay:
                    score += 3
                hits.append((score, stamp, turn))
        if not hits:
            return f"No saved chats match '{q}'. Use an empty query to list the most recent chats."
        hits.sort(key=lambda item: item[0], reverse=True)
        lines = []
        for _score, stamp, turn in hits[:limit]:
            lines.append(
                f"[Chat {stamp}] User: {_shorten(turn.get('user', ''), 160)}\n"
                f"Lumas: {_shorten(turn.get('assistant', ''), 240)}"
            )
        return "\n\n".join(lines)[:3200]

    def format_for_tool(self, query: str = "", limit: int = 5) -> str:
        return self.search(query, limit)


_CHAT_MEMORY: Optional[ChatMemory] = None
_CHAT_MEMORY_LOCK = threading.Lock()


def get_chat_memory() -> ChatMemory:
    """Return the shared chat memory instance (loaded from chats.json)."""
    global _CHAT_MEMORY
    if _CHAT_MEMORY is None:
        with _CHAT_MEMORY_LOCK:
            if _CHAT_MEMORY is None:
                _CHAT_MEMORY = ChatMemory()
    return _CHAT_MEMORY
