"""
Tests del grabador y de la lógica de IA que no necesita cargar modelos.

Las funciones que invocan a Whisper/AST/EnCodec no se testean aquí: cargarlos
tarda decenas de segundos y ya se han verificado contra audio real. Lo que sí
se fija es todo lo que los rodea, que es donde se cuelan los fallos.
"""
from __future__ import annotations

import numpy as np
import pytest

from ai.models import (
    MUSIC_HINTS, _resample, _to_mono, _to_mono_16k, find_music_segments,
)
from sdr.recorder import Recorder


@pytest.fixture
def recorder(tmp_path):
    return Recorder(tmp_path / "recordings", sample_rate=8000)


def test_recording_roundtrip_preserves_audio(recorder):
    """Lo grabado se puede releer con la misma forma y amplitud."""
    recorder.start(name="prueba")
    tone = (0.5 * np.sin(2 * np.pi * 440 * np.arange(8000) / 8000)).astype(np.float32)
    recorder.write(tone)
    info = recorder.stop()

    assert info["seconds"] == pytest.approx(1.0, abs=0.01)
    audio, rate = recorder.read(info["file"])
    assert rate == 8000
    assert len(audio) == 8000
    # PCM de 16 bits: el error de cuantización es del orden de 1/32768.
    assert np.max(np.abs(audio - tone)) < 1e-3


def test_recording_stops_itself_at_max_seconds(recorder):
    """`max_seconds` cierra la grabación sola, sin que nadie llame a stop()."""
    recorder.start(max_seconds=0.5)
    recorder.write(np.zeros(8000, dtype=np.float32))     # 1 s de golpe
    assert not recorder.active


def test_writing_without_starting_is_ignored(recorder):
    """El hilo de RX escribe siempre; sin grabación activa no debe petar."""
    recorder.write(np.zeros(100, dtype=np.float32))      # no lanza
    assert not recorder.active


def test_cannot_start_two_recordings(recorder):
    recorder.start()
    with pytest.raises(ValueError):
        recorder.start()


def test_stop_without_recording_raises(recorder):
    with pytest.raises(ValueError):
        recorder.stop()


def test_peaks_are_clipped_not_wrapped(recorder):
    """Un pico fuera de [-1, 1] debe saturar, no envolver.

    Sin el recorte, convertir 1.5 a int16 desborda y suena como un chasquido
    en vez de como una saturación.
    """
    recorder.start()
    recorder.write(np.array([1.5, -1.5, 0.0], dtype=np.float32))
    audio, _ = recorder.read(recorder.stop()["file"])
    assert audio[0] > 0.99 and audio[1] < -0.99


def test_resolve_rejects_path_traversal(recorder):
    """Un nombre con ../ no puede escaparse del directorio de grabaciones."""
    recorder.start()
    recorder.stop()
    for evil in ("../../etc/passwd", "/etc/passwd", "../secreto.wav"):
        with pytest.raises(ValueError):
            recorder.resolve(evil)


def test_list_recordings_reports_duration(recorder):
    recorder.start(name="uno")
    recorder.write(np.zeros(4000, dtype=np.float32))
    recorder.stop()
    listed = recorder.list_recordings()
    assert len(listed) == 1
    assert listed[0]["seconds"] == pytest.approx(0.5, abs=0.01)


# ---------------------------------------------------------------------------
#  Utilidades de audio
# ---------------------------------------------------------------------------
def test_resample_changes_length_proportionally():
    audio = np.sin(2 * np.pi * 5 * np.arange(1000) / 1000).astype(np.float32)
    assert len(_resample(audio, 1000, 500)) == 500
    assert len(_resample(audio, 1000, 2000)) == 2000
    # Mismo sample rate: no debe tocar nada.
    assert _resample(audio, 1000, 1000) is audio


def test_to_mono_averages_channels():
    stereo = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32)
    assert np.allclose(_to_mono(stereo), [0.5, 0.5])


def test_to_mono_16k_normalizes_for_the_models():
    """Whisper y AST esperan mono a 16 kHz: la conversión debe darles eso."""
    audio = np.zeros((50_000, 2), dtype=np.float32)      # 1 s estéreo a 50 kHz
    out = _to_mono_16k(audio, 50_000)
    assert out.ndim == 1
    assert len(out) == pytest.approx(16_000, abs=2)


# ---------------------------------------------------------------------------
#  Detección de tramos de música
# ---------------------------------------------------------------------------
def _win(start, end, label, score=0.6):
    return {"start": start, "end": end, "labels": [{"label": label, "score": score}]}


def test_find_music_segments_merges_consecutive_windows():
    """Ventanas de música seguidas forman un solo tramo."""
    segments = [
        _win(0, 3, "Speech"),
        _win(3, 6, "Music"),
        _win(6, 9, "Guitar"),
        _win(9, 12, "Music"),
        _win(12, 15, "Static"),
        _win(15, 18, "Piano"),
    ]
    runs = find_music_segments(segments)
    # Se ordenan de más largo a más corto.
    assert runs[0]["start"] == 3 and runs[0]["end"] == 12
    assert runs[0]["duration"] == 9
    assert runs[1]["start"] == 15


def test_find_music_segments_ignores_weak_scores():
    """Una etiqueta de música con confianza ínfima no cuenta."""
    assert find_music_segments([_win(0, 3, "Music", score=0.001)]) == []


def test_find_music_segments_without_music():
    segments = [_win(0, 3, "Speech"), _win(3, 6, "Static")]
    assert find_music_segments(segments) == []


def test_music_hints_cover_instruments_not_just_music():
    """AudioSet distingue instrumentos y géneros, no solo la etiqueta 'Music'.

    Buscar únicamente "music" dejaría fuera casi todo lo que de verdad suena
    en una radio musical.
    """
    for label in ("Electric guitar", "Piano", "Drum kit", "Singing"):
        assert any(h in label.lower() for h in MUSIC_HINTS), label
