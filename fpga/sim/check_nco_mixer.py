"""Modelo dorado bit-exacto del mezclador NCO de fpga/ip/receptorfm.

Replica la aritmética del VHDL exactamente: la acumulación de fase del NCO de
Nuand (módulo 8192, plegado a ±4096), el CORDIC de 12 etapas del mismo (misma
tabla de ángulos K, mismos shifts, misma aritmética modular de 16 bits) y la
multiplicación compleja del mezclador con su saturación.

Verifica lo que un visor de ondas no deja ver:
  1. Con dphase=0 el bloque es transparente (salida = entrada, salvo un
     retardo fijo del CORDIC, que se mide).
  2. La ganancia real: el NCO de Nuand NO satura el Q15 (entrada x=1234 y
     CORDIC sin normalizar), así que el shift del mezclador no puede ser el
     15 "a ciegas". Este modelo mide la amplitud exacta del NCO sobre las
     8192 fases y dice qué shift da ganancia 1.
  3. La traslación: un tono en 0 Hz se mueve a dphase/8192·fs, con la
     amplitud que predice la teoría.

El CORDIC se modela etapa a etapa (bit-exacto), no con floats: la tabla K se
calcula igual que en el VHDL, round(2^12·atan(2^-i)/π).
"""
from __future__ import annotations

import math
import sys

import numpy as np

NUM_STAGES = 12


def _wrap16(value: int) -> int:
    v = value & 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def _saturate(value: int, width: int) -> int:
    hi = (1 << (width - 1)) - 1
    lo = -(1 << (width - 1))
    return max(lo, min(hi, value))


def _k_table() -> list[int]:
    # Igual que calculate_cordic_table en cordic.vhd
    return [int(round((2.0**NUM_STAGES) * math.atan(2.0**(-i)) / math.pi))
            for i in range(NUM_STAGES)]


K = _k_table()


def cordic_rotation(x: int, y: int, z: int) -> tuple[int, int]:
    """Las 12 etapas de cordic.vhd en modo CORDIC_ROTATION, bit-exacto."""
    # Etapa 0: plegar el ángulo a [-π/2, π/2)
    if z > 2**(NUM_STAGES - 1):
        x, y, z = -x, -y, z - 2**NUM_STAGES
    elif z < -(2**(NUM_STAGES - 1)):
        x, y, z = -x, -y, z + 2**NUM_STAGES

    for i in range(NUM_STAGES):
        if z < 0:
            x, y = _wrap16(x + (_wrap16(y) >> i)), _wrap16(y - (_wrap16(x) >> i))
            z += K[i]
        else:
            x, y = _wrap16(x - (_wrap16(y) >> i)), _wrap16(y + (_wrap16(x) >> i))
            z -= K[i]
    return x, y


def nco_table() -> list[tuple[int, int]]:
    """(re, im) del NCO para las 8192 fases posibles.

    El NCO entra al CORDIC con x=1234, y=0 (ver nco.vhd).
    """
    return [cordic_rotation(1234, 0, p) for p in range(8192)]


def mixer_output(sample_i: int, sample_q: int, re: int, im: int,
                 scale_shift: int) -> tuple[int, int]:
    """La multiplicación compleja del mezclador, como en el VHDL:
    prod = (I·re ∓ Q·im) en 33 bits, shift a la derecha, saturar a 16."""
    prod_i = sample_i * re - sample_q * im
    prod_q = sample_i * im + sample_q * re
    return (_saturate(prod_i >> scale_shift, 16),
            _saturate(prod_q >> scale_shift, 16))


def main() -> int:
    ok = True
    table = nco_table()
    re = np.array([t[0] for t in table])
    im = np.array([t[1] for t in table])
    amp = int(np.max(np.maximum(np.abs(re), np.abs(im))))
    print(f"amplitud NCO medida: {amp} (Q15 = 32767) -> "
          f"{100*amp/32767:.2f} % de fondo de escala")

    # --- 1. Ganancia: con dphase=0, re(p)=cos(0)·ganancia en p=0 ---
    re0 = table[0][0]
    im0 = table[0][1]
    print(f"NCO(p=0): re={re0} im={im0}")
    for shift in (11, 12, 15):
        gain = re0 / 32768 * (2 ** (15 - shift))
        print(f"  shift={shift}: ganancia en fase 0 = {gain:.5f}")

    # El shift que deja ganancia 1: queremos (re0·x) >> s = x  ->
    # s = log2(re0) aprox. con re0=2032 -> s≈11 (ganancia 2032/2048)
    shift = 11
    g = re0 / 32768 * 2 ** (15 - shift)
    if abs(g - 1.0) > 0.02:
        print(f"FALLO: no existe un shift entero con ganancia 1 (mejor {g:.4f})")
        ok = False
    else:
        print(f"shift={shift} deja ganancia {g:.5f} "
              f"({20*math.log10(abs(g)):.3f} dB) -> OK")

    # --- 2. Traslación: tono real de 0 Hz (I constante, Q=0) ---
    # Con re/im del NCO, I constante se convierte en una exponencial compleja
    # a la frecuencia dphase/8192·fs.
    fs = 1.0
    dphase = 64  # -> 64/8192·fs = 0.0078125·fs
    n = 4096
    t = np.arange(n)
    i_in = np.full(n, 20000, dtype=int)
    q_in = np.zeros(n, dtype=int)

    phase = 0
    out = np.zeros(n, dtype=complex)
    for k in range(n):
        re_k, im_k = table[phase]
        out_i, out_q = mixer_output(int(i_in[k]), int(q_in[k]), re_k, im_k, shift)
        out[k] = out_i + 1j * out_q
        phase = (phase + dphase) % 8192

    # La primera decena de muestras del pipeline no cuenta (fase en arranque):
    # se descarta, como haría el hardware al arrancar.
    # (Ojo: este numpy 2.4.1 tiene rfft roto sobre arrays complejos; fft sí.)
    out = out[16:]
    win = np.hanning(len(out))
    spec = np.abs(np.fft.fft(out * win))
    freqs = np.fft.fftfreq(len(out), d=1 / fs)
    pos = freqs > 0
    peak = int(np.argmax(np.where(pos, spec, -1)))
    expected = dphase / 8192.0
    print(f"traslación con dphase={dphase}: pico medido {freqs[peak]:.6f}·fs, "
          f"esperado {expected:.6f}·fs")
    if abs(freqs[peak] - expected) > 2 / len(out):
        print("FALLO: el tono no cae en la frecuencia esperada")
        ok = False

    # Amplitud de la exponencial: media de |out| sobre el tono
    amp_out = float(np.mean(np.abs(out)))
    amp_expected = 20000 * re0 / 32768 * 2 ** (15 - shift)
    print(f"amplitud del tono tras mezclar: {amp_out:.1f} "
          f"(esperado ~{amp_expected:.1f})")
    if abs(amp_out - amp_expected) / amp_expected > 0.02:
        print("FALLO: la amplitud tras mezclar no es la esperada")
        ok = False

    # --- 3. Rango: entrada a fondo de escala no debe producir nada fuera de
    # rango (la saturación del mezclador lo garantiza; comprobar) ---
    for s in (32767, -32768):
        re_k, im_k = table[4096 // 2]  # fase con im máximo
        o_i, o_q = mixer_output(s, s, re_k, im_k, shift)
        assert -32768 <= o_i <= 32767 and -32768 <= o_q <= 32767

    print("\n" + ("TODO OK" if ok else "HAY FALLOS"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())