"""Shazam-powered music recognition for Lumas (mirrors d0x-dev/AirBeats Shazam engine).

Captures 16kHz mono audio (prefers Stereo Mix if internal music is playing loudly,
otherwise uses the microphone) and identifies the track via shazamio-core fingerprinting.
"""

from __future__ import annotations

import asyncio
import io
import logging
import threading
import wave
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

import numpy as np
import sounddevice as sd
from shazamio import Shazam

log = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000


@dataclass
class RecognitionResult:
    success: bool
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    release_year: Optional[str] = None
    genre: Optional[str] = None
    label: Optional[str] = None
    isrc: Optional[str] = None
    shazam_url: Optional[str] = None
    cover_art_url: Optional[str] = None
    lyrics_preview: Optional[str] = None
    source: str = "microphone"
    raw: Dict[str, Any] = field(default_factory=dict)

    def format_card(self) -> str:
        if not self.success or not self.title:
            return "I couldn't recognize the song. Try turning the volume up or moving closer to the speaker."
        lines = [f"🎵 {self.title}"]
        if self.artist:
            lines.append(f"Artist: {self.artist}")
        details = []
        if self.album:
            details.append(f"Album: {self.album}")
        if self.release_year:
            details.append(f"Released: {self.release_year}")
        if self.genre:
            details.append(f"Genre: {self.genre}")
        if details:
            lines.append(" • ".join(details))
        if self.label:
            lines.append(f"Label: {self.label}")
        if self.isrc:
            lines.append(f"ISRC: {self.isrc}")
        if self.lyrics_preview:
            lines.append(f"Lyrics: \"{self.lyrics_preview}\"")
        if self.shazam_url:
            lines.append(f"Shazam: {self.shazam_url}")
        return "\n".join(lines)

    def format_spoken(self) -> str:
        if not self.success or not self.title:
            return "I couldn't recognize that song. Try playing it a bit louder and ask me again."
        parts = [f"That's {self.title}"]
        if self.artist:
            parts.append(f"by {self.artist}")
        sentence = " ".join(parts) + "."
        extras = []
        if self.album:
            extras.append(f"from the album {self.album}")
        if self.release_year:
            extras.append(f"released in {self.release_year}")
        if extras:
            sentence += " It's " + ", ".join(extras) + "."
        if self.genre:
            sentence += f" Genre is {self.genre}."
        return sentence


def list_input_devices() -> list[tuple[int, str]]:
    """Return available audio input devices as (index, name)."""
    out: list[tuple[int, str]] = []
    try:
        for idx, d in enumerate(sd.query_devices()):
            if d.get("max_input_channels", 0) > 0:
                out.append((idx, str(d.get("name", f"Device {idx}"))))
    except Exception:
        pass
    return out


def _find_stereo_mix_index() -> Optional[int]:
    """Find Windows 'Stereo Mix' input device if available for crisp direct audio capture."""
    try:
        devices = sd.query_devices()
        for idx, d in enumerate(devices):
            if d.get("max_input_channels", 0) > 0 and "stereo mix" in str(d.get("name", "")).lower():
                return idx
    except Exception:
        pass
    return None


def _pcm_to_wav_bytes(pcm_float: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE) -> bytes:
    clipped = np.clip(pcm_float, -1.0, 1.0)
    int16 = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16.tobytes())
    return buf.getvalue()


def _record_device_pcm(
    device_index: Optional[int],
    duration_s: float,
    sample_rate: int = TARGET_SAMPLE_RATE,
    on_level: Optional[Callable[[float], None]] = None,
    stop_event: Optional[threading.Event] = None,
) -> np.ndarray:
    block_size = int(sample_rate * 0.05)  # 50ms chunks for responsive pulsing & cancel
    total_blocks = max(1, int(duration_s / 0.05))
    chunks: list[np.ndarray] = []

    with sd.InputStream(
        device=device_index,
        samplerate=sample_rate,
        channels=1,
        dtype="float32",
        blocksize=block_size,
    ) as stream:
        for _ in range(total_blocks):
            if stop_event is not None and stop_event.is_set():
                break
            data, _ = stream.read(block_size)
            mono = data[:, 0].copy()
            chunks.append(mono)
            if on_level:
                rms = float(np.sqrt(np.mean(np.square(mono)) + 1e-12))
                on_level(min(1.0, rms * 18.0))
    if on_level:
        on_level(0.0)
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks)


def _resolve_preferred_device(device_pref: str) -> Optional[int]:
    pref = (device_pref or "auto").strip()
    if not pref or pref.lower() == "auto":
        return None
    if pref.isdigit():
        return int(pref)
    low = pref.lower()
    for idx, name in list_input_devices():
        if low in name.lower():
            return idx
    return None


def _record_best_audio(
    duration_s: float,
    on_level: Optional[Callable[[float], None]] = None,
    stop_event: Optional[threading.Event] = None,
    device_preference: str = "auto",
) -> tuple[np.ndarray, str]:
    """Capture from preferred device, or Stereo Mix + mic simultaneously in auto mode."""
    forced_idx = _resolve_preferred_device(device_preference)
    if forced_idx is not None:
        pcm = _record_device_pcm(forced_idx, duration_s, TARGET_SAMPLE_RATE, on_level, stop_event)
        label = next((n for i, n in list_input_devices() if i == forced_idx), f"device #{forced_idx}")
        return pcm, label

    stereo_idx = _find_stereo_mix_index()
    if stereo_idx is None:
        pcm = _record_device_pcm(None, duration_s, TARGET_SAMPLE_RATE, on_level, stop_event)
        return pcm, "microphone"

    stereo_res: Dict[str, np.ndarray] = {}

    def _cap_stereo() -> None:
        try:
            stereo_res["pcm"] = _record_device_pcm(stereo_idx, duration_s, TARGET_SAMPLE_RATE, None, stop_event)
        except Exception as exc:
            log.debug("Stereo Mix capture skipped: %s", exc)

    t = threading.Thread(target=_cap_stereo, daemon=True)
    t.start()
    mic_pcm = _record_device_pcm(None, duration_s, TARGET_SAMPLE_RATE, on_level, stop_event)
    t.join(timeout=1.5)

    st_pcm = stereo_res.get("pcm")
    if st_pcm is not None and st_pcm.size > 0:
        st_rms = float(np.sqrt(np.mean(np.square(st_pcm)) + 1e-12))
        mic_rms = float(np.sqrt(np.mean(np.square(mic_pcm)) + 1e-12)) if mic_pcm.size > 0 else 0.0
        # Stereo Mix is crystal-clear with zero room noise when system audio is playing!
        if st_rms >= 0.004 and st_rms >= mic_rms * 0.5:
            log.info("Using Stereo Mix audio (rms=%.4f vs mic=%.4f)", st_rms, mic_rms)
            return st_pcm, "system audio (Stereo Mix)"
        log.info("Using microphone audio (mic rms=%.4f vs stereo=%.4f)", mic_rms, st_rms)
    return mic_pcm, "microphone"


def _parse_shazam_response(data: Dict[str, Any], source: str) -> RecognitionResult:
    track = data.get("track")
    if not isinstance(track, dict) or not track.get("title"):
        return RecognitionResult(success=False, source=source, raw=data)

    title = str(track.get("title", "")).strip() or None
    artist = str(track.get("subtitle", "")).strip() or None
    genre = (track.get("genres") or {}).get("primary") or None
    shazam_url = track.get("url") or None
    isrc = track.get("isrc") or None

    images = track.get("images") or {}
    cover_art = images.get("coverarthq") or images.get("coverart") or None

    album: Optional[str] = None
    release_year: Optional[str] = None
    label: Optional[str] = None
    lyrics_preview: Optional[str] = None

    for section in track.get("sections") or []:
        if not isinstance(section, dict):
            continue
        stype = str(section.get("type", "")).upper()
        if stype == "SONG":
            for item in section.get("metadata") or []:
                if not isinstance(item, dict):
                    continue
                mt = str(item.get("title", "")).lower()
                mx = str(item.get("text", "")).strip()
                if not mx:
                    continue
                if mt == "album":
                    album = mx
                elif mt == "released":
                    release_year = mx
                elif mt == "label":
                    label = mx
        elif stype == "LYRICS" and lyrics_preview is None:
            lines = [str(l).strip() for l in (section.get("text") or []) if str(l).strip()]
            if lines:
                lyrics_preview = " / ".join(lines[:3])

    return RecognitionResult(
        success=True,
        title=title,
        artist=artist,
        album=album,
        release_year=release_year,
        genre=genre,
        label=label,
        isrc=isrc,
        shazam_url=shazam_url,
        cover_art_url=cover_art,
        lyrics_preview=lyrics_preview,
        source=source,
        raw=data,
    )


async def _recognize_wav_async(wav_bytes: bytes) -> Dict[str, Any]:
    shazam = Shazam()
    try:
        return await shazam.recognize(wav_bytes)
    finally:
        try:
            await shazam.close()
        except Exception:
            pass


def recognize_song_live(
    on_status: Optional[Callable[[str], None]] = None,
    on_level: Optional[Callable[[float], None]] = None,
    stop_event: Optional[threading.Event] = None,
    device_preference: str = "auto",
    first_duration_s: float = 5.5,
) -> RecognitionResult:
    """Progressive Shazam capture: tries first_duration_s, then extends to 7.0s (AirBeats optimal window)."""
    d1 = max(3.5, min(12.0, float(first_duration_s)))
    attempts = [(d1, "Listening to the song..."), (7.0, "Still listening closely...")]
    last_source = "microphone"

    for idx, (dur_s, status_msg) in enumerate(attempts, start=1):
        if stop_event is not None and stop_event.is_set():
            return RecognitionResult(success=False, source=last_source)
        if on_status:
            on_status(status_msg)

        pcm, source = _record_best_audio(
            dur_s, on_level=on_level, stop_event=stop_event, device_preference=device_preference
        )
        last_source = source
        if stop_event is not None and stop_event.is_set():
            return RecognitionResult(success=False, source=last_source)
        if pcm.size < TARGET_SAMPLE_RATE:  # < 1s captured
            continue

        # Normalize quiet mic captures gently for better Shazam fingerprint peaks
        peak = float(np.max(np.abs(pcm)))
        if peak > 0.0015 and peak < 0.45:
            pcm = np.clip(pcm * min(14.0, 0.75 / peak), -1.0, 1.0)

        wav_bytes = _pcm_to_wav_bytes(pcm, TARGET_SAMPLE_RATE)
        if on_status:
            on_status("Identifying with Shazam...")

        try:
            raw = asyncio.run(_recognize_wav_async(wav_bytes))
        except Exception as exc:
            log.exception("Shazam recognition error (attempt %d): %s", idx, exc)
            continue

        result = _parse_shazam_response(raw, source)
        if result.success:
            log.info("Shazam matched via %s: '%s' by '%s'", source, result.title, result.artist)
            return result

    return RecognitionResult(success=False, source=last_source)
