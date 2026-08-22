import numpy as np
import pytest

from sdr.waveforms import WaveformGenerator


@pytest.fixture
def gen():
    return WaveformGenerator(sample_rate=1_000_000, audio_rate=50_000)


def test_default_mode_is_fm_audio(gen):
    assert gen.mode_name == "fm_audio"


def test_off_mode_is_silence(gen):
    gen.set_mode("off")
    iq = gen.generate(n_synth=100, n_audio=100)
    assert np.all(iq == 0)


def test_carrier_mode_amplitude(gen):
    gen.set_mode("carrier")
    gen.configure(amplitude=0.5)
    iq = gen.generate(n_synth=50, n_audio=50)
    assert np.allclose(iq, 0.5)


def test_tone_mode_has_unit_amplitude_envelope(gen):
    gen.set_mode("tone")
    gen.configure(amplitude=1.0, tone_freq=1000.0)
    iq = gen.generate(n_synth=2000, n_audio=2000)
    assert np.allclose(np.abs(iq), 1.0, atol=1e-5)


def test_tone_phase_is_continuous_across_calls(gen):
    gen.set_mode("tone")
    gen.configure(amplitude=1.0, tone_freq=1000.0)
    first = gen.generate(n_synth=1000, n_audio=1000)
    second = gen.generate(n_synth=1000, n_audio=1000)
    # La fase debe seguir avanzando de forma coherente: la frecuencia
    # instantánea derivada de la fase debe mantenerse ~constante en el
    # empalme entre bloques (no debe haber salto).
    phase = np.unwrap(np.angle(np.concatenate([first, second])))
    inst_freq = np.diff(phase) * gen.fs / (2 * np.pi)
    boundary = inst_freq[len(first) - 3 : len(first) + 2]
    assert np.allclose(boundary, 1000.0, atol=5.0)


def test_two_tone_contains_two_frequencies(gen):
    gen.set_mode("two_tone")
    gen.configure(amplitude=1.0, tone_freq=1000.0, tone_freq2=5000.0)
    iq = gen.generate(n_synth=8192, n_audio=8192)
    spectrum = np.abs(np.fft.fft(iq))
    freqs = np.fft.fftfreq(len(iq), d=1 / gen.fs)
    peak_freqs = np.abs(freqs[np.argsort(spectrum)[-6:]])
    assert any(abs(f - 1000.0) < 200 for f in peak_freqs)
    assert any(abs(f - 5000.0) < 200 for f in peak_freqs)


def test_invalid_mode_raises(gen):
    with pytest.raises(ValueError):
        gen.set_mode("not_a_real_mode")


def test_sweep_stays_within_bounds(gen):
    gen.set_mode("sweep")
    gen.configure(amplitude=1.0, sweep_start=-1000.0, sweep_stop=1000.0, sweep_time=0.01)
    iq = gen.generate(n_synth=20000, n_audio=20000)
    assert np.all(np.isfinite(iq))
    assert np.allclose(np.abs(iq), 1.0, atol=1e-5)
