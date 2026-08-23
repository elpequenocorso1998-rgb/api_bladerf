"""
Tests de integración de la API REST, contra el backend simulado — no
requieren una BladeRF conectada, así que corren en cualquier máquina / CI.
"""
import io
import os
import struct
from pathlib import Path

os.environ.setdefault("SDR_BACKEND", "simulated")
os.environ.setdefault("SDR_API_KEY", "")

import pytest

from app import create_app


@pytest.fixture(scope="module")
def client():
    flask_app, socketio, engine = create_app()
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as c:
        yield c
    engine.stop()


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_status_reports_simulated_backend(client):
    resp = client.get("/api/status")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["hardware"]["backend"] == "SimulatedBackend"


def test_rx_tune_valid(client):
    resp = client.post("/api/rx/tune", json={"freq": 100.5})
    assert resp.status_code == 200
    assert resp.get_json()["freq_mhz"] == pytest.approx(100.5, abs=1e-3)


def test_rx_tune_missing_field_returns_400(client):
    resp = client.post("/api/rx/tune", json={})
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_rx_tune_clamped_to_configured_limits(client):
    resp = client.post("/api/rx/tune", json={"freq": 999999})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["freq_mhz"] <= 6000.0  # límite por defecto


def test_tx_mode_valid_and_invalid(client):
    ok = client.post("/api/tx/mode", json={"mode": "carrier"})
    assert ok.status_code == 200

    bad = client.post("/api/tx/mode", json={"mode": "not_a_mode"})
    assert bad.status_code == 400


def test_tx_modes_listing(client):
    resp = client.get("/api/tx/modes")
    assert resp.status_code == 200
    body = resp.get_json()
    ids = [m["id"] for m in body["available"]]
    assert "fm_audio" in ids and "carrier" in ids


def test_squelch_update(client):
    resp = client.post("/api/rx/squelch", json={"threshold": -60})
    assert resp.status_code == 200
    status = client.get("/api/status").get_json()
    assert status["rx_telemetry"]["squelch_threshold_db"] == -60


def test_dashboard_route_renders(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"BladeRF" in resp.data


def test_api_key_enforced_when_configured(client, monkeypatch):
    from config import config as cfg
    monkeypatch.setattr(cfg, "api_key", "s3cret", raising=False)
    resp = client.get("/api/status")
    assert resp.status_code == 401
    resp_ok = client.get("/api/status", headers={"X-API-Key": "s3cret"})
    assert resp_ok.status_code == 200


def _minimal_wav_bytes() -> bytes:
    """Cabecera RIFF/WAVE de 44 bytes con 0 bytes de datos.

    El endpoint solo valida extensión, tamaño y nombre (no decodifica el
    audio), así que basta con la estructura binaria mínima de un WAV.
    """
    data_size = 0
    audio_format = 1          # PCM
    num_channels = 1
    sample_rate = 8000
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    riff = b"RIFF" + struct.pack("<I", 36 + data_size) + b"WAVE"
    fmt = b"fmt " + struct.pack(
        "<IHHIIHH", 16, audio_format, num_channels,
        sample_rate, byte_rate, block_align, bits_per_sample,
    )
    data = b"data" + struct.pack("<I", data_size)
    return riff + fmt + data


class TestTxUpload:
    """POST /api/tx/upload — guarda audio para los modos TX *_audio."""

    def test_upload_wav_ok_and_cleans_up(self, client):
        wav = _minimal_wav_bytes()
        resp = client.post(
            "/api/tx/upload",
            data={"file": (io.BytesIO(wav), "cancion.wav")},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 200
        body = resp.get_json()
        path = Path(body["path"])
        assert path.exists()
        try:
            # El nombre en disco tiene el prefijo uuid y conserva el basename.
            assert path.name.endswith("_cancion.wav")
            assert body["name"] == path.name
            assert body["message"].startswith("Audio guardado: ")
        finally:
            path.unlink(missing_ok=True)  # no dejar basura en media/

    def test_upload_missing_file_field(self, client):
        resp = client.post(
            "/api/tx/upload",
            data={},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 400
        assert "file" in resp.get_json()["error"]

    def test_upload_unsupported_extension(self, client):
        resp = client.post(
            "/api/tx/upload",
            data={"file": (io.BytesIO(b"MZ\x00\x00"), "malware.exe")},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 400
        assert "Extensión no soportada" in resp.get_json()["error"]

    def test_upload_rejects_path_traversal(self, client):
        resp = client.post(
            "/api/tx/upload",
            data={"file": (io.BytesIO(_minimal_wav_bytes()), "../../evil.mp3")},
            content_type="multipart/form-data",
        )
        assert resp.status_code == 400
        assert resp.get_json()["error"] == "Nombre de archivo no válido."
