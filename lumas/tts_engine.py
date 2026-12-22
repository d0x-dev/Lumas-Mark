"""Low-latency neural TTS engine with persistent asyncio loop & instant cancellation.

Fixes:
- Single warm daemon asyncio loop eliminates per-call loop teardown & 'Unclosed client session' leaks.
- Generation counter (_play_seq) immediately supersedes prior voice previews or speech with zero lock queueing.
- allow_fallback=False for voice previews guarantees you ALWAYS hear the exact selected voice (never silently swapped).
- Larger LRU PCM cache (96 clips, up to 180 chars) makes repeated previews and wake greetings instant.
"""

from __future__ import annotations

import asyncio
import base64
import collections
import concurrent.futures
import json
import logging
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import edge_tts
import httpx
import miniaudio
import numpy as np
import sounddevice as sd

from lumas.config import CUSTOM_VOICE_PREFIX, LumasConfig, WAKE_GREETINGS, get_custom_voice_by_id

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
        # Split the opening sentence aggressively so speech starts in <1s on long replies;
        # keep later sentences slightly larger to reduce websocket handshakes and Edge 1006 throttling.
        split_thresh = 62 if s_idx == 0 else 115
        group_max = 72 if s_idx == 0 else 135
        if len(sent) > split_thresh:
            phrases = [p.strip() for p in _PHRASE_SPLIT_RE.split(sent) if p.strip()]
            buf = ""
            grouped: List[str] = []
            for p in phrases:
                if buf and len(buf) + len(p) + 1 > group_max:
                    grouped.append(buf)
                    buf = p
                elif buf and s_idx == 0 and len(buf) >= 24:
                    grouped.append(buf)
                    buf = p
                elif buf and len(buf) >= 48 and len(p) >= 35:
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


def _decode_audio_bytes(raw_bytes: bytes, mime_type: str = "", default_sr: int = SAMPLE_RATE) -> np.ndarray:
    """Decode MP3/WAV/OGG/FLAC via miniaudio OR raw PCM/L16 (e.g. Google Gemini TTS) to 24kHz float32."""
    if not raw_bytes:
        return np.zeros(0, dtype=np.float32)
    mt = (mime_type or "").lower()
    if "pcm" in mt or "audio/l16" in mt:
        sr_match = re.search(r"rate=(\d+)", mt)
        src_sr = int(sr_match.group(1)) if sr_match else default_sr
        usable = len(raw_bytes) - (len(raw_bytes) % 2)
        if usable <= 0:
            return np.zeros(0, dtype=np.float32)
        pcm = np.frombuffer(raw_bytes[:usable], dtype="<i2").astype(np.float32) / 32768.0
        if src_sr != SAMPLE_RATE and pcm.size > 1:
            new_len = max(1, int(round(pcm.size * SAMPLE_RATE / src_sr)))
            x_old = np.linspace(0.0, 1.0, pcm.size, endpoint=False)
            x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
            pcm = np.interp(x_new, x_old, pcm).astype(np.float32)
        return _smooth_and_trim_pcm(pcm, SAMPLE_RATE)
    return _decode_mp3_to_pcm(raw_bytes)


def _rate_str_to_speed_float(rate_str: str, base_speed: float = 1.0) -> float:
    m = re.search(r"([+-]?\d+)", str(rate_str or ""))
    if not m:
        return max(0.5, min(2.0, float(base_speed)))
    pct = int(m.group(1))
    return max(0.5, min(2.0, float(base_speed) * (1.0 + pct / 100.0)))


def _substitute_json_placeholders(obj: Any, mapping: Dict[str, str]) -> Any:
    """Safely substitute {{text}}, {{voice}}, {{model}} inside parsed JSON values (no escaping bugs)."""
    if isinstance(obj, str):
        out = obj
        for k, v in mapping.items():
            out = out.replace(f"{{{{{k}}}}}", v)
        return out
    if isinstance(obj, list):
        return [_substitute_json_placeholders(item, mapping) for item in obj]
    if isinstance(obj, dict):
        return {k: _substitute_json_placeholders(v, mapping) for k, v in obj.items()}
    return obj


def _resolve_cmd_argv(
    template: str,
    text: str,
    output_path: str,
    model_path: str = "",
    voice_name: str = "",
) -> List[str]:
    """Tokenize CLI command safely with shell=False and substitute placeholders inside individual tokens."""
    tokens = shlex.split(template.strip(), posix=(sys.platform != "win32"))
    argv: List[str] = []
    for tok in tokens:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in {"'", '"'}:
            tok = tok[1:-1]
        tok = (
            tok.replace("{text}", text)
            .replace("{output}", output_path)
            .replace("{model}", model_path)
            .replace("{voice}", voice_name)
        )
        argv.append(tok)
    return argv


def list_all_edge_voices() -> List[Dict[str, str]]:
    """Fetch live catalog of all Microsoft Edge Neural voices (name, locale, gender)."""
    async def _go():
        return await edge_tts.list_voices()

    voices = asyncio.run(_go())
    out: List[Dict[str, str]] = []
    for v in voices or []:
        short = str(v.get("ShortName") or "").strip()
        if not short:
            continue
        out.append(
            {
                "id": short,
                "locale": str(v.get("Locale") or ""),
                "gender": str(v.get("Gender") or ""),
                "label": f"{short}  [{v.get('Locale', '')} · {v.get('Gender', '')}]",
            }
        )
    out.sort(key=lambda x: (x["locale"], x["id"]))
    return out


def list_elevenlabs_voices(api_key: str, base_url: str = "https://api.elevenlabs.io/v1") -> List[Dict[str, str]]:
    """Fetch available voices from an ElevenLabs account."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Please enter your ElevenLabs API key first.")
    base = (base_url or "https://api.elevenlabs.io/v1").strip().rstrip("/")
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        r = client.get(f"{base}/voices", headers={"xi-api-key": key})
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:180]}")
        data = r.json()
    out: List[Dict[str, str]] = []
    for v in data.get("voices") or []:
        vid = str(v.get("voice_id") or "").strip()
        name = str(v.get("name") or vid).strip()
        cat = str(v.get("category") or "").strip()
        if vid:
            out.append({"id": vid, "name": name, "label": f"{name}  [{cat or 'voice'}]  ({vid[:8]}...)"})
    return out


def _synth_custom_voice_pcm(cv: Dict[str, Any], text: str, rate_override: str = "") -> np.ndarray:
    """Synthesize speech using any non-Edge custom voice backend (OpenAI, ElevenLabs, Gemini, HTTP, CLI)."""
    method = str(cv.get("method") or "").strip().lower()
    headers = dict(cv.get("custom_headers") or {})
    api_key = str(cv.get("api_key") or "").strip()
    base_url = str(cv.get("base_url") or "").strip().rstrip("/")
    voice_id = str(cv.get("voice_id") or "").strip()
    model = str(cv.get("model") or "").strip()
    instructions = str(cv.get("instructions") or "").strip()

    if method == "openai_tts":
        endpoint = base_url or "https://api.openai.com/v1"
        if not endpoint.endswith("/audio/speech"):
            endpoint = f"{endpoint}/audio/speech"
        if api_key and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {api_key}"
        headers.setdefault("Content-Type", "application/json")
        speed = float(cv.get("speed") or 1.0)
        if rate_override and rate_override != "+0%":
            speed = _rate_str_to_speed_float(rate_override, base_speed=speed)
        payload: Dict[str, Any] = {
            "model": model or "tts-1",
            "voice": voice_id or "nova",
            "input": text,
            "response_format": "mp3",
            "speed": round(max(0.25, min(4.0, speed)), 2),
        }
        if instructions:
            payload["instructions"] = instructions
        with httpx.Client(timeout=28.0, follow_redirects=True) as client:
            resp = client.post(endpoint, headers=headers, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"OpenAI TTS HTTP {resp.status_code}: {resp.text[:200]}")
            return _decode_audio_bytes(resp.content, resp.headers.get("content-type", ""))

    if method == "elevenlabs":
        if not api_key:
            raise ValueError("ElevenLabs API key is required.")
        if not voice_id:
            raise ValueError("ElevenLabs Voice ID is required.")
        base = base_url or "https://api.elevenlabs.io/v1"
        endpoint = f"{base}/text-to-speech/{urllib.parse.quote(voice_id)}"
        headers.setdefault("xi-api-key", api_key)
        headers.setdefault("Content-Type", "application/json")
        headers.setdefault("Accept", "audio/mpeg")
        payload = {
            "text": text,
            "model_id": model or "eleven_multilingual_v2",
            "voice_settings": {
                "stability": float(cv.get("stability", 0.5)),
                "similarity_boost": float(cv.get("similarity", 0.75)),
            },
        }
        with httpx.Client(timeout=28.0, follow_redirects=True) as client:
            resp = client.post(endpoint, headers=headers, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"ElevenLabs HTTP {resp.status_code}: {resp.text[:200]}")
            return _decode_audio_bytes(resp.content, resp.headers.get("content-type", "audio/mpeg"))

    if method == "gemini_tts":
        if not api_key:
            raise ValueError("Google Gemini API key is required.")
        base = base_url or "https://generativelanguage.googleapis.com/v1beta"
        mdl = model or "gemini-2.5-flash-preview-tts"
        endpoint = f"{base}/models/{urllib.parse.quote(mdl)}:generateContent"
        headers.setdefault("Content-Type", "application/json")
        prompt_text = f"{instructions}: {text}" if instructions else text
        payload = {
            "contents": [{"parts": [{"text": prompt_text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": voice_id or "Kore",
                        }
                    }
                },
            },
        }
        with httpx.Client(timeout=32.0, follow_redirects=True) as client:
            resp = client.post(endpoint, params={"key": api_key}, headers=headers, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"Gemini TTS HTTP {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
        parts = (
            ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        )
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and inline.get("data"):
                raw = base64.b64decode(inline["data"])
                mime = str(inline.get("mimeType") or inline.get("mime_type") or "audio/L16;codec=pcm;rate=24000")
                return _decode_audio_bytes(raw, mime_type=mime, default_sr=24000)
        raise RuntimeError("Gemini TTS response did not include audio inlineData.")

    if method == "custom_http":
        if not base_url:
            raise ValueError("Custom HTTP endpoint URL is required.")
        if api_key and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {api_key}"
        verb = str(cv.get("http_method") or "POST").strip().upper()
        if verb not in {"GET", "POST", "PUT"}:
            verb = "POST"
        url = (
            base_url
            .replace("{text}", urllib.parse.quote_plus(text))
            .replace("{voice}", urllib.parse.quote_plus(voice_id))
            .replace("{model}", urllib.parse.quote_plus(model))
        )
        body_tpl = str(cv.get("body_template") or "").strip()
        json_payload = None
        if verb != "GET":
            mapping = {"text": text, "voice": voice_id, "model": model}
            if body_tpl:
                parsed = json.loads(body_tpl)
                json_payload = _substitute_json_placeholders(parsed, mapping)
            else:
                json_payload = {"text": text, "voice": voice_id, "model": model}
            headers.setdefault("Content-Type", "application/json")
        with httpx.Client(timeout=28.0, follow_redirects=True) as client:
            resp = client.request(verb, url, headers=headers, json=json_payload)
            if resp.status_code != 200:
                raise RuntimeError(f"Custom HTTP TTS {resp.status_code}: {resp.text[:200]}")
            return _decode_audio_bytes(resp.content, resp.headers.get("content-type", ""))

    if method == "local_cmd":
        cmd_tpl = str(cv.get("command_template") or "").strip()
        if not cmd_tpl:
            raise ValueError("Local CLI command template is required (use {text} and {output}).")
        model_path = str(cv.get("model_path") or "").strip()
        fd, tmp_wav = tempfile.mkstemp(prefix="lumas_tts_", suffix=".wav")
        os.close(fd)
        try:
            argv = _resolve_cmd_argv(cmd_tpl, text, tmp_wav, model_path=model_path, voice_name=voice_id)
            if not argv:
                raise ValueError("Command template resolved to empty arguments.")
            # If template omits {output}, pipe text via stdin only when {text} wasn't used
            stdin_data = None
            if "{text}" not in cmd_tpl:
                stdin_data = text.encode("utf-8")
            proc = subprocess.run(
                argv,
                input=stdin_data,
                capture_output=True,
                timeout=35,
                shell=False,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            if proc.returncode != 0:
                err_txt = (proc.stderr or proc.stdout or b"").decode("utf-8", errors="ignore").strip()
                raise RuntimeError(f"Local CLI exited {proc.returncode}: {err_txt[:180]}")
            out_bytes = Path(tmp_wav).read_bytes() if Path(tmp_wav).exists() else b""
            if not out_bytes:
                raise RuntimeError("Local CLI finished but wrote no audio to {output}.")
            return _decode_audio_bytes(out_bytes, "")
        finally:
            try:
                Path(tmp_wav).unlink(missing_ok=True)
            except Exception:
                pass

    raise ValueError(f"Unsupported custom voice method: '{method}'.")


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
        if str(voice or "").startswith(CUSTOM_VOICE_PREFIX):
            # Never burn paid custom TTS API credits (ElevenLabs/OpenAI/Gemini) during silent startup
            return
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
        custom_voice: Optional[Dict[str, Any]] = None,
        timeout_s: float = 7.0,
        max_retries: int = 2,
    ) -> Tuple[Optional[np.ndarray], Optional[str]]:
        if self._is_cancelled(seq):
            return None, None

        # Route custom voice models (OpenAI, ElevenLabs, Gemini, HTTP, Local CLI, or custom Edge ID)
        if custom_voice is not None:
            method = str(custom_voice.get("method") or "edge_neural").strip().lower()
            if method == "edge_neural":
                edge_vid = str(custom_voice.get("voice_id") or "").strip()
                if not edge_vid:
                    return None, "Custom Edge voice ID is empty."
                voice = edge_vid
            else:
                ckey = (
                    f"custom:{custom_voice.get('id', 'draft')}:{method}:{custom_voice.get('voice_id', '')}:{custom_voice.get('model', '')}",
                    rate,
                    pitch,
                    chunk_text,
                )
                cached_cv = self._cache_get(ckey)
                if cached_cv is not None:
                    return cached_cv, None
                try:
                    pcm = _synth_custom_voice_pcm(custom_voice, chunk_text, rate_override=rate)
                    if self._is_cancelled(seq):
                        return None, None
                    if pcm.size == 0:
                        return None, f"Custom voice '{custom_voice.get('name', 'Custom')}' returned empty audio."
                    if len(chunk_text) <= 180 and custom_voice.get("id"):
                        self._cache_put(ckey, pcm)
                    return pcm, None
                except Exception as exc:
                    err_msg = f"Custom voice '{custom_voice.get('name', 'Custom')}' failed: {exc}"
                    log.warning(err_msg)
                    if not allow_fallback:
                        return None, err_msg
                    # On live reply errors, fall back cleanly to default Edge voice so Lumas never stays mute
                    voice = URDU_VOICE_ID if (reply_language or "").lower() == "urdu" else MULTILINGUAL_PRIMARY_ID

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
            max_tries = max(1, int(max_retries)) if v == chosen_voice else 1
            for attempt in range(max_tries):
                if self._is_cancelled(seq):
                    return None, None
                fut = self._async_loop.submit(self._synth_mp3_coro(chunk_text, v, rate, pitch, seq=seq))
                self._track_future(fut)
                try:
                    mp3_bytes = fut.result(timeout=timeout_s)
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
                except concurrent.futures.TimeoutError:
                    fut.cancel()
                    last_err = f"Voice '{v}' timed out after {timeout_s:.0f}s."
                    log.warning("TTS voice %s timed out (try %d/%d, %.0fs) for (%s)", v, attempt + 1, max_tries, timeout_s, chunk_text[:30])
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
        custom_voice_override: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Synthesize & play immediately, cancelling any older speech/preview cleanly."""
        spoken = _sanitize_for_natural_speech(text)
        if not spoken:
            return

        seq = self._new_session()
        voice = voice_override or self.config.voice
        rate = rate_override if rate_override is not None else self.config.voice_rate
        pitch = pitch_override if pitch_override is not None else self.config.voice_pitch

        custom_voice = custom_voice_override
        if custom_voice is None and str(voice).startswith(CUSTOM_VOICE_PREFIX):
            custom_voice = get_custom_voice_by_id(self.config, voice)
            if custom_voice is None:
                msg = f"Custom voice '{voice}' not found. Open Settings -> Voice & Preview."
                log.warning(msg)
                if on_error:
                    on_error(msg)
                return

        auto_route = bool(getattr(self.config, "auto_route_indic_voice", True)) and allow_fallback
        reply_language = str(getattr(self.config, "reply_language", "") or "")
        if custom_voice is not None:
            m = str(custom_voice.get("method") or "edge_neural").lower()
            effective_voice = str(custom_voice.get("voice_id") or "") if m == "edge_neural" else f"custom:{custom_voice.get('id', 'draft')}:{m}"
            log.info(
                "Speaking [seq=%d, custom=%s, method=%s, lang=%s, fallback=%s]: %s",
                seq, custom_voice.get("name", "Custom"), m, reply_language or "auto", allow_fallback, spoken[:80],
            )
            cached_exact = None
        else:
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
                reply_language=reply_language, custom_voice=custom_voice,
            )
            if self._is_cancelled(seq):
                return
            if pcm is None:
                if err and on_error:
                    on_error(err)
                return
            self._play_single_pcm_when_ready(pcm, seq, pause_ms)
            return

        # Sliding-window prefetch (3 concurrent chunks): chunk 0 speaks the instant it arrives,
        # never blocks exiting on stuck threads, and never crashes on TimeoutError.
        window = 3
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=window)
        pending: Dict[int, concurrent.futures.Future] = {}
        total = len(chunks)
        next_submit = 0

        def _submit_up_to(limit_idx: int) -> None:
            nonlocal next_submit
            while next_submit < min(total, limit_idx) and not self._is_cancelled(seq):
                c_txt, _pm = chunks[next_submit]
                pending[next_submit] = pool.submit(
                    self._fetch_chunk_pcm, c_txt, voice, rate, pitch, seq,
                    allow_fallback, auto_route, reply_language, custom_voice, 7.0, 2,
                )
                next_submit += 1

        try:
            _submit_up_to(window)
            first_pcm: Optional[np.ndarray] = None
            first_err: Optional[str] = None
            try:
                first_pcm, first_err = pending.pop(0).result(timeout=15.0)
            except concurrent.futures.CancelledError:
                return
            except Exception as exc:
                first_pcm, first_err = None, f"TTS timeout: {exc}"
                log.warning("First chunk timed out/failed: %s", first_err)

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
                    for idx, (_c_txt, pause_ms) in enumerate(chunks):
                        if self._is_cancelled(seq):
                            break
                        _submit_up_to(idx + window)
                        if idx == 0:
                            pcm, err = first_pcm, first_err
                        else:
                            fut = pending.pop(idx, None)
                            if fut is None:
                                continue
                            try:
                                pcm, err = fut.result(timeout=15.0)
                            except concurrent.futures.CancelledError:
                                break
                            except Exception as exc:
                                pcm, err = None, f"TTS timeout: {exc}"
                                log.warning("Chunk %d skipped after timeout: %s", idx, exc)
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
        finally:
            # Never wait=True on stuck network sockets — cancel pending futures and return immediately!
            for f in pending.values():
                f.cancel()
            pool.shutdown(wait=False, cancel_futures=True)

    def audition_voices(
        self,
        entries: List[Tuple[str, Dict[str, str], str]],
        on_voice_start: Callable[[int, int, str, Dict[str, str]], None],
        on_voice_skip: Optional[Callable[[int, int, str, Dict[str, str], str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        """Fast gapless voice audition with 3-voice lookahead prefetch & strict per-voice skip timeout."""
        if not entries:
            return
        seq = self._new_session()
        total = len(entries)
        window = 3
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=window)
        pending: Dict[int, concurrent.futures.Future] = {}
        next_submit = 0

        def _cancelled() -> bool:
            return self._is_cancelled(seq) or (cancel_event is not None and cancel_event.is_set())

        def _prefetch_up_to(limit_idx: int) -> None:
            nonlocal next_submit
            while next_submit < min(total, limit_idx) and not _cancelled():
                _k, info, sample = entries[next_submit]
                spoken = _sanitize_for_natural_speech(sample)
                pending[next_submit] = pool.submit(
                    self._fetch_chunk_pcm,
                    spoken,
                    info["id"],
                    info.get("rate", "+0%"),
                    info.get("pitch", "+0Hz"),
                    seq,
                    False,   # allow_fallback=False -> ALWAYS exact voice
                    False,   # auto_route=False
                    "",
                    None,
                    6.0,     # tight 6s timeout so slow voices never stall the list
                    1,       # single try in batch audition -> skip cleanly if Edge drops it
                )
                next_submit += 1

        try:
            _prefetch_up_to(window)
            if not self._acquire_play_lock(seq):
                return
            try:
                self.is_speaking = True
                with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
                    for idx, (key, info, _sample) in enumerate(entries):
                        if _cancelled():
                            break
                        _prefetch_up_to(idx + 1 + window)
                        on_voice_start(idx + 1, total, key, info)
                        fut = pending.pop(idx, None)
                        if fut is None:
                            continue
                        try:
                            pcm, err = fut.result(timeout=7.0)
                        except concurrent.futures.CancelledError:
                            break
                        except Exception as exc:
                            pcm, err = None, f"Timed out ({exc or 'no response'})"
                        if _cancelled():
                            break
                        if pcm is None or pcm.size == 0:
                            log.warning("Audition skipped voice %d/%d (%s): %s", idx + 1, total, info.get("id"), err)
                            if on_voice_skip:
                                on_voice_skip(idx + 1, total, key, info, err or "Service busy")
                            continue
                        self._play_pcm_stream(stream, pcm, seq, SAMPLE_RATE)
                        self._play_pause_silence(stream, 200, seq, SAMPLE_RATE)
            finally:
                self._emit_level(0.0)
                if not self._is_cancelled(seq):
                    self.is_speaking = False
                self._play_lock.release()
        finally:
            for f in pending.values():
                f.cancel()
            pool.shutdown(wait=False, cancel_futures=True)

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
