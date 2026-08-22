"""
Generadores de formas de onda para TX.

Cada modo es una clase pequeña con su propio estado (fase, posición de
barrido, etc.), en vez de un único método gigante con un `if/elif` por
modo y variables de fase compartidas y fáciles de mezclar entre modos
(como en la versión original). `WaveformGenerator` actúa de registro y
fachada: el motor solo necesita `set_mode()` y `generate(n)`.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field

import numpy as np
from scipy.signal import resample_poly


class Waveform(abc.ABC):
    """Una forma de onda sabe generar `n` muestras IQ complejas y reiniciar
    su fase al activarse (para no arrastrar estado de un modo a otro)."""

    def reset(self) -> None:
        pass

    @abc.abstractmethod
    def generate(self, n: int, amp: float) -> np.ndarray: ...


class OffWaveform(Waveform):
    def generate(self, n: int, amp: float) -> np.ndarray:
        return np.zeros(n, dtype=np.complex64)


class CarrierWaveform(Waveform):
    """Portadora pura (CW, "tecla abajo")."""

    def generate(self, n: int, amp: float) -> np.ndarray:
        return np.full(n, amp, dtype=np.complex64)


class ToneWaveform(Waveform):
    """Tono senoidal desplazado del centro."""

    def __init__(self, fs: int, freq_hz: float = 1000.0):
        self.fs = fs
        self.freq_hz = freq_hz
        self._phase = 0.0

    def reset(self) -> None:
        self._phase = 0.0

    def generate(self, n: int, amp: float) -> np.ndarray:
        k = np.arange(1, n + 1) / self.fs
        phase = self._phase + 2.0 * np.pi * self.freq_hz * k
        self._phase = float(phase[-1] % (2.0 * np.pi))
        return (amp * np.exp(1j * phase)).astype(np.complex64)


class TwoToneWaveform(Waveform):
    """Dos tonos simultáneos (prueba de intermodulación)."""

    def __init__(self, fs: int, freq1_hz: float = 1000.0, freq2_hz: float = 3000.0):
        self.fs = fs
        self.freq1_hz = freq1_hz
        self.freq2_hz = freq2_hz
        self._phase1 = 0.0
        self._phase2 = 0.0

    def reset(self) -> None:
        self._phase1 = 0.0
        self._phase2 = 0.0

    def generate(self, n: int, amp: float) -> np.ndarray:
        k = np.arange(1, n + 1) / self.fs
        p1 = self._phase1 + 2.0 * np.pi * self.freq1_hz * k
        p2 = self._phase2 + 2.0 * np.pi * self.freq2_hz * k
        self._phase1 = float(p1[-1] % (2.0 * np.pi))
        self._phase2 = float(p2[-1] % (2.0 * np.pi))
        iq = amp * 0.5 * (np.exp(1j * p1) + np.exp(1j * p2))
        return iq.astype(np.complex64)


class SweepWaveform(Waveform):
    """Barrido / chirp lineal de frecuencia entre `start_hz` y `stop_hz`."""

    def __init__(self, fs: int, start_hz: float = -200_000.0, stop_hz: float = 200_000.0,
                 sweep_time_s: float = 1.0):
        self.fs = fs
        self.start_hz = start_hz
        self.stop_hz = stop_hz
        self.sweep_time_s = sweep_time_s
        self._phase = 0.0
        self._pos = 0

    def reset(self) -> None:
        self._phase = 0.0
        self._pos = 0

    def generate(self, n: int, amp: float) -> np.ndarray:
        sweep_len = max(1, int(self.sweep_time_s * self.fs))
        pos = (self._pos + np.arange(n)) % sweep_len
        inst_f = self.start_hz + (self.stop_hz - self.start_hz) * (pos / sweep_len)
        phase = self._phase + 2.0 * np.pi * np.cumsum(inst_f) / self.fs
        self._phase = float(phase[-1] % (2.0 * np.pi))
        self._pos = int((self._pos + n) % sweep_len)
        return (amp * np.exp(1j * phase)).astype(np.complex64)


class NoiseWaveform(Waveform):
    """Ruido blanco de banda ancha."""

    def __init__(self):
        self._rng = np.random.default_rng()

    def generate(self, n: int, amp: float) -> np.ndarray:
        noise = (self._rng.standard_normal(n) + 1j * self._rng.standard_normal(n)) / np.sqrt(2.0)
        return (amp * noise).astype(np.complex64)


class _AudioSource:
    """Fuente de audio compartida por los modos fm_audio / am_audio: mantiene
    el buffer cargado y la posición de reproducción."""

    def __init__(self, audio_rate: int):
        self.audio_rate = audio_rate
        self.samples: np.ndarray = np.array([], dtype=np.float32)
        self.idx = 0
        self.paused = False
        self.volume = 1.0
        self.filename: str | None = None

    def load(self, samples: np.ndarray, filename: str) -> None:
        self.samples = samples
        self.idx = 0
        self.filename = filename
        self.paused = False

    def next_chunk(self, n: int) -> np.ndarray | None:
        if len(self.samples) == 0 or self.paused:
            return None
        if self.idx >= len(self.samples):
            self.idx = 0
        end = min(self.idx + n, len(self.samples))
        chunk = self.samples[self.idx:end] * self.volume
        self.idx = end
        if len(chunk) < n:
            chunk = np.pad(chunk, (0, n - len(chunk)))
        return np.clip(chunk, -1.0, 1.0)


class FMAudioWaveform(Waveform):
    def __init__(self, fs: int, audio_source: _AudioSource, deviation_hz: float = 75000.0):
        self.fs = fs
        self.audio_source = audio_source
        self.deviation_hz = deviation_hz
        self._fm_phase = 0.0

    def reset(self) -> None:
        self._fm_phase = 0.0

    def generate(self, n: int, amp: float) -> np.ndarray:
        chunk_audio = int(self.audio_source.audio_rate * 0.1)
        chunk = self.audio_source.next_chunk(chunk_audio)
        if chunk is None:
            return np.zeros(int(self.fs * 0.05), dtype=np.complex64)
        message = resample_poly(chunk, self.fs, self.audio_source.audio_rate)
        step = 2.0 * np.pi * self.deviation_hz / self.fs
        phase = self._fm_phase + np.cumsum(message * step)
        self._fm_phase = float(phase[-1] % (2.0 * np.pi))
        return (amp * np.exp(1j * phase)).astype(np.complex64)


class AMAudioWaveform(Waveform):
    def __init__(self, fs: int, audio_source: _AudioSource, mod_index: float = 0.7):
        self.fs = fs
        self.audio_source = audio_source
        self.mod_index = mod_index

    def generate(self, n: int, amp: float) -> np.ndarray:
        chunk_audio = int(self.audio_source.audio_rate * 0.1)
        chunk = self.audio_source.next_chunk(chunk_audio)
        if chunk is None:
            return np.zeros(int(self.fs * 0.05), dtype=np.complex64)
        message = resample_poly(chunk, self.fs, self.audio_source.audio_rate)
        env = np.clip(1.0 + self.mod_index * message, 0.0, 2.0)
        return (amp * 0.5 * env).astype(np.complex64)


class FMToneWaveform(Waveform):
    """FM de un tono senoidal generado internamente (sin archivo de audio)."""

    def __init__(self, fs: int, freq_hz: float = 1000.0, deviation_hz: float = 75000.0):
        self.fs = fs
        self.freq_hz = freq_hz
        self.deviation_hz = deviation_hz
        self._fm_phase = 0.0

    def reset(self) -> None:
        self._fm_phase = 0.0

    def generate(self, n: int, amp: float) -> np.ndarray:
        t = np.arange(n) / self.fs
        message = np.sin(2.0 * np.pi * self.freq_hz * t)
        step = 2.0 * np.pi * self.deviation_hz / self.fs
        phase = self._fm_phase + np.cumsum(message * step)
        self._fm_phase = float(phase[-1] % (2.0 * np.pi))
        return (amp * np.exp(1j * phase)).astype(np.complex64)


MODE_DESCRIPTIONS = {
    "fm_audio": "FM de un archivo de audio",
    "am_audio": "AM de un archivo de audio",
    "fm_tone": "FM de un tono senoidal interno",
    "carrier": "Portadora pura (CW, tecla abajo)",
    "tone": "Tono senoidal desplazado del centro",
    "two_tone": "Dos tonos (prueba de intermodulación)",
    "sweep": "Barrido / chirp lineal de frecuencia",
    "noise": "Ruido blanco de banda ancha",
    "off": "Silencio (ceros al TX)",
}


class WaveformGenerator:
    """Fachada: mantiene todos los modos instanciados (para no perder su
    estado al cambiar y volver a cambiar de modo) y delega en el activo."""

    def __init__(self, sample_rate: int, audio_rate: int):
        self.fs = sample_rate
        self.audio_source = _AudioSource(audio_rate)
        self.amplitude = 0.9
        self.mode_name = "fm_audio"

        self.modes: dict[str, Waveform] = {
            "off": OffWaveform(),
            "carrier": CarrierWaveform(),
            "tone": ToneWaveform(sample_rate),
            "two_tone": TwoToneWaveform(sample_rate),
            "sweep": SweepWaveform(sample_rate),
            "noise": NoiseWaveform(),
            "fm_audio": FMAudioWaveform(sample_rate, self.audio_source),
            "am_audio": AMAudioWaveform(sample_rate, self.audio_source),
            "fm_tone": FMToneWaveform(sample_rate),
        }

    @property
    def available_modes(self) -> list[str]:
        return list(self.modes.keys())

    def set_mode(self, name: str) -> None:
        if name not in self.modes:
            raise ValueError(f"Modo inválido. Usa uno de: {self.available_modes}")
        self.mode_name = name
        self.modes[name].reset()

    def configure(self, **kwargs) -> None:
        """Aplica parámetros a los modos que los soportan (ignora los que no aplican)."""
        tone = self.modes["tone"]
        two_tone = self.modes["two_tone"]
        sweep = self.modes["sweep"]
        fm_audio = self.modes["fm_audio"]
        am_audio = self.modes["am_audio"]
        fm_tone = self.modes["fm_tone"]

        if "amplitude" in kwargs:
            self.amplitude = float(np.clip(kwargs["amplitude"], 0.0, 1.0))
        if "tone_freq" in kwargs:
            tone.freq_hz = two_tone.freq1_hz = fm_tone.freq_hz = float(kwargs["tone_freq"])
        if "tone_freq2" in kwargs:
            two_tone.freq2_hz = float(kwargs["tone_freq2"])
        if "am_mod_index" in kwargs:
            am_audio.mod_index = float(np.clip(kwargs["am_mod_index"], 0.0, 1.0))
        if "sweep_start" in kwargs:
            sweep.start_hz = float(kwargs["sweep_start"])
        if "sweep_stop" in kwargs:
            sweep.stop_hz = float(kwargs["sweep_stop"])
        if "sweep_time" in kwargs:
            sweep.sweep_time_s = max(0.01, float(kwargs["sweep_time"]))
        if "fm_deviation" in kwargs:
            fm_audio.deviation_hz = fm_tone.deviation_hz = float(max(0.0, kwargs["fm_deviation"]))
        if "volume" in kwargs:
            self.audio_source.volume = max(0.0, float(kwargs["volume"]))

    def generate(self, n_synth: int, n_audio: int) -> np.ndarray:
        active = self.modes[self.mode_name]
        n = n_audio if isinstance(active, (FMAudioWaveform, AMAudioWaveform)) else n_synth
        return active.generate(n, self.amplitude)
