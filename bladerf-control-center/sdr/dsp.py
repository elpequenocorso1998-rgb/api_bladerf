"""
Procesado de señal: demodulación FM, filtros de audio y análisis espectral.

Separado del motor para poder testear cada pieza con arrays de numpy
sencillos, sin tocar hilos ni hardware.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, lfilter


class FMDemodulator:
    """Demodulador FM + de-énfasis + paso-bajo, con estado entre bloques
    (continuidad de fase y de los filtros IIR) para no producir clics
    entre llamadas consecutivas."""

    def __init__(self, audio_rate: int, decim_iq: int = 5, decim_audio: int = 4,
                 deemphasis_us: float = 50.0, lpf_cutoff_hz: float = 15000.0):
        self.audio_rate = audio_rate
        self.decim_iq = decim_iq
        self.decim_audio = decim_audio
        self._last_iq = 0j

        nyquist = audio_rate / 2.0
        self.b_lpf, self.a_lpf = butter(4, lpf_cutoff_hz / nyquist, btype="low")

        tau = deemphasis_us * 1e-6
        dt = 1.0 / audio_rate
        alpha = dt / (tau + dt)
        self.b_deemp = [alpha]
        self.a_deemp = [1.0, -(1.0 - alpha)]

        self._zi_lpf = np.zeros(max(len(self.b_lpf), len(self.a_lpf)) - 1)
        self._zi_deemp = np.zeros(max(len(self.b_deemp), len(self.a_deemp)) - 1)

    def process(self, iq: np.ndarray) -> np.ndarray:
        """Recibe un bloque IQ (a sample_rate) y devuelve audio demodulado
        (a audio_rate), listo para reproducir."""
        iq = iq - np.mean(iq)
        iq_dec = iq[:: self.decim_iq]

        delayed = np.insert(iq_dec[:-1], 0, self._last_iq)
        self._last_iq = iq_dec[-1] if len(iq_dec) else self._last_iq

        demod = np.angle(iq_dec * np.conj(delayed))
        audio_raw = demod[:: self.decim_audio]

        audio, self._zi_deemp = lfilter(self.b_deemp, self.a_deemp, audio_raw, zi=self._zi_deemp)
        audio, self._zi_lpf = lfilter(self.b_lpf, self.a_lpf, audio, zi=self._zi_lpf)

        audio = audio - np.mean(audio)
        return (audio * 5.0).astype(np.float32)


class AMDemodulator:
    """Demodulador AM por envolvente, con DC-block y paso-bajo."""

    def __init__(self, audio_rate: int, decim: int, lpf_cutoff_hz: float = 5000.0):
        self.decim = decim
        nyquist = audio_rate / 2.0
        self.b_lpf, self.a_lpf = butter(4, lpf_cutoff_hz / nyquist, btype="low")
        self._zi_lpf = np.zeros(max(len(self.b_lpf), len(self.a_lpf)) - 1)

    def process(self, iq: np.ndarray) -> np.ndarray:
        envelope = np.abs(iq[:: self.decim])
        audio, self._zi_lpf = lfilter(self.b_lpf, self.a_lpf, envelope, zi=self._zi_lpf)
        audio = audio - np.mean(audio)
        return (audio * 5.0).astype(np.float32)


def rssi_dbfs(iq: np.ndarray) -> float:
    """Potencia media del bloque IQ en dBFS (0 dBFS = escala completa)."""
    power = float(np.mean(np.abs(iq) ** 2))
    return 10.0 * np.log10(power + 1e-12)


class SpectrumAnalyzer:
    """FFT con ventana Hanning y suavizado exponencial entre actualizaciones,
    para un espectro/waterfall menos ruidoso que una FFT instantánea cruda."""

    def __init__(self, fft_size: int = 1024, smoothing: float = 0.35):
        self.fft_size = fft_size
        self.smoothing = smoothing  # 0 = sin memoria, 1 = congelado
        self._window = np.hanning(fft_size)
        self._window_sum = float(np.sum(self._window)) + 1e-12
        self.psd_db = np.full(fft_size, -120.0, dtype=np.float32)

    def update(self, iq: np.ndarray) -> np.ndarray:
        n = self.fft_size
        seg = iq[:n]
        if len(seg) < n:
            seg = np.pad(seg, (0, n - len(seg)))
        spec = np.fft.fftshift(np.fft.fft(seg * self._window))
        psd = 20.0 * np.log10(np.abs(spec) / self._window_sum + 1e-9)
        alpha = 1.0 - self.smoothing
        self.psd_db = (self.smoothing * self.psd_db + alpha * psd).astype(np.float32)
        return self.psd_db
