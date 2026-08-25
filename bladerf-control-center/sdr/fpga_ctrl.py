"""
Control de los bloques DSP que viven dentro del FPGA.

CÓMO LLEGA UNA ESCRITURA HASTA EL FPGA
--------------------------------------
No hace falta recompilar la libbladeRF ni el firmware del Nios: el camino ya
existe entero en el diseño oficial de Nuand y está sin usar.

    wb_write(offset, valor)
      -> bladerf_wishbone_master_write(dev, offset, valor)   [libbladeRF 2.5.0]
      -> paquete 32x32, target NIOS_PKT_32x32_TARGET_WB_MSTR
      -> Nios: IOWR_32DIRECT(WISHBONE_MASTER_0_BASE, offset, valor)
      -> bus Wishbone (base 0x10000000)
      -> receptorfm_ctrl (fpga/ip/receptorfm/synthesis/receptorfm_ctrl.vhd)

Tres cosas que hay que saber, todas verificadas:

1. El binding Python de Nuand (1.4.0) NO expone esas funciones como método de
   `BladeRF`. Pero es CFFI en modo ABI: el objeto del `.so` sí las tiene, y
   `BladeRF.dev` es un `struct bladerf *[1]` que se les puede pasar tal cual.

2. En `devices.c` de Nuand las funciones de Wishbone están dentro de un
   `#ifdef WISHBONE_MASTER_0_BASE`. Si el `system.h` generado por Qsys no
   define esa macro, el firmware hace lecturas y escrituras **a la nada y
   devuelve 0 en silencio**. En el diseño generado aquí sí la define
   (`0x10000000`), pero por eso `available` comprueba el registro de versión
   en vez de fiarse de que la llamada no dé error.

3. Un bitstream sin nuestro bloque responde 0 (o basura) en todos los
   offsets. Por eso los offsets sin mapear devuelven `0xDEADBEEF`: un 0 real
   y "no hay nadie escuchando" se distinguen.

Si el FPGA no lleva nuestro bitstream, `available` es False y todo el módulo
se queda quieto. El resto de la aplicación funciona exactamente igual que
antes: esto es una aceleración opcional, no una dependencia.
"""

from __future__ import annotations

import logging
import math

logger = logging.getLogger(__name__)


# --- Mapa de registros (offsets respecto a 0x10000000) -----------------------
# Debe coincidir con la cabecera de receptorfm_ctrl.vhd. Si tocas uno, toca el
# otro: no hay nada que lo verifique en tiempo de compilación.

REG_RX_DECIMATION = 0x00   # W  [15:0] 1..64 (1 = bypass)
REG_RX_SHIFT = 0x04        # W  [7:0]  ceil(N*log2(R*M))
REG_RX_DPHASE = 0x08       # W  [15:0] firmado, NCO
REG_PM_WINDOW = 0x0C       # W  [23:0] muestras por ventana
REG_PM_CLIP_THRESHOLD = 0x10  # W [15:0]
REG_TX_INTERPOLATION = 0x14   # W [15:0] 1..64
REG_TX_SHIFT = 0x18        # W  [7:0]
REG_TX_DPHASE = 0x1C       # W  [15:0] firmado
REG_PM_POWER_LO = 0x20     # R  [31:0]
REG_PM_POWER_HI = 0x24     # R  [23:0]
REG_PM_PEAK = 0x28         # R  [15:0]
REG_PM_CLIPS = 0x2C        # R  [23:0]
REG_STATUS = 0x30          # R  [0] resultado nuevo, [24:8] versión
REG_VERSION = 0x34         # R  0x000100

#: Lo que devuelve un offset sin mapear. Elegido para NO ser confundible con
#: un valor legítimo ni con el 0 que da un bus sin nadie al otro lado.
UNMAPPED = 0xDEADBEEF

#: Versión del bloque que este módulo sabe manejar.
EXPECTED_VERSION = 0x000100

#: Los offsets de arriba son de BYTE, pero `wb_adr` llega al esclavo como
#: dirección de PALABRA: el offset que se le pasa a libbladeRF acaba dividido
#: entre 4 por el camino Avalon->Wishbone. Medido sobre la placa: el registro
#: de versión (0x34) responde cuando se pide el offset 0xD0 = 0x34*4.
#:
#: Se descubrió sondeando el bus: TODOS los offsets devolvían 0xDEADBEEF (el
#: centinela de "sin mapear" de nuestro propio bloque, que ya demostraba que
#: el bloque estaba vivo y contestando), y el mapa entero aparecía 4 veces más
#: arriba. Sin este factor no se acierta ni un registro.
WB_ADDR_SCALE = 4

#: El NCO de Nuand acumula fase módulo 8192, NO 65536. El comentario del
#: nco_mixer.vhd original decía 65536 y estaba mal; con 65536 la traslación
#: sale 8 veces corta. Verificado con fpga/sim/check_nco_mixer.py.
NCO_PHASE_STEPS = 8192

#: Etapas del CIC, fijadas en el VHDL (N_STAGES). El retardo diferencial M es 1.
CIC_STAGES = 4

MAX_RATE_CHANGE = 64


class FpgaControlUnavailable(RuntimeError):
    """El FPGA no lleva el bitstream de receptorFM (o no hay placa)."""


class FpgaControl:
    """
    Acceso a los registros de `receptorfm_ctrl` sobre el bus Wishbone.

    Se construye alrededor de un `bladerf.BladeRF` ya abierto. No abre ni
    cierra el dispositivo: la vida de la placa la gestiona el backend.
    """

    def __init__(self, sdr) -> None:
        self._sdr = sdr
        self._lib = None
        self._ffi = None
        self._version: int | None = None
        self._probed = False

    # --- Plomería CFFI ------------------------------------------------------

    def _load(self) -> bool:
        if self._lib is not None:
            return True
        try:
            from bladerf._bladerf import libbladeRF, ffi
        except Exception as exc:  # binding ausente o distinto
            logger.debug("No se pudo importar el objeto CFFI de bladerf: %s", exc)
            return False
        if not hasattr(libbladeRF, "bladerf_wishbone_master_write"):
            # libbladeRF anterior a la 2.5.0: no exporta el acceso Wishbone.
            logger.debug("libbladeRF no exporta bladerf_wishbone_master_write")
            return False
        self._lib, self._ffi = libbladeRF, ffi
        return True

    def _handle(self):
        """El puntero que esperan las funciones C.

        `BladeRF.dev` es un `struct bladerf *[1]` (un array de un puntero), y
        las funciones piden un `struct bladerf *`. Pasar `dev` directamente
        revienta con:

            TypeError: initializer for ctype 'struct bladerf *' must be a
            pointer to same type, not cdata 'struct bladerf *[1]'

        Hay que desreferenciar. Verificado sobre la placa.
        """
        return self._sdr.dev[0]

    def wb_write(self, offset: int, value: int) -> None:
        """Escribe una palabra de 32 bits en el bus Wishbone."""
        if not self._load():
            raise FpgaControlUnavailable("libbladeRF sin acceso Wishbone")
        rc = self._lib.bladerf_wishbone_master_write(
            self._handle(), int(offset) * WB_ADDR_SCALE, int(value) & 0xFFFFFFFF
        )
        if rc != 0:
            raise FpgaControlUnavailable(f"escritura Wishbone en 0x{offset:02x}: rc={rc}")

    def wb_read(self, offset: int) -> int:
        """Lee una palabra de 32 bits del bus Wishbone."""
        if not self._load():
            raise FpgaControlUnavailable("libbladeRF sin acceso Wishbone")
        out = self._ffi.new("uint32_t *")
        rc = self._lib.bladerf_wishbone_master_read(
            self._handle(), int(offset) * WB_ADDR_SCALE, out
        )
        if rc != 0:
            raise FpgaControlUnavailable(f"lectura Wishbone en 0x{offset:02x}: rc={rc}")
        return int(out[0])

    # --- Disponibilidad -----------------------------------------------------

    @property
    def available(self) -> bool:
        """
        True solo si al otro lado del bus responde NUESTRO bloque.

        No basta con que la llamada no dé error: un bitstream sin el bloque, o
        un firmware compilado sin `WISHBONE_MASTER_0_BASE`, devuelven 0 sin
        quejarse. Se comprueba leyendo el registro de versión.
        """
        if not self._probed:
            self._probed = True
            try:
                version = self.wb_read(REG_VERSION)
            except Exception as exc:
                logger.info("Control de FPGA no disponible: %s", exc)
                self._version = None
            else:
                if version == EXPECTED_VERSION:
                    self._version = version
                    logger.info("receptorfm_ctrl v%d.%d en el FPGA",
                                (version >> 8) & 0xFF, version & 0xFF)
                else:
                    self._version = None
                    logger.info(
                        "El FPGA no lleva receptorfm_ctrl (versión leída 0x%08x, "
                        "esperada 0x%06x). El DSP sigue en el host.",
                        version, EXPECTED_VERSION,
                    )
        return self._version is not None

    def _require(self) -> None:
        if not self.available:
            raise FpgaControlUnavailable(
                "el FPGA no lleva el bitstream de receptorFM; "
                "cárgalo con: bladeRF-cli -l <bitstream>.rbf"
            )

    # --- Cadena RX ----------------------------------------------------------

    def set_rx_decimation(self, factor: int) -> None:
        """
        Diezmado en fabric. 1 = bypass (la cadena se porta como la de Nuand).

        OJO con la semántica de tasas: con diezmado activo, la tasa que ve el
        host es `tasa_de_hardware / factor`. Para entregar `f` muestras por
        segundo al host hay que pedirle a la placa `factor * f` y escribir
        aquí `factor`. Si se olvida lo primero, el audio sale a `f/factor` y
        suena lento — el mismo síntoma que el desastre del firmware v0.16.0,
        y igual de silencioso.
        """
        self._require()
        factor = _check_rate_change(factor, "diezmado")
        self.wb_write(REG_RX_SHIFT, cic_shift(factor))
        self.wb_write(REG_RX_DECIMATION, factor)

    def set_rx_offset_hz(self, offset_hz: float, sample_rate: int) -> float:
        """
        Traslada el canal `offset_hz` sin retunear el AD9361.

        Esto es lo que hace rápido el barrido: retunear el sintetizador cuesta
        milisegundos y obliga a descartar bloques, mientras que mover el NCO es
        una escritura y surte efecto en el ciclo siguiente.

        Devuelve el desplazamiento realmente aplicado, que está cuantizado a
        `sample_rate / 8192`.
        """
        self._require()
        dphase = nco_dphase(offset_hz, sample_rate)
        self.wb_write(REG_RX_DPHASE, dphase & 0xFFFF)
        return dphase * sample_rate / NCO_PHASE_STEPS

    def configure_power_meter(self, window: int, clip_threshold: int = 32000) -> None:
        """Ventana de integración (en muestras) y umbral de saturación."""
        self._require()
        if not 1 <= window <= 0xFFFFFF:
            raise ValueError(f"ventana fuera de rango (1..16777215): {window}")
        if not 0 <= clip_threshold <= 0xFFFF:
            raise ValueError(f"umbral fuera de rango (0..65535): {clip_threshold}")
        self.wb_write(REG_PM_WINDOW, window)
        self.wb_write(REG_PM_CLIP_THRESHOLD, clip_threshold)

    def read_power(self) -> dict | None:
        """
        Última medida del power meter, o None si aún no hay ninguna nueva.

        El orden de lectura importa: `status` primero (dice si hay resultado
        nuevo) y los datos después. Leer los datos es lo que rearma el flag.
        """
        self._require()
        if not self.wb_read(REG_STATUS) & 1:
            return None
        lo = self.wb_read(REG_PM_POWER_LO)
        hi = self.wb_read(REG_PM_POWER_HI) & 0xFFFFFF
        peak = self.wb_read(REG_PM_PEAK) & 0xFFFF
        clips = self.wb_read(REG_PM_CLIPS) & 0xFFFFFF
        return {"power": (hi << 32) | lo, "peak": peak, "clips": clips}

    # --- Cadena TX ----------------------------------------------------------

    def set_tx_interpolation(self, factor: int) -> None:
        """Interpolación en fabric. 1 = bypass."""
        self._require()
        factor = _check_rate_change(factor, "interpolación")
        # Vista desde la tasa baja la ganancia del interpolador es R^(N-1), no
        # R^N: el relleno de ceros reparte las líneas espectrales. Verificado
        # con fpga/sim/check_cic_interp.py. cic_shift() deja margen de sobra.
        self.wb_write(REG_TX_SHIFT, cic_shift(factor))
        self.wb_write(REG_TX_INTERPOLATION, factor)

    def set_tx_offset_hz(self, offset_hz: float, sample_rate: int) -> float:
        """Traslada la señal emitida sin retunear. Devuelve lo aplicado."""
        self._require()
        dphase = nco_dphase(offset_hz, sample_rate)
        self.wb_write(REG_TX_DPHASE, dphase & 0xFFFF)
        return dphase * sample_rate / NCO_PHASE_STEPS

    # --- Vuelta a lo conocido ----------------------------------------------

    def bypass(self) -> None:
        """
        Deja la cadena en el modo que es idéntico al firmware de Nuand.

        Con decimation=1, interpolation=1, dphase=0 y shift=0 el CIC es
        transparencia exacta (integradores y peines se cancelan) y el NCO
        multiplica por (1,0). Es el A/B contra lo conocido y la salida de
        emergencia si algo va raro.
        """
        self._require()
        for reg in (REG_RX_SHIFT, REG_RX_DPHASE, REG_TX_SHIFT, REG_TX_DPHASE):
            self.wb_write(reg, 0)
        self.wb_write(REG_RX_DECIMATION, 1)
        self.wb_write(REG_TX_INTERPOLATION, 1)


# --- Funciones puras (probables sin hardware) --------------------------------

def _check_rate_change(factor: int, what: str) -> int:
    factor = int(factor)
    if not 1 <= factor <= MAX_RATE_CHANGE:
        raise ValueError(f"{what} fuera de rango (1..{MAX_RATE_CHANGE}): {factor}")
    return factor


def cic_shift(rate_change: int, stages: int = CIC_STAGES, diff_delay: int = 1) -> int:
    """
    Bits a descartar a la salida del CIC: `ceil(N*log2(R*M))`.

    Es el crecimiento de bits del filtro. Quedarse corto desborda; pasarse
    tira resolución. Con R=1 da 0, que es lo que hace que el bypass sea
    transparencia exacta y no una división por algo.
    """
    if rate_change < 1:
        raise ValueError(f"factor inválido: {rate_change}")
    if rate_change == 1 and diff_delay == 1:
        return 0
    return math.ceil(stages * math.log2(rate_change * diff_delay))


def nco_dphase(offset_hz: float, sample_rate: int) -> int:
    """
    Incremento de fase del NCO para trasladar `offset_hz`.

    El acumulador es de 8192 pasos por vuelta (NO 65536) y el valor viaja como
    entero de 16 bits con signo. Redondear, no truncar: truncar sesga siempre
    hacia el cero y el error se acumula al barrer.
    """
    if sample_rate <= 0:
        raise ValueError(f"sample_rate inválido: {sample_rate}")
    limit = sample_rate / 2.0
    if not -limit <= offset_hz <= limit:
        raise ValueError(
            f"offset {offset_hz} Hz fuera de la banda muestreada (±{limit} Hz)"
        )
    dphase = int(round(offset_hz / sample_rate * NCO_PHASE_STEPS))
    return max(-NCO_PHASE_STEPS // 2, min(NCO_PHASE_STEPS // 2 - 1, dphase))
