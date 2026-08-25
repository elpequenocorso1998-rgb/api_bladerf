"""Modelo dorado bit-exacto del power_meter de fpga/ip/receptorfm.

Replica la aritmética del VHDL: safe_abs (con la trampa de -2^15), suma de
cuadrados en 33 bits, acumulador de 56, pico, cuenta de saturadas y la lógica
de ventana (la muestra que cierra la ventana entra en el resultado).

Verifica lo que no se ve en un espectro:
  1. El resultado es bit-exacto: Σ(|I|²+|Q|²) de la ventana, sin una muestra
     más ni una menos (el bug clásico es perder la última muestra de la
     ventana o contarla en la siguiente).
  2. safe_abs(-32768) = 32767: un abs() ingenuo le daría la vuelta al signo
     y el cuadrado saldría bien (¡-32768² = 32768²!) pero el pico y el umbral
     de saturación se romperían.
  3. El umbral de clips es >= (no >): el valor exacto al umbral cuenta como
     saturado.
  4. Ventanas de distinto tamaño y el caso window_len=1.
"""
from __future__ import annotations

import sys

SAMPLE_WIDTH = 16
ACCUM_WIDTH = 56


def _saturate(value: int, width: int) -> int:
    hi = (1 << (width - 1)) - 1
    lo = -(1 << (width - 1))
    return max(lo, min(hi, value))


def safe_abs(x: int) -> int:
    """Como safe_abs en power_meter.vhd: |x| saturado al máximo positivo."""
    if x == -(1 << (SAMPLE_WIDTH - 1)):
        return (1 << (SAMPLE_WIDTH - 1)) - 1
    return abs(x)


def _wrap16(value: int) -> int:
    v = value & 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


class PowerMeter:
    """Modelo bit-exacto de power_meter.vhd (mismo orden de operaciones)."""

    def __init__(self, window_len: int, clip_threshold: int):
        self.window_len = window_len
        self.clip_threshold = clip_threshold
        self.accum = 0
        self.peak = 0
        self.clips = 0
        self.count = 0
        self.result = None  # (power_sum, peak, clips)

    def step(self, in_i: int, in_q: int, in_valid: bool = True):
        self.result = None
        if not in_valid:
            return

        # El puerto es de 16 bits: el hardware ya habría plegado cualquier
        # valor mayor.
        in_i = _wrap16(in_i)
        in_q = _wrap16(in_q)

        abs_i = safe_abs(in_i)
        abs_q = safe_abs(in_q)
        sq = (abs_i * abs_i) + (abs_q * abs_q)  # ≤ 2^31, sin wrap (33 bits)

        # El estado que INCLUYE la muestra actual se calcula primero (como en
        # el VHDL), y solo después se decide publicar o acumular.
        new_accum = self.accum + sq  # 56 bits: nunca desborda en la práctica
        new_peak = max(self.peak, abs_i, abs_q)
        new_clips = self.clips + (1 if (abs_i >= self.clip_threshold or
                                        abs_q >= self.clip_threshold) else 0)

        if self.count >= self.window_len - 1:
            self.result = (new_accum, new_peak, new_clips)
            self.accum = 0
            self.peak = 0
            self.clips = 0
            self.count = 0
        else:
            self.accum = new_accum
            self.peak = new_peak
            self.clips = new_clips
            self.count += 1


def main() -> int:
    ok = True

    # --- 1. Bit-exactitud contra cálculo directo ---
    samples = [
        (3000, -2000), (-32768, 0), (32767, 32767), (0, 0),
        (-1, -1), (-31064, -500), (200, -25536), (12345, -9876),
    ]
    window = 5
    thr = 32000
    stream = samples * 3  # 3 vueltas: 4 ventanas completas y media
    pm = PowerMeter(window, thr)
    results = []
    for s in stream:
        pm.step(*s)
        if pm.result is not None:
            results.append(pm.result)

    for w in range(3):
        chunk = stream[w * window:(w + 1) * window]
        expect_sum = sum(safe_abs(i) ** 2 + safe_abs(q) ** 2 for i, q in chunk)
        expect_peak = max(safe_abs(i) for i, q in chunk)
        expect_peak = max(expect_peak, max(safe_abs(q) for i, q in chunk))
        expect_clips = sum(1 for i, q in chunk
                           if safe_abs(i) >= thr or safe_abs(q) >= thr)
        got = results[w]
        match = (got == (expect_sum, expect_peak, expect_clips))
        print(f"ventana {w}: suma={got[0]} (esperado {expect_sum}) "
              f"pico={got[1]} (esperado {expect_peak}) "
              f"clips={got[2]} (esperado {expect_clips}) "
              f"{'OK' if match else 'FALLO'}")
        if not match:
            ok = False

    # --- 2. safe_abs de -2^15 ---
    pm = PowerMeter(1, 0)
    pm.step(-32768, 0)
    _, peak, clips = pm.result
    print(f"pico con entrada -32768: {peak} (esperado 32767) "
          f"{'OK' if peak == 32767 else 'FALLO'}")
    if peak != 32767:
        ok = False
    pm = PowerMeter(1, 32767)
    pm.step(-32768, 0)
    _, _, clips = pm.result
    # safe_abs(-32768) = 32767; 32767 >= 32767 -> cuenta como clip.
    # (Con un abs() ingenuo saldría -32768, que en unsigned sería 65536 y
    # también contaría, pero el pico saldría desbordado: ahí se ve el fallo.)
    print(f"clips con umbral=32767 y entrada -32768: {clips} (esperado 1) "
          f"{'OK' if clips == 1 else 'FALLO'}")
    if clips != 1:
        ok = False

    # --- 3. Umbral >= ---
    pm = PowerMeter(4, 1000)
    for i, q in [(1000, 0), (999, 0), (0, 1000), (0, 1001)]:
        pm.step(i, q)
    _, _, clips = pm.result
    print(f"clips con umbral 1000 (entradas 1000,999,1000,1001): {clips} "
          f"(esperado 3) {'OK' if clips == 3 else 'FALLO'}")
    if clips != 3:
        ok = False

    # --- 4. window_len = 1 ---
    pm = PowerMeter(1, 0)
    pm.step(3, 4)
    got = pm.result
    # Umbral 0: 3 >= 0 y 4 >= 0 -> la muestra cuenta como clip.
    print(f"ventana de 1: {got} (esperado (25, 4, 1)) "
          f"{'OK' if got == (25, 4, 1) else 'FALLO'}")
    if got != (25, 4, 1):
        ok = False

    # --- 5. La muestra que cierra la ventana entra en el resultado ---
    pm = PowerMeter(4, 0)
    for i, q in [(1, 0), (1, 0), (1, 0), (100, 0)]:
        pm.step(i, q)
    got = pm.result
    # Si la última (100,0) se perdiera, la suma sería 3 en vez de 10003.
    print(f"cierre de ventana: suma={got[0]} (esperado 10003) "
          f"{'OK' if got[0] == 10003 else 'FALLO'}")
    if got[0] != 10003:
        ok = False

    print("\n" + ("TODO OK" if ok else "HAY FALLOS"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())