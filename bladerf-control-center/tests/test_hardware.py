"""
Tests contra la BladeRF REAL conectada.

Se saltan solos si no hay placa (`pytest` sigue siendo verde en una máquina
sin hardware). Para ejecutarlos explícitamente:

    pytest -m hardware -v

Estos tests son los que han ido destapando los fallos de verdad de este
proyecto, así que cada uno documenta qué bug concreto vigila:

- El canal de RX es RX1 y no RX2.
- La ganancia solo tiene efecto con el AGC desactivado.
- La ganancia solo se late cuando el módulo está habilitado.
- Los enums reales del binding coinciden con los que usa `sdr.constants`.
"""
from __future__ import annotations

import numpy as np
import pytest

pytestmark = pytest.mark.hardware


def _device_available() -> bool:
    try:
        import bladerf
    except ImportError:
        return False
    try:
        dev = bladerf.BladeRF()
    except Exception:
        return False
    dev.close()
    return True


requires_device = pytest.mark.skipif(
    not _device_available(),
    reason="No hay ninguna BladeRF conectada",
)


def open_backend(sample_rate: int = 2_000_000, buffer_size: int = 8192,
                 *, rx_agc: bool = False, retries: int = 6, delay: float = 0.7):
    """Abre un `BladeRFBackend` reintentando si la placa sigue ocupada.

    Cerrar el handle USB no libera el dispositivo instantáneamente: si un
    test abre la placa justo después de que otro la cierre, libbladeRF
    responde NoDevError. Reintentar unas cuantas veces evita fallos
    intermitentes que no tienen nada que ver con el código bajo test.
    """
    import time

    from sdr.hal import BladeRFBackend

    last: Exception | None = None
    for _ in range(retries):
        backend = BladeRFBackend(rx_agc=rx_agc)
        try:
            backend.connect(sample_rate=sample_rate, buffer_size=buffer_size)
            return backend
        except Exception as exc:       # noqa: BLE001 - se reintenta a propósito
            last = exc
            time.sleep(delay)
    raise AssertionError(f"No se pudo abrir la BladeRF tras {retries} intentos: {last}")


@pytest.fixture
def sdr():
    """Abre la placa para UN test y la cierra al terminar.

    Deliberadamente de ámbito por test: la BladeRF solo admite un handle
    abierto a la vez, así que un fixture de ámbito módulo dejaría el
    dispositivo ocupado y los tests que construyen su propio backend
    fallarían con NoDevError.
    """
    import bladerf
    from bladerf._bladerf import ChannelLayout, Format, GainMode

    dev = bladerf.BladeRF()
    rx = bladerf.CHANNEL_RX(0)
    dev.set_sample_rate(rx, 2_000_000)
    dev.set_bandwidth(rx, 1_500_000)
    dev.set_frequency(rx, int(97e6))
    dev.sync_config(ChannelLayout.RX_X1, Format.SC16_Q11, 16, 8192, 8, 3500)
    dev.enable_module(rx, True)
    dev.set_gain_mode(rx, GainMode.Manual)
    yield dev, rx
    dev.enable_module(rx, False)
    dev.close()


def _capture(dev, rx, n_blocks=8, block=8192):
    buf = np.empty(2 * block, dtype=np.int16)
    out = np.empty(n_blocks * block, dtype=np.complex64)
    for k in range(n_blocks):
        dev.sync_rx(buf, block, timeout_ms=5000)
        out[k * block:(k + 1) * block].real = buf[0::2]
        out[k * block:(k + 1) * block].imag = buf[1::2]
    return out / 2048.0


@requires_device
def test_constants_match_the_real_binding():
    """`sdr.constants` debe cargar los enums REALES, no el mirror local.

    El bug original: `constants.py` buscaba `bladerf.ChannelLayout`, que no
    existe (los enums viven en `bladerf._bladerf`), así que caía siempre al
    mirror local incluso hablando con hardware real.
    """
    from bladerf import _bladerf

    from sdr import constants

    assert constants.BLADERF_AVAILABLE, (
        "Con los bindings instalados, constants.py debe usar los enums reales"
    )
    assert constants.ChannelLayoutRX == _bladerf.ChannelLayout.RX_X1
    assert constants.ChannelLayoutTX == _bladerf.ChannelLayout.TX_X1
    assert constants.FormatSC16Q11 == _bladerf.Format.SC16_Q11
    assert constants.GainModeManual == _bladerf.GainMode.Manual


@requires_device
def test_device_is_a_bladerf2_micro_on_usb3(sdr):
    """La placa debe enumerar a SuperSpeed: a USB 2.0 el streaming falla."""
    dev, _ = sdr
    assert dev.get_fpga_size() == 301, "se esperaba una xA9 (FPGA de 301 kLE)"
    speed = str(dev.get_device_speed())
    assert "Super" in speed, (
        f"la placa está a {speed}. En USB 2.0 (High) el bulk IN da NAK y el "
        "streaming entra en timeout: usa un puerto y un cable USB 3.0."
    )


@requires_device
def test_rx_streaming_delivers_real_samples(sdr):
    """El camino de datos entrega muestras vivas, no ceros ni un valor fijo."""
    dev, rx = sdr
    iq = _capture(dev, rx)
    assert len(iq) == 8 * 8192
    assert np.count_nonzero(iq) > 0.9 * len(iq), "demasiadas muestras a cero"
    assert np.std(iq.real) > 1e-4, "la señal no varía: el RX no está capturando"


@requires_device
def test_manual_gain_actually_changes_signal_level(sdr):
    """Con AGC en Manual, subir la ganancia debe subir la potencia recibida.

    Este es el bug de la ganancia: `GainMode.Default` en esta placa es
    SlowAttack_AGC, y con el AGC activo `set_gain()` no hace absolutamente
    nada. Medido en hardware: en Manual, de -10 dB a 60 dB la potencia sube
    ~60 dB de forma monótona; con AGC se queda clavada.
    """
    from bladerf._bladerf import GainMode

    dev, rx = sdr
    dev.set_gain_mode(rx, GainMode.Manual)

    powers = []
    for gain in (0, 20, 40):
        dev.set_gain(rx, gain)
        assert dev.get_gain(rx) == gain, "la ganancia no se aplicó"
        _capture(dev, rx, n_blocks=4)                 # descarta el transitorio
        iq = _capture(dev, rx, n_blocks=8)
        powers.append(10 * np.log10(np.mean(np.abs(iq) ** 2) + 1e-20))

    assert powers[1] > powers[0] + 8, f"20 dB no subió la potencia: {powers}"
    assert powers[2] > powers[1] + 8, f"40 dB no subió la potencia: {powers}"


@requires_device
def test_gain_is_only_latched_while_module_enabled():
    """La ganancia debe escribirse con el módulo YA habilitado.

    Medido en hardware: `set_gain(40)` antes de `enable_module` leía de vuelta
    60, y solo pasaba a 40 después del enable. Por eso el backend reaplica la
    ganancia dentro de `enable_rx`.
    """
    import bladerf
    from bladerf._bladerf import ChannelLayout, Format, GainMode

    dev = bladerf.BladeRF()
    try:
        rx = bladerf.CHANNEL_RX(0)
        dev.set_sample_rate(rx, 2_000_000)
        dev.sync_config(ChannelLayout.RX_X1, Format.SC16_Q11, 16, 8192, 8, 3500)
        dev.enable_module(rx, True)
        dev.set_gain_mode(rx, GainMode.Manual)
        for gain in (15, 35):
            dev.set_gain(rx, gain)
            assert dev.get_gain(rx) == gain
    finally:
        dev.enable_module(bladerf.CHANNEL_RX(0), False)
        dev.close()


@requires_device
def test_backend_uses_channel_rx1_and_tx1():
    """El backend usa RX1/TX1, coherentes con el layout X1 del stream.

    El código original pedía `CHANNEL_RX(1)` (= RX2) mientras configuraba el
    stream con layout RX_X1 (= RX1), así que ajustaba la ganancia sobre un
    canal distinto del que entregaba muestras.
    """
    import bladerf

    backend = open_backend()
    try:
        assert backend.ch_rx == bladerf.CHANNEL_RX(0), "el backend debe usar RX1"
        assert backend.ch_tx == bladerf.CHANNEL_TX(0), "el backend debe usar TX1"
    finally:
        backend.close()


@requires_device
def test_backend_end_to_end_captures_fm_band():
    """El backend completo sintoniza la banda de FM y entrega IQ con señal."""
    backend = open_backend(rx_agc=True)
    try:
        backend.set_rx_frequency(int(97e6))
        backend.enable_rx(True)
        for _ in range(4):
            backend.sync_rx(8192)
        iq = backend.sync_rx(8192)
        assert iq.dtype == np.complex64
        assert len(iq) == 8192
        power_db = 10 * np.log10(np.mean(np.abs(iq) ** 2) + 1e-20)
        assert power_db > -80, f"potencia irrisoria ({power_db:.1f} dBFS)"
    finally:
        backend.enable_rx(False)
        backend.close()


@requires_device
def test_detects_real_dvbt_multiplex():
    """Detecta un múltiplex DVB-T real del aire e identifica el estándar.

    Barre los canales UHF 21-48 y exige encontrar al menos uno con OFDM cuya
    separación entre subportadoras case con DVB-T. Verificado en Pamplona:
    el canal 26 (514 MHz) da Nfft=8192, guarda 1/32 y df=1116.1 Hz frente a
    los 1116.07 Hz del estándar.

    Si este test falla puede ser cobertura y no código: revisa la antena.
    """
    from sdr.analyzers.standards import StandardsAnalyzer, clipping_fraction
    from sdr.bandplan import dvbt_uhf_channels

    fs = 9_142_857                       # 64/7 Msps, el ráster de DVB-T
    backend = open_backend(sample_rate=fs, buffer_size=16384)
    analyzer = StandardsAnalyzer()
    found = []
    try:
        backend.enable_rx(True)
        # 35 dB: por debajo falta SNR, por encima satura en los canales
        # fuertes y la autocorrelación del CP deja de encontrar nada.
        backend.set_rx_gain(35)

        for channel in dvbt_uhf_channels():
            backend.set_rx_frequency(int(channel.center_hz))
            for _ in range(4):
                backend.sync_rx(16384)
            iq = np.concatenate([backend.sync_rx(16384) for _ in range(24)])
            if clipping_fraction(iq) > 0.02:
                continue                 # saturado: la medida no vale
            for det in analyzer.analyze(iq, fs, channel.center_hz):
                if det.standard.startswith("DVB-T") and det.confidence > 0.5:
                    found.append((channel.label, det))
    finally:
        backend.enable_rx(False)
        backend.close()

    assert found, "no se detectó ningún múltiplex DVB-T en los canales 21-48"
    label, det = found[0]
    assert det.details["n_fft"] in (2048, 8192)
    # La separación medida debe caer muy cerca de la del estándar.
    assert det.details["spacing_error_pct"] < 5.0


@requires_device
def test_streaming_keeps_up_with_the_requested_sample_rate():
    """El hardware debe entregar las muestras al ritmo pedido, no más lento.

    Este test existe por una regresión real: al flashear el bitstream de FPGA
    v0.16.0, libbladeRF 2.5.0 (que avisa de que esa versión es «newer than
    entries in its compatibility table») solo recibía **0,500 Msps de los
    2 Msps pedidos — exactamente el 25 %**. Nada fallaba de forma visible: no
    había errores, ni timeouts, y el resto de tests de hardware seguían en
    verde porque ninguno medía el CAUDAL.

    El síntoma llegaba muy lejos del origen: el audio de FM se generaba a la
    cuarta parte del ritmo real y sonaba acelerado y entrecortado, como
    estática. Se revirtió a v0.14.0, que entrega el 100 %.

    Un margen del 90 % deja sitio a la variabilidad del USB sin dejar pasar
    una degradación seria.
    """
    import time

    backend = open_backend(sample_rate=2_000_000, buffer_size=16384)
    try:
        backend.set_rx_frequency(int(94.9e6))
        backend.enable_rx(True)
        for _ in range(20):                       # descarta el arranque
            backend.sync_rx(16384)

        blocks = 100
        started = time.perf_counter()
        for _ in range(blocks):
            backend.sync_rx(16384)
        elapsed = time.perf_counter() - started
    finally:
        backend.enable_rx(False)
        backend.close()

    achieved = blocks * 16384 / elapsed
    fraction = achieved / 2_000_000
    assert fraction > 0.9, (
        f"solo se reciben {achieved/1e6:.3f} Msps de los 2 Msps pedidos "
        f"({fraction:.0%}). Suele significar que el bitstream de la FPGA no es "
        f"compatible con la libbladeRF instalada: mira el aviso "
        f"«FPGA version ... is newer than entries in libbladeRF's compatibility "
        f"table» al abrir el dispositivo."
    )


@requires_device
def test_gpu_pipeline_keeps_up_at_wideband():
    """El pipeline GPU debe procesar cada bloque más rápido de lo que llega.

    A 9,142857 Msps (banda DVB-T) el DSP de CPU consumía ~60 % de un nucleo;
    este test vigila que el camino GPU (1) no se convierta en el cuello de
    botella —el tiempo por bloque debe ser menor que el periodo del bloque— y
    (2) que el caudal recibido siga siendo el pedido (como el test de arriba,
    pero con el pipeline GPU corriendo encima, que es la condición real de uso).
    """
    import time

    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("sin GPU/CUDA no hay pipeline GPU que vigilar")

    from sdr.gpu_dsp import GpuRxPipeline

    rate = 9_142_857
    block = 16384
    backend = open_backend(sample_rate=rate, buffer_size=block)
    gpu = GpuRxPipeline(50_000, rate, block, device="cuda")
    try:
        backend.set_rx_frequency(int(514.0e6))
        backend.enable_rx(True)
        for _ in range(20):                       # descarta el arranque
            backend.sync_rx(block)
            gpu.process(backend.sync_rx(block))

        blocks = 300
        started = time.perf_counter()
        proc_total = 0.0
        for _ in range(blocks):
            iq = backend.sync_rx(block)
            t0 = time.perf_counter()
            gpu.process(iq)
            proc_total += time.perf_counter() - t0
        elapsed = time.perf_counter() - started
    finally:
        backend.enable_rx(False)
        backend.close()

    achieved = blocks * block / elapsed
    period = block / rate
    mean_proc = proc_total / blocks
    assert achieved / rate > 0.9, (
        f"con el pipeline GPU activo solo se reciben {achieved/1e6:.3f} Msps "
        f"de {rate/1e6:.6g} pedidos ({achieved/rate:.0%}).")
    assert mean_proc < period, (
        f"el pipeline GPU tarda {mean_proc*1e3:.2f} ms por bloque, más que el "
        f"periodo de {period*1e3:.2f} ms: el DSP se ha vuelto cuello de botella."
    )
