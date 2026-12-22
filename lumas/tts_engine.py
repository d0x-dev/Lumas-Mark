"""Noor-style natural conversational neural TTS engine (Edge Neural TTS, not Windows SAPI).

Delivers a soft, warm, calm, feminine voice with:
- 0.95x moderate speaking speed (-5%), natural medium pitch (+0Hz)
- Consistent single multilingual voice across English, Hindi, and Urdu (no random voice switching)
- Natural phrase pauses (200-350 ms) and sentence pauses (350-500 ms)
- Gentle edge fade + tail padding so the final word is never clipped
- Parallel sentence prefetch + instant wake-greeting cache
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import re
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

from lumas.config import LumasConfig, WAKE_GREETINGS

log = logging.getLogger(__name__)

# Noor Conversational Timing Defaults (matched to specification)
SAMPLE_RATE = 24000
PHRASE_PAUSE_MS = 260     # 200-350 ms subtle breathing pause after commas/phrases
SENTENCE_PAUSE_MS = 420   # 350-500 ms natural pause after completed sentences
FINAL_TAIL_PAD_MS = 140   # Smooth ending pad so final word never cuts off abruptly

HINDI_VOICE_ID = "hi-IN-SwaraNeural"
URDU_VOICE_ID = "ur-PK-UzmaNeural"
MULTILINGUAL_PRIMARY_ID = "en-US-AvaMultilingualNeural"
MULTILINGUAL_FALLBACK_ID = "en-US-EmmaMultilingualNeural"

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_ARABIC_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_HINGLISH_WORDS = {
    "namaste", "namaskar", "kya", "kaise", "kaisa", "kaisi", "hoon", "hun", "hain", "hai",
    "nahi", "nahin", "mein", "mera", "meri", "mere", "tera", "teri", "aap", "aapka", "aapki",
    "tum", "tumhara", "karo", "karna", "karenge", "madad", "batao", "bata", "suno", "sun",
    "ruko", "ruk", "chup", "shukriya", "dhanyavad", "accha", "acha", "theek", "thik",
    "bahut", "bohot", "haan", "han", "kahan", "kab", "kyun", "kyu", "abhi", "aaj", "kal",
}

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।॥۔])\s+")
_PHRASE_SPLIT_RE = re.compile(r"(?<=[,;:،])\s+")


def _is_multilingual_voice(voice_id: str) -> bool:
    return "multilingual" in (voice_id or "").lower()


def _pick_voice_for_chunk(chunk_text: str, default_voice: str) -> str:
    """Keep vocal personality consistent for multilingual/Arabic voices; auto-route Hindi when needed."""
    if _is_multilingual_voice(default_voice):
        # True multilingual voices (AvaMultilingual / EmmaMultilingual) speak EN, HI, and UR natively
        return default_voice

    if default_voice.startswith("ar-"):
        # Egyptian/Arabic neural voices (Salma, Noura, Layla) speak EN, AR, and UR natively!
        # Only fall back to Swara for Devanagari Hindi script or heavy Hinglish.
        if _DEVANAGARI_RE.search(chunk_text):
            return HINDI_VOICE_ID
        words = re.findall(r"[a-z]+", chunk_text.lower())
        if sum(1 for w in words if w in _HINGLISH_WORDS) >= 2:
            return HINDI_VOICE_ID
        return default_voice

    if _DEVANAGARI_RE.search(chunk_text):
        return HINDI_VOICE_ID
    if _ARABIC_URDU_RE.search(chunk_text):
        return URDU_VOICE_ID
    words = re.findall(r"[a-z]+", chunk_text.lower())
    if sum(1 for w in words if w in _HINGLISH_WORDS) >= 2:
        return HINDI_VOICE_ID
    return default_voice


def _sanitize_for_natural_speech(text: str) -> str:
    """Clean text so punctuation is never read literally and spacing stays natural."""
    s = (text or "").strip()
    s = s.replace("...", "… ")
    s = s.replace("—", ", ").replace("–", ", ")
    # Remove stray literal markdown/bracket chars while keeping EN/HI/UR punctuation intact
    s = re.sub(r"[*_~`#|<>{}\[\]]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _split_into_chunks_with_pauses(
    text: str,
    phrase_pause_ms: int = PHRASE_PAUSE_MS,
    sentence_pause_ms: int = SENTENCE_PAUSE_MS,
) -> List[Tuple[str, int]]:
    """Split text into natural speaking phrases with (chunk_text, pause_ms_after)."""
    cleaned = _sanitize_for_natural_speech(text)
    if not cleaned:
        return []

    raw_sentences = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
    result: List[Tuple[str, int]] = []

    for s_idx, sent in enumerate(raw_sentences):
        # Keep short/medium sentences whole so Edge TTS handles subtle internal flow naturally.
        # Split longer sentences (> 85 chars) on commas/semicolons for genuine breathing pauses.
        if len(sent) > 85:
            phrases = [p.strip() for p in _PHRASE_SPLIT_RE.split(sent) if p.strip()]
            buf = ""
            grouped: List[str] = []
            for p in phrases:
                if buf and len(buf) + len(p) + 1 > 95:
                    grouped.append(buf)
                    buf = p
                elif buf and len(buf) >= 35 and len(p) >= 28:
                    grouped.append(buf)
                    buf = p
                else:
                    buf = f"{buf} {p}".strip() if buf else p
            if buf:
                grouped.append(buf)
            for p_idx, phrase in enumerate(grouped):
                is_last_phrase = p_idx == len(grouped) - 1
                if not is_last_phrase:
                    result.append((phrase, phrase_pause_ms))
                else:
                    pause_ms = sentence_pause_ms if s_idx < len(raw_sentences) - 1 else FINAL_TAIL_PAD_MS
                    result.append((phrase, pause_ms))
        else:
            pause_ms = sentence_pause_ms if s_idx < len(raw_sentences) - 1 else FINAL_TAIL_PAD_MS
            result.append((sent, pause_ms))

    return result or [(cleaned, FINAL_TAIL_PAD_MS)]


def _split_into_chunks(text: str) -> List[str]:
    """Backwards-compatible list of chunk strings."""
    return [c for c, _ in _split_into_chunks_with_pauses(text)]


def _smooth_and_trim_pcm(pcm: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Trim excessive dead silence at chunk edges and apply gentle fade-in/out for smooth delivery."""
    if pcm.size == 0:
        return pcm

    # Gently trim excess dead silence so our controlled phrase/sentence pauses don't stack too long
    threshold = 0.0045
    active = np.where(np.abs(pcm) > threshold)[0]
    if active.size > 0:
        pad_head = int(sample_rate * 0.025)   # keep 25ms soft onset
        pad_tail = int(sample_rate * 0.055)   # keep 55ms soft natural release
        start = max(0, int(active[0]) - pad_head)
        end = min(pcm.size, int(active[-1]) + pad_tail)
        pcm = pcm[start:end].copy()

    # Soft, consistent conversational loudness (avoid sharp peaks or harsh volume)
    peak = float(np.max(np.abs(pcm)))
    if peak > 0.01:
        pcm = pcm * min(1.0, 0.84 / peak)

    # Gentle fade-in (6ms) and fade-out (14ms) to eliminate clicks and abrupt cutoffs
    fade_in = min(int(sample_rate * 0.006), pcm.size // 4)
    fade_out = min(int(sample_rate * 0.014), pcm.size // 4)
    if fade_in > 1:
        pcm[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
    if fade_out > 1:
        pcm[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)

    return pcm


def _decode_mp3_to_pcm(mp3_bytes: bytes) -> np.ndarray:
    decoded = miniaudio.decode(
        mp3_bytes,
        output_format=miniaudio.SampleFormat.FLOAT32,
        nchannels=1,
        sample_rate=SAMPLE_RATE,
    )
    pcm = np.frombuffer(decoded.samples, dtype=np.float32).copy()
    return _smooth_and_trim_pcm(pcm, SAMPLE_RATE)


class NeuralTTSEngine:
    """Synthesizes natural warm conversational voices (default: Noor) with smooth timing & live RMS."""

    def __init__(
        self,
        config: LumasConfig,
        on_level: Callable[[float], None] | None = None,
        on_first_audio: Callable[[], None] | None = None,
    ) -> None:
        self.config = config
        self._on_level = on_level
        self._on_first_audio = on_first_audio
        self._stop_event = threading.Event()
        self._play_lock = threading.Lock()
        self._cache: Dict[Tuple[str, str, str, str], np.ndarray] = {}
        self.is_speaking = False

        # Pre-warm wake greetings in the background so "Hi, Lumas" replies instantaneously
        threading.Thread(target=self._prewarm_greetings, daemon=True).start()

    def _prewarm_greetings(self) -> None:
        voice = self.config.voice
        rate = self.config.voice_rate
        pitch = self.config.voice_pitch

        def _warm_one(phrase: str) -> None:
            key = (voice, rate, pitch, phrase)
            if key in self._cache:
                return
            try:
                mp3 = asyncio.run(self._synthesize_mp3_async(phrase, voice, rate, pitch))
                if mp3:
                    pcm = _decode_mp3_to_pcm(mp3)
                    if pcm.size > 0:
                        self._cache[key] = pcm
            except Exception:
                pass

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(_warm_one, WAKE_GREETINGS))
        log.debug("Pre-warmed %d wake greeting clips for %s.", len(self._cache), voice)

    def stop(self) -> None:
        """Immediately stop any ongoing playback, pause, or prefetch synthesis."""
        self._stop_event.set()

    def _emit_level(self, level: float) -> None:
        if self._on_level:
            try:
                self._on_level(max(0.0, min(1.0, level)))
            except Exception:
                pass

    def _play_pcm_stream(self, stream: sd.OutputStream, pcm: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
        chunk_frames = max(256, int(sample_rate * 0.032))
        total = pcm.shape[0]
        idx = 0
        smooth = 0.0
        while idx < total and not self._stop_event.is_set():
            end = min(idx + chunk_frames, total)
            chunk = pcm[idx:end]
            rms = float(np.sqrt(np.mean(np.square(chunk)) + 1e-12))
            target = min(1.0, rms * 5.0)
            smooth = smooth * 0.60 + target * 0.40
            self._emit_level(smooth)
            out = chunk.reshape(-1, 1) if chunk.ndim == 1 else chunk
            stream.write(np.ascontiguousarray(out, dtype=np.float32))
            idx = end

    def _play_pause_silence(self, stream: sd.OutputStream, pause_ms: int, sample_rate: int = SAMPLE_RATE) -> None:
        """Play quiet breathing silence in tiny interruptible slices so barge-in stays instant."""
        if pause_ms <= 0 or self._stop_event.is_set():
            return
        self._emit_level(0.0)
        slice_ms = 25
        remaining_ms = pause_ms
        slice_frames = int(sample_rate * (slice_ms / 1000.0))
        zeros = np.zeros((slice_frames, 1), dtype=np.float32)
        while remaining_ms > 0 and not self._stop_event.is_set():
            if remaining_ms >= slice_ms:
                stream.write(zeros)
                remaining_ms -= slice_ms
            else:
                tail = np.zeros((max(1, int(sample_rate * (remaining_ms / 1000.0))), 1), dtype=np.float32)
                stream.write(tail)
                remaining_ms = 0

    def play_wake_chime(self) -> None:
        threading.Thread(
            target=self._play_chime_notes, args=([587.33, 880.0, 1174.66], 0.08), daemon=True
        ).start()

    def play_sleep_chime(self) -> None:
        threading.Thread(
            target=self._play_chime_notes, args=([783.99, 523.25], 0.07), daemon=True
        ).start()

    def _play_chime_notes(self, freqs: list[float], step: float) -> None:
        try:
            sr = SAMPLE_RATE
            parts = []
            for i, f in enumerate(freqs):
                dur = 0.22 if i == len(freqs) - 1 else step + 0.07
                t = np.linspace(0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
                env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 0.7
                wave = (
                    0.55 * np.sin(2 * np.pi * f * t)
                    + 0.20 * np.sin(2 * np.pi * f * 2 * t)
                ) * env * 0.13
                parts.append(wave.astype(np.float32))
            audio = np.concatenate(parts)
            with sd.OutputStream(samplerate=sr, channels=1, dtype="float32") as stream:
                stream.write(audio.reshape(-1, 1))
        except Exception as exc:
            log.debug("Chime skipped: %s", exc)

    async def _synthesize_mp3_async(self, text: str, voice: str, rate: str, pitch: str) -> bytes:
        communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
        buf = bytearray()
        async for chunk in communicate.stream():
            if self._stop_event.is_set():
                return b""
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)

    def _fetch_chunk_pcm(self, chunk_text: str, voice: str, rate: str, pitch: str) -> Optional[np.ndarray]:
        chosen_voice = (
            _pick_voice_for_chunk(chunk_text, voice)
            if getattr(self.config, "auto_route_indic_voice", True)
            else voice
        )
        key = (chosen_voice, rate, pitch, chunk_text)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        # Stable fallback chain preserving warm feminine multilingual tone
        candidates = [chosen_voice]
        if _DEVANAGARI_RE.search(chunk_text):
            fallbacks = (MULTILINGUAL_PRIMARY_ID, MULTILINGUAL_FALLBACK_ID, HINDI_VOICE_ID)
        elif _ARABIC_URDU_RE.search(chunk_text):
            fallbacks = (MULTILINGUAL_PRIMARY_ID, MULTILINGUAL_FALLBACK_ID, URDU_VOICE_ID)
        else:
            fallbacks = (MULTILINGUAL_PRIMARY_ID, MULTILINGUAL_FALLBACK_ID, HINDI_VOICE_ID)

        for fb in fallbacks:
            if fb not in candidates:
                candidates.append(fb)

        mp3_bytes = b""
        for v in candidates:
            if self._stop_event.is_set():
                return None
            try:
                mp3_bytes = asyncio.run(self._synthesize_mp3_async(chunk_text, v, rate, pitch))
                if mp3_bytes:
                    if v != chosen_voice:
                        log.info("Voice fallback succeeded: %s -> %s", chosen_voice, v)
                    chosen_voice = v
                    break
            except Exception as exc:
                log.warning("TTS voice %s failed for chunk (%s): %s", v, chunk_text[:30], exc)

        if self._stop_event.is_set() or not mp3_bytes:
            return None
        pcm = _decode_mp3_to_pcm(mp3_bytes)
        if pcm.size == 0:
            return None
        if len(chunk_text) <= 55 and len(self._cache) < 32:
            self._cache[(chosen_voice, rate, pitch, chunk_text)] = pcm
        return pcm

    def speak(
        self,
        text: str,
        voice_override: Optional[str] = None,
        rate_override: Optional[str] = None,
        pitch_override: Optional[str] = None,
    ) -> None:
        """Synthesize and stream text smoothly with natural phrase/sentence pauses & parallel prefetch."""
        spoken = _sanitize_for_natural_speech(text)
        if not spoken:
            return

        with self._play_lock:
            self._stop_event.clear()
            self.is_speaking = True
            try:
                voice = voice_override or self.config.voice
                rate = rate_override if rate_override is not None else self.config.voice_rate
                pitch = pitch_override if pitch_override is not None else self.config.voice_pitch
                log.info("Speaking with neural voice %s (rate=%s, pitch=%s): %s", voice, rate, pitch, spoken[:80])

                # Fast path: exact cached wake greeting (instant playback)
                exact_key = (voice, rate, pitch, text.strip())
                if exact_key in self._cache:
                    pcm = self._cache[exact_key]
                    if self._on_first_audio:
                        self._on_first_audio()
                    with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                        self._play_pcm_stream(stream, pcm, SAMPLE_RATE)
                        self._play_pause_silence(stream, FINAL_TAIL_PAD_MS, SAMPLE_RATE)
                    return

                chunks = _split_into_chunks_with_pauses(
                    spoken,
                    phrase_pause_ms=int(getattr(self.config, "phrase_pause_ms", PHRASE_PAUSE_MS)),
                    sentence_pause_ms=int(getattr(self.config, "sentence_pause_ms", SENTENCE_PAUSE_MS)),
                )
                if not chunks:
                    return

                # Single short chunk
                if len(chunks) == 1:
                    chunk_text, pause_ms = chunks[0]
                    pcm = self._fetch_chunk_pcm(chunk_text, voice, rate, pitch)
                    if pcm is not None and not self._stop_event.is_set():
                        if self._on_first_audio:
                            self._on_first_audio()
                        with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                            self._play_pcm_stream(stream, pcm, SAMPLE_RATE)
                            self._play_pause_silence(stream, pause_ms, SAMPLE_RATE)
                    return

                # Multi-phrase PARALLEL pipeline: synthesize chunks at t=0, insert natural pauses between them
                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                    futures = [
                        (pool.submit(self._fetch_chunk_pcm, c, voice, rate, pitch), pause_ms)
                        for c, pause_ms in chunks
                    ]
                    first_sent = False
                    with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                        for fut, pause_ms in futures:
                            if self._stop_event.is_set():
                                for rem, _ in futures:
                                    rem.cancel()
                                break
                            try:
                                pcm = fut.result(timeout=20.0)
                            except Exception as exc:
                                log.warning("TTS chunk failed: %s", exc)
                                pcm = None
                            if pcm is None or self._stop_event.is_set():
                                continue
                            if not first_sent:
                                first_sent = True
                                if self._on_first_audio:
                                    self._on_first_audio()
                            self._play_pcm_stream(stream, pcm, SAMPLE_RATE)
                            self._play_pause_silence(stream, pause_ms, SAMPLE_RATE)
            except Exception as exc:
                log.exception("Neural TTS error: %s", exc)
            finally:
                self._emit_level(0.0)
                self.is_speaking = False
