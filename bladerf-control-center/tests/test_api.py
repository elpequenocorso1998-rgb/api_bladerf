"""
Tests de integración de la API REST, contra el backend simulado — no
requieren una BladeRF conectada, así que corren en cualquier máquina / CI.
"""
import os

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
