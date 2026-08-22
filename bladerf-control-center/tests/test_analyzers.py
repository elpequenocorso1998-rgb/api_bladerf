"""
Tests de los analizadores OFDM.

Se genera OFDM sintético con parámetros conocidos y se comprueba que el
estimador ciego los recupera. Los valores de referencia son los de los
estándares reales, así que estos tests fallan si alguien rompe la
identificación de DVB-T / LTE / WiFi.
"""
from __future__ import annotations

import numpy as np
import pytest

from sdr.analyzers.ofdm import (
    OFDMAnalyzer, estimate_cfo_from_cp, estimate_ofdm_parameters,
    cfo_unambiguous_range_hz, snap_guard_fraction,
)
from sdr.analyzers.standards import (
    StandardsAnalyzer, clipping_fraction, identify_ofdm_standard,
)


def make_ofdm(n_fft: int, n_cp: int, n_sym: int, *, snr_db: float = 20.0,
              cfo_hz: float = 0.0, sample_rate: float = 1e6, seed: int = 0) -> np.ndarray:
    """Genera OFDM con QPSK en todas las subportadoras."""
    rng = np.random.default_rng(seed)
    symbols = []
    for _ in range(n_sym):
        data = (rng.choice([-1, 1], n_fft) + 1j * rng.choice([-1, 1], n_fft)) / np.sqrt(2)
        body = np.fft.ifft(data) * np.sqrt(n_fft)
        symbols.append(np.concatenate([body[-n_cp:], body]))
    x = np.concatenate(symbols)

    if cfo_hz:
        x = x * np.exp(2j * np.pi * cfo_hz * np.arange(len(x)) / sample_rate)

    power = np.mean(np.abs(x) ** 2)
    noise_power = power / (10 ** (snr_db / 10))
    noise = rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x))
    return (x + np.sqrt(noise_power / 2) * noise).astype(np.complex64)


@pytest.mark.parametrize("n_fft,n_cp,n_sym", [
    (64, 16, 400),        # WiFi 20 MHz
    (2048, 144, 60),      # LTE CP normal
    (2048, 512, 60),      # DVB-T 2K guarda 1/4
    (8192, 1024, 20),     # DVB-T 8K guarda 1/8
    (1024, 72, 120),      # 5G NR mu=1
])
def test_estimates_nfft_exactly(n_fft, n_cp, n_sym):
    x = make_ofdm(n_fft, n_cp, n_sym)
    params = estimate_ofdm_parameters(x, 1e6)
    assert params is not None, "no detectó OFDM en una señal OFDM limpia"
    # Nfft debe salir EXACTO: es el discriminante principal.
    assert params.n_fft == n_fft
    # Ncp es aproximado; basta con que quede en el orden correcto.
    assert 0 < params.n_cp < n_fft


def test_pure_noise_is_not_detected_as_ofdm():
    rng = np.random.default_rng(42)
    noise = (rng.standard_normal(200_000) + 1j * rng.standard_normal(200_000)).astype(np.complex64)
    assert estimate_ofdm_parameters(noise, 1e6) is None


def test_subcarrier_spacing_matches_dvbt_8k():
    """DVB-T 8K a 64/7 Msps debe dar 1116 Hz de separación."""
    fs = 64e6 / 7
    x = make_ofdm(8192, 1024, 20, sample_rate=fs)
    params = estimate_ofdm_parameters(x, fs)
    assert params is not None
    assert params.subcarrier_spacing_hz == pytest.approx(1116.07, rel=0.01)
    assert params.useful_symbol_time_s == pytest.approx(896e-6, rel=0.01)


def test_cfo_estimation_within_unambiguous_range():
    fs, n_fft, n_cp = 1e6, 2048, 144
    limit = cfo_unambiguous_range_hz(fs, n_fft)
    assert limit == pytest.approx(244.14, rel=0.01)
    for cfo in (-200.0, -50.0, 0.0, 50.0, 200.0):
        x = make_ofdm(n_fft, n_cp, 60, snr_db=30, cfo_hz=cfo, sample_rate=fs)
        estimated = estimate_cfo_from_cp(x, fs, n_fft, n_cp)
        assert estimated == pytest.approx(cfo, abs=0.05 * limit)


def test_snap_guard_fraction():
    assert snap_guard_fraction(8192, 265) == (1 / 32, 256)
    assert snap_guard_fraction(2048, 500) == (1 / 4, 512)
    # Una guarda absurda no debe encajarse a la fuerza.
    assert snap_guard_fraction(8192, 4000) is None


def test_identify_standards_by_subcarrier_spacing():
    """El identificador se apoya en la separación entre subportadoras."""
    cases = [
        (1116.07, "DVB-T 8K"),
        (4464.29, "DVB-T 2K"),
        (15000.0, "LTE"),
        (30000.0, "5G NR (mu=1)"),
        (312500.0, "WiFi 802.11a/g/n"),
        (1000.0, "DAB+"),
    ]
    for spacing, expected in cases:
        match = identify_ofdm_standard(spacing)
        assert match is not None, f"no identificó {expected}"
        assert match[0].name == expected

    # Algo que no se parece a ningún estándar debe quedar sin identificar.
    assert identify_ofdm_standard(77_000.0) is None


def test_standards_analyzer_identifies_dvbt():
    fs = 64e6 / 7
    x = make_ofdm(8192, 256, 20, sample_rate=fs)
    detections = StandardsAnalyzer().analyze(x, fs, 514e6)
    assert detections, "no identificó un DVB-T 8K sintético"
    assert detections[0].standard == "DVB-T 8K"
    assert detections[0].center_freq_hz == 514e6


def test_ofdm_analyzer_returns_nothing_on_noise():
    rng = np.random.default_rng(7)
    noise = (rng.standard_normal(100_000) + 1j * rng.standard_normal(100_000)).astype(np.complex64)
    assert OFDMAnalyzer().analyze(noise, 1e6, 100e6) == []


def test_clipping_fraction_detects_saturation():
    clean = (np.random.default_rng(1).standard_normal(1000) * 0.1).astype(np.complex64)
    assert clipping_fraction(clean) == 0.0
    saturated = np.ones(1000, dtype=np.complex64)
    assert clipping_fraction(saturated) == 1.0
