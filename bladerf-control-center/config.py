"""
Configuración centralizada de la aplicación.

Todo se lee de variables de entorno (con valores por defecto razonables)
para poder desplegar el mismo código en distintas máquinas / bandas sin
tocar el código fuente. Copia `.env.example` a `.env` y ajusta a tu gusto.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv es opcional; si no está, se usan solo las env vars reales

BASE_DIR = Path(__file__).resolve().parent


def _bool_env(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Config:
    # --- Backend de hardware ---
    # "simulated" no requiere ningún dispositivo conectado: genera IQ sintético
    # para RX y descarta el TX. Útil para desarrollar/probar la app entera
    # (dashboard, API, DSP) sin tener una BladeRF a mano.
    backend: str = os.getenv("SDR_BACKEND", "simulated")

    # --- Parámetros de radio por defecto ---
    center_freq_mhz: float = float(os.getenv("SDR_FREQ_MHZ", "92.2"))
    rx_gain_db: int = int(os.getenv("SDR_RX_GAIN", "0"))
    tx_gain_db: int = int(os.getenv("SDR_TX_GAIN", "15"))
    sample_rate: int = int(os.getenv("SDR_SAMPLE_RATE", "1000000"))
    audio_rate: int = int(os.getenv("SDR_AUDIO_RATE", "50000"))
    buffer_size: int = int(os.getenv("SDR_BUFFER_SIZE", "16384"))

    # --- Límites de seguridad / cumplimiento normativo ---
    # Ajusta estos límites a lo que tu licencia/hardware permitan.
    # La API rechaza cualquier valor fuera de rango con 400 en vez de
    # dejar que el hardware reciba un valor arbitrario.
    freq_min_mhz: float = float(os.getenv("SDR_FREQ_MIN_MHZ", "47"))
    freq_max_mhz: float = float(os.getenv("SDR_FREQ_MAX_MHZ", "6000"))
    # El rango de ganancia de RX del AD9361 en la BladeRF 2.0 es [-15, 60] dB.
    # Estaba fijado a 0 como mínimo, lo que impedía bajar lo suficiente en
    # emisoras locales muy fuertes: a 0 dB todavía saturaban los picos.
    gain_min_db: int = int(os.getenv("SDR_GAIN_MIN", "-15"))
    gain_max_db: int = int(os.getenv("SDR_GAIN_MAX", "60"))
    tx_default_enabled: bool = _bool_env("SDR_TX_DEFAULT_ENABLED", False)

    # AGC de RX. Con el AGC del AD9361 activo, la ganancia manual NO tiene
    # efecto ninguno. Por defecto apagado para que el control de ganancia
    # del dashboard sirva de algo y para poder comparar potencias entre
    # canales durante un barrido.
    rx_agc: bool = _bool_env("SDR_RX_AGC", False)

    # Permite emitir fuera de las bandas marcadas como libres en
    # `sdr.bandplan`. Actívalo solo si tienes licencia para la banda: emitir
    # en FM comercial, aviación, móvil o TDT es ilegal y peligroso.
    tx_override_bandplan: bool = _bool_env("SDR_TX_OVERRIDE_BANDPLAN", False)

    # Dónde corre el DSP del camino caliente del RX (demodulación, espectro,
    # RSSI): "auto" (CUDA si hay, CPU si no), "cuda" o "cpu". A 9,142857
    # Msps el camino de CPU consumía ~69 % de un nucleo; en GPU casi nada.
    dsp_device: str = os.getenv("SDR_DSP_DEVICE", "auto")

    # Si es True, además de transmitir el audio demodulado al navegador por
    # WebSocket, también se reproduce por los altavoces de la propia máquina
    # que corre el servidor (comportamiento de la versión original). Por
    # defecto apagado: el "control center" está pensado para usarse en
    # remoto desde el navegador.
    local_audio_playback: bool = _bool_env("SDR_LOCAL_AUDIO_PLAYBACK", False)

    # --- Servidor ---
    host: str = os.getenv("SDR_HOST", "0.0.0.0")
    port: int = int(os.getenv("SDR_PORT", "5000"))
    debug: bool = _bool_env("SDR_DEBUG", False)

    # --- Seguridad ---
    # Si se define, todas las rutas /api/* exigen la cabecera X-API-Key.
    # Déjalo vacío solo en redes de laboratorio de confianza.
    api_key: str = os.getenv("SDR_API_KEY", "")

    # Orígenes permitidos por CORS. El frontend de Next.js vive en otro
    # puerto, así que necesita estar aquí para que el navegador no bloquee
    # las llamadas a /api/*.
    cors_origins: str = os.getenv("SDR_CORS_ORIGINS", "*")

    # --- Persistencia ---
    settings_path: Path = BASE_DIR / "data" / "settings.json"

    # --- Logging ---
    log_level: str = os.getenv("SDR_LOG_LEVEL", "INFO")


config = Config()
