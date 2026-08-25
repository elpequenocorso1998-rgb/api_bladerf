"""Modelo dorado bit-exacto del diezmador CIC de fpga/ip/receptorfm.

Replica la aritmética del VHDL exactamente: mismo ancho de acumulador, mismo
desbordamiento modular en complemento a dos, mismo desplazamiento de salida y
misma saturación. Si este modelo y el VHDL divergen, es que uno de los dos
está mal — y el modelo es mucho más barato de depurar.

Verifica tres cosas que un visor de ondas NO deja ver:
  1. Que salga exactamente una muestra por cada R de entrada.
  2. Que la escala sea correcta (un CIC mal escalado satura o se queda sordo).
  3. Que el rechazo de alias sea real, que es la razón de poner el filtro.
"""
from __future__ import annotations

import math
import sys

import numpy as np

N_STAGES = 4
M_DELAY = 1
R_MAX = 64
INPUT_WIDTH = 16
OUTPUT_WIDTH = 16

GROWTH = math.ceil(N_STAGES * math.log2(R_MAX * M_DELAY))
ACC_W = INPUT_WIDTH + GROWTH


def _wrap(value: int, width: int) -> int:
    """Complemento a dos de `width` bits, igual que un acumulador VHDL."""
    mask = (1 << width) - 1
    value &= mask
    if value >= (1 << (width - 1)):
        value -= 1 << width
    return value


def _saturate(value: int, width: int) -> int:
    hi = (1 << (width - 1)) - 1
    lo = -(1 << (width - 1))
    return max(lo, min(hi, value))


def cic_decimate(samples: np.ndarray, decimation: int, out_shift: int) -> np.ndarray:
    """Diezmado CIC, aritmética idéntica a cic_decimator.vhd."""
    integ = [0] * N_STAGES
    comb_delay = [0] * N_STAGES
    out = []
    count = 0

    for x in samples:
        # Integradores: se dejan desbordar a propósito (el peine lo deshace).
        prev = list(integ)
        integ[0] = _wrap(int(x) + prev[0], ACC_W)
        for k in range(1, N_STAGES):
            integ[k] = _wrap(prev[k - 1] + prev[k], ACC_W)

        if count >= decimation - 1:
            count = 0
            v = integ[N_STAGES - 1]
            for k in range(N_STAGES):
                nxt = _wrap(v - comb_delay[k], ACC_W)
                comb_delay[k] = v
                v = nxt
            out.append(_saturate(v >> out_shift, OUTPUT_WIDTH))
        else:
            count += 1

    return np.array(out, dtype=np.int32)


def main() -> int:
    fs = 2_000_000.0
    decim = 8
    shift = math.ceil(N_STAGES * math.log2(decim * M_DELAY))  # = 12
    n = 16384

    tone_hz = 10_000.0     # dentro de banda: debe sobrevivir
    # 280 kHz con fs_out=250 kHz se pliega a 30 kHz: LEJOS del tono útil,
    # que es lo que permite medir el rechazo por separado. Con 240 kHz se
    # plegaría exactamente sobre los 10 kHz y la medida daría 0 dB por
    # solapamiento, no por falta de filtro.
    alias_hz = 280_000.0   # se plegaría al diezmar por 8: debe morir

    t = np.arange(n) / fs
    wanted = 0.35 * np.sin(2 * np.pi * tone_hz * t)
    alias = 0.35 * np.sin(2 * np.pi * alias_hz * t)
    x = np.round((wanted + alias) * 32767.0).astype(np.int64)

    y = cic_decimate(x, decim, shift)

    print(f"ACC_W={ACC_W} bits (crecimiento {GROWTH}), R={decim}, shift={shift}")
    print(f"entradas={n}  salidas={len(y)}  esperadas={n // decim}")

    ok = True

    # --- 1. Ritmo de salida ---
    if abs(len(y) - n // decim) > 1:
        print(f"FALLO: el diezmado no da el ritmo esperado")
        ok = False

    # --- 2. Escala: sin saturar pero audible ---
    steady = y[len(y) // 4:]
    peak = int(np.max(np.abs(steady)))
    clipped = float(np.mean(np.abs(steady) >= 32767))
    print(f"pico={peak}  saturadas={clipped:.2%}")
    if clipped > 0.001:
        print("FALLO: la salida satura -> el shift se queda corto")
        ok = False
    if peak < 1000:
        print("FALLO: la salida es demasiado pequeña -> el shift se pasa")
        ok = False

    # --- 3. Rechazo de alias ---
    fs_out = fs / decim
    win = np.hanning(len(steady))
    spec = np.abs(np.fft.rfft(steady * win))
    freqs = np.fft.rfftfreq(len(steady), d=1 / fs_out)

    def level_at(f_hz: float) -> float:
        idx = int(np.argmin(np.abs(freqs - f_hz)))
        return 20 * np.log10(np.max(spec[max(0, idx - 2): idx + 3]) + 1e-9)

    alias_folded = abs(alias_hz - round(alias_hz / fs_out) * fs_out)
    wanted_db = level_at(tone_hz)
    alias_db = level_at(alias_folded)
    if abs(alias_folded - tone_hz) < 5000:
        raise AssertionError(
            f"el alias se pliega a {alias_folded/1e3:.1f} kHz, encima del tono "
            f"util de {tone_hz/1e3:.0f} kHz: la medida no valdria nada")

    print(f"tono util {tone_hz/1e3:.0f} kHz: {wanted_db:.1f} dB")
    print(f"alias plegado a {alias_folded/1e3:.1f} kHz: {alias_db:.1f} dB")
    print(f"rechazo = {wanted_db - alias_db:.1f} dB")

    if wanted_db - alias_db < 40:
        print("FALLO: rechazo de alias insuficiente (<40 dB)")
        ok = False

    print("\n" + ("TODO OK" if ok else "HAY FALLOS"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
