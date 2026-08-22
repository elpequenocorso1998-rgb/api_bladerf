"""
Identificación del estándar a partir de los parámetros OFDM medidos.

El discriminante es la SEPARACIÓN ENTRE SUBPORTADORAS (df = fs / Nfft).

Por qué esa y no `Nfft` a secas: `Nfft` depende del sample rate al que
capturemos (la misma señal muestreada más rápido da un Nfft mayor), mientras
que `df` es una propiedad física de la señal emitida y sale igual sin
importar cómo la muestreemos. Es, de hecho, el parámetro que define cada
estándar.

Medido en campo con la bladeRF sobre un múltiplex DVB-T real (canal 26,
514 MHz): df = 1116.1 Hz, frente a los 1116.07 Hz que fija el estándar para
el modo 8K. Es un identificador muy discriminante.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from sdr.analyzers.base import Detection, SignalAnalyzer
from sdr.analyzers.ofdm import (
    estimate_cfo_from_cp, estimate_ofdm_parameters, snap_guard_fraction,
)


@dataclass(frozen=True)
class OFDMStandard:
    name: str
    subcarrier_spacing_hz: float
    typical_bandwidth_hz: float
    guard_fractions: tuple[float, ...]
    notes: str = ""


#: Separaciones entre subportadoras de los estándares OFDM soportados.
OFDM_STANDARDS: tuple[OFDMStandard, ...] = (
    OFDMStandard("DVB-T 8K", 1116.07, 7.61e6, (1 / 4, 1 / 8, 1 / 16, 1 / 32),
                 "TDT europea, canal de 8 MHz, 6817 portadoras."),
    OFDMStandard("DVB-T 2K", 4464.29, 7.61e6, (1 / 4, 1 / 8, 1 / 16, 1 / 32),
                 "TDT modo 2K, 1705 portadoras."),
    OFDMStandard("DAB+", 1000.0, 1.536e6, (0.246,),
                 "Radio digital, modo I, 1536 portadoras."),
    OFDMStandard("LTE", 15000.0, 10e6, (0.0703, 0.25),
                 "CP normal (~7 %) o extendido (25 %)."),
    OFDMStandard("5G NR (mu=1)", 30000.0, 20e6, (0.0703,),
                 "Numerología mu=1."),
    OFDMStandard("5G NR (mu=2)", 60000.0, 40e6, (0.0703, 0.25),
                 "Numerología mu=2."),
    OFDMStandard("WiFi 802.11a/g/n", 312500.0, 16.6e6, (0.25, 0.125),
                 "Canal de 20 MHz, Nfft=64, CP de 0.8 us."),
)

#: Tolerancia relativa al comparar la separación medida con la del estándar.
SPACING_TOLERANCE = 0.12


def identify_ofdm_standard(subcarrier_spacing_hz: float,
                           guard_fraction: float | None = None
                           ) -> tuple[OFDMStandard, float] | None:
    """Empareja una separación medida con un estándar conocido.

    Devuelve (estándar, confianza 0..1) o None si no encaja en ninguno.
    """
    if subcarrier_spacing_hz <= 0:
        return None

    best: OFDMStandard | None = None
    best_err = np.inf
    for std in OFDM_STANDARDS:
        err = abs(subcarrier_spacing_hz - std.subcarrier_spacing_hz) / std.subcarrier_spacing_hz
        if err < best_err:
            best_err, best = err, std

    if best is None or best_err > SPACING_TOLERANCE:
        return None

    # La confianza cae linealmente con el error relativo de separación.
    confidence = float(np.clip(1.0 - best_err / SPACING_TOLERANCE, 0.0, 1.0))

    # Si además la guarda medida coincide con una de las del estándar, sube.
    if guard_fraction is not None and best.guard_fractions:
        gerr = min(abs(guard_fraction - g) / g for g in best.guard_fractions)
        if gerr < 0.35:
            confidence = min(1.0, confidence + 0.15)

    return best, confidence


class StandardsAnalyzer(SignalAnalyzer):
    """Identifica el estándar de una señal OFDM (LTE, 5G, WiFi, DVB-T, DAB)."""

    name = "standards"
    min_samples = 32768

    def analyze(self, iq: np.ndarray, sample_rate: float,
                center_freq_hz: float) -> list[Detection]:
        x = self._normalize(iq)
        params = estimate_ofdm_parameters(x, sample_rate)
        if params is None:
            return []

        snapped = snap_guard_fraction(params.n_fft, params.n_cp)
        guard_fraction = snapped[0] if snapped else params.guard_fraction

        match = identify_ofdm_standard(params.subcarrier_spacing_hz, guard_fraction)
        if match is None:
            return []

        std, confidence = match
        cfo = estimate_cfo_from_cp(iq, sample_rate, params.n_fft, params.n_cp)

        details = params.as_dict()
        details.update({
            "guard_fraction_snapped": (
                f"1/{int(round(1 / snapped[0]))}" if snapped else None
            ),
            "cfo_hz": round(cfo, 2),
            "standard_spacing_hz": std.subcarrier_spacing_hz,
            "spacing_error_pct": round(
                100 * abs(params.subcarrier_spacing_hz - std.subcarrier_spacing_hz)
                / std.subcarrier_spacing_hz, 3),
            "notes": std.notes,
        })

        return [
            Detection(
                standard=std.name,
                # Se combina la confianza de "esto es OFDM" con la de "es este
                # estándar concreto": ambas tienen que sostenerse.
                confidence=float(params.confidence * confidence),
                center_freq_hz=center_freq_hz,
                bandwidth_hz=self.occupied_bandwidth(iq, sample_rate),
                details=details,
            )
        ]


def clipping_fraction(iq: np.ndarray, threshold: float = 0.995) -> float:
    """Fracción de muestras saturadas (|I| o |Q| pegados al fondo de escala).

    Importa mucho más de lo que parece: en pruebas con DVB-T real, un 4.7 %
    de muestras saturadas bastaba para que la autocorrelación del prefijo
    cíclico dejara de encontrar la señal por completo. Los canales MÁS
    fuertes eran justo los que fallaban. Ante una detección negativa, lo
    primero que hay que mirar es esto.
    """
    if len(iq) == 0:
        return 0.0
    return float(np.mean((np.abs(iq.real) >= threshold) | (np.abs(iq.imag) >= threshold)))
