"""
Contrato común de los analizadores de señal.

Un `SignalAnalyzer` recibe un bloque contiguo de IQ (ya a un sample rate
conocido) y devuelve cero o más `Detection`. No toca hardware, no tiene
hilos y no guarda estado entre llamadas: así cada analizador se puede
testear con IQ sintético generado en el propio test.

Alcance deliberado: estos analizadores **detectan, miden y sincronizan**
contra los canales de sincronización públicos de cada estándar (que es lo
que hace cualquier analizador de espectro comercial). No decodifican
tráfico de usuario.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Detection:
    """Una señal identificada dentro del bloque analizado."""

    standard: str                  # "LTE", "5G-NR", "WiFi", "DVB-T", "GSM", ...
    confidence: float              # 0..1
    center_freq_hz: float          # centro absoluto estimado
    bandwidth_hz: float            # ancho ocupado estimado
    snr_db: float = float("nan")
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "standard": self.standard,
            "confidence": round(float(self.confidence), 4),
            "center_freq_mhz": round(self.center_freq_hz / 1e6, 6),
            "bandwidth_khz": round(self.bandwidth_hz / 1e3, 3),
            "snr_db": None if np.isnan(self.snr_db) else round(float(self.snr_db), 2),
            "details": self.details,
        }


class SignalAnalyzer(abc.ABC):
    """Analizador de un estándar concreto."""

    #: Nombre corto, usado en la API y el dashboard.
    name: str = "unknown"

    #: Sample rate al que el analizador espera trabajar. El motor se encarga
    #: de sintonizar/remuestrear antes de llamar. `None` = cualquiera.
    preferred_sample_rate: float | None = None

    #: Muestras mínimas necesarias para que la detección sea fiable.
    min_samples: int = 8192

    @abc.abstractmethod
    def analyze(self, iq: np.ndarray, sample_rate: float,
                center_freq_hz: float) -> list[Detection]:
        """Analiza un bloque de IQ y devuelve las detecciones encontradas."""

    # --- utilidades compartidas ---

    @staticmethod
    def _normalize(iq: np.ndarray) -> np.ndarray:
        """Quita DC y normaliza a potencia unidad.

        El DC importa: el AD9361 mete un spur de continua que, si no se
        elimina, domina cualquier autocorrelación y produce falsos positivos
        en todos los detectores basados en correlación.
        """
        iq = np.asarray(iq, dtype=np.complex64)
        iq = iq - iq.mean()
        power = float(np.mean(np.abs(iq) ** 2))
        if power > 0:
            iq = iq / np.sqrt(power)
        return iq

    @staticmethod
    def occupied_bandwidth(iq: np.ndarray, sample_rate: float,
                           fraction: float = 0.99) -> float:
        """Ancho de banda ocupado (por defecto el 99 % de la potencia)."""
        n = min(len(iq), 65536)
        spec = np.abs(np.fft.fftshift(np.fft.fft(iq[:n] * np.hanning(n)))) ** 2
        total = spec.sum()
        if total <= 0:
            return 0.0
        # Ventana creciente alrededor del pico hasta capturar `fraction`.
        csum = np.cumsum(spec)
        target = fraction * total
        lo_idx = np.searchsorted(csum, (1 - fraction) / 2 * total)
        hi_idx = np.searchsorted(csum, total - (1 - fraction) / 2 * total)
        return float((hi_idx - lo_idx) / n * sample_rate)
