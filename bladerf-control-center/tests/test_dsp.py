import numpy as np

from sdr.dsp import FMDemodulator, SpectrumAnalyzer, rssi_dbfs


def test_rssi_of_silence_is_very_negative():
    iq = np.zeros(1000, dtype=np.complex64)
    assert rssi_dbfs(iq) < -100


def test_rssi_of_full_scale_tone_is_near_zero():
    n = 4096
    t = np.arange(n) / 1_000_000
    iq = np.exp(1j * 2 * np.pi * 1000 * t).astype(np.complex64)
    assert -1.0 < rssi_dbfs(iq) < 1.0


def test_fm_demodulator_recovers_tone_frequency():
    fs = 1_000_000
    audio_rate = 50_000
    demod = FMDemodulator(audio_rate=audio_rate, decim_iq=5, decim_audio=4)

    # Genera una señal FM con un tono de 1 kHz y desviación de 75 kHz.
    n = fs  # 1 segundo
    t = np.arange(n) / fs
    message = np.sin(2 * np.pi * 1000 * t)
    deviation = 75_000
    phase = 2 * np.pi * deviation * np.cumsum(message) / fs
    iq = np.exp(1j * phase).astype(np.complex64)

    audio = demod.process(iq)
    assert len(audio) == n // (5 * 4)

    # Descarta el arranque de los filtros y comprueba el tono dominante.
    steady = audio[len(audio) // 4 :]
    spectrum = np.abs(np.fft.fft(steady))
    freqs = np.fft.fftfreq(len(steady), d=1 / audio_rate)
    peak_freq = abs(freqs[np.argmax(spectrum[: len(spectrum) // 2])])
    assert 900 < peak_freq < 1100


def test_spectrum_analyzer_shape():
    analyzer = SpectrumAnalyzer(fft_size=256)
    iq = (np.random.randn(1000) + 1j * np.random.randn(1000)).astype(np.complex64)
    psd = analyzer.update(iq)
    assert psd.shape == (256,)
    assert np.all(np.isfinite(psd))


def test_spectrum_analyzer_smoothing_reduces_variance():
    analyzer = SpectrumAnalyzer(fft_size=256, smoothing=0.9)
    rng = np.random.default_rng(0)
    last = None
    diffs = []
    for _ in range(10):
        iq = (rng.standard_normal(1000) + 1j * rng.standard_normal(1000)).astype(np.complex64)
        psd = analyzer.update(iq)
        if last is not None:
            diffs.append(np.mean(np.abs(psd - last)))
        last = psd.copy()
    assert np.mean(diffs) < 20  # el suavizado evita saltos bruscos entre frames
