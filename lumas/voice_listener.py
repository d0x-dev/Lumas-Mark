"""Continuous wake-word & voice command listener using sounddevice + VAD."""

from __future__ import annotations

import collections
import difflib
import io
import logging
import queue
import re
import threading
import time
import wave
from typing import Callable, Optional, Tuple

import numpy as np
import sounddevice as sd
import speech_recognition as sr

from lumas.config import LumasConfig, SLEEP_PHRASES, WAKE_PHRASES

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BLOCK_DURATION = 0.032  # 32ms
BLOCK_SIZE = int(SAMPLE_RATE * BLOCK_DURATION)
PRE_ROLL_BLOCKS = 18  # ~576ms so soft opening syllables are never clipped


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9\s]", " ", text.lower()).strip()


def classify_wake_group(phrase_norm: str) -> str:
    """Map an activation phrase to its natural contextual greeting pool."""
    p = phrase_norm.lower()
    if any(k in p for k in ("anyone here", "anybody here", "anyone there", "anybody there", "you there", "still there")):
        return "presence"
    if any(k in p for k in ("listening", "hear me", "listen up")):
        return "listening"
    if any(k in p for k in ("how are you", "how s it going", "how you doing", "how r u")):
        return "how_are_you"
    if any(k in p for k in ("what s up", "whats up", "what up", "sup ", "going on")):
        return "whats_up"
    if any(k in p for k in ("wake up", "arise", "turn on")):
        return "wake_up"
    if "help" in p:
        return "help"
    if "morning" in p:
        return "morning"
    if "afternoon" in p:
        return "afternoon"
    if "evening" in p:
        return "evening"
    if "night" in p:
        return "night"
    return "default"


def match_wake_phrase(transcript: str, extra_phrases: Optional[list[str]] = None) -> Tuple[bool, str]:
    """Return (matched, trailing_command) if transcript contains any wake phrase."""
    raw = transcript.strip()
    norm = re.sub(r"\s+", " ", _normalize(raw))
    if not norm:
        return False, ""

    all_phrases = list(WAKE_PHRASES)
    if extra_phrases:
        all_phrases.extend(extra_phrases)

    # 1. Exact phrase matching (longest first so "hi lumas" / "what up lumas" win over "lumas")
    sorted_phrases = sorted(
        {_normalize(p) for p in all_phrases if _normalize(p)},
        key=len,
        reverse=True,
    )
    for phrase in sorted_phrases:
        pattern = rf"(?:^|\b){re.escape(phrase)}(?:\b|$)"
        match = re.search(pattern, norm)
        if match:
            after = norm[match.end() :].strip(" ,.")
            return True, after

    # 2. Phonetic fuzzy match for "lumas" (catches STT variants like "loomis", "luma's", "lumos")
    words = norm.split()
    greetings = {"hi", "hey", "hello", "ok", "okay", "high", "i", "yo", "sup"}
    for idx, w in enumerate(words):
        sim = difflib.SequenceMatcher(None, w, "lumas").ratio()
        if sim >= 0.72:
            if idx > 0 and words[idx - 1] in greetings:
                after = " ".join(words[idx + 1 :]).strip()
                return True, after
            if sim >= 0.84:
                after = " ".join(words[idx + 1 :]).strip()
                return True, after
        if idx > 0 and words[idx - 1] in greetings:
            if w in {"luma", "lumus", "lomas", "loomis", "loumas", "lumos", "luminous", "rumas", "ruma"}:
                after = " ".join(words[idx + 1 :]).strip()
                return True, after

    return False, ""


def is_sleep_phrase(transcript: str) -> bool:
    norm = re.sub(r"\s+", " ", _normalize(transcript))
    if not norm:
        return False
    for phrase in SLEEP_PHRASES:
        p = _normalize(phrase)
        if norm == p or norm.startswith(p + " ") or norm.endswith(" " + p):
            return True
    return False


BARGE_IN_EXACT_PHRASES = (
    "stop speaking",
    "stop talking",
    "stop it",
    "lumas stop",
    "hey lumas stop",
    "ok stop",
    "okay stop",
    "hey stop",
    "listen to me",
    "lumas listen",
    "hey lumas listen",
    "hey listen",
    "ok listen",
    "okay listen",
    "be quiet",
    "hold on",
    "wait a second",
    "wait a minute",
    "shut up",
    "band karo",
    "stop",
    "stopped",
    "listen",
    "listening",
    "liston",
    "wait",
    "quiet",
    "ruko",
    "ruk",
    "suno",
    "sun",
    "chup",
    "bas",
)

HINDI_BARGE_IN_TOKENS = (
    "रुको", "रुक", "सुनो", "सुन", "चुप", "बस", "बंद करो", "स्टॉप", "लिसन",
)


def match_barge_in_phrase(transcript: str, current_spoken: str = "") -> Tuple[bool, str]:
    """Return (triggered, trailing_command) when user interrupts speech (English or Hindi)."""
    raw = (transcript or "").strip()
    if not raw:
        return False, ""

    # Instant Devanagari Hindi stop/listen detection
    for tok in HINDI_BARGE_IN_TOKENS:
        if tok in raw:
            idx = raw.find(tok) + len(tok)
            after = raw[idx:].strip(" ,.।!?")
            return True, after

    norm = re.sub(r"\s+", " ", _normalize(raw)).strip()
    if not norm:
        return False, ""

    spoken_norm = re.sub(r"\s+", " ", _normalize(current_spoken)).strip()

    for phrase in sorted(BARGE_IN_EXACT_PHRASES, key=len, reverse=True):
        pattern = rf"(?:^|\b){re.escape(phrase)}(?:\b|$)"
        m = re.search(pattern, norm)
        if m:
            # Echo guard: only skip if a 3+ word snippet verbatim matches Lumas's own spoken text
            if spoken_norm and len(norm.split()) >= 3 and norm in spoken_norm:
                return False, ""
            after = norm[m.end() :].strip()
            filler_tails = {"please", "now", "talking", "speaking", "it", "to me", "lumas", "bro", "yaar"}
            if after in filler_tails or len(after) < 3:
                after = ""
            if phrase in {"wait", "quiet", "sun", "bas"} and len(norm.split()) > 5:
                continue
            return True, after

    return False, ""


def _clean_and_normalize_pcm(pcm_float: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Remove DC offset & low fan rumble, then apply 99th-percentile soft gain normalization."""
    if pcm_float.size == 0:
        return pcm_float
    # 1. DC offset removal
    pcm = pcm_float.astype(np.float32) - float(np.mean(pcm_float))

    # 2. Fast vectorized high-pass filter (~90 Hz cutoff) to strip laptop fan hum & desk rumble
    win = max(3, int(sample_rate / 90.0))
    if pcm.size > win:
        kernel = np.ones(win, dtype=np.float32) / float(win)
        low_end = np.convolve(pcm, kernel, mode="same")
        pcm = pcm - low_end

    # 3. 99th-percentile normalization (ignores single sharp mic clicks/pops!)
    abs_pcm = np.abs(pcm)
    ref = float(np.percentile(abs_pcm, 99.0))
    if ref > 0.0008:
        gain = min(30.0, 0.52 / ref)
        pcm = np.tanh(pcm * gain * 1.15) * 0.92
    return np.clip(pcm, -1.0, 1.0).astype(np.float32)


def _pcm_to_audio_data(pcm_float: np.ndarray, sample_rate: int = SAMPLE_RATE) -> sr.AudioData:
    clipped = np.clip(pcm_float, -1.0, 1.0)
    int16 = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16.tobytes())
    return sr.AudioData(buf.getvalue()[44:], sample_rate, 2)


class VoiceListener:
    """Listens continuously on the microphone for 'Hi, Lumas' and follow-up commands."""

    def __init__(
        self,
        config: LumasConfig,
        on_wake: Callable[[str], None],
        on_command: Callable[[str], None],
        on_level: Callable[[float], None],
        on_status: Callable[[str], None],
        on_error: Callable[[str], None],
        on_barge_in: Optional[Callable[[str], None]] = None,
        on_partial: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.config = config
        self._on_wake = on_wake
        self._on_command = on_command
        self._on_level = on_level
        self._on_status = on_status
        self._on_error = on_error
        self._on_barge_in = on_barge_in
        self._on_partial = on_partial

        self._recognizer = sr.Recognizer()
        self._audio_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=250)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._mode: str = "standby"  # "standby" | "active"
        self._muted: bool = False
        self._paused_until: float = 0.0
        self._paused: bool = False
        self._barge_in: bool = False
        self._current_spoken: str = ""
        self._utterance_seq: int = 0
        self._partial_in_flight: bool = False
        self.last_wake_group: str = "default"
        self._lock = threading.Lock()

        # Adaptive ambient noise calibration
        self._noise_floor: float = 0.008
        self._speech_reset_flag = threading.Event()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="LumasVoiceListener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def set_mode(self, mode: str) -> None:
        with self._lock:
            self._mode = mode
        self._speech_reset_flag.set()

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self._muted = muted
        if muted:
            self._speech_reset_flag.set()
            self._on_level(0.0)

    def pause(self, allow_barge_in: bool = False, spoken_text: str = "") -> None:
        """Pause normal commands while busy/speaking; optionally stay alert for 'stop'/'listen' barge-in."""
        with self._lock:
            self._paused = True
            self._barge_in = allow_barge_in
            self._current_spoken = spoken_text if allow_barge_in else ""
        self._speech_reset_flag.set()
        self._drain_queue()
        if not allow_barge_in:
            self._on_level(0.0)

    def resume(self, tail_guard: float = 0.28) -> None:
        """Resume microphone processing after TTS stops."""
        with self._lock:
            self._paused = False
            self._barge_in = False
            self._current_spoken = ""
            self._paused_until = time.monotonic() + tail_guard
        self._drain_queue()

    def _drain_queue(self) -> None:
        while True:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        if self._stop_event.is_set():
            return
        chunk = indata[:, 0].copy()
        try:
            self._audio_queue.put_nowait(chunk)
        except queue.Full:
            pass

    def _transcribe_with_lang(self, audio_data: sr.AudioData, lang: str) -> str:
        try:
            raw = self._recognizer.recognize_google(audio_data, language=lang, show_all=True)
            if isinstance(raw, dict):
                alts = raw.get("alternative") or []
                if alts:
                    # Pick highest-confidence transcript if confidence scores exist
                    best = max(
                        alts,
                        key=lambda a: (float(a.get("confidence", 0.5)), len(str(a.get("transcript", "")))),
                    )
                    return str(best.get("transcript", "")).strip()
                return ""
            if isinstance(raw, str):
                return raw.strip()
            return ""
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as exc:
            log.warning("Speech recognition request failed (%s): %s", lang, exc)
            self._on_error("Speech service unreachable — check internet.")
            return ""

    def _transcribe(self, pcm: np.ndarray, is_final: bool = True) -> str:
        cleaned = _clean_and_normalize_pcm(pcm, SAMPLE_RATE)
        audio_data = _pcm_to_audio_data(cleaned, SAMPLE_RATE)
        primary_lang = self.config.speech_language or "en-IN"
        text = self._transcribe_with_lang(audio_data, primary_lang)
        # Fallback to en-US if primary returned empty on final utterance
        if is_final and not text and primary_lang.lower() != "en-us":
            text = self._transcribe_with_lang(audio_data, "en-US")
        return text

    def _handle_partial(self, snap: np.ndarray, seq: int) -> None:
        try:
            text = self._transcribe(snap, is_final=False)
            if not text:
                return
            with self._lock:
                if seq != self._utterance_seq or self._paused or self._muted or self._mode != "active":
                    return
            if self._on_partial:
                self._on_partial(text)
        finally:
            with self._lock:
                self._partial_in_flight = False

    def _handle_utterance(
        self, captured: np.ndarray, mode_at_capture: str, is_barge_in: bool = False
    ) -> None:
        rms_avg = float(np.sqrt(np.mean(np.square(captured)) + 1e-12))
        peak = float(np.max(np.abs(captured)))
        dur_s = captured.shape[0] / SAMPLE_RATE
        text = self._transcribe(captured, is_final=not is_barge_in)
        tag = "barge_in" if is_barge_in else mode_at_capture
        log.info(
            "[%s] Utterance %.2fs rms=%.5f peak=%.5f -> %r",
            tag,
            dur_s,
            rms_avg,
            peak,
            text,
        )
        if not text:
            return

        with self._lock:
            muted = self._muted
            paused = self._paused
            barge_in_now = self._barge_in
            spoken_now = self._current_spoken
            current_mode = self._mode

        if muted:
            return

        if is_barge_in:
            if not (paused and barge_in_now and getattr(self.config, "enable_barge_in", True)):
                return
            triggered, trailing = match_barge_in_phrase(text, spoken_now)
            if triggered and self._on_barge_in:
                log.info("Barge-in triggered by %r (trailing=%r)", text, trailing)
                self._on_barge_in(trailing)
            return

        if paused:
            return

        if current_mode == "standby":
            if not getattr(self.config, "enable_wake_word", True):
                return
            extra = getattr(self.config, "custom_wake_words", None)
            matched, trailing = match_wake_phrase(text, extra_phrases=extra)
            if matched:
                norm_text = re.sub(r"\s+", " ", _normalize(text))
                self.last_wake_group = classify_wake_group(norm_text)
                log.info("Wake word matched (group=%s)! Trailing=%r", self.last_wake_group, trailing)
                self._on_wake(trailing)
        else:
            # Already activated: NEVER hide or re-activate — always send straight as a prompt!
            self._on_command(text)

    def _run_loop(self) -> None:
        try:
            stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=BLOCK_SIZE,
                callback=self._audio_callback,
            )
        except Exception as exc:
            log.exception("Failed to open microphone: %s", exc)
            self._on_error("No microphone detected. You can still type or click Ask.")
            return

        with stream:
            self._on_status("Calibrating mic...")
            # Quick 0.6s ambient noise floor calibration
            samples = []
            t0 = time.monotonic()
            while time.monotonic() - t0 < 0.6 and not self._stop_event.is_set():
                try:
                    blk = self._audio_queue.get(timeout=0.1)
                    rms = float(np.sqrt(np.mean(np.square(blk)) + 1e-12))
                    samples.append(rms)
                except queue.Empty:
                    continue
            if samples:
                median_noise = float(np.median(samples))
                self._noise_floor = max(0.0002, min(0.04, median_noise))
            log.info("Microphone calibrated. Noise floor=%.5f", self._noise_floor)
            self._on_status("Say \"Hi, Lumas\"")

            pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=PRE_ROLL_BLOCKS)
            utterance: list[np.ndarray] = []
            speaking = False
            speech_blocks = 0
            silence_blocks = 0
            smooth_level = 0.0
            last_rolling_check = 0.0
            last_partial_time = 0.0

            while not self._stop_event.is_set():
                if self._speech_reset_flag.is_set():
                    self._speech_reset_flag.clear()
                    with self._lock:
                        self._utterance_seq += 1
                    utterance.clear()
                    pre_roll.clear()
                    speaking = False
                    speech_blocks = 0
                    silence_blocks = 0

                try:
                    block = self._audio_queue.get(timeout=0.15)
                except queue.Empty:
                    continue

                with self._lock:
                    paused = self._paused or (time.monotonic() < self._paused_until)
                    barge_in = self._paused and self._barge_in
                    muted = self._muted
                    mode = self._mode

                if muted or (paused and not barge_in):
                    smooth_level *= 0.7
                    self._on_level(smooth_level)
                    continue

                rms = float(np.sqrt(np.mean(np.square(block)) + 1e-12))
                sens_map = {"low": 1.6, "normal": 1.25, "high": 1.0, "ultra": 0.72}
                sens = sens_map.get(str(getattr(self.config, "vad_sensitivity", "high")).lower(), 1.0)
                # Adaptive thresholds tuned for laptop microphones
                if barge_in:
                    threshold = max(0.0012, min(0.04, self._noise_floor * 2.3 * sens))
                elif mode == "active":
                    threshold = max(0.0009, min(0.032, self._noise_floor * 2.2 * sens))
                else:
                    threshold = max(0.0012, min(0.035, self._noise_floor * 2.8 * sens))

                # Update live visual amplitude level (skip overwriting TTS wave during barge-in)
                if not barge_in:
                    norm_lvl = max(0.0, (rms - self._noise_floor * 1.2) / max(threshold * 4.5, 0.015))
                    norm_lvl = min(1.0, norm_lvl)
                    smooth_level = smooth_level * 0.58 + norm_lvl * 0.42
                    if mode == "active":
                        self._on_level(smooth_level)
                    else:
                        self._on_level(smooth_level * 0.35)

                is_voice = rms > threshold

                if not speaking:
                    pre_roll.append(block)
                    if is_voice:
                        speech_blocks += 1
                        if speech_blocks >= 2:  # ~64ms sustained voice starts capture
                            speaking = True
                            silence_blocks = 0
                            last_partial_time = time.monotonic()
                            utterance = list(pre_roll)
                            with self._lock:
                                self._utterance_seq += 1
                    else:
                        speech_blocks = 0
                        if not barge_in:
                            self._noise_floor = (
                                self._noise_floor * 0.992 + max(0.00015, min(0.03, rms)) * 0.008
                            )
                else:
                    utterance.append(block)
                    if is_voice:
                        silence_blocks = 0
                    else:
                        silence_blocks += 1

                    now_m = time.monotonic()
                    cur_dur = len(utterance) * BLOCK_DURATION

                    if barge_in:
                        max_silence_s = 0.28
                        max_utterance_s = 1.65
                        if cur_dur >= 0.90 and (now_m - last_rolling_check) >= 0.72:
                            last_rolling_check = now_m
                            snap = np.concatenate(utterance[-int(1.4 / BLOCK_DURATION):])
                            threading.Thread(
                                target=self._handle_utterance,
                                args=(snap, mode, True),
                                daemon=True,
                            ).start()
                    else:
                        # Configurable pause tolerance in active mode so you can think & finish speaking
                        active_pause = max(0.8, min(5.0, float(getattr(self.config, "vad_pause_seconds", 2.2))))
                        max_silence_s = active_pause if mode == "active" else 0.72
                        max_utterance_s = 30.0 if mode == "active" else 6.0

                        # Real-time live transcript update every ~0.85s while speaking in active mode
                        if (
                            mode == "active"
                            and self._on_partial is not None
                            and cur_dur >= 0.85
                            and (now_m - last_partial_time) >= 0.85
                        ):
                            with self._lock:
                                busy_partial = self._partial_in_flight
                                cur_seq = self._utterance_seq
                                if not busy_partial:
                                    self._partial_in_flight = True
                            if not busy_partial:
                                last_partial_time = now_m
                                snap = np.concatenate(utterance)
                                threading.Thread(
                                    target=self._handle_partial,
                                    args=(snap, cur_seq),
                                    daemon=True,
                                ).start()

                    end_by_silence = (silence_blocks * BLOCK_DURATION) >= max_silence_s
                    end_by_length = cur_dur >= max_utterance_s

                    if end_by_silence or end_by_length:
                        captured = np.concatenate(utterance)
                        with self._lock:
                            self._utterance_seq += 1
                        utterance.clear()
                        pre_roll.clear()
                        speaking = False
                        speech_blocks = 0
                        silence_blocks = 0

                        dur_s = captured.shape[0] / SAMPLE_RATE
                        if dur_s < (0.22 if barge_in else 0.35):
                            continue

                        threading.Thread(
                            target=self._handle_utterance,
                            args=(captured, mode, barge_in),
                            daemon=True,
                        ).start()
