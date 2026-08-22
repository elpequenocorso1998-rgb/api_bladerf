"""
Enums de bajo nivel para la interfaz síncrona de BladeRF.

La versión anterior de este proyecto definía un `MockEnum` a mano y unos
enteros (`BLADERF_RX_X1 = 0`, ...) para simular los enums reales de la
librería `bladerf`. El problema es que si la librería real está instalada
pero con otros valores internos, ese hack pasa valores incorrectos al
hardware sin avisar — un bug silencioso y potencialmente peligroso al
tratarse de RF.

Aquí se importan los enums reales cuando la librería está disponible, y
solo se usa un mirror local (marcado explícitamente) cuando no lo está,
lo cual únicamente es válido para el backend simulado.

IMPORTANTE (bug corregido): los enums NO viven en el paquete `bladerf`
sino en el submódulo `bladerf._bladerf`. La versión anterior hacía
`bladerf.ChannelLayout`, que lanza AttributeError incluso con los bindings
oficiales instalados y correctos — es decir, el mirror local se usaba
SIEMPRE, incluso hablando con hardware real. Verificado con bladerf 1.4.0:

    >>> import bladerf; hasattr(bladerf, "ChannelLayout")
    False
    >>> from bladerf import _bladerf; _bladerf.ChannelLayout.RX_X1
    <ChannelLayout.RX_X1: 0>
"""
from __future__ import annotations

import logging
from enum import IntEnum

logger = logging.getLogger(__name__)

try:
    # Los bindings de Nuand exponen los enums en el submódulo CFFI, no en el
    # paquete raíz. Se intenta primero el submódulo y se cae al paquete por si
    # una versión futura los reexporta.
    try:
        from bladerf import _bladerf as _bl
    except ImportError:
        import bladerf as _bl  # type: ignore[no-redef]

    ChannelLayoutRX = _bl.ChannelLayout.RX_X1
    ChannelLayoutTX = _bl.ChannelLayout.TX_X1
    FormatSC16Q11 = _bl.Format.SC16_Q11

    # `GainMode.Default` en la BladeRF 2.0 significa SlowAttack_AGC: el AGC del
    # AD9361 pisa cualquier ganancia que escribas. Para que un control de
    # ganancia manual sirva de algo hay que poner el canal en `Manual`.
    GainModeManual = _bl.GainMode.Manual
    GainModeSlowAGC = _bl.GainMode.SlowAttack_AGC
    GainModeFastAGC = _bl.GainMode.FastAttack_AGC

    BLADERF_AVAILABLE = True

except (ImportError, AttributeError):
    logger.warning(
        "No se pudieron importar los enums reales de 'bladerf' "
        "(librería no instalada o API distinta). Se usan mirrors locales: "
        "válido para el backend simulado, pero para hardware real instala "
        "los bindings oficiales de Nuand (`pip install bladerf`)."
    )

    class ChannelLayout(IntEnum):
        RX_X1 = 0
        TX_X1 = 1
        RX_X2 = 2
        TX_X2 = 3

    class Format(IntEnum):
        SC16_Q11 = 0
        SC16_Q11_META = 1

    class GainMode(IntEnum):
        Default = 0
        Manual = 1
        FastAttack_AGC = 2
        SlowAttack_AGC = 3
        Hybrid_AGC = 4

    ChannelLayoutRX = ChannelLayout.RX_X1
    ChannelLayoutTX = ChannelLayout.TX_X1
    FormatSC16Q11 = Format.SC16_Q11
    GainModeManual = GainMode.Manual
    GainModeSlowAGC = GainMode.SlowAttack_AGC
    GainModeFastAGC = GainMode.FastAttack_AGC
    BLADERF_AVAILABLE = False
