"""
Tests del detector GSM (FCCH).

Los umbrales y valores de referencia (fracción de tono, tolerancia) están
calibrados con capturas reales sobre el aire: ver el docstring de
sdr/analyzers/gsm.py. ARFCN46 de GSM900 (944.2 MHz) dio fracción 0.58-0.71
en 5 capturas independientes; un canal vacío dio 0.03. Estos tests fijan
esa distancia con señales sintéticas para no depender de tener la placa
conectada.
"""
from __future__ import annotations

import numpy as np
import pytest

from sdr.analyzers.gsm import (
    FCCH_OFFSET_HZ, GSM_SYMBOL_RATE_HZ, GSMAnalyzer, burst_power_envelope,
    detect_fcch,
)


def make_fcch_burst(sample_rate: float, duration_s: float = 0.01,
                    snr_db: float = 25.0, offset_hz: float = FCCH_OFFSET_HZ,
                    seed: int = 0) -> np.ndarray:
    """Tono puro desplazado `offset_hz`: lo que produce GMSK con ceros."""
    n = int(duration_s * sample_rate)
    t = np.arange(n) / sample_rate
    tone = np.exp(2j * np.pi * offset_hz * t).astype(np.complex128)

    power = 1.0
    noise_power = power / (10 ** (snr_db / 10))
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n) + 1j * rng.standard_normal(n)
    return (tone + np.sqrt(noise_power / 2) * noise).astype(np.complex64)


def make_modulated_carrier(sample_rate: float, duration_s: float = 0.01,
                           seed: int = 1) -> np.ndarray:
    """Portadora con fase aleatoria: lo que NO es FCCH (voz/datos GSM)."""
    n = int(duration_s * sample_rate)
    rng = np.random.default_rng(seed)
    # Paseo aleatorio de fase, como una señal modulada de verdad: la
    # frecuencia instantánea varía en vez de mantenerse constante.
    phase = np.cumsum(rng.standard_normal(n) * 0.6)
    return np.exp(1j * phase).astype(np.complex64)


class TestDetectFCCH:
    def test_pure_tone_at_expected_offset_is_detected(self):
        sr = 1_000_000
        iq = make_fcch_burst(sr)
        result = detect_fcch(iq, sr)
        assert result is not None
        # A 25 dB de SNR el ruido de fase ya hace que algunas ventanas caigan
        # fuera de la tolerancia; en campo, con una BTS cercana fuerte, la
        # fracción fue 0,58-0,71. Aquí basta con superar el umbral mínimo de
        # detección (0,35) con margen.
        assert result.tone_fraction > 0.4
        assert result.offset_error_pct < 1.0
        assert result.confidence > 0.35

    def test_noise_alone_is_not_detected(self):
        sr = 1_000_000
        rng = np.random.default_rng(2)
        noise = (rng.standard_normal(20_000) + 1j * rng.standard_normal(20_000)).astype(np.complex64)
        assert detect_fcch(noise, sr) is None

    def test_modulated_carrier_is_not_confused_with_fcch(self):
        """Una portadora con fase variable (tráfico GSM normal) no debe
        confundirse con la ráfaga FCCH: la firma es un tono CONSTANTE."""
        sr = 1_000_000
        iq = make_modulated_carrier(sr)
        result = detect_fcch(iq, sr)
        assert result is None or result.tone_fraction < 0.5

    def test_tone_at_wrong_offset_is_rejected(self):
        """Un tono puro pero a otra frecuencia no es el FCCH de GSM."""
        sr = 1_000_000
        iq = make_fcch_burst(sr, offset_hz=150_000.0)   # muy lejos de 67.7 kHz
        assert detect_fcch(iq, sr) is None

    def test_offset_error_matches_field_measurement_order(self):
        """Referencia de campo: en 5 capturas reales el error estuvo entre
        0,7 % y 1,0 %. Un tono sintético con un desvío del 1 % debe seguir
        detectándose con un error del orden esperado."""
        sr = 1_000_000
        drifted = FCCH_OFFSET_HZ * 1.008          # +0.8 %, como en campo
        iq = make_fcch_burst(sr, offset_hz=drifted)
        result = detect_fcch(iq, sr)
        assert result is not None
        assert 0.3 < result.offset_error_pct < 2.0


class TestGSMAnalyzer:
    def test_detects_synthetic_fcch(self):
        sr = 1_000_000
        iq = make_fcch_burst(sr)
        detections = GSMAnalyzer().analyze(iq, sr, center_freq_hz=944.2e6)
        assert len(detections) == 1
        assert detections[0].standard == "GSM (FCCH)"
        assert detections[0].center_freq_hz == 944.2e6
        assert detections[0].bandwidth_hz == 200_000.0

    def test_rejects_noise(self):
        sr = 1_000_000
        rng = np.random.default_rng(3)
        noise = (rng.standard_normal(20_000) + 1j * rng.standard_normal(20_000)).astype(np.complex64)
        assert GSMAnalyzer().analyze(noise, sr, 944.2e6) == []

    def test_requires_enough_sample_rate_to_resolve_the_tone(self):
        """A un sample rate por debajo de 4x el offset del FCCH, el tono ni
        siquiera se puede resolver sin plegarse: debe rendirse, no adivinar."""
        sr = 100_000       # muy por debajo de 4*67708 Hz
        iq = make_fcch_burst(1_000_000)[:2000]
        assert GSMAnalyzer().analyze(iq, sr, 944.2e6) == []

    def test_does_not_fire_on_ofdm(self):
        """Una señal OFDM (DVB-T, LTE...) no debe disparar el detector GSM."""
        from tests.test_analyzers import make_ofdm

        sr = 1_000_000
        ofdm = make_ofdm(2048, 144, 60, sample_rate=sr)
        assert GSMAnalyzer().analyze(ofdm, sr, 944.2e6) == []


def test_burst_power_envelope_length_matches_burst_count():
    sr = 1_000_000
    burst_samples = int(sr * (156.25 / GSM_SYMBOL_RATE_HZ))
    iq = np.ones(burst_samples * 5, dtype=np.complex64)
    env = burst_power_envelope(iq, sr)
    assert len(env) == 5


def test_gsm_symbol_rate_matches_specification():
    """1625000/6 Hz es el valor exacto de la especificación GSM."""
    assert GSM_SYMBOL_RATE_HZ == pytest.approx(270833.33, abs=0.01)
    assert FCCH_OFFSET_HZ == pytest.approx(67708.33, abs=0.01)
