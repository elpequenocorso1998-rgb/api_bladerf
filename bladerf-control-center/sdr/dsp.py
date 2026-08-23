"""
Procesado de señal: demodulación FM, filtros de audio y análisis espectral.

Separado del motor para poder testear cada pieza con arrays de numpy
sencillos, sin tocar hilos ni hardware.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, lfilter

#: Ancho de un canal de FM comercial. La etapa intermedia del demodulador no
#: debe bajar de aquí o se recorta la propia señal.
FM_CHANNEL_HZ = 200_000


def _split_decimation(sample_rate: int, audio_rate: int) -> tuple[int, int]:
    """Reparte el diezmado total en dos etapas: IQ -> FI -> audio.

    La primera etapa lleva la señal a una frecuencia intermedia que siga
    conteniendo el canal de FM completo (>= 200 kHz); la segunda baja de ahí
    al ritmo de audio. Devuelve (decim_iq, decim_audio) cuyo producto es el
    diezmado total.
    """
    total = max(1, int(round(sample_rate / audio_rate)))

    # Se busca el mayor divisor de `total` que deje la FI por encima del
    # ancho del canal de FM.
    best = 1
    for d in range(1, total + 1):
        if total % d == 0 and sample_rate / d >= FM_CHANNEL_HZ:
            best = d
    return best, max(1, total // best)


class FMDemodulator:
    """Demodulador FM + de-énfasis + paso-bajo, con estado entre bloques
    (continuidad de fase y de los filtros IIR) para no producir clics
    entre llamadas consecutivas.

    IMPORTANTE — el diezmado depende del sample rate
    ------------------------------------------------
    La versión anterior tenía `decim_iq=5` y `decim_audio=4` fijos, o sea un
    diezmado total de 20, y nunca miraba el sample rate de entrada. Eso solo
    produce audio a la velocidad correcta si `sample_rate == 20 * audio_rate`,
    que con los valores por defecto (1 Msps / 50 kHz) se cumplía **por pura
    coincidencia**.

    En cuanto se arrancaba a otro sample rate el audio salía a una velocidad
    distinta de la anunciada: a 2 Msps se generaban 100 kHz de audio que el
    navegador reproducía como si fueran 50 kHz, es decir, a mitad de
    velocidad y una octava por debajo.

    Ahora el diezmado se deriva de `sample_rate / audio_rate`. Se puede
    forzar pasando `decim_iq` y `decim_audio` explícitamente.
    """

    def __init__(self, audio_rate: int, sample_rate: int | None = None,
                 decim_iq: int | None = None, decim_audio: int | None = None,
                 deemphasis_us: float = 50.0, lpf_cutoff_hz: float = 15000.0):
        self.audio_rate = audio_rate
        self.sample_rate = sample_rate

        if decim_iq is not None and decim_audio is not None:
            self.decim_iq, self.decim_audio = decim_iq, decim_audio
        else:
            self.decim_iq, self.decim_audio = _split_decimation(
                sample_rate if sample_rate is not None else 20 * audio_rate,
                audio_rate,
            )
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
