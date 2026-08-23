"""
Empuje en tiempo real por WebSocket (Socket.IO).

El dashboard original sondeaba `/api/rx/spectrum` cada 60 ms, `/api/status`
cada 700 ms y `/api/rx/discovered` cada 1500 ms con `fetch()` — funciona,
pero desperdicia peticiones HTTP completas (con sus cabeceras) para datos
que cambian constantemente, y el audio demodulado ni siquiera llegaba al
navegador (solo se oía por los altavoces del servidor).

Aquí el motor empuja tres flujos por WebSocket en cuanto hay datos nuevos:
  - "spectrum": PSD (para el analizador de espectro + waterfall)
  - "status":   telemetría general (RSSI, frecuencias, modo TX, etc.)
  - "audio":    PCM16 mono del audio demodulado, para reproducirse en el
                navegador con la Web Audio API (control remoto real).
  - "station_found": una emisora nueva descubierta por el escáner.
"""
from __future__ import annotations

import logging

import numpy as np
from flask_socketio import SocketIO

from config import config
from sdr.engine import RadioEngine

logger = logging.getLogger(__name__)


def register_socket_events(socketio: SocketIO, engine: RadioEngine) -> None:
    @socketio.on("connect")
    def _on_connect(auth):
        # Mismo esquema de API key que la REST: si config.api_key está
        # definida, el cliente debe mandarla en `io(url, {auth: {api_key}})`.
        if config.api_key:
            provided = (auth or {}).get("api_key", "")
            if provided != config.api_key:
                logger.warning("Conexión WebSocket rechazada: API key inválida o ausente.")
                return False
        logger.info("Cliente WebSocket conectado.")
        socketio.emit("status", engine.get_status())

    @socketio.on("disconnect")
    def _on_disconnect():
        logger.info("Cliente WebSocket desconectado.")

    def _push_spectrum(psd_db: np.ndarray, rssi_db: float) -> None:
        # Paridad REST/WS: mismos campos que /api/rx/spectrum para que el cliente pueda intercambiar ambos.
        socketio.emit("spectrum", {
            "power_db": psd_db.round(1).tolist(),
            "rssi_db": round(rssi_db, 2),
            "squelch_db": engine.squelch_threshold_db,
            "center_mhz": round(engine.rx_freq_hz / 1e6, 4),
            "span_hz": int(engine.sample_rate),
            "bins": len(psd_db),
        })

    def _push_status(status: dict) -> None:
        socketio.emit("status", status)

    def _push_audio(audio: np.ndarray) -> None:
        # PCM16 little-endian mono: barato de decodificar en el navegador
        # con un AudioWorklet / ScriptProcessor.
        pcm16 = np.clip(audio * 32767.0, -32768, 32767).astype("<i2")
        socketio.emit("audio", pcm16.tobytes())

    def _push_station_found(freq_mhz: float, rssi_db: float) -> None:
        socketio.emit("station_found", {"freq_mhz": freq_mhz, "rssi_db": rssi_db})

    engine.on_spectrum = _push_spectrum
    engine.on_status = _push_status
    engine.on_audio_frame = _push_audio
    engine.on_station_found = _push_station_found
