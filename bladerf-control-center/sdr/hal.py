"""
Capa de abstracción de hardware (HAL).

`RadioBackend` define el contrato que el motor (`sdr.engine.RadioEngine`)
necesita. Hay dos implementaciones:

- `BladeRFBackend`: habla con una BladeRF real a través de los bindings
  oficiales de Nuand.
- `SimulatedBackend`: no requiere hardware. Genera IQ sintético en RX
  (ruido + una señal de prueba cerca del centro) y descarta el TX. Permite
  desarrollar y testear TODA la aplicación (API, DSP, dashboard, sockets)
  en un portátil sin BladeRF conectada.

Separar esto del motor es lo que antes faltaba: la clase original mezclaba
generación de formas de onda, DSP, hilos y acceso al hardware en un único
objeto de 700 líneas, imposible de testear sin el dispositivo físico.
"""
from __future__ import annotations

import abc
import logging
import time

import numpy as np

from sdr.constants import (
    ChannelLayoutRX, ChannelLayoutTX, FormatSC16Q11,
    GainModeManual, GainModeSlowAGC,
)

logger = logging.getLogger(__name__)


class RadioBackend(abc.ABC):
    """Contrato mínimo que necesita el motor de radio."""

    @abc.abstractmethod
    def connect(self, sample_rate: int, buffer_size: int) -> None: ...

    @abc.abstractmethod
    def set_rx_frequency(self, freq_hz: int) -> None: ...

    @abc.abstractmethod
    def set_tx_frequency(self, freq_hz: int) -> None: ...

    @abc.abstractmethod
    def set_rx_gain(self, gain_db: int) -> None: ...

    @abc.abstractmethod
    def set_tx_gain(self, gain_db: int) -> None: ...

    @abc.abstractmethod
    def enable_rx(self, state: bool) -> None: ...

    @abc.abstractmethod
    def enable_tx(self, state: bool) -> None: ...

    @abc.abstractmethod
    def sync_rx(self, num_samples: int) -> np.ndarray:
        """Devuelve `num_samples` muestras IQ complejas (complex64, escala ~[-1,1])."""

    @abc.abstractmethod
    def sync_tx(self, iq: np.ndarray) -> None:
        """Transmite un array de muestras IQ complejas (complex64, escala ~[-1,1])."""

    @abc.abstractmethod
    def close(self) -> None: ...

    # --- Opcionales: con implementación por defecto para que un backend
    #     sencillo no tenga que declararlos. ---

    def set_rx_agc(self, enabled: bool) -> None:
        """Activa/desactiva el AGC de RX. Por defecto, no-op."""
        self.rx_agc = bool(enabled)

    def set_sample_rate(self, sample_rate: int) -> int:
        """Cambia el sample rate en caliente. Devuelve el valor efectivo."""
        return int(sample_rate)


class BladeRFBackend(RadioBackend):
    """
    Backend real, para una BladeRF conectada por USB.

    Notas de hardware (BladeRF 2.0 micro xA9, AD9361), verificadas sobre la
    placa serial 4082a5d0...:

    - RX1 es `CHANNEL_RX(0)` y RX2 es `CHANNEL_RX(1)`. La versión anterior
      usaba `CHANNEL_RX(1)` (= RX2) pero configuraba el stream con layout
      `RX_X1` (= RX1): tuneaba y ajustaba ganancia sobre un canal distinto
      del que realmente entregaba muestras.
    - RX1 y RX2 comparten el sintetizador del AD9361, así que el error de
      canal no se notaba al sintonizar (ambos cambian de frecuencia a la vez),
      pero SÍ en la ganancia, que es por canal.
    - `GainMode.Default` en esta placa es `SlowAttack_AGC`. Mientras el AGC
      está activo, `set_gain()` no tiene ningún efecto sobre la señal. Para
      que el control manual de ganancia funcione hay que poner el canal en
      `GainMode.Manual` explícitamente.
    """

    def __init__(self, *, rx_agc: bool = False) -> None:
        import bladerf  # import diferido: solo se exige si de verdad se usa hardware real

        self._bladerf = bladerf
        self.sdr: "bladerf.BladeRF | None" = None
        self.ch_rx = None
        self.ch_tx = None
        self.rx_agc = rx_agc
        self._rx_gain_db: int | None = None
        self._rx_buf = np.empty(0, dtype=np.int16)

    def connect(self, sample_rate: int, buffer_size: int) -> None:
        logger.info("Conectando con BladeRF real...")
        self.sdr = self._bladerf.BladeRF()

        # RX1 / TX1: índice 0 en ambos casos (coherente con el layout X1).
        self.ch_rx = self._bladerf.CHANNEL_RX(0)
        self.ch_tx = self._bladerf.CHANNEL_TX(0)

        self.sdr.set_sample_rate(self.ch_rx, int(sample_rate))
        self.sdr.set_bandwidth(self.ch_rx, int(_rx_bandwidth_for(sample_rate)))
        self.sdr.set_sample_rate(self.ch_tx, int(sample_rate))
        self.sdr.set_bandwidth(self.ch_tx, int(_rx_bandwidth_for(sample_rate)))

        self.set_rx_agc(self.rx_agc)

        self.sdr.sync_config(
            ChannelLayoutRX, FormatSC16Q11,
            num_buffers=16, buffer_size=buffer_size, num_transfers=8, stream_timeout=3500,
        )
        self.sdr.sync_config(
            ChannelLayoutTX, FormatSC16Q11,
            num_buffers=16, buffer_size=buffer_size, num_transfers=8, stream_timeout=3500,
        )

        # Buffer reutilizado entre llamadas: a 40 Msps se llama a sync_rx miles
        # de veces por segundo y reasignar un bytearray cada vez es puro coste.
        self._rx_buf = np.empty(2 * buffer_size, dtype=np.int16)

        speed = self.sdr.get_device_speed()
        logger.info(
            "BladeRF conectada: serial=%s FPGA=%s fw=%s USB=%s AGC_RX=%s",
            self.sdr.get_serial(), self.sdr.get_fpga_version(),
            self.sdr.get_fw_version(), speed, self.rx_agc,
        )
        if str(speed).endswith("High"):
            logger.warning(
                "La BladeRF se ha enumerado a USB 2.0 (480 Mbps). El streaming "
                "sufrirá timeouts por encima de ~5 Msps. Usa un puerto y un cable "
                "USB 3.0 (deberías ver DeviceSpeed.Super)."
            )

    def set_rx_agc(self, enabled: bool) -> None:
        """Activa el AGC del AD9361 o deja la ganancia en manual.

        Con AGC activo, `set_rx_gain` no tiene efecto: es el propio RFIC quien
        decide la ganancia. Se registra en el log para que no sorprenda.
        """
        self.rx_agc = bool(enabled)
        mode = GainModeSlowAGC if enabled else GainModeManual
        self.sdr.set_gain_mode(self.ch_rx, mode)

    def set_rx_frequency(self, freq_hz: int) -> None:
        self.sdr.set_frequency(self.ch_rx, int(freq_hz))

    def set_tx_frequency(self, freq_hz: int) -> None:
        self.sdr.set_frequency(self.ch_tx, int(freq_hz))

    def set_rx_gain(self, gain_db: int) -> None:
        self._rx_gain_db = int(gain_db)
        if self.rx_agc:
            logger.debug("set_rx_gain(%s) ignorado: el AGC de RX está activo.", gain_db)
            return
        self.sdr.set_gain(self.ch_rx, int(gain_db))

    def set_tx_gain(self, gain_db: int) -> None:
        self.sdr.set_gain(self.ch_tx, int(gain_db))

    def set_sample_rate(self, sample_rate: int) -> int:
        """Cambia el sample rate en caliente (para análisis de banda ancha)."""
        self.sdr.set_sample_rate(self.ch_rx, int(sample_rate))
        self.sdr.set_bandwidth(self.ch_rx, int(_rx_bandwidth_for(sample_rate)))
        return int(self.sdr.get_sample_rate(self.ch_rx))

    def enable_rx(self, state: bool) -> None:
        self.sdr.enable_module(self.ch_rx, bool(state))
        if state:
            # El AD9361 solo late el modo de ganancia y el valor cuando el
            # módulo está activo: si se escriben antes de `enable_module`, la
            # lectura de vuelta devuelve el valor anterior y el ajuste puede
            # perderse. Verificado sobre hardware: set_gain(40) antes de
            # habilitar leía 60, y solo pasaba a 40 tras el enable.
            self.set_rx_agc(self.rx_agc)
            if not self.rx_agc and self._rx_gain_db is not None:
                self.sdr.set_gain(self.ch_rx, int(self._rx_gain_db))

    def enable_tx(self, state: bool) -> None:
        self.sdr.enable_module(self.ch_tx, bool(state))

    def sync_rx(self, num_samples: int) -> np.ndarray:
        if self._rx_buf.size < 2 * num_samples:
            self._rx_buf = np.empty(2 * num_samples, dtype=np.int16)
        buf = self._rx_buf
        self.sdr.sync_rx(buf, num_samples)
        raw = buf[: 2 * num_samples]
        # Q11: el fondo de escala del AD9361 son 2048 cuentas.
        iq = np.empty(num_samples, dtype=np.complex64)
        iq.real = raw[0::2]
        iq.imag = raw[1::2]
        iq /= 2048.0
        return iq

    def sync_tx(self, iq: np.ndarray) -> None:
        i = np.clip(np.real(iq) * 2047, -2048, 2047).astype(np.int16)
        q = np.clip(np.imag(iq) * 2047, -2048, 2047).astype(np.int16)
        samples = np.empty(len(i) * 2, dtype=np.int16)
        samples[0::2] = i
        samples[1::2] = q
        self.sdr.sync_tx(samples, len(i))

    def close(self) -> None:
        if not self.sdr:
            return
        for name, ch in (("RX", self.ch_rx), ("TX", self.ch_tx)):
            if ch is None:
                continue
            try:
                self.sdr.enable_module(ch, False)
            except Exception:
                logger.exception("Error deshabilitando el módulo %s", name)
        try:
            self.sdr.close()
        except Exception:
            logger.exception("Error cerrando la BladeRF")


def _rx_bandwidth_for(sample_rate: int) -> int:
    """Ancho de banda analógico del filtro del AD9361 para un sample rate dado.

    Se deja un margen respecto a Nyquist (0.8*fs en vez de fs/2) porque el
    filtro analógico no es abrupto: pedir exactamente fs/2 deja que entre
    energía por encima de Nyquist y se aliasee. El AD9361 admite
    [200 kHz, 56 MHz]; se satura a ese rango.
    """
    return int(np.clip(0.8 * sample_rate, 200_000, 56_000_000))


class SimulatedBackend(RadioBackend):
    """
    Backend sin hardware. Genera IQ sintético para que el resto de la app
    (escáner, squelch, espectro, waterfall, dashboard, API) funcione de
    verdad en desarrollo/CI/demos, sin depender de una BladeRF conectada.
    """

    def __init__(self) -> None:
        self.sample_rate = 1_000_000
        self.rx_freq = 0
        self.tx_freq = 0
        self.rx_gain = 0
        self.tx_gain = 0
        self.rx_enabled = False
        self.tx_enabled = False
        self._t = 0.0
        self._rng = np.random.default_rng()

    def connect(self, sample_rate: int, buffer_size: int) -> None:
        self.sample_rate = sample_rate
        logger.info("Backend SIMULADO activo (sin hardware). sample_rate=%s", sample_rate)

    def set_sample_rate(self, sample_rate: int) -> int:
        self.sample_rate = int(sample_rate)
        return self.sample_rate

    def set_rx_frequency(self, freq_hz: int) -> None:
        self.rx_freq = freq_hz

    def set_tx_frequency(self, freq_hz: int) -> None:
        self.tx_freq = freq_hz

    def set_rx_gain(self, gain_db: int) -> None:
        self.rx_gain = gain_db

    def set_tx_gain(self, gain_db: int) -> None:
        self.tx_gain = gain_db

    def enable_rx(self, state: bool) -> None:
        self.rx_enabled = state

    def enable_tx(self, state: bool) -> None:
        self.tx_enabled = state

    def sync_rx(self, num_samples: int) -> np.ndarray:
        # Simula el tiempo real que tardaría el hardware en entregar el buffer,
        # para que los hilos de trabajo no giren en un busy-loop.
        time.sleep(num_samples / self.sample_rate)

        noise_floor_db = -85.0 + (self.rx_gain * 0.15)
        noise_amp = 10 ** (noise_floor_db / 20.0)
        n = self._rng.standard_normal(num_samples) + 1j * self._rng.standard_normal(num_samples)
        iq = (noise_amp * n / np.sqrt(2.0)).astype(np.complex64)

        # "Emisora" sintética fija a 100.0 MHz para que el escáner y el
        # squelch tengan algo real que descubrir en modo demo.
        fake_station_hz = 100_000_000
        offset = fake_station_hz - self.rx_freq
        if abs(offset) < self.sample_rate / 2:
            t = self._t + np.arange(num_samples) / self.sample_rate
            tone = 0.05 * np.exp(1j * 2 * np.pi * offset * t)
            iq += tone.astype(np.complex64)

        self._t += num_samples / self.sample_rate
        return iq

    def sync_tx(self, iq: np.ndarray) -> None:
        time.sleep(len(iq) / self.sample_rate)  # nada que transmitir; solo ritmo realista

    def close(self) -> None:
        logger.info("Backend simulado cerrado.")


def create_backend(name: str, *, rx_agc: bool = False) -> RadioBackend:
    if name == "bladerf":
        return BladeRFBackend(rx_agc=rx_agc)
    if name == "simulated":
        backend = SimulatedBackend()
        backend.rx_agc = rx_agc
        return backend
    raise ValueError(f"Backend desconocido: {name!r}. Usa 'bladerf' o 'simulated'.")
