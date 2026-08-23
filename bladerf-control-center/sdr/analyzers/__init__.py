"""
Analizadores de señal por estándar.

`build_default_analyzers()` devuelve la lista que usa el motor. Añadir un
estándar nuevo es escribir una subclase de `SignalAnalyzer` y sumarla aquí.
"""
from __future__ import annotations

from sdr.analyzers.base import Detection, SignalAnalyzer
from sdr.analyzers.gsm import GSMAnalyzer, detect_fcch
from sdr.analyzers.ofdm import (
    OFDMAnalyzer, OFDMParameters, cyclic_autocorrelation,
    estimate_cfo_from_cp, estimate_ofdm_parameters, refine_cp_length,
    snap_guard_fraction,
)
from sdr.analyzers.standards import StandardsAnalyzer, identify_ofdm_standard

__all__ = [
    "Detection",
    "SignalAnalyzer",
    "OFDMAnalyzer",
    "OFDMParameters",
    "GSMAnalyzer",
    "StandardsAnalyzer",
    "detect_fcch",
    "build_default_analyzers",
    "cyclic_autocorrelation",
    "estimate_cfo_from_cp",
    "estimate_ofdm_parameters",
    "identify_ofdm_standard",
    "refine_cp_length",
    "snap_guard_fraction",
]


def build_default_analyzers() -> list[SignalAnalyzer]:
    return [StandardsAnalyzer(), OFDMAnalyzer(), GSMAnalyzer()]
