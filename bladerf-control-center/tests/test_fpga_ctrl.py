"""
Tests del control de los bloques DSP del FPGA.

Ninguno necesita la placa ni el bitstream propio: se prueban las funciones
puras (que son donde vive la aritmética que ya ha dado dos sustos) y la
máquina de estados de `available` contra un bus falso.
"""

import math

import pytest

from sdr import fpga_ctrl
from sdr.fpga_ctrl import (
    EXPECTED_VERSION,
    NCO_PHASE_STEPS,
    REG_RX_DECIMATION,
    REG_RX_DPHASE,
    REG_RX_SHIFT,
    REG_STATUS,
    REG_TX_INTERPOLATION,
    REG_VERSION,
    FpgaControl,
    FpgaControlUnavailable,
    cic_shift,
    nco_dphase,
)


class FakeBus:
    """Un `receptorfm_ctrl` de mentira: registros en un diccionario."""

    def __init__(self, version=EXPECTED_VERSION, fail=False):
        self.regs = {REG_VERSION: version, REG_STATUS: 0}
        self.writes = []
        self.fail = fail

    def install(self, ctrl):
        ctrl._lib = self
        ctrl._ffi = self

        def read(offset):
            if self.fail:
                raise FpgaControlUnavailable("bus caído")
            return self.regs.get(offset, fpga_ctrl.UNMAPPED)

        def write(offset, value):
            if self.fail:
                raise FpgaControlUnavailable("bus caído")
            self.writes.append((offset, value))
            self.regs[offset] = value

        ctrl.wb_read = read
        ctrl.wb_write = write
        return self, ctrl


def make(version=EXPECTED_VERSION, fail=False):
    ctrl = FpgaControl(sdr=object())
    return FakeBus(version, fail).install(ctrl)


# --- cic_shift ---------------------------------------------------------------


def test_cic_shift_is_zero_for_bypass():
    """Con R=1 no se descarta ningún bit: el bypass ha de ser transparente.

    Si aquí saliera algo distinto de 0, el modo que debe ser idéntico al
    firmware de Nuand estaría dividiendo la señal.
    """
    assert cic_shift(1) == 0


@pytest.mark.parametrize("rate", [2, 3, 4, 8, 16, 32, 64])
def test_cic_shift_covers_the_filter_gain(rate):
    """El shift nunca puede quedarse corto: quedarse corto es desbordar."""
    shift = cic_shift(rate)
    gain = rate ** fpga_ctrl.CIC_STAGES
    assert 2**shift >= gain, f"R={rate}: shift {shift} no cubre ganancia {gain}"


def test_cic_shift_matches_the_formula():
    assert cic_shift(4) == math.ceil(fpga_ctrl.CIC_STAGES * math.log2(4))


def test_cic_shift_rejects_nonsense():
    with pytest.raises(ValueError):
        cic_shift(0)


# --- nco_dphase --------------------------------------------------------------


def test_nco_dphase_uses_8192_steps_not_65536():
    """El acumulador del NCO de Nuand da la vuelta en 8192, no en 65536.

    El comentario del nco_mixer.vhd original decía 65536. Con ese número la
    traslación sale 8 veces corta, y sale *silenciosamente*: el canal
    simplemente no está donde se cree.
    """
    # Un cuarto de la tasa de muestreo son exactamente 8192/4 pasos.
    assert nco_dphase(500_000, 2_000_000) == NCO_PHASE_STEPS // 4


def test_nco_dphase_is_zero_at_zero_offset():
    assert nco_dphase(0, 2_000_000) == 0


def test_nco_dphase_is_signed():
    assert nco_dphase(-250_000, 2_000_000) == -(NCO_PHASE_STEPS // 8)


def test_nco_dphase_rounds_instead_of_truncating():
    """Truncar sesga siempre hacia cero y el error se acumula al barrer."""
    fs = 2_000_000
    # Un offset que cae justo entre dos pasos y algo por encima.
    offset = 0.6 * fs / NCO_PHASE_STEPS
    assert nco_dphase(offset, fs) == 1


def test_nco_dphase_rejects_offsets_outside_the_sampled_band():
    with pytest.raises(ValueError):
        nco_dphase(2_000_000, 2_000_000)


def test_nco_dphase_rejects_bad_sample_rate():
    with pytest.raises(ValueError):
        nco_dphase(0, 0)


# --- available ---------------------------------------------------------------


def test_available_is_true_when_the_version_matches():
    _, ctrl = make()
    assert ctrl.available is True


def test_available_is_false_when_the_bus_answers_zero():
    """Un firmware sin WISHBONE_MASTER_0_BASE lee 0 sin dar ningún error.

    Ese es el fallo que hay que cazar: no hay excepción, no hay log, solo
    ceros. Por eso se comprueba la versión y no que la llamada no falle.
    """
    _, ctrl = make(version=0)
    assert ctrl.available is False


def test_available_is_false_on_a_stock_bitstream():
    _, ctrl = make(version=fpga_ctrl.UNMAPPED)
    assert ctrl.available is False


def test_available_is_false_when_the_bus_errors():
    _, ctrl = make(fail=True)
    assert ctrl.available is False


def test_setters_refuse_to_run_when_unavailable():
    _, ctrl = make(version=0)
    with pytest.raises(FpgaControlUnavailable):
        ctrl.set_rx_decimation(4)


# --- escrituras --------------------------------------------------------------


def test_set_rx_decimation_writes_shift_before_the_factor():
    """El shift ha de estar puesto antes de que el diezmado empiece a producir.

    Al revés hay una ventana en la que el CIC ya diezma con el shift viejo.
    """
    bus, ctrl = make()
    ctrl.set_rx_decimation(4)
    assert bus.writes == [(REG_RX_SHIFT, cic_shift(4)), (REG_RX_DECIMATION, 4)]


def test_set_rx_decimation_rejects_out_of_range():
    _, ctrl = make()
    for bad in (0, 65, -1):
        with pytest.raises(ValueError):
            ctrl.set_rx_decimation(bad)


def test_set_tx_interpolation_rejects_out_of_range():
    _, ctrl = make()
    with pytest.raises(ValueError):
        ctrl.set_tx_interpolation(0)


def test_set_rx_offset_reports_the_quantised_value():
    """El desplazamiento está cuantizado a fs/8192 y se devuelve el real.

    Devolver el pedido en vez del aplicado haría que el barrido creyera estar
    en una frecuencia en la que no está.
    """
    _, ctrl = make()
    fs = 2_000_000
    applied = ctrl.set_rx_offset_hz(500_000, fs)
    assert applied == pytest.approx(500_000.0)

    # Uno que no cae en la rejilla: se aplica el paso más cercano.
    applied = ctrl.set_rx_offset_hz(100.0, fs)
    assert applied == pytest.approx(round(100.0 / fs * NCO_PHASE_STEPS) * fs / NCO_PHASE_STEPS)


def test_negative_offset_is_written_as_two_complement():
    bus, ctrl = make()
    ctrl.set_rx_offset_hz(-500_000, 2_000_000)
    offset, value = bus.writes[-1]
    assert offset == REG_RX_DPHASE
    assert value == (-(NCO_PHASE_STEPS // 4)) & 0xFFFF


# --- power meter -------------------------------------------------------------


def test_read_power_returns_none_without_a_new_result():
    _, ctrl = make()
    assert ctrl.read_power() is None


def test_read_power_reassembles_the_48_bit_counter():
    bus, ctrl = make()
    bus.regs[REG_STATUS] = 1
    bus.regs[fpga_ctrl.REG_PM_POWER_LO] = 0x89ABCDEF
    bus.regs[fpga_ctrl.REG_PM_POWER_HI] = 0x000123
    bus.regs[fpga_ctrl.REG_PM_PEAK] = 30000
    bus.regs[fpga_ctrl.REG_PM_CLIPS] = 7
    assert ctrl.read_power() == {
        "power": (0x000123 << 32) | 0x89ABCDEF,
        "peak": 30000,
        "clips": 7,
    }


def test_configure_power_meter_rejects_bad_window():
    _, ctrl = make()
    with pytest.raises(ValueError):
        ctrl.configure_power_meter(0)


# --- bypass ------------------------------------------------------------------


def test_bypass_restores_the_stock_behaviour():
    """El bypass es el camino de vuelta: ha de dejar los seis registros netos."""
    bus, ctrl = make()
    ctrl.set_rx_decimation(8)
    ctrl.set_rx_offset_hz(300_000, 2_000_000)
    bus.writes.clear()
    ctrl.bypass()
    assert dict(bus.writes) == {
        REG_RX_SHIFT: 0,
        REG_RX_DPHASE: 0,
        fpga_ctrl.REG_TX_SHIFT: 0,
        fpga_ctrl.REG_TX_DPHASE: 0,
        REG_RX_DECIMATION: 1,
        REG_TX_INTERPOLATION: 1,
    }
