"""
Esquemas de validación de las peticiones de la API.

La versión original hacía `request.json['freq']` directamente: si faltaba
la clave o tenía el tipo equivocado, Flask devolvía un 500 con una traza
interna. Aquí cada endpoint valida su cuerpo con pydantic y, si falla,
la API responde 400 con un mensaje claro (ver `api.routes.validate`).
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class RxTuneRequest(BaseModel):
    freq: float = Field(..., description="Frecuencia RX en MHz")


class TxTuneRequest(BaseModel):
    freq: float = Field(..., description="Frecuencia TX en MHz")


class GainRequest(BaseModel):
    gain: int = Field(..., description="Ganancia en dB")


class SquelchRequest(BaseModel):
    threshold: float = Field(..., description="Umbral de squelch en dB")


class MuteRequest(BaseModel):
    mute: bool


class ScanRequest(BaseModel):
    enable: bool = False
    min_mhz: Optional[float] = None
    max_mhz: Optional[float] = None
    step_mhz: Optional[float] = Field(None, gt=0)


class TxModeRequest(BaseModel):
    mode: str


class TxParamsRequest(BaseModel):
    amplitude: Optional[float] = Field(None, ge=0.0, le=1.0)
    tone_freq: Optional[float] = None
    tone_freq2: Optional[float] = None
    am_mod_index: Optional[float] = Field(None, ge=0.0, le=1.0)
    sweep_start: Optional[float] = None
    sweep_stop: Optional[float] = None
    sweep_time: Optional[float] = Field(None, gt=0)


class TxStateRequest(BaseModel):
    enable: bool


class TxVolumeRequest(BaseModel):
    volume: float = Field(..., ge=0.0)


class TxDeviationRequest(BaseModel):
    deviation: float = Field(..., ge=0.0)


class TxPlayRequest(BaseModel):
    file: str = Field(..., min_length=1)


class TxPauseRequest(BaseModel):
    pause: bool


class SampleRateRequest(BaseModel):
    """Sample rate de RX en muestras por segundo.

    El AD9361 de la BladeRF 2.0 admite [520834, 61440000], pero sobre USB 3.0
    el streaming sostenido se queda en torno a 40 Msps.
    """
    sample_rate: int = Field(..., ge=520_834, le=61_440_000)


class AgcRequest(BaseModel):
    enable: bool


class AutoGainRequest(BaseModel):
    """Nivel objetivo del ajuste automático de ganancia.

    -20 dBFS deja unos 20 dB de margen antes de saturar, suficiente para los
    picos de una señal modulada sin desperdiciar rango del ADC.
    """
    target_dbfs: float = Field(default=-20.0, ge=-60.0, le=-3.0)


class RecordStartRequest(BaseModel):
    """Arranque de una grabación."""
    name: Optional[str] = Field(default=None, max_length=40,
                                description="Sufijo para el nombre del fichero")
    max_seconds: Optional[float] = Field(default=None, gt=0, le=7200,
                                         description="Corta sola al llegar aquí")


class AiFileRequest(BaseModel):
    file: str = Field(..., description="Nombre de la grabación (no una ruta)")
    language: str = Field(default="spanish", description="Idioma para Whisper")


class AiEnhanceRequest(BaseModel):
    file: str
    # Menos ancho de banda comprime más: limpia más pero degrada más.
    bandwidth: float = Field(default=6.0, ge=1.5, le=24.0)


class AiCutRequest(BaseModel):
    file: str
    start: float = Field(..., ge=0)
    end: float = Field(..., gt=0)
