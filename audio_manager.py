# -*- coding: utf-8 -*-
"""Low-latency Persona 3 Reload UI sound engine (RAM-PCM warm QAudioSink).

Modeled on Morgana Companion's warm push-mode `QAudioSink` architecture, optimized for
uncompressed WAV assets in `assets/audio/` (PyInstaller-safe via `app_paths.resource_path()`):
  * Decodes all 9 P3R UI cues (~365 KB) directly via Python's stdlib `wave` module in <20 ms
    (zero FFmpeg demuxer threads, zero 300 ms `QMediaPlayer` cold-start pauses).
  * Automatically adapts PCM format (Int16 / Float / Int32 / UInt8, mono/stereo, sample rate)
    to the active Windows/Linux audio device's preferred `QAudioFormat`.
  * Streams from RAM through 4 warm low-buffer (35 ms) push-mode `QAudioSink` channels that
    auto-stop after 3s of silence (0% CPU at rest, ~15-25 ms trigger latency).
  * Safely degrades to silent no-op in headless/offscreen or no-audio-device environments.
  * Users can replace any `.wav` file inside `assets/audio/` to customize sound effects.
"""
from __future__ import annotations

import logging
import os
import struct
import sys
import time
import wave
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer

import app_paths

log = logging.getLogger("velvet.audio")

AUDIO_DIR = app_paths.resource_path("assets/audio")

SFX_FILES: dict[str, str] = {
    "hover": "p3r_hover.wav",
    "select": "p3r_select.wav",
    "cancel": "p3r_cancel.wav",
    "open": "p3r_open.wav",
    "close": "p3r_close.wav",
    "pin": "p3r_pin.wav",
    "sync_done": "p3r_sync_done.wav",
    "notify": "p3r_notify.wav",
    "error": "p3r_error.wav",
}

_SFX_GAIN: dict[str, float] = {
    "hover": 0.46,
    "select": 0.72,
    "cancel": 0.68,
    "open": 0.80,
    "close": 0.72,
    "pin": 0.84,
    "sync_done": 0.88,
    "notify": 0.74,
    "error": 0.78,
}

# Micro-debounce ONLY on hover to prevent cursor-jitter buzz; clicks/dialogs never drop.
_SFX_COOLDOWN: dict[str, float] = {
    "hover": 0.028,
}


def _configure_linux_audio_backend() -> None:
    """Prevent Qt6 PipeWire segfault on Linux environments without PipeWire client.conf."""
    if not sys.platform.startswith("linux") or "QT_AUDIO_BACKEND" in os.environ:
        return
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    has_pw_conf = (
        Path("/usr/share/pipewire/client.conf").is_file()
        or Path("/etc/pipewire/client.conf").is_file()
    )
    has_pw_sock = (runtime / "pipewire-0").exists()
    if has_pw_conf and has_pw_sock:
        return
    if (runtime / "pulse" / "native").exists():
        os.environ["QT_AUDIO_BACKEND"] = "pulseaudio"
    else:
        os.environ["QT_AUDIO_BACKEND"] = "alsa"


_configure_linux_audio_backend()

try:
    from PyQt6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices

    _MULTIMEDIA_OK = True
except Exception as exc:  # pragma: no cover - optional runtime safeguard
    log.warning("QtMultimedia unavailable, UI audio disabled: %s", exc)
    QAudio = QAudioFormat = QAudioSink = QMediaDevices = None
    _MULTIMEDIA_OK = False


def resolve_audio(filename: str) -> Path | None:
    path = AUDIO_DIR / filename
    return path if path.is_file() else None


def _read_wav_stereo_f32(path: Path) -> tuple[int, list[float], list[float]] | None:
    """Load an uncompressed 8/16-bit mono/stereo WAV file into normalized float stereo channels."""
    try:
        with wave.open(str(path), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            if ch not in (1, 2) or sw not in (1, 2) or sr <= 0 or n_frames <= 0:
                return None
            # Guard against unexpectedly huge user drop-in files (> 6 seconds of UI SFX)
            n_frames = min(n_frames, sr * 6)
            raw = wf.readframes(n_frames)
    except (OSError, wave.Error) as exc:
        log.debug("Failed to read WAV %s: %s", path.name, exc)
        return None

    left: list[float] = []
    right: list[float] = []
    if sw == 2:
        total = len(raw) // 2
        vals = struct.unpack(f"<{total}h", raw[: total * 2])
        inv = 1.0 / 32768.0
        if ch == 2:
            left = [vals[i] * inv for i in range(0, total - 1, 2)]
            right = [vals[i + 1] * inv for i in range(0, total - 1, 2)]
        else:
            left = [v * inv for v in vals]
            right = list(left)
    else:
        inv = 1.0 / 128.0
        if ch == 2:
            n = len(raw) - (len(raw) % 2)
            left = [(raw[i] - 128) * inv for i in range(0, n, 2)]
            right = [(raw[i + 1] - 128) * inv for i in range(0, n, 2)]
        else:
            left = [(b - 128) * inv for b in raw]
            right = list(left)
    return sr, left, right


def _resample_linear(samples: list[float], src_sr: int, dst_sr: int) -> list[float]:
    if src_sr == dst_sr or not samples:
        return samples
    ratio = src_sr / float(dst_sr)
    dst_len = max(1, int(round(len(samples) * dst_sr / float(src_sr))))
    last = len(samples) - 1
    out = [0.0] * dst_len
    for i in range(dst_len):
        pos = i * ratio
        idx = int(pos)
        if idx >= last:
            out[i] = samples[last]
        else:
            frac = pos - idx
            out[i] = samples[idx] + (samples[idx + 1] - samples[idx]) * frac
    return out


def _encode_pcm_for_format(path: Path, fmt) -> bytes:
    """Read WAV and pack PCM bytes matching `QAudioFormat` (`fmt`)."""
    loaded = _read_wav_stereo_f32(path)
    if loaded is None:
        return b""
    src_sr, left, right = loaded
    dst_sr = int(fmt.sampleRate()) if fmt is not None else src_sr
    dst_ch = int(fmt.channelCount()) if fmt is not None else 2
    sfmt = fmt.sampleFormat() if fmt is not None else None

    if dst_sr != src_sr and dst_sr > 0:
        left = _resample_linear(left, src_sr, dst_sr)
        right = _resample_linear(right, src_sr, dst_sr)

    n = min(len(left), len(right))
    if dst_ch == 1:
        interleaved = [(left[i] + right[i]) * 0.5 for i in range(n)]
    elif dst_ch == 2:
        interleaved = [0.0] * (n * 2)
        interleaved[0::2] = left[:n]
        interleaved[1::2] = right[:n]
    else:
        interleaved = [0.0] * (n * dst_ch)
        for i in range(n):
            base = i * dst_ch
            interleaved[base] = left[i]
            interleaved[base + 1] = right[i]

    if _MULTIMEDIA_OK and sfmt == QAudioFormat.SampleFormat.Float:
        return struct.pack(f"<{len(interleaved)}f", *(max(-1.0, min(1.0, x)) for x in interleaved))
    if _MULTIMEDIA_OK and sfmt == QAudioFormat.SampleFormat.Int32:
        return struct.pack(
            f"<{len(interleaved)}i",
            *(max(-2147483647, min(2147483647, int(round(x * 2147483647.0)))) for x in interleaved),
        )
    if _MULTIMEDIA_OK and sfmt == QAudioFormat.SampleFormat.UInt8:
        return bytes(max(0, min(255, int(round(x * 127.0 + 128.0)))) for x in interleaved)
    return struct.pack(
        f"<{len(interleaved)}h",
        *(max(-32767, min(32767, int(round(x * 32767.0)))) for x in interleaved),
    )


def _default_fallback_format():
    fmt = QAudioFormat()
    fmt.setSampleRate(48000)
    fmt.setChannelCount(2)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    return fmt


def _pick_output_format(device):
    """Choose a device-native `QAudioFormat` guaranteed supported by `device`."""
    if device is None or device.isNull():
        return _default_fallback_format()
    preferred_wav = _default_fallback_format()
    if device.isFormatSupported(preferred_wav):
        return preferred_wav
    pref = device.preferredFormat()
    if not pref.isValid() or pref.sampleFormat() == QAudioFormat.SampleFormat.Unknown:
        return preferred_wav
    if pref.channelCount() > 2:
        stereo = QAudioFormat(pref)
        stereo.setChannelCount(2)
        if device.isFormatSupported(stereo):
            return stereo
    return pref


class _WarmPcmChannel(QObject):
    """Push-mode RAM PCM channel using a low-buffer `QAudioSink` that auto-idles after 3s."""

    BUFFER_US = 35_000       # 35 ms hardware ring buffer -> snappy UI responsiveness
    PUMP_MS = 12             # feed every 12 ms while playing / warm
    WARM_KEEPALIVE_S = 3.0   # drop to 0% CPU after 3s of silence

    def __init__(self, device, fmt, parent=None) -> None:
        super().__init__(parent)
        self._device = device
        self._fmt = fmt
        self._frame_bytes = max(1, fmt.bytesPerFrame())
        self._silence_byte = (
            b"\x80" if fmt.sampleFormat() == QAudioFormat.SampleFormat.UInt8 else b"\x00"
        )
        self._sink = None
        self._io = None
        self._pcm: bytes = b""
        self._pos: int = 0
        self._idle_since: float | None = None
        self._last_play_t: float = 0.0
        self._gain_mult: float = 1.0
        self._master_vol: float = 0.75

        self._pump_timer = QTimer(self)
        self._pump_timer.setInterval(self.PUMP_MS)
        self._pump_timer.timeout.connect(self._pump)

        if device is not None and not device.isNull():
            try:
                sink = QAudioSink(device, fmt, self)
                buf_sz = max(self._frame_bytes * 64, fmt.bytesForDuration(self.BUFFER_US))
                buf_sz -= buf_sz % self._frame_bytes
                sink.setBufferSize(buf_sz)
                self._sink = sink
            except Exception as exc:
                log.debug("Failed to create QAudioSink: %s", exc)
                self._sink = None

    @property
    def is_playing_audio(self) -> bool:
        return self._io is not None and self._pos < len(self._pcm)

    @property
    def is_warm_idle(self) -> bool:
        return self._io is not None and self._pos >= len(self._pcm)

    @property
    def is_stopped(self) -> bool:
        return self._io is None

    @property
    def last_play_t(self) -> float:
        return self._last_play_t

    def apply_master_volume(self, master: float) -> None:
        self._master_vol = max(0.0, min(1.0, float(master)))
        if self._sink is not None:
            self._sink.setVolume(max(0.0, min(1.0, self._master_vol * self._gain_mult)))

    def play(self, pcm: bytes, master_vol: float, gain_mult: float = 1.0) -> None:
        if not pcm:
            return
        self._pcm = pcm
        self._pos = 0
        self._idle_since = None
        self._last_play_t = time.monotonic()
        self._gain_mult = gain_mult
        self._master_vol = master_vol
        if self._sink is None:
            return
        try:
            self._sink.setVolume(max(0.0, min(1.0, master_vol * gain_mult)))
            if self._io is None or self._sink.state() == QAudio.State.StoppedState:
                self._io = self._sink.start()
            self._pump()
            if not self._pump_timer.isActive():
                self._pump_timer.start()
        except Exception as exc:
            log.debug("QAudioSink play failed: %s", exc)

    def stop(self) -> None:
        self._pump_timer.stop()
        self._pcm = b""
        self._pos = 0
        self._idle_since = None
        self._io = None
        if self._sink is not None:
            try:
                self._sink.stop()
            except Exception:
                pass

    def _pump(self) -> None:
        if self._sink is None or self._io is None:
            self._pump_timer.stop()
            return
        free = self._sink.bytesFree()
        free -= free % self._frame_bytes
        if free <= 0:
            return

        total = len(self._pcm)
        if self._pos < total:
            end = min(total, self._pos + free)
            written = self._io.write(self._pcm[self._pos:end])
            if written > 0:
                self._pos += written
            rem_free = free - max(0, written)
            rem_free -= rem_free % self._frame_bytes
            if self._pos >= total and rem_free > 0:
                self._io.write(self._silence_byte * rem_free)
            if self._pos >= total:
                self._idle_since = time.monotonic()
        else:
            now = time.monotonic()
            if self._idle_since is None:
                self._idle_since = now
            if now - self._idle_since >= self.WARM_KEEPALIVE_S:
                self.stop()
                return
            self._io.write(self._silence_byte * free)


class VelvetAudioManager(QObject):
    """Manages Persona 3 Reload UI sound effects with instant RAM-PCM playback."""

    def __init__(self, parent=None, enabled: bool = True, volume_pct: int = 75) -> None:
        super().__init__(parent)
        self._enabled = bool(enabled)
        self._volume = max(0, min(100, int(volume_pct))) / 100.0
        self._device = None
        self._fmt = None
        self._devices_watcher = None
        self._pcm: dict[str, bytes] = {}
        self._pool: list[_WarmPcmChannel] = []
        self._last_t: dict[str, float] = {}
        self._ready = False
        self._init_engine()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def volume_pct(self) -> int:
        return int(round(self._volume * 100))

    @property
    def loaded_keys(self) -> list[str]:
        return sorted(self._pcm.keys())

    def _is_offscreen(self) -> bool:
        return os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"

    def _init_engine(self) -> None:
        if not AUDIO_DIR.is_dir():
            return
        if not _MULTIMEDIA_OK or self._is_offscreen():
            # Still pre-load PCM bytes in Int16 format so tests can verify assets safely
            self._load_all_wavs(None)
            return
        try:
            self._devices_watcher = QMediaDevices(self)
            self._devices_watcher.audioOutputsChanged.connect(self._on_devices_changed)
            self._device = QMediaDevices.defaultAudioOutput()
            if self._device is None or self._device.isNull():
                self._load_all_wavs(None)
                return
            self._fmt = _pick_output_format(self._device)
            self._rebuild_channels()
            self._load_all_wavs(self._fmt)
            self._ready = True
        except Exception as exc:
            log.warning("Audio engine init fallback to silent mode: %s", exc)
            self._ready = False

    def _rebuild_channels(self) -> None:
        for ch in self._pool:
            ch.stop()
            ch.deleteLater()
        if self._device is None or self._device.isNull() or self._fmt is None:
            self._pool = []
            return
        self._pool = [_WarmPcmChannel(self._device, self._fmt, self) for _ in range(4)]
        for ch in self._pool:
            ch.apply_master_volume(self._volume)

    def _load_all_wavs(self, fmt) -> None:
        self._pcm.clear()
        for key, fname in SFX_FILES.items():
            path = resolve_audio(fname)
            if path is None:
                continue
            data = _encode_pcm_for_format(path, fmt)
            if data:
                self._pcm[key] = data

    def _on_devices_changed(self) -> None:
        if not _MULTIMEDIA_OK or self._is_offscreen():
            return
        try:
            new_dev = QMediaDevices.defaultAudioOutput()
            if new_dev is None or new_dev.isNull():
                self._device = None
                self._rebuild_channels()
                self._ready = False
                return
            new_fmt = _pick_output_format(new_dev)
            fmt_changed = self._fmt is None or new_fmt != self._fmt
            self._device = new_dev
            self._fmt = new_fmt
            self._rebuild_channels()
            if fmt_changed:
                self._load_all_wavs(self._fmt)
            self._ready = True
        except Exception as exc:
            log.debug("Audio output refresh failed: %s", exc)

    def _pick_channel(self) -> _WarmPcmChannel | None:
        if not self._pool:
            return None
        for ch in self._pool:
            if ch.is_warm_idle:
                return ch
        for ch in self._pool:
            if ch.is_stopped:
                return ch
        return min(self._pool, key=lambda c: c.last_play_t)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            for ch in self._pool:
                ch.stop()

    def set_volume_pct(self, pct: int) -> None:
        self._volume = max(0, min(100, int(pct))) / 100.0
        for ch in self._pool:
            ch.apply_master_volume(self._volume)

    def play(self, key: str) -> bool:
        if not self._enabled or self._volume <= 0.0:
            return False
        pcm = self._pcm.get(key)
        if not pcm:
            return False
        now = time.monotonic()
        cd = _SFX_COOLDOWN.get(key, 0.0)
        if cd > 0.0 and (now - self._last_t.get(key, 0.0)) < cd:
            return False
        self._last_t[key] = now
        if not self._ready:
            return False
        ch = self._pick_channel()
        if ch is None:
            return False
        ch.play(pcm, self._volume, _SFX_GAIN.get(key, 0.75))
        return True

    def shutdown(self) -> None:
        if self._devices_watcher is not None:
            try:
                self._devices_watcher.audioOutputsChanged.disconnect(self._on_devices_changed)
            except Exception:
                pass
            self._devices_watcher.deleteLater()
            self._devices_watcher = None
        for ch in self._pool:
            ch.stop()
            ch.deleteLater()
        self._pool.clear()
        self._ready = False


# ---------------------------------------------------------------------------
# Process-wide singleton helpers for widgets & dialogs
# ---------------------------------------------------------------------------
_MANAGER: VelvetAudioManager | None = None


def init_audio(parent=None, enabled: bool = True, volume_pct: int = 75) -> VelvetAudioManager:
    global _MANAGER
    if _MANAGER is not None:
        _MANAGER.shutdown()
    _MANAGER = VelvetAudioManager(parent=parent, enabled=enabled, volume_pct=volume_pct)
    return _MANAGER


def get_audio_manager() -> VelvetAudioManager | None:
    return _MANAGER


def play_sfx(key: str) -> bool:
    if _MANAGER is None:
        return False
    return _MANAGER.play(key)


def set_sound_enabled(enabled: bool) -> None:
    if _MANAGER is not None:
        _MANAGER.set_enabled(enabled)


def set_sfx_volume(pct: int) -> None:
    if _MANAGER is not None:
        _MANAGER.set_volume_pct(pct)


def is_sound_enabled() -> bool:
    return bool(_MANAGER.enabled) if _MANAGER is not None else False


def get_sfx_volume() -> int:
    return _MANAGER.volume_pct if _MANAGER is not None else 75


def shutdown_audio() -> None:
    global _MANAGER
    if _MANAGER is not None:
        _MANAGER.shutdown()
        _MANAGER = None
