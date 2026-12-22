"""Low-latency neural TTS engine with persistent asyncio loop & instant cancellation.

Fixes:
- Single warm daemon asyncio loop eliminates per-call loop teardown & 'Unclosed client session' leaks.
- Generation counter (_play_seq) immediately supersedes prior voice previews or speech with zero lock queueing.
- allow_fallback=False for voice previews guarantees you ALWAYS hear the exact selected voice (never silently swapped).
- Larger LRU PCM cache (96 clips, up to 180 chars) makes repeated previews and wake greetings instant.
"""

from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import logging
import re
import threading
from typing import Callable, List, Optional, Tuple

import edge_tts
import miniaudio
import numpy as np
import sounddevice as sd

from lumas.config import LumasConfig, WAKE_GREETINGS

log = logging.getLogger(__name__)

# Natural conversational timing defaults
SAMPLE_RATE = 24000
PHRASE_PAUSE_MS = 220
SENTENCE_PAUSE_MS = 360
FINAL_TAIL_PAD_MS = 100

HINDI_VOICE_ID = "hi-IN-SwaraNeural"
URDU_VOICE_ID = "ur-PK-UzmaNeural"
URDU_FALLBACK_ID = "ur-IN-GulNeural"
MULTILINGUAL_PRIMARY_ID = "en-US-AvaMultilingualNeural"
MULTILINGUAL_FALLBACK_ID = "en-US-EmmaMultilingualNeural"

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_ARABIC_URDU_RE = re.compile(r"[\u0600-\u06FF]")
# Letters used in Urdu Nastaliq script but not standard Arabic (distinguishes Urdu from Egyptian Arabic)
_URDU_UNIQUE_RE = re.compile(
    r"[\u0679\u0688\u0691\u06BA\u06D2\u067E\u0686\u0698\u06AF\u06BE\u06C1\u06C2\u06A9\u06CC\u0626\u0624]"
)
_URDU_STRONG_WORDS = {
    "assalam", "alaikum", "walaikum", "shukriya", "janab", "zindagi", "bataiye",
    "kijiye", "urdu", "khuda", "hafiz", "mehfil", "sukoon", "mohabbat", "shairi",
    "shayari", "paigham", "waqt", "hazir", "khairiyat", "mashaallah", "inshallah",
}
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


def _pick_voice_for_chunk(chunk_text: str, default_voice: str, reply_language: str = "") -> str:
    """Keep vocal personality consistent while ALWAYS routing Urdu text/language to native Urdu TTS."""
    if default_voice.startswith("ur-"):
        return default_voice
    lang_low = (reply_language or "").strip().lower()
    has_urdu_unique = bool(_URDU_UNIQUE_RE.search(chunk_text))
    has_arabic_script = bool(_ARABIC_URDU_RE.search(chunk_text))

    # Never speak Urdu script or Urdu-locked replies with Egyptian Arabic or US multilingual voices!
    if has_urdu_unique or lang_low == "urdu":
        return URDU_VOICE_ID
    if has_arabic_script:
        if lang_low.startswith(("arabic", "egyptian")) or default_voice.startswith("ar-"):
            return default_voice
        return URDU_VOICE_ID
    if _DEVANAGARI_RE.search(chunk_text):
        return default_voice if _is_multilingual_voice(default_voice) else HINDI_VOICE_ID
    words = re.findall(r"[a-z]+", chunk_text.lower())
    if not lang_low.startswith(("arabic", "egyptian", "hindi")):
        if sum(1 for w in words if w in _URDU_STRONG_WORDS) >= 2:
            return URDU_VOICE_ID
    if _is_multilingual_voice(default_voice):
        return default_voice
    if sum(1 for w in words if w in _HINGLISH_WORDS) >= 2:
        return HINDI_VOICE_ID
    return default_voice


def _sanitize_for_natural_speech(text: str) -> str:
    s = (text or "").strip()
    s = s.replace("...", "… ")
    s = s.replace("—", ", ").replace("–", ", ")
    s = re.sub(r"[*_~`#|<>{}\[\]]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _split_into_chunks_with_pauses(
    text: str,
    phrase_pause_ms: int = PHRASE_PAUSE_MS,
    sentence_pause_ms: int = SENTENCE_PAUSE_MS,
) -> List[Tuple[str, int]]:
    cleaned = _sanitize_for_natural_speech(text)
    if not cleaned:
        return []
    raw_sentences = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
    result: List[Tuple[str, int]] = []
    for s_idx, sent in enumerate(raw_sentences):
        if len(sent) > 95:
            phrases = [p.strip() for p in _PHRASE_SPLIT_RE.split(sent) if p.strip()]
            buf = ""
            grouped: List[str] = []
            for p in phrases:
                if buf and len(buf) + len(p) + 1 > 105:
                    grouped.append(buf)
                    buf = p
                elif buf and len(buf) >= 38 and len(p) >= 30:
                    grouped.append(buf)
                    buf = p
                else:
                    buf = f"{buf} {p}".strip() if buf else p
            if buf:
                grouped.append(buf)
            for p_idx, phrase in enumerate(grouped):
                if p_idx < len(grouped) - 1:
                    result.append((phrase, phrase_pause_ms))
                else:
                    pause_ms = sentence_pause_ms if s_idx < len(raw_sentences) - 1 else FINAL_TAIL_PAD_MS
                    result.append((phrase, pause_ms))
        else:
            pause_ms = sentence_pause_ms if s_idx < len(raw_sentences) - 1 else FINAL_TAIL_PAD_MS
            result.append((sent, pause_ms))
    return result or [(cleaned, FINAL_TAIL_PAD_MS)]


def _split_into_chunks(text: str) -> List[str]:
    return [c for c, _ in _split_into_chunks_with_pauses(text)]


def _smooth_and_trim_pcm(pcm: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    if pcm.size == 0:
        return pcm
    threshold = 0.0045
    active = np.where(np.abs(pcm) > threshold)[0]
    if active.size > 0:
        pad_head = int(sample_rate * 0.020)
        pad_tail = int(sample_rate * 0.045)
        start = max(0, int(active[0]) - pad_head)
        end = min(pcm.size, int(active[-1]) + pad_tail)
        pcm = pcm[start:end].copy()
    peak = float(np.max(np.abs(pcm)))
    if peak > 0.01:
        pcm = pcm * min(1.0, 0.85 / peak)
    fade_in = min(int(sample_rate * 0.006), pcm.size // 4)
    fade_out = min(int(sample_rate * 0.012), pcm.size // 4)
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


class _AsyncSynthLoop:
    """Single warm background asyncio loop so aiohttp sessions close cleanly with zero leaks."""

    def __init__(self) -> None:
        self._ready = threading.Event()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread = threading.Thread(target=self._run, name="LumasTTSLoop", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        loop.run_forever()

    def submit(self, coro) -> concurrent.futures.Future:
        assert self._loop is not None
        return asyncio.run_coroutine_threadsafe(coro, self._loop)


class NeuralTTSEngine:
    """Fast, non-queuing Edge Neural TTS engine with exact voice selection & instant barge-in."""

    def __init__(
        self,
        config: LumasConfig,
        on_level: Callable[[float], None] | None = None,
        on_first_audio: Callable[[], None] | None = None,
    ) -> None:
        self.config = config
        self._on_level = on_level
        self._on_first_audio = on_first_audio

        self._async_loop = _AsyncSynthLoop()
        self._state_lock = threading.Lock()
        self._play_lock = threading.Lock()
        self._play_seq = 0
        self._active_futures: set[concurrent.futures.Future] = set()
        self._cache: collections.OrderedDict[Tuple[str, str, str, str], np.ndarray] = collections.OrderedDict()
        self._cache_limit = 96
        self.is_speaking = False

        threading.Thread(target=self._prewarm_greetings, daemon=True).start()

    def _is_cancelled(self, seq: int) -> bool:
        with self._state_lock:
            return seq != self._play_seq

    def _new_session(self) -> int:
        with self._state_lock:
            self._play_seq += 1
            seq = self._play_seq
            stale = list(self._active_futures)
            self._active_futures.clear()
        for f in stale:
            f.cancel()
        return seq

    def _track_future(self, fut: concurrent.futures.Future) -> None:
        with self._state_lock:
            self._active_futures.add(fut)

    def _untrack_future(self, fut: concurrent.futures.Future) -> None:
        with self._state_lock:
            self._active_futures.discard(fut)

    def _cache_get(self, key: Tuple[str, str, str, str]) -> Optional[np.ndarray]:
        with self._state_lock:
            pcm = self._cache.get(key)
            if pcm is not None:
                self._cache.move_to_end(key)
            return pcm

    def _cache_put(self, key: Tuple[str, str, str, str], pcm: np.ndarray) -> None:
        with self._state_lock:
            self._cache[key] = pcm
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_limit:
                self._cache.popitem(last=False)

    def _prewarm_greetings(self) -> None:
        voice = self.config.voice
        rate = self.config.voice_rate
        pitch = self.config.voice_pitch

        for phrase in WAKE_GREETINGS[:6]:
            key = (voice, rate, pitch, phrase)
            if self._cache_get(key) is not None:
                continue
            try:
                fut = self._async_loop.submit(self._synth_mp3_coro(phrase, voice, rate, pitch, seq=None))
                mp3 = fut.result(timeout=12.0)
                if mp3:
                    pcm = _decode_mp3_to_pcm(mp3)
                    if pcm.size > 0:
                        self._cache_put(key, pcm)
            except Exception:
                pass

    def stop(self) -> None:
        """Immediately cancel any ongoing synthesis or audio playback."""
        self._new_session()

    def _emit_level(self, level: float) -> None:
        if self._on_level:
            try:
                self._on_level(max(0.0, min(1.0, level)))
            except Exception:
                pass

    def _play_pcm_stream(self, stream: sd.OutputStream, pcm: np.ndarray, seq: int, sample_rate: int = SAMPLE_RATE) -> None:
        chunk_frames = max(256, int(sample_rate * 0.025))
        total = pcm.shape[0]
        idx = 0
        smooth = 0.0
        while idx < total and not self._is_cancelled(seq):
            end = min(idx + chunk_frames, total)
            chunk = pcm[idx:end]
            rms = float(np.sqrt(np.mean(np.square(chunk)) + 1e-12))
            target = min(1.0, rms * 5.0)
            smooth = smooth * 0.60 + target * 0.40
            self._emit_level(smooth)
            out = chunk.reshape(-1, 1) if chunk.ndim == 1 else chunk
            stream.write(np.ascontiguousarray(out, dtype=np.float32))
            idx = end

    def _play_pause_silence(self, stream: sd.OutputStream, pause_ms: int, seq: int, sample_rate: int = SAMPLE_RATE) -> None:
        if pause_ms <= 0 or self._is_cancelled(seq):
            return
        self._emit_level(0.0)
        slice_ms = 25
        remaining_ms = pause_ms
        slice_frames = int(sample_rate * (slice_ms / 1000.0))
        zeros = np.zeros((slice_frames, 1), dtype=np.float32)
        while remaining_ms > 0 and not self._is_cancelled(seq):
            if remaining_ms >= slice_ms:
                stream.write(zeros)
                remaining_ms -= slice_ms
            else:
                tail = np.zeros((max(1, int(sample_rate * (remaining_ms / 1000.0))), 1), dtype=np.float32)
                stream.write(tail)
                remaining_ms = 0

    def play_wake_chime(self) -> None:
        threading.Thread(
            target=self._play_chime_notes, args=([587.33, 880.0, 1174.66], 0.075), daemon=True
        ).start()

    def play_sleep_chime(self) -> None:
        threading.Thread(
            target=self._play_chime_notes, args=([783.99, 523.25], 0.065), daemon=True
        ).start()

    def _play_chime_notes(self, freqs: list[float], step: float) -> None:
        try:
            sr = SAMPLE_RATE
            parts = []
            for i, f in enumerate(freqs):
                dur = 0.20 if i == len(freqs) - 1 else step + 0.06
                t = np.linspace(0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
                env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 0.7
                wave = (
                    0.55 * np.sin(2 * np.pi * f * t)
                    + 0.20 * np.sin(2 * np.pi * f * 2 * t)
                ) * env * 0.12
                parts.append(wave.astype(np.float32))
            audio = np.concatenate(parts)
            with sd.OutputStream(samplerate=sr, channels=1, dtype="float32") as stream:
                stream.write(audio.reshape(-1, 1))
        except Exception as exc:
            log.debug("Chime skipped: %s", exc)

    async def _synth_mp3_coro(
        self, text: str, voice: str, rate: str, pitch: str, seq: Optional[int]
    ) -> bytes:
        communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
        buf = bytearray()
        agen = communicate.stream()
        try:
            async for chunk in agen:
                if seq is not None and self._is_cancelled(seq):
                    return b""
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
        finally:
            try:
                await agen.aclose()
            except Exception:
                pass
        return bytes(buf)

    def _fetch_chunk_pcm(
        self,
        chunk_text: str,
        voice: str,
        rate: str,
        pitch: str,
        seq: int,
        allow_fallback: bool = True,
        auto_route: bool = True,
        reply_language: str = "",
    ) -> Tuple[Optional[np.ndarray], Optional[str]]:
        if self._is_cancelled(seq):
            return None, None
        chosen_voice = (
            _pick_voice_for_chunk(chunk_text, voice, reply_language)
            if (auto_route and allow_fallback)
            else voice
        )
        key = (chosen_voice, rate, pitch, chunk_text)
        cached = self._cache_get(key)
        if cached is not None:
            return cached, None

        candidates = [chosen_voice]
        lang_low = (reply_language or "").strip().lower()
        if allow_fallback:
            if chosen_voice.startswith("ur-") or _URDU_UNIQUE_RE.search(chunk_text) or lang_low == "urdu":
                fallbacks = (URDU_VOICE_ID, URDU_FALLBACK_ID, MULTILINGUAL_PRIMARY_ID, MULTILINGUAL_FALLBACK_ID)
            elif _DEVANAGARI_RE.search(chunk_text):
                fallbacks = (HINDI_VOICE_ID, MULTILINGUAL_PRIMARY_ID, MULTILINGUAL_FALLBACK_ID)
            elif _ARABIC_URDU_RE.search(chunk_text):
                fallbacks = (URDU_VOICE_ID, URDU_FALLBACK_ID, MULTILINGUAL_PRIMARY_ID, MULTILINGUAL_FALLBACK_ID)
            else:
                fallbacks = (MULTILINGUAL_PRIMARY_ID, MULTILINGUAL_FALLBACK_ID, HINDI_VOICE_ID)
            for fb in fallbacks:
                if fb not in candidates:
                    candidates.append(fb)

        mp3_bytes = b""
        last_err: Optional[str] = None
        for v in candidates:
            # Retry the exact requested voice once on transient Edge 1006 closes before any fallback
            max_tries = 2 if v == chosen_voice else 1
            for attempt in range(max_tries):
                if self._is_cancelled(seq):
                    return None, None
                fut = self._async_loop.submit(self._synth_mp3_coro(chunk_text, v, rate, pitch, seq=seq))
                self._track_future(fut)
                try:
                    mp3_bytes = fut.result(timeout=15.0)
                    if self._is_cancelled(seq):
                        return None, None
                    if mp3_bytes:
                        if v != chosen_voice:
                            log.info("Voice fallback used: %s -> %s", chosen_voice, v)
                        chosen_voice = v
                        break
                    last_err = f"Voice '{v}' returned empty audio."
                except concurrent.futures.CancelledError:
                    return None, None
                except Exception as exc:
                    last_err = f"Voice '{v}' failed: {exc}"
                    log.warning("TTS voice %s failed (try %d/%d) for (%s): %s", v, attempt + 1, max_tries, chunk_text[:30], exc)
                finally:
                    self._untrack_future(fut)
            if mp3_bytes:
                break

        if self._is_cancelled(seq) or not mp3_bytes:
            return None, last_err
        pcm = _decode_mp3_to_pcm(mp3_bytes)
        if pcm.size == 0:
            return None, f"Voice '{chosen_voice}' produced silent audio."
        if len(chunk_text) <= 180:
            self._cache_put((chosen_voice, rate, pitch, chunk_text), pcm)
        return pcm, None

    def speak(
        self,
        text: str,
        voice_override: Optional[str] = None,
        rate_override: Optional[str] = None,
        pitch_override: Optional[str] = None,
        allow_fallback: bool = True,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Synthesize & play immediately, cancelling any older speech/preview cleanly."""
        spoken = _sanitize_for_natural_speech(text)
        if not spoken:
            return

        seq = self._new_session()
        voice = voice_override or self.config.voice
        rate = rate_override if rate_override is not None else self.config.voice_rate
        pitch = pitch_override if pitch_override is not None else self.config.voice_pitch
        auto_route = bool(getattr(self.config, "auto_route_indic_voice", True)) and allow_fallback
        reply_language = str(getattr(self.config, "reply_language", "") or "")
        effective_voice = _pick_voice_for_chunk(spoken, voice, reply_language) if auto_route else voice
        log.info(
            "Speaking [seq=%d, voice=%s, routed=%s, lang=%s, rate=%s, pitch=%s, fallback=%s]: %s",
            seq, voice, effective_voice, reply_language or "auto", rate, pitch, allow_fallback, spoken[:80],
        )

        # Fast path: exact cached greeting/preview starts playback immediately without waiting
        exact_key = (effective_voice, rate, pitch, spoken)
        cached_exact = self._cache_get(exact_key)
        if cached_exact is not None:
            self._play_single_pcm_when_ready(cached_exact, seq, FINAL_TAIL_PAD_MS)
            return

        chunks = _split_into_chunks_with_pauses(
            spoken,
            phrase_pause_ms=int(getattr(self.config, "phrase_pause_ms", PHRASE_PAUSE_MS)),
            sentence_pause_ms=int(getattr(self.config, "sentence_pause_ms", SENTENCE_PAUSE_MS)),
        )
        if not chunks:
            return

        # Synthesize BEFORE acquiring _play_lock so network latency never stalls cancellation
        if len(chunks) == 1:
            chunk_text, pause_ms = chunks[0]
            pcm, err = self._fetch_chunk_pcm(
                chunk_text, voice, rate, pitch, seq,
                allow_fallback=allow_fallback, auto_route=auto_route,
                reply_language=reply_language,
            )
            if self._is_cancelled(seq):
                return
            if pcm is None:
                if err and on_error:
                    on_error(err)
                return
            self._play_single_pcm_when_ready(pcm, seq, pause_ms)
            return

        # Multi-chunk parallel synthesis on the single warm event loop
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(chunks))) as pool:
            jobs = [
                (
                    pool.submit(
                        self._fetch_chunk_pcm, c, voice, rate, pitch, seq,
                        allow_fallback, auto_route, reply_language,
                    ),
                    pause_ms,
                )
                for c, pause_ms in chunks
            ]
            # Wait briefly for first chunk before grabbing audio device
            first_pcm, first_err = jobs[0][0].result(timeout=18.0)
            if self._is_cancelled(seq):
                return
            if first_pcm is None and first_err and not allow_fallback and on_error:
                on_error(first_err)
                return
            if not self._acquire_play_lock(seq):
                return
            try:
                self.is_speaking = True
                first_sent = False
                with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                    for idx, (fut, pause_ms) in enumerate(jobs):
                        if self._is_cancelled(seq):
                            break
                        if idx == 0:
                            pcm, err = first_pcm, first_err
                        else:
                            try:
                                pcm, err = fut.result(timeout=18.0)
                            except Exception as exc:
                                pcm, err = None, str(exc)
                        if pcm is None or self._is_cancelled(seq):
                            if err and not allow_fallback and on_error:
                                on_error(err)
                            continue
                        if not first_sent:
                            first_sent = True
                            if self._on_first_audio:
                                self._on_first_audio()
                        self._play_pcm_stream(stream, pcm, seq, SAMPLE_RATE)
                        self._play_pause_silence(stream, pause_ms, seq, SAMPLE_RATE)
            except Exception as exc:
                log.exception("Neural TTS playback error: %s", exc)
                if on_error:
                    on_error(str(exc))
            finally:
                self._emit_level(0.0)
                if not self._is_cancelled(seq):
                    self.is_speaking = False
                self._play_lock.release()

    def _acquire_play_lock(self, seq: int) -> bool:
        while not self._is_cancelled(seq):
            if self._play_lock.acquire(timeout=0.05):
                if self._is_cancelled(seq):
                    self._play_lock.release()
                    return False
                return True
        return False

    def _play_single_pcm_when_ready(self, pcm: np.ndarray, seq: int, pause_ms: int) -> None:
        if not self._acquire_play_lock(seq):
            return
        try:
            self.is_speaking = True
            if self._on_first_audio:
                self._on_first_audio()
            with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                self._play_pcm_stream(stream, pcm, seq, SAMPLE_RATE)
                self._play_pause_silence(stream, pause_ms, seq, SAMPLE_RATE)
        except Exception as exc:
            log.exception("Neural TTS output error: %s", exc)
        finally:
            self._emit_level(0.0)
            if not self._is_cancelled(seq):
                self.is_speaking = False
            self._play_lock.release()
