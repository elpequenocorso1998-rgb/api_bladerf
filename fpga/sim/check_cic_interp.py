"""Modelo dorado del CIC interpolador (fpga/ip/receptorfm/synthesis/
cic_interpolator.vhd).

Dos objetivos:

1. MOSTRAR el bug de ritmo de la versión actual: con `interpolation=R` el
   bloque tarda **R+1** ciclos por muestra de entrada (1 de peine + R de
   salida). Con R=1 no es bypass: 2 ciclos por muestra.

2. VERIFICAR la corrección (solape: aceptar la entrada siguiente en el
   último ciclo de salida del grupo):
   - el ritmo pasa a R ciclos por muestra (R=1 -> 1 ciclo, bypass de verdad);
   - la transparencia con R=1 es EXACTA (salida = entrada con retardo fijo,
     bit a bit, no aproximación);
   - lo más importante: para la MISMA secuencia de entradas, la versión
     corregida produce la MISMA secuencia de salidas que la actual. La
     corrección es solo de timing; si este test falla, el solape tocó la
     matemática.

Bit-exacto: mismas anchuras que el VHDL (ACC_W = 16 + ceil(N·log2(R_MAX·M))),
mismo plegado modular, mismo shift aritmético, y la misma trampa de que
`out_sample` usa el estado de los integradores ANTES de la actualización del
ciclo (asignaciones no bloqueantes).
"""
from __future__ import annotations

import math
import sys


def wrap(x: int, w: int) -> int:
    """Plegado a w bits con interpretación de complemento a dos."""
    m = 1 << w
    x &= m - 1
    return x - m if x >> (w - 1) else x


def saturate(v: int, w: int) -> int:
    hi = (1 << (w - 1)) - 1
    lo = -(1 << (w - 1))
    return max(lo, min(hi, v))


def cic_growth(n: int, m: int, rmax: int) -> int:
    """cic_growth_bits del paquete: ceil(N·log2(R_MAX·M))."""
    return int(math.ceil(n * math.log2(rmax * m)))


class CICInterpolator:
    """Modelo bit-exacto de cic_interpolator.vhd TAL COMO ESTÁ (con el bug)."""

    N = 4
    M = 1
    R_MAX = 64
    IW = 16
    OW = 16

    def __init__(self):
        self.ACC_W = self.IW + cic_growth(self.N, self.M, self.R_MAX)
        self.comb = [0] * self.N
        self.intg = [0] * self.N
        self.stuff_count = 0
        self.interp_act = 1
        self.busy = False
        self.stuff_value = 0
        self.out_sample = 0
        self.out_valid = False
        self.in_ready = True

    def _comb_chain(self, x: int) -> int:
        """Cadena de peines. Lecturas de los valores anteriores (no bloqueante).

        En cada etapa k:  v_out = v_comb - comb_delay(k);  comb_delay(k) <= v_comb
        """
        W = self.ACC_W
        v = wrap(x, W)
        new_comb = self.comb[:]
        for k in range(self.N):
            v_out = wrap(v - self.comb[k], W)
            new_comb[k] = v
            v = v_out
        self.comb = new_comb
        return v

    def _integrator(self, feed: int) -> None:
        """Integradores en cascada, con valores anteriores en los RHS."""
        W = self.ACC_W
        new_intg = [0] * self.N
        v = wrap(feed + self.intg[0], W)
        new_intg[0] = v
        for k in range(1, self.N):
            v = wrap(self.intg[k - 1] + self.intg[k], W)
            new_intg[k] = v
        self.intg = new_intg

    def ready(self) -> bool:
        """in_ready combinacional, calculado del estado ACTUAL (antes del
        flanco). En el hardware es una asignación continua: refleja busy en
        cada instante, no el valor del ciclo anterior."""
        return not self.busy

    def cycle(self, in_sample: int = 0, in_valid: bool = False,
              interpolation: int = 1, out_shift: int = 0) -> None:
        # in_ready DURANTE este ciclo (valor pre-flanco).
        self.in_ready = self.ready()
        self.out_valid = False

        if not self.busy:
            if in_valid:
                v = self._comb_chain(in_sample)
                self.stuff_value = v
                self.stuff_count = 0
                self.busy = True
                if 1 <= interpolation <= self.R_MAX:
                    self.interp_act = interpolation
        else:
            feed = self.stuff_value if self.stuff_count == 0 else 0
            # out_sample usa el estado ANTERIOR de los integradores.
            old_last = self.intg[-1]
            self._integrator(feed)
            self.out_sample = saturate(old_last >> out_shift, self.OW)
            self.out_valid = True

            if self.stuff_count >= self.interp_act - 1:
                self.busy = False
                self.stuff_count = 0
            else:
                self.stuff_count += 1


class CICInterpolatorFixed(CICInterpolator):
    """Corrección: solapar el peine del grupo siguiente con el último ciclo
    de salida del actual. Mismo datapath; el ritmo pasa a R ciclos/muestra.

    `in_ready` se pone alto también en el último ciclo de salida del grupo,
    donde se acepta (y peina) la entrada siguiente. Si no hay entrada en ese
    ciclo, el bloque se libera.
    """

    def ready(self) -> bool:
        is_last = self.busy and self.stuff_count >= self.interp_act - 1
        return (not self.busy) or is_last

    def cycle(self, in_sample: int = 0, in_valid: bool = False,
              interpolation: int = 1, out_shift: int = 0) -> None:
        self.in_ready = self.ready()
        is_last = self.busy and self.stuff_count >= self.interp_act - 1
        self.out_valid = False

        if not self.busy:
            if in_valid:
                v = self._comb_chain(in_sample)
                self.stuff_value = v
                self.stuff_count = 0
                self.busy = True
                if 1 <= interpolation <= self.R_MAX:
                    self.interp_act = interpolation
        else:
            feed = self.stuff_value if self.stuff_count == 0 else 0
            old_last = self.intg[-1]
            self._integrator(feed)
            self.out_sample = saturate(old_last >> out_shift, self.OW)
            self.out_valid = True

            if is_last:
                self.stuff_count = 0
                if in_valid:
                    # Solape: peinar la siguiente entrada AHORA, sin parar.
                    v = self._comb_chain(in_sample)
                    self.stuff_value = v
                    if 1 <= interpolation <= self.R_MAX:
                        self.interp_act = interpolation
                    # busy se queda a 1
                else:
                    self.busy = False
            else:
                self.stuff_count += 1


def run_stream(dut, xs, R, out_shift=0, max_cycles=1_000_000):
    """Testbench: una entrada por ciclo cuando in_ready. Devuelve
    (salidas, ciclos, aceptadas).

    `dut.ready()` se lee ANTES de cada flanco, como haría un hardware real
    que mira la señal combinacional en cada instante."""
    outs = []
    cycles = 0
    i = 0
    while cycles < max_cycles:
        take = i < len(xs) and dut.ready()
        dut.cycle(in_sample=xs[i] if take else 0, in_valid=take,
                  interpolation=R, out_shift=out_shift)
        cycles += 1
        if take:
            i += 1
        if dut.out_valid:
            outs.append(dut.out_sample)
        if i >= len(xs) and not dut.busy:
            break
    return outs, cycles, i


def pseudo(n, seed=1234):
    """Seudocasual 16 bits, reproducible (LCG)."""
    out = []
    s = seed & 0xFFFFFFFF
    for _ in range(n):
        s = (s * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(wrap((s >> 8) & 0xFFFF, 16))
    return out


def main() -> int:
    ok = True

    # ===== 1. El bug: ritmo R+1 de la versión actual =====
    xs = pseudo(200)
    for R in (1, 4):
        dut = CICInterpolator()
        outs, cycles, n_acc = run_stream(dut, xs, R)
        per = cycles / n_acc
        expect = R + 1
        match = (per == expect) and (len(outs) == n_acc * R)
        print(f"VHDL actual R={R}: {per:.3f} ciclos/muestra "
              f"(esperado R+1={expect}) salidas={len(outs)} (esperado "
              f"{n_acc * R}) {'OK (bug confirmado)' if match else 'FALLO'}")
        if not match:
            ok = False

    # ===== 2. La corrección: ritmo R =====
    for R in (1, 4):
        dut = CICInterpolatorFixed()
        _, cycles, n_acc = run_stream(dut, xs, R)
        # Primer grupo: 1 (peine) + R (salidas). Cada grupo siguiente, R.
        expect_cycles = 1 + R * n_acc
        match = (cycles == expect_cycles)
        print(f"corregido R={R}: {cycles} ciclos para {n_acc} muestras "
              f"(esperado 1+R·N={expect_cycles}) "
              f"{'OK' if match else 'FALLO'}")
        if not match:
            ok = False

    # ===== 3. La corrección NO cambia la matemática =====
    # Misma secuencia de entradas -> misma secuencia de salidas, bit a bit.
    for R in (1, 4):
        buggy = CICInterpolator()
        fixed = CICInterpolatorFixed()
        o_b, _, _ = run_stream(buggy, xs, R)
        o_f, _, _ = run_stream(fixed, xs, R)
        match = o_b == o_f
        print(f"mismas salidas con R={R}: {len(o_f)} valores "
              f"{'OK' if match else 'FALLO (el solape tocó el datapath)'}")
        if not match:
            first_diff = next((k for k in range(min(len(o_b), len(o_f)))
                               if o_b[k] != o_f[k]), -1)
            print(f"  primera diferencia en la salida {first_diff}: "
                  f"buggy={o_b[first_diff]} fixed={o_f[first_diff]}")
            ok = False

    # ===== 4. Transparencia EXACTA con R=1 (corregido) =====
    xs2 = pseudo(5000, seed=77)
    fixed = CICInterpolatorFixed()
    outs, _, _ = run_stream(fixed, xs2, 1)
    best_d, best_bad = None, None
    for d in range(0, 40):
        bad = sum(1 for n in range(d, len(outs))
                  if outs[n] != xs2[n - d])
        if best_bad is None or bad < best_bad:
            best_d, best_bad = d, bad
    match = (best_bad == 0)
    print(f"R=1 transparencia: mejor retardo d={best_d}, "
          f"mismatches={best_bad} sobre {len(outs)} "
          f"{'OK' if match else 'FALLO'}")
    if not match:
        ok = False

    # ===== 5. Ganancia DC exacta con R=4 (corregido) =====
    # Vista desde la TASA BAJA (la que importa para elegir out_shift): una
    # entrada constante A sale constante A·R^(N-1) (M=1). Verificado con la
    # referencia float del test 6 y con el caso trivial N=1, R=2 (ganancia 1).
    # NO es R^N: ese factor incluye el relleno de ceros visto en tasa alta.
    xs3 = [100] * 400
    for shift, expect in ((8, 100 * 64 // 256), (0, 100 * 64)):
        fixed = CICInterpolatorFixed()
        outs, _, _ = run_stream(fixed, xs3, 4, out_shift=shift)
        tail = outs[-50:]
        match = all(v == expect for v in tail)
        print(f"ganancia DC R=4 N=4 shift={shift}: cola {tail[:3]}... "
              f"(esperado constante {expect} = A·R^(N-1)/2^shift) "
              f"{'OK' if match else 'FALLO'}")
        if not match:
            ok = False

    # ===== 6. Tono: el modelo coincide con la referencia float =====
    # Referencia independiente: peine en tasa baja, relleno de ceros,
    # integradores, todo en float (cumsum). Si el modelo VHDL difiere,
    # alguno de los dos tiene un error de aritmética.
    import numpy as np

    def cic_interp_float(x, R, N):
        c = x.astype(np.float64).copy()
        for _ in range(N):
            c = c - np.concatenate(([0.0], c[:-1]))
        s = np.zeros(len(x) * R)
        s[0::R] = c
        y = s.copy()
        for _ in range(N):
            y = np.cumsum(y)
        return y

    NPER = 64
    A = 10000
    n_in = 4000
    xs4 = [saturate(round(A * math.sin(2 * math.pi * k / NPER)), 16)
           for k in range(n_in)]
    R = 4
    fixed = CICInterpolatorFixed()
    outs, _, _ = run_stream(fixed, xs4, R, out_shift=8)
    yf = cic_interp_float(np.array(xs4, dtype=np.float64), R, 4) / 256.0

    # Alinear por correlación (el modelo tiene retardos de pipeline propios:
    # el retardo real medido es ~124 ciclos en tasa alta para esta config).
    # La salida del modelo en el índice t corresponde a la referencia en
    # t - off.
    t0, W = 2048, 4096
    tail = np.array(outs[t0:t0 + W], dtype=np.float64)
    best_off, best_err = 0, None
    for off in range(0, 401):
        seg = yf[t0 - off:t0 - off + W]
        if len(seg) < W:
            continue
        err = np.abs(seg - tail).mean()
        if best_err is None or err < best_err:
            best_off, best_err = off, err
    max_diff = np.abs(yf[t0 - best_off:t0 - best_off + W] - tail).max()
    match = max_diff <= 2.0  # 2 LSB de tolerancia (redondeo de la referencia)
    print(f"tono R=4 N=4: modelo vs referencia float, offset {best_off}, "
          f"max|diff| {max_diff:.1f} LSB {'OK' if match else 'FALLO'}")
    if not match:
        ok = False

    # Frecuencia del tono de salida: periodo de 256 muestras en tasa alta.
    o = tail
    amp_meas = (o.max() - o.min()) / 2
    pos = [k for k in range(1, len(o) - 1)
           if abs(o[k]) > 0.9 * amp_meas and
           abs(o[k]) >= abs(o[k - 1]) and abs(o[k]) >= abs(o[k + 1])]
    if len(pos) > 10:
        half = [b - a for a, b in zip(pos, pos[1:])]
        period = 2 * (min(half, key=lambda h: abs(h - 128)))
        match = 255 <= period <= 257
        print(f"periodo medido {period} muestras (esperado 256) "
              f"{'OK' if match else 'FALLO'}")
        if not match:
            ok = False

    # Ganancia en el tono (informativo), ya aplicado el out_shift=8: debe
    # estar cerca de R^(N-1)/256 en la banda plana, no cerca de R^N/256.
    gain_meas = amp_meas / A
    print(f"[info] ganancia medida en el tono (con shift=8): {gain_meas:.3f} "
          f"(R^(N-1)/256={R ** 3 / 256:.3f}, R^N/256={R ** 4 / 256:.3f})")

    # Rechazo de réplicas (informativo): pico cerca de 0.25·fs frente al
    # tono principal. Un CIC no las mata del todo: los lóbulos de la
    # respuesta senoidal se colorean. Solo se imprime para decidir si hace
    # falta un FIR final en TX.
    spec = np.abs(np.fft.fft(tail))
    n = len(tail)
    main_bin = n / 256
    main = spec[int(round(main_bin))]
    img = spec[int(0.20 * n):int(0.30 * n)].max()
    rej = 20 * math.log10(main / img) if img > 0 else float("inf")
    print(f"[info] réplica en 0.25·fs: {rej:.1f} dB por debajo del tono")

    print("\n" + ("TODO OK" if ok else "HAY FALLOS"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())