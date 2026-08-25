"""
Tests de equivalencia CPU/GPU del DSP (sdr.gpu_dsp).

Se ejecutan solo con CUDA disponible; en el resto de máquinas se saltan.
El criterio no es la igualdad bit a bit (float32 vs float64, IFFT vs lfilter)
sino que el resultado sea indistinguible en términos de señal: mismo tono,
mismo nivel, misma forma de onda, mismo RSSI y mismo espectro.
"""
import os

import numpy as np
import pytest

torch = pytest.importorskip("torch")

pytestmark = pytest.mark.skipif(
    not torch.cuda.is_available(), reason="sin GPU/CUDA no hay camino GPU que probar")

from sdr.dsp import FMDemodulator, SpectrumAnalyzer, rssi_dbfs  # noqa: E402
from sdr.gpu_dsp import (GpuRxPipeline, _decim_len, resolve_device)  # noqa: E402

AUDIO_RATE = 50_000
BLOCK = 16384


def _fm_iq(fs: int, n: int, tone_hz: float = 1000.0, dev_hz: float = 45_000.0,
           interferer: bool = True, seed: int = 0) -> np.ndarray:
    """FM sintético con tono de mensaje y (opcional) interferente fuera de canal."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / fs
    msg = np.sin(2 * np.pi * tone_hz * t)
    iq = np.exp(1j * 2 * np.pi * dev_hz * np.cumsum(msg) / fs)
    if interferer:
        iq = iq + 0.5 * np.exp(2j * np.pi * 400_000 * t)
    iq = iq + 0.01 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    return iq.astype(np.complex64)


def _run_both(fs: int, n_blocks: int):
    iq = _fm_iq(fs, n_blocks * BLOCK)
    cpu = FMDemodulator(AUDIO_RATE, fs)
    gpu = GpuRxPipeline(AUDIO_RATE, fs, BLOCK, device="cuda")
    a_cpu, a_gpu, r_gpu = [], [], []
    for i in range(0, len(iq), BLOCK):
        blk = iq[i:i + BLOCK]
        a_cpu.append(cpu.process(blk))
        a, psd, r = gpu.process(blk)
        a_gpu.append(a)
        r_gpu.append(r)
    return np.concatenate(a_cpu), np.concatenate(a_gpu), r_gpu, iq


def _peak_hz(audio: np.ndarray) -> tuple[float, float]:
    steady = audio[len(audio) // 4:]
    spec = np.abs(np.fft.rfft(steady))
    freqs = np.fft.rfftfreq(len(steady), d=1 / AUDIO_RATE)
    k = int(np.argmax(spec))
    return float(freqs[k]), float(spec[k])


def test_gpu_fm_recovers_the_tone_like_cpu():
    a_cpu, a_gpu, _, _ = _run_both(2_000_000, 8)
    f_cpu, l_cpu = _peak_hz(a_cpu)
    f_gpu, l_gpu = _peak_hz(a_gpu)
    assert 900 < f_gpu < 1100, f"el GPU no recupera el tono: pico en {f_gpu:.1f} Hz"
    assert f_gpu == pytest.approx(f_cpu, abs=20)
    # Mismo nivel del tono (el interferente debe quedar filtrado en ambos).
    assert l_gpu == pytest.approx(l_cpu, rel=0.05)


def test_gpu_fm_waveform_matches_cpu():
    a_cpu, a_gpu, _, _ = _run_both(2_000_000, 8)
    n = len(a_cpu) // 4  # descarta el arranque de los filtros
    assert len(a_gpu) == len(a_cpu)
    corr = float(np.corrcoef(a_cpu[n:], a_gpu[n:])[0, 1])
    assert corr > 0.995, f"las formas de onda divergen (corr {corr:.4f})"
    assert np.max(np.abs(a_cpu - a_gpu)) < 0.02


def test_gpu_fm_output_length_matches_cpu():
    a_cpu, a_gpu, _, _ = _run_both(9_142_857, 4)
    # A 9,142857 Msps el diezmado total no divide exacto el bloque: las
    # longitudes deben coincidir igualmente (slice ceil, como en numpy).
    assert len(a_gpu) == len(a_cpu)
    assert len(a_cpu) > 0


def test_gpu_rssi_matches_cpu():
    _, _, r_gpu, iq = _run_both(2_000_000, 8)
    r_cpu = rssi_dbfs(iq[:BLOCK])
    assert r_gpu[0] == pytest.approx(r_cpu, abs=0.1)


def test_gpu_spectrum_matches_cpu():
    fs = 2_000_000
    iq = _fm_iq(fs, BLOCK * 16)
    cpu_spec = SpectrumAnalyzer(fft_size=1024)
    gpu = GpuRxPipeline(AUDIO_RATE, fs, BLOCK, device="cuda")
    for i in range(0, len(iq), BLOCK):
        cpu_spec.update(iq[i:i + BLOCK])
        _, psd_gpu, _ = gpu.process(iq[i:i + BLOCK])
    diff = np.abs(psd_gpu - cpu_spec.psd_db)
    # El float32 de la GPU da una diferencia pequeña pero no nula; lo que no
    # puede pasar es que el pico del canal se mueva o cambie de nivel a fondo.
    assert np.mean(diff) < 3.0, f"espectros divergen (media {np.mean(diff):.1f} dB)"
    k_cpu = int(np.argmax(cpu_spec.psd_db))
    k_gpu = int(np.argmax(psd_gpu))
    assert abs(k_cpu - k_gpu) <= 2, "el pico del espectro no está en el mismo sitio"


def test_decim_len_matches_numpy_slice():
    for n, d in [(16384, 10), (16384, 1), (16384, 16384), (100, 7), (1, 3)]:
        assert _decim_len(n, d) == len(np.arange(n)[::d])


def test_resolve_device_cpu_is_always_cpu():
    assert resolve_device("cpu") == "cpu"
    assert resolve_device("auto") in ("cpu", "cuda")
    # 'cuda' sin GPU disponible no debe tirar: baja a 'cpu' (aquí sí hay GPU,
    # así que el caso sin GPU solo se puede forzar con el flag cpu).
    assert resolve_device("cuda") == "cuda"