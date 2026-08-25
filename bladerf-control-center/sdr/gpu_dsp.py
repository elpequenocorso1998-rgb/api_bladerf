"""
DSP en GPU (PyTorch/CUDA) para el camino caliente del RX: antialias,
discriminador FM, diezmado, espectro y RSSI, bloque a bloque.

Por qué PyTorch y no CuPy/Numba
-------------------------------
El entorno ya trae torch compilado con CUDA (los modelos de IA del panel
Estudio lo usan), así que no añade dependencia. Una RTX 4080 hace en GPU
en microsegundos lo que el camino de numpy+scipy tarda en milisegundos:
a 9,142857 Msps el DSP de CPU consumía ~60 % de un nucleo; aquí debe
bajar a casi nada.

Qué se lleva la GPU y qué se queda en CPU
-----------------------------------------
- GPU: FIR de antialias (vía FFT, convolución lineal EXACTA con el estado
  entre bloques), discriminador de fase, diezmado, FFT del espectro y RSSI.
- CPU: las dos IIR finales del FM (de-énfasis + Butterworth 4º orden).
  Son secuencias cortas (decenas de muestras por bloque tras el diezmado)
  y una IIR en GPU costaría más en lanzamientos de kernels que en cálculo;
  con scipy sobre ~400 muestras se resuelve en decenas de microsegundos.

Equivalencia numérica
---------------------
Mismos taps y parámetros que `sdr.dsp.FMDemodulator` (se reutilizan las
funciones de ese módulo, no se duplican): la diferencia CPU/GPU es float32
vs float64, del orden de 1e-5 relativo. Los tests de `tests/test_gpu_dsp.py`
lo verifican contra FM sintético.
"""
from __future__ import annotations

import logging

import numpy as np
from scipy.signal import butter, firwin, lfilter

from sdr.dsp import _split_decimation

logger = logging.getLogger(__name__)


def gpu_available() -> bool:
    """¿Hay PyTorch con CUDA utilizable en esta máquina? (sin abrir contexto)"""
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def resolve_device(requested: str) -> str:
    """'auto' -> 'cuda' si está disponible, 'cpu' si no; 'cuda' falla blando."""
    if requested == "cuda":
        return "cuda" if gpu_available() else "cpu"
    if requested == "auto":
        return "cuda" if gpu_available() else "cpu"
    return "cpu"


def _decim_len(n: int, d: int) -> int:
    """Longitud de `x[::d]` cuando `x` tiene `n` elementos (ceil, como numpy)."""
    return (n - 1) // d + 1


class _GpuFir:
    """FIR exacto (convolución lineal) sobre bloques de tamaño FIJO, por FFT.

    `lfilter(taps, [1], x)` con estado `zi` es convolución lineal con el
    rastro de las `len(taps)-1` muestras anteriores. Se replica: cada bloque
    se concatena al rastro del bloque anterior, se hace FFT de tamaño fijo
    (potencia de 2 >= block+ntaps-1), se multiplica por el espectro
    precalculado del kernel y se recorta. Resultado idéntico al lfilter
    directo (salvo float32/float64).
    """

    def __init__(self, taps: np.ndarray, block: int, device: str):
        import torch

        self.block = int(block)
        self.tl = len(taps) - 1  # longitud del rastro entre bloques
        n = 1
        while n < self.block + self.tl:
            n *= 2
        self.n = n

        h = torch.zeros(n, dtype=torch.complex64, device=device)
        h[: self.tl + 1] = torch.tensor(
            taps, dtype=torch.complex64, device=device)
        self._H = torch.fft.fft(h)

        self._tail = torch.zeros(self.tl, dtype=torch.complex64, device=device)
        self._inp = torch.zeros(n, dtype=torch.complex64, device=device)

    def filter(self, x):
        """x: tensor complex64 de longitud `block` en el mismo dispositivo."""
        import torch  # perezoso: el módulo es importable sin torch

        self._inp.zero_()
        if self.tl:
            self._inp[: self.tl].copy_(self._tail)
        self._inp[self.tl: self.tl + self.block].copy_(x)
        out = torch.fft.ifft(torch.fft.fft(self._inp) * self._H)
        y = out[self.tl: self.tl + self.block].clone()
        if self.tl:
            self._tail.copy_(x[-self.tl:])
        return y


class GpuFmDemodulator:
    """Gemelo GPU de `sdr.dsp.FMDemodulator` para bloques de tamaño fijo.

    Mismos filtros (taps, cutoffs, IIR) y misma normalización física
    (radianes -> Hz -> fracción de la desviación máxima). La salida es
    float32 a audio_rate, lista para el mismo trato posterior que la de CPU.
    """

    def __init__(self, audio_rate: int, sample_rate: int, buffer_size: int,
                 device: str = "cuda", deemphasis_us: float = 50.0,
                 lpf_cutoff_hz: float = 15000.0,
                 max_deviation_hz: float = 75_000.0):
        import torch

        self.audio_rate = audio_rate
        self.sample_rate = sample_rate
        self.device = device
        self.max_deviation_hz = max_deviation_hz

        self.decim_iq, self.decim_audio = _split_decimation(sample_rate, audio_rate)
        self.if_rate = float(audio_rate * self.decim_audio)

        # Mismos taps que FMDemodulator (se reutiliza la construcción).
        # Longitud del bloque tras cada diezmado (slice [::d] = ceil, como en el CPU).
        self._len_after_iq = _decim_len(buffer_size, self.decim_iq)
        if self.decim_iq > 1:
            taps_iq = firwin(129, 0.9 / self.decim_iq)
            self._fir_iq = _GpuFir(taps_iq, buffer_size, device)
        else:
            self._fir_iq = None
        if self.decim_audio > 1:
            cutoff = min(lpf_cutoff_hz, 0.45 * audio_rate)
            taps_audio = firwin(129, cutoff / (self.if_rate / 2.0))
            self._fir_audio = _GpuFir(taps_audio, self._len_after_iq, device)
        else:
            self._fir_audio = None

        # IIR finales en CPU: mismas coeficientes y mismo estado que el de CPU.
        nyquist = audio_rate / 2.0
        self.b_lpf, self.a_lpf = butter(4, lpf_cutoff_hz / nyquist, btype="low")
        tau = deemphasis_us * 1e-6
        alpha = (1.0 / audio_rate) / (tau + 1.0 / audio_rate)
        self.b_deemp = np.array([alpha])
        self.a_deemp = np.array([1.0, -(1.0 - alpha)])
        self._zi_lpf = np.zeros(max(len(self.b_lpf), len(self.a_lpf)) - 1)
        self._zi_deemp = np.zeros(max(len(self.b_deemp), len(self.a_deemp)) - 1)

        self._last_iq = torch.zeros(1, dtype=torch.complex64, device=device)
        # Escala fija del discriminador (precalculada, como en CPU).
        self._freq_scale = torch.tensor(
            self.if_rate / (2.0 * np.pi) / max_deviation_hz,
            dtype=torch.float32, device=device)

    def process(self, x) -> np.ndarray:
        """x: tensor complex64 en GPU con un bloque completo. Devuelve audio
        float32 (numpy) a audio_rate, equivalente al de FMDemodulator."""
        import torch

        x = x - x.mean()
        y = self._fir_iq.filter(x) if self._fir_iq is not None else x
        y = y[:: self.decim_iq]

        delayed = torch.cat([self._last_iq, y[:-1]])
        self._last_iq = y[-1:].clone()
        demod = torch.angle(y * torch.conj(delayed)) * self._freq_scale

        z = self._fir_audio.filter(demod) if self._fir_audio is not None else demod
        # El IFFT del FIR devuelve complejo con parte imaginaria residual (~1e-7);
        # la señal es real por construcción (entradas reales, taps reales).
        audio = z[:: self.decim_audio].real.cpu().numpy().astype(np.float32, copy=False)

        audio, self._zi_deemp = lfilter(self.b_deemp, self.a_deemp, audio,
                                        zi=self._zi_deemp)
        audio, self._zi_lpf = lfilter(self.b_lpf, self.a_lpf, audio,
                                      zi=self._zi_lpf)
        return (audio - np.mean(audio)).astype(np.float32)


class GpuRxPipeline:
    """El camino completo por bloque, en una sola subida a GPU.

    process(iq) recibe el numpy complex64 que entrega el backend (Q11 tal cual,
    como llega de `hal.sync_rx`) y devuelve (audio, psd_db, rssi_db):
    lo mismo que hoy produce en CPU `fm_demod.process` + `spectrum.update` +
    `rssi_dbfs`, sin coste de CPU apreciable.
    """

    def __init__(self, audio_rate: int, sample_rate: int, buffer_size: int,
                 fft_size: int = 1024, smoothing: float = 0.35,
                 device: str = "cuda"):
        import torch

        self.device = device
        self.fm = GpuFmDemodulator(audio_rate, sample_rate, buffer_size, device)

        # Mismo ventana que SpectrumAnalyzer: np.hanning = hann simétrica.
        win = torch.hann_window(fft_size, periodic=False, device=device)
        self._win = win.to(torch.complex64)
        self._win_sum = torch.tensor(
            float(win.sum()) + 1e-12, dtype=torch.float32, device=device)
        self.psd_db = torch.full((fft_size,), -120.0,
                                 dtype=torch.float32, device=device)
        self._smoothing = float(smoothing)
        self._fft_n = fft_size
        self._buf = torch.empty(buffer_size, dtype=torch.complex64, device=device)

    def process(self, iq: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
        import torch

        # Un solo H2D por bloque: el espectro y el demodulan comparten el tensor.
        x = self._buf
        x.copy_(torch.from_numpy(np.ascontiguousarray(iq)))

        # RSSI: igual que rssi_dbfs (potencia media en dBFS).
        rssi = 10.0 * torch.log10(
            torch.abs(x).pow(2).mean() + 1e-12).item()

        # Espectro: ventana + FFT + log + suavizado exponencial (como SpectrumAnalyzer).
        seg = x[: self._fft_n]
        spec = torch.fft.fftshift(torch.fft.fft(seg * self._win))
        psd = 20.0 * torch.log10(torch.abs(spec) / self._win_sum + 1e-9)
        alpha = 1.0 - self._smoothing
        self.psd_db.mul_(self._smoothing).add_(psd, alpha=alpha)

        audio = self.fm.process(x)
        psd_np = self.psd_db.cpu().numpy().astype(np.float32, copy=False)
        return audio, psd_np, float(rssi)