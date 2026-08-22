"""
Endpoints REST. Cada handler:
  1. valida el cuerpo JSON con un esquema de `api.schemas` (400 claro si falla),
  2. llama a un método del `RadioEngine` (nunca toca el hardware directamente),
  3. devuelve un JSON de respuesta consistente.

Comparado con la versión original, aquí ya no hay `request.json['clave']`
suelto (KeyError -> 500 opaco), y toda la lógica de negocio vive en el
motor, no en la vista — así el motor se puede testear sin Flask.
"""
from __future__ import annotations

import logging
import threading

from flask import Blueprint, current_app, jsonify, request
from pydantic import BaseModel, ValidationError

from api.auth import require_api_key
from api.schemas import (
    AgcRequest, GainRequest, MuteRequest, RxTuneRequest, SampleRateRequest,
    ScanRequest, SquelchRequest, TxDeviationRequest, TxModeRequest,
    TxParamsRequest, TxPauseRequest, TxPlayRequest, TxStateRequest,
    TxTuneRequest, TxVolumeRequest,
)
from sdr import bandplan
from sdr.waveforms import MODE_DESCRIPTIONS

logger = logging.getLogger(__name__)
api_bp = Blueprint("api", __name__, url_prefix="/api")


def _engine():
    return current_app.config["RADIO_ENGINE"]


def validate(model: type[BaseModel]):
    """Valida request.json contra `model`. Devuelve la instancia validada o
    lanza `BadRequest` (capturado por el errorhandler de más abajo)."""
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise BadRequest(exc.errors())


class BadRequest(Exception):
    def __init__(self, errors):
        self.errors = errors


@api_bp.errorhandler(BadRequest)
def _handle_bad_request(exc: BadRequest):
    return jsonify({"error": "Petición inválida", "details": exc.errors}), 400


@api_bp.errorhandler(ValueError)
def _handle_value_error(exc: ValueError):
    return jsonify({"error": str(exc)}), 400


# --- GENERAL ---
@api_bp.route("/health", methods=["GET"])
def health():
    """Comprobación de salud del servicio (sin autenticar)."""
    return jsonify({"status": "ok"})


@api_bp.route("/status", methods=["GET"])
@require_api_key
def get_status():
    """Estado general y telemetría del SDR."""
    return jsonify(_engine().get_status())


@api_bp.route("/rx/spectrum", methods=["GET"])
@require_api_key
def rx_spectrum():
    """Espectro instantáneo (PSD en dB) del canal RX. Para tiempo real de
    verdad, prefiere el evento websocket `spectrum` (ver /realtime)."""
    engine = _engine()
    spec = engine.spectrum.psd_db
    return jsonify({
        "center_mhz": round(engine.rx_freq_hz / 1e6, 4),
        "span_hz": engine.sample_rate,
        "bins": len(spec),
        "rssi_db": round(engine.current_rssi_db, 2),
        "squelch_db": engine.squelch_threshold_db,
        "power_db": [round(float(v), 1) for v in spec],
    })


# --- RX / ESCÁNER ---
@api_bp.route("/rx/tune", methods=["POST"])
@require_api_key
def rx_tune():
    body = validate(RxTuneRequest)
    freq = _engine().set_rx_frequency(body.freq)
    return jsonify({"message": f"RX sintonizado a {freq:.3f} MHz. Escáner detenido.", "freq_mhz": freq})


@api_bp.route("/rx/gain", methods=["POST"])
@require_api_key
def rx_gain():
    body = validate(GainRequest)
    gain = _engine().set_rx_gain(body.gain)
    return jsonify({"message": f"Ganancia RF RX ajustada a {gain} dB", "gain_db": gain})


@api_bp.route("/rx/squelch", methods=["POST"])
@require_api_key
def rx_squelch():
    body = validate(SquelchRequest)
    _engine().set_squelch(body.threshold)
    return jsonify({"message": f"Squelch ajustado a {body.threshold} dB"})


@api_bp.route("/rx/mute", methods=["POST"])
@require_api_key
def rx_mute():
    body = validate(MuteRequest)
    _engine().set_mute(body.mute)
    return jsonify({"message": f"Altavoces RX {'silenciados' if body.mute else 'activados'}"})


@api_bp.route("/rx/scan", methods=["POST"])
@require_api_key
def rx_scan():
    body = validate(ScanRequest)
    _engine().set_scanner(body.enable, body.min_mhz, body.max_mhz, body.step_mhz)
    msg = "Escáner ACTIVADO. Buscando señales..." if body.enable else "Escáner DESACTIVADO."
    return jsonify({"message": msg})


@api_bp.route("/rx/discovered", methods=["GET"])
@require_api_key
def rx_discovered():
    engine = _engine()
    stations = engine.get_discovered_stations()
    return jsonify({
        "status": "scanning" if engine.scanner.enabled else "stopped",
        "total_found": len(stations),
        "stations": stations,
    })


@api_bp.route("/rx/discovered", methods=["DELETE"])
@require_api_key
def rx_clear_discovered():
    _engine().clear_discovered()
    return jsonify({"message": "Memoria de emisoras reiniciada."})


# --- TX ---
@api_bp.route("/tx/modes", methods=["GET"])
@require_api_key
def tx_modes():
    engine = _engine()
    return jsonify({
        "current": engine.waveform.mode_name,
        "available": [
            {"id": mode_id, "description": description}
            for mode_id, description in MODE_DESCRIPTIONS.items()
        ],
    })


@api_bp.route("/tx/mode", methods=["POST"])
@require_api_key
def tx_mode():
    body = validate(TxModeRequest)
    _engine().set_tx_mode(body.mode)
    return jsonify({"message": f"Modo TX = {body.mode}"})


@api_bp.route("/tx/params", methods=["POST"])
@require_api_key
def tx_params():
    body = validate(TxParamsRequest)
    _engine().set_tx_params(**body.model_dump(exclude_none=True))
    return jsonify({"message": "Parámetros TX actualizados"})


@api_bp.route("/tx/tune", methods=["POST"])
@require_api_key
def tx_tune():
    body = validate(TxTuneRequest)
    freq = _engine().set_tx_frequency(body.freq)
    return jsonify({"message": f"TX sintonizado a {freq:.3f} MHz", "freq_mhz": freq})


@api_bp.route("/tx/state", methods=["POST"])
@require_api_key
def tx_state():
    body = validate(TxStateRequest)
    _engine().set_tx_hardware(body.enable)
    return jsonify({"message": f"Hardware TX {'activado' if body.enable else 'desactivado'}"})


@api_bp.route("/tx/gain", methods=["POST"])
@require_api_key
def tx_gain():
    body = validate(GainRequest)
    gain = _engine().set_tx_gain(body.gain)
    return jsonify({"message": f"Ganancia RF TX ajustada a {gain} dB", "gain_db": gain})


@api_bp.route("/tx/volume", methods=["POST"])
@require_api_key
def tx_volume():
    body = validate(TxVolumeRequest)
    _engine().set_tx_volume(body.volume)
    return jsonify({"message": f"Volumen digital TX ajustado a x{body.volume}"})


@api_bp.route("/tx/deviation", methods=["POST"])
@require_api_key
def tx_deviation():
    body = validate(TxDeviationRequest)
    _engine().set_fm_deviation(body.deviation)
    return jsonify({"message": f"Desviación FM ajustada a {body.deviation} Hz"})


@api_bp.route("/tx/play", methods=["POST"])
@require_api_key
def tx_play():
    body = validate(TxPlayRequest)
    threading.Thread(target=_engine().load_audio_file, args=(body.file,), daemon=True).start()
    return jsonify({"message": "Procesando audio..."})


@api_bp.route("/tx/pause", methods=["POST"])
@require_api_key
def tx_pause():
    body = validate(TxPauseRequest)
    _engine().set_tx_paused(body.pause)
    return jsonify({"message": f"Audio TX {'pausado' if body.pause else 'reanudado'}"})


# --- ANÁLISIS DE SEÑAL ---
@api_bp.route("/analyze", methods=["GET"])
@require_api_key
def analyze():
    """Identifica el estándar de la señal sintonizada ahora mismo.

    Trabaja sobre la instantánea que va dejando el hilo de RX, así que no
    interrumpe la adquisición. Detecta OFDM y, si la separación entre
    subportadoras encaja con uno de los estándares conocidos, lo nombra
    (DVB-T, DAB+, LTE, 5G NR, WiFi).
    ---
    parameters:
      - name: samples
        in: query
        type: integer
        required: false
        description: Muestras máximas a analizar (por defecto 1000000).
    responses:
      200:
        description: Detecciones ordenadas por confianza.
    """
    try:
        max_samples = int(request.args.get("samples", 1_000_000))
    except ValueError:
        raise BadRequest([{"loc": ["samples"], "msg": "debe ser un entero"}])
    return jsonify(_engine().analyze_signal(max_samples=max_samples))


@api_bp.route("/rx/sample_rate", methods=["POST"])
@require_api_key
def rx_sample_rate():
    """Cambia el sample rate de RX (necesario para señales anchas).

    Para analizar WiFi o LTE hace falta muestrear mucho más rápido que para
    FM: un canal WiFi ocupa 20 MHz.
    """
    body = validate(SampleRateRequest)
    effective = _engine().set_sample_rate(int(body.sample_rate))
    return jsonify({
        "message": f"Sample rate ajustado a {effective/1e6:.6f} Msps",
        "sample_rate": effective,
    })


@api_bp.route("/rx/agc", methods=["POST"])
@require_api_key
def rx_agc():
    """Activa o desactiva el AGC de RX.

    Con el AGC activo la ganancia manual NO tiene efecto: la fija el propio
    AD9361. Para comparar potencias entre canales hay que desactivarlo.
    """
    body = validate(AgcRequest)
    engine = _engine()
    engine.backend.set_rx_agc(body.enable)
    if not body.enable:
        engine.backend.set_rx_gain(engine.rx_gain_db)
    return jsonify({
        "message": f"AGC de RX {'activado' if body.enable else 'desactivado'}",
        "agc": body.enable,
    })


# --- PLAN DE BANDAS ---
@api_bp.route("/bands", methods=["GET"])
@require_api_key
def bands():
    """Lista las bandas conocidas y si se puede emitir en ellas."""
    return jsonify({"bands": [b.as_dict() for b in bandplan.BANDS]})


@api_bp.route("/bands/channels", methods=["GET"])
@require_api_key
def band_channels():
    """Canales concretos de una banda (?band=DVB-T UHF).

    Sin parámetro devuelve todos los canales conocidos.
    """
    wanted = request.args.get("band")
    channels = bandplan.all_channels()
    if wanted:
        channels = [c for c in channels if c.band.lower() == wanted.lower()]
        if not channels:
            names = sorted({c.band for c in bandplan.all_channels()})
            raise BadRequest([{"loc": ["band"],
                               "msg": f"banda desconocida; opciones: {names}"}])
    return jsonify({"count": len(channels), "channels": [c.as_dict() for c in channels]})


@api_bp.route("/bands/lookup", methods=["GET"])
@require_api_key
def band_lookup():
    """Dice a qué banda pertenece una frecuencia (?freq_mhz=514)."""
    try:
        freq_mhz = float(request.args.get("freq_mhz", ""))
    except ValueError:
        raise BadRequest([{"loc": ["freq_mhz"], "msg": "debe ser un número en MHz"}])
    freq_hz = freq_mhz * 1e6
    band = bandplan.band_for(freq_hz)
    allowed, reason = bandplan.tx_is_allowed(freq_hz)
    return jsonify({
        "freq_mhz": freq_mhz,
        "band": band.as_dict() if band else None,
        "tx_allowed": allowed,
        "tx_reason": reason,
    })
