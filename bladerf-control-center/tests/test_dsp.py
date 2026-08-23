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


def test_fm_output_stays_within_pcm_range():
    """La salida del demodulador no puede salirse de ±1.

    Se envía al navegador como PCM16 con `np.clip(audio * 32767)`, así que
    cualquier exceso se recorta. El factor `x5` fijo que había antes daba
    picos de ±12 y recortaba el 76,6 % de las muestras sobre FM real: eso no
    suena a música, suena a distorsión constante. La escala correcta es
    física (radianes -> Hz de desviación -> fracción de los 75 kHz de
    desviación máxima), no una constante inventada.
    """
    fs, audio_rate = 1_000_000, 50_000
    n = fs // 2
    t = np.arange(n) / fs

    # FM con desviación PLENA (75 kHz), que es el peor caso legítimo.
    message = np.sin(2 * np.pi * 1000 * t)
    phase = 2 * np.pi * 75_000 * np.cumsum(message) / fs
    iq = np.exp(1j * phase).astype(np.complex64)

    demod = FMDemodulator(audio_rate=audio_rate, sample_rate=fs)
    audio = np.concatenate([demod.process(iq[i:i + 16384])
                            for i in range(0, len(iq) - 16384, 16384)])

    clipped = np.mean(np.abs(audio) > 1.0)
    assert clipped < 0.01, f"{clipped:.1%} de muestras fuera de ±1 (se recortarían)"
    # Y tampoco puede quedarse tan bajo que no se oiga nada.
    assert np.sqrt(np.mean(audio ** 2)) > 0.01


def test_fm_decimation_filters_out_adjacent_channels():
    """Diezmar sin filtrar antes pliega las emisoras vecinas sobre la buena.

    Se construye una señal con la emisora deseada en el centro y una
    interferencia fuerte a 400 kHz — que al diezmar por 20 sin filtrar caería
    justo dentro de la banda de audio. Con el antialias en su sitio, la
    interferencia tiene que quedar muy por debajo.
    """
    fs, audio_rate = 1_000_000, 50_000
    n = fs // 2
    t = np.arange(n) / fs

    wanted = np.exp(1j * 2 * np.pi * 75_000 * np.cumsum(np.sin(2 * np.pi * 1000 * t)) / fs)
    # Interferencia potente fuera del canal: debe quedar filtrada, no plegada.
    interferer = 3.0 * np.exp(2j * np.pi * 400_000 * t)
    iq = (wanted + interferer).astype(np.complex64)

    demod = FMDemodulator(audio_rate=audio_rate, sample_rate=fs)
    audio = np.concatenate([demod.process(iq[i:i + 16384])
                            for i in range(0, len(iq) - 16384, 16384)])

    steady = audio[len(audio) // 3:]
    spectrum = np.abs(np.fft.rfft(steady))
    freqs = np.fft.rfftfreq(len(steady), d=1 / audio_rate)

    # El tono de 1 kHz de la emisora deseada debe seguir siendo el dominante.
    peak = freqs[np.argmax(spectrum)]
    assert 900 < peak < 1100, f"la interferencia se plegó encima: pico en {peak:.0f} Hz"
