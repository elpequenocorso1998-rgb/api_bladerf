"""
Punto de entrada de la aplicación.

Arranca Flask + Socket.IO, construye el motor de radio (con el backend
que indique SDR_BACKEND: 'simulated' por defecto, 'bladerf' para
hardware real), registra la API REST, los eventos WebSocket y sirve el
dashboard.

Ejecutar:
    python app.py

Variables de entorno relevantes: ver config.py / .env.example
"""
from __future__ import annotations

import atexit
import logging
import signal

from flasgger import Swagger
from flask import Flask, render_template
from flask_cors import CORS
from flask_socketio import SocketIO

from api.routes import api_bp
from config import config
from realtime.socket_events import register_socket_events
from sdr.engine import RadioEngine
from sdr.hal import create_backend

logging.basicConfig(
    level=getattr(logging, config.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger("bladerf_control_center")


def create_app() -> tuple[Flask, SocketIO, RadioEngine]:
    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    app.url_map.strict_slashes = False

    # El frontend de Next.js corre en otro origen (localhost:3000, dentro de
    # Docker) y el navegador llama a esta API directamente, así que sin CORS
    # todas las peticiones se quedan en el preflight.
    CORS(app, resources={r"/api/*": {"origins": config.cors_origins}})

    swagger_config = {
        "headers": [],
        "specs": [{"endpoint": "apispec", "route": "/apispec.json",
                   "rule_filter": lambda r: True, "model_filter": lambda t: True}],
        "swagger_ui": True,
        "specs_route": "/apidocs/",
        "title": "BladeRF Control Center API",
        "description": "API REST SDR (formas de onda, escáner, squelch, telemetría, espectro)",
    }
    Swagger(app, config=swagger_config)

    backend = create_backend(config.backend, rx_agc=config.rx_agc)
    engine = RadioEngine(
        backend,
        settings_path=config.settings_path,
        sample_rate=config.sample_rate,
        audio_rate=config.audio_rate,
        buffer_size=config.buffer_size,
        freq_limits_mhz=(config.freq_min_mhz, config.freq_max_mhz),
        gain_limits_db=(config.gain_min_db, config.gain_max_db),
        dsp_device=config.dsp_device,
    )
    engine.tx_override_bandplan = config.tx_override_bandplan
    app.config["RADIO_ENGINE"] = engine
    app.register_blueprint(api_bp)

    @app.route("/")
    def dashboard():
        return render_template("dashboard.html", backend_name=type(backend).__name__)

    socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")
    register_socket_events(socketio, engine)

    if config.local_audio_playback:
        # Import perezoso: `sounddevice` exige la librería nativa PortAudio
        # instalada en el sistema. Si no se usa reproducción local (el modo
        # por defecto, todo va al navegador), no debe hacer falta para
        # arrancar el servidor.
        from sdr.local_audio import LocalAudioPlayer

        player = LocalAudioPlayer(config.audio_rate)
        player.start()
        original_hook = engine.on_audio_frame

        def _combined_audio_hook(audio):
            player.push(audio)
            if original_hook:
                original_hook(audio)

        engine.on_audio_frame = _combined_audio_hook
        atexit.register(player.stop)

    engine.start(
        initial_freq_hz=int(config.center_freq_mhz * 1e6),
        initial_rx_gain=config.rx_gain_db,
        initial_tx_gain=config.tx_gain_db,
    )
    atexit.register(engine.stop)

    return app, socketio, engine


# `create_app()` NO se llama a nivel de módulo: importarlo (lo hacen los
# tests con `from app import create_app`) no debe abrir la placa ni arrancar
# hilos. Antes esa llamada vivía fuera del `__main__` y el primer test
# heredaba un motor ya conectado, que ocupaba la BladeRF y hacía que la
# segunda conexión fallara con NoDevError.
if __name__ == "__main__":
    app, socketio, radio_engine = create_app()
    logger.info("Backend de hardware: %s", config.backend)
    logger.info("Dashboard web:  http://%s:%s/", config.host, config.port)
    logger.info("Swagger UI:     http://%s:%s/apidocs/", config.host, config.port)
    if config.backend == "simulated":
        logger.warning(
            "Ejecutando en modo SIMULADO (sin hardware real). "
            "Define SDR_BACKEND=bladerf para usar una BladeRF conectada."
        )

    # Un SIGTERM/SIGINT normal (kill, make stop, Ctrl+C) debe salir por
    # SystemExit para que el atexit de arriba ejecute engine.stop() y
    # persista la última frecuencia/ganancia. Sin esto, un `kill` mata al
    # proceso sin atexit y el estado en disco queda el de la última vez que
    # se guardó, no el real.
    def _shutdown(signum, _frame):
        logger.info("Señal %s recibida: apagando con persistencia de estado.", signum)
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    socketio.run(app, host=config.host, port=config.port, debug=config.debug,
                 use_reloader=False, allow_unsafe_werkzeug=True)
