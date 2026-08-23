"""
Detección de GSM (2G) por el canal de corrección de frecuencia (FCCH).

Idea
----
La ráfaga FCCH (Frequency Correction Burst) de GSM son 148 bits puestos a
cero. GSM modula en GMSK con índice 0.5: una secuencia de ceros produce una
desviación de frecuencia CONSTANTE de +symbol_rate/4 sobre la portadora — es
decir, un tono puro desplazado, no una señal modulada. El BTS emite esta
ráfaga periódicamente (en el timeslot 0 de ciertas tramas) precisamente para
que el móvil pueda enganchar su AFC con ella.

    symbol_rate = 1625000/6 Hz = 270833.33 sps   (exacto, de la especificación)
    FCCH_OFFSET = symbol_rate / 4 = 67708.33 Hz

Verificado sobre el aire (Pamplona, 2026-08-23): ARFCN46 de GSM900
(944.2 MHz) da un tono con fracción 0.58-0.71 de las ventanas analizadas y
un desplazamiento medio de 68 138-68 408 Hz frente a los 67 708,33 Hz
teóricos — error entre 0,7 % y 1,0 %, repetible en 5 capturas independientes.
Un canal vacío (970 MHz, control negativo) da fracción 0,03.

Método
------
1. Se calcula la frecuencia instantánea de la señal: la derivada de la fase,
   angle(x[n] * conj(x[n-1])) * fs / (2*pi).
2. Se recorre en ventanas cortas (0,5 ms: unos 135 símbolos, menor que los
   148 bits de la ráfaga) y se mide qué fracción de cada ventana cae dentro
   de una tolerancia alrededor de FCCH_OFFSET.
3. La mejor ventana del bloque da la puntuación. Un tono puro sostenido en
   una fracción alta de una ventana es la firma del FCCH; ruido o una
   portadora modulada no la producen (la fase varía, no se mantiene).

No requiere ningún sample rate concreto siempre que sea suficiente para
resolver ±68 kHz sin plegarse (con margen, 1 Msps o más).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from sdr.analyzers.base import Detection, SignalAnalyzer

#: Símbolos por segundo del GMSK de GSM. Valor exacto de la especificación:
#: la portadora de referencia es 13 MHz y el símbolo se deriva como
#: 1625000/6 Hz.
GSM_SYMBOL_RATE_HZ = 1_625_000 / 6

#: Desplazamiento del tono FCCH sobre la portadora: symbol_rate/4.
FCCH_OFFSET_HZ = GSM_SYMBOL_RATE_HZ / 4

#: Duración de una ráfaga GSM (156.25 símbolos) y de un timeslot.
BURST_SYMBOLS = 156.25
BURST_DURATION_S = BURST_SYMBOLS / GSM_SYMBOL_RATE_HZ

#: Ancho de canal GSM.
GSM_CHANNEL_HZ = 200_000.0

#: Tolerancia de la ventana de detección alrededor de FCCH_OFFSET. Con el
#: VCTCXO del bladeRF, un error del 1 % (≈680 Hz) es normal; 5 kHz da margen
#: de sobra sin confundirse con una portadora modulada cercana.
_TOLERANCE_HZ = 5_000.0


@dataclass
class FCCHDetection:
    tone_fraction: float          # 0..1, fracción de la mejor ventana en el tono
    offset_hz: float              # desplazamiento medio medido
    offset_error_pct: float       # error relativo frente al valor teórico
    confidence: float


def detect_fcch(iq: np.ndarray, sample_rate: float,
                window_s: float = 0.0005,
                min_confidence: float = 0.35) -> FCCHDetection | None:
    """Busca la ráfaga FCCH en un bloque de IQ ya centrado en el canal.

    Recorre el bloque en ventanas deslizantes y se queda con la que tenga
    mayor fracción de muestras dentro de la tolerancia alrededor del tono
    esperado. Un canal GSM real con tráfico intercala ráfagas FCCH entre
    otras (voz, señalización), así que basta con que APAREZCA una ventana
    limpia, no con que todo el bloque sea FCCH.
    """
    x = np.asarray(iq, dtype=np.complex128)
    if len(x) < 3:
        return None

    inst_freq = np.angle(x[1:] * np.conj(x[:-1])) * sample_rate / (2 * np.pi)

    win = max(8, int(window_s * sample_rate))
    if win >= len(inst_freq):
        win = len(inst_freq)

    best_fraction = 0.0
    best_offset = 0.0
    step = max(1, win // 2)
    for start in range(0, max(1, len(inst_freq) - win + 1), step):
        seg = inst_freq[start:start + win]
        near = np.abs(seg - FCCH_OFFSET_HZ) < _TOLERANCE_HZ
        fraction = float(np.mean(near))
        if fraction > best_fraction:
            best_fraction = fraction
            best_offset = float(np.mean(seg[near])) if fraction > 0 else 0.0

    if best_fraction < min_confidence:
        return None

    error_pct = 100.0 * abs(best_offset - FCCH_OFFSET_HZ) / FCCH_OFFSET_HZ

    # La confianza combina cuánto de "tono puro" hay (fracción de la
    # ventana) con cuánto se acerca el desplazamiento medido al teórico: un
    # tono ancho pero desplazado no es FCCH, es otra cosa.
    accuracy = max(0.0, 1.0 - error_pct / 15.0)
    confidence = float(np.clip(best_fraction * accuracy, 0.0, 1.0))

    return FCCHDetection(
        tone_fraction=round(best_fraction, 4),
        offset_hz=round(best_offset, 1),
        offset_error_pct=round(error_pct, 3),
        confidence=confidence,
    )


def burst_power_envelope(iq: np.ndarray, sample_rate: float) -> np.ndarray:
    """Envolvente de potencia por ráfaga (una muestra por timeslot de 577 µs).

    Un canal GSM activo muestra ráfagas de potencia periódicas (el TDMA de 8
    timeslots); un canal vacío o una portadora continua no. Sirve como pista
    adicional, no como detector por sí solo: la resolución temporal es
    gruesa.
    """
    win = max(1, int(BURST_DURATION_S * sample_rate))
    n = len(iq) // win
    if n == 0:
        return np.array([])
    trimmed = iq[: n * win].reshape(n, win)
    return 10.0 * np.log10(np.mean(np.abs(trimmed) ** 2, axis=1) + 1e-20)


def arfcn_for_frequency(freq_hz: float) -> dict | None:
    """Traduce una frecuencia a su ARFCN GSM, si cae en una banda conocida.

    Solo GSM900 (P-GSM: 1-124) y DCS1800 (512-885), que son las que se ven
    en España/Europa. Las fórmulas son las de la especificación 3GPP 45.005.
    """
    f_mhz = freq_hz / 1e6
    if 935.2 <= f_mhz <= 959.8:
        n = round((f_mhz - 935.2) / 0.2) + 1
        return {"arfcn": n, "band": "GSM900"}
    if 1805.2 <= f_mhz <= 1879.8:
        n = round((f_mhz - 1805.2) / 0.2) + 512
        return {"arfcn": n, "band": "DCS1800"}
    return None


class GSMAnalyzer(SignalAnalyzer):
    """Detector de GSM (2G) por el tono FCCH."""

    name = "gsm"
    #: Al menos un par de ráfagas para que la ventana deslizante tenga
    #: margen de sobra.
    min_samples = 4096

    def analyze(self, iq: np.ndarray, sample_rate: float,
                center_freq_hz: float) -> list[Detection]:
        # No tiene sentido buscar un tono de 68 kHz si el sample rate no lo
        # resuelve con margen (Nyquist debe superarlo cómodamente).
        if sample_rate < 4 * FCCH_OFFSET_HZ:
            return []

        arfcn = arfcn_for_frequency(center_freq_hz)

        fcch = detect_fcch(iq - np.mean(iq), sample_rate)
        if fcch is None:
            return []

        envelope = burst_power_envelope(iq, sample_rate)
        burst_variation = float(np.std(envelope)) if len(envelope) > 1 else 0.0

        return [
            Detection(
                standard="GSM (FCCH)",
                confidence=fcch.confidence,
                center_freq_hz=center_freq_hz,
                bandwidth_hz=GSM_CHANNEL_HZ,
                details={
                    "tone_fraction": fcch.tone_fraction,
                    "offset_hz": fcch.offset_hz,
                    "expected_offset_hz": round(FCCH_OFFSET_HZ, 1),
                    "offset_error_pct": fcch.offset_error_pct,
                    "symbol_rate_hz": round(GSM_SYMBOL_RATE_HZ, 2),
                    "arfcn": arfcn,
                    "burst_power_std_db": round(burst_variation, 2),
                    "notes": (
                        "Tono FCCH: 148 bits a cero en GMSK producen una "
                        "desviación de frecuencia constante de symbol_rate/4 "
                        "sobre la portadora. Es la firma que usan los móviles "
                        "para el AFC."
                    ),
                },
            )
        ]
