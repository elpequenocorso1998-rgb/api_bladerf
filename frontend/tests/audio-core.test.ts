import { describe, expect, it } from "vitest";
import { Int16Ring, LevelWindow, StreamingResampler } from "@/lib/useAudio";

// Tests de las tres clases puras del pipeline de audio (lib/useAudio.ts):
// solo lógica de buffers y remuestreo, sin DOM ni renderizado de componentes.
// Todo es determinista (senoidales y constantes fijas, sin Math.random).

/** RMS de las primeras `n` muestras de `a` (helper para comparar niveles). */
function rms(a: Float32Array, n: number): number {
  let s = 0;
  for (let i = 0; i < n; i++) s += a[i] * a[i];
  return Math.sqrt(s / n);
}

describe("Int16Ring (anillo de int16)", () => {
  it("push+read devuelve las muestras en orden (FIFO)", () => {
    const r = new Int16Ring(8);
    r.push(new Int16Array([10, 20, 30]));

    const out = new Int16Array(3);
    expect(r.read(out, 3)).toBe(3);
    expect(Array.from(out)).toEqual([10, 20, 30]);
    expect(r.size).toBe(0);
  });

  it("wraparound: escribir y leer más veces que la capacidad no pierde muestras", () => {
    const r = new Int16Ring(4);
    const seq: number[] = [];
    const out = new Int16Array(2);
    const take = (n: number) => {
      const k = r.read(out, n);
      expect(k).toBe(n);
      for (let i = 0; i < k; i++) seq.push(out[i]);
    };

    r.push(new Int16Array([1, 2, 3, 4]));
    // Leer 2 / escribir 2 por vuelta: el head recorre el buffer completo
    // (cruzando del final al inicio) sin que en ningún momento se supere la
    // capacidad, así que la secuencia leída debe ser exactamente 1..8 aunque
    // se hayan escrito 10 muestras (2,5 × la capacidad).
    for (let next = 5; next <= 8; next += 2) {
      take(2);
      r.push(new Int16Array([next, next + 1]));
    }
    // Se escribieron 8 muestras (2 × la capacidad) y se leen todas.
    take(2);
    take(2);

    expect(seq).toEqual([1, 2, 3, 4, 5, 6, 7, 8]);
    expect(r.size).toBe(0);
  });

  it("anillo lleno: push sobreescribe la más antigua", () => {
    const r = new Int16Ring(4);
    r.push(new Int16Array([1, 2, 3, 4]));
    expect(r.size).toBe(4);

    r.push(new Int16Array([5, 6])); // sin hueco: 5 y 6 reemplazan a 1 y 2
    expect(r.size).toBe(4);

    const out = new Int16Array(4);
    expect(r.read(out, 4)).toBe(4);
    expect(Array.from(out)).toEqual([3, 4, 5, 6]);
  });

  it("read con capacidad insuficiente: devuelve lo disponible sin corromper el anillo", () => {
    const r = new Int16Ring(8);
    r.push(new Int16Array([1, 2, 3]));

    const out = new Int16Array(5).fill(-1);
    expect(r.read(out, 5)).toBe(3);
    // Solo se escriben las posiciones leídas; el resto del buffer de destino
    // se deja intacto.
    expect(Array.from(out)).toEqual([1, 2, 3, -1, -1]);
    expect(r.size).toBe(0);

    // El anillo queda totalmente usable: lo nuevo se lee igual de bien.
    r.push(new Int16Array([4, 5]));
    const out2 = new Int16Array(2);
    expect(r.read(out2, 2)).toBe(2);
    expect(Array.from(out2)).toEqual([4, 5]);
  });

  it("clear() vacía el anillo", () => {
    const r = new Int16Ring(8);
    r.push(new Int16Array([1, 2, 3]));

    r.clear();
    expect(r.size).toBe(0);
    const out = new Int16Array(3);
    expect(r.read(out, 3)).toBe(0);

    // Tras el clear el anillo acepta y entrega nuevas muestras sin residuos.
    r.push(new Int16Array([9]));
    expect(r.read(out, 1)).toBe(1);
    expect(out[0]).toBe(9);
  });
});

describe("StreamingResampler (remuestreo lineal en streaming)", () => {
  it("ratio 1.0 (mismas tasas): la señal se reproduce idéntica", () => {
    const rs = new StreamingResampler(50000, 50000);
    const n = 100;
    // El lerp necesita la muestra siguiente de entrada, así que N salidas
    // exigen N+1 entradas.
    const src = new Float32Array(n + 1).fill(0.5);
    rs.push(src);

    const out = new Float32Array(n);
    expect(rs.produce(out, 0, n)).toBe(n); // longitud correcta: lo pedido
    for (let i = 0; i < n; i++) expect(out[i]).toBe(0.5);

    // Con una rampa, frac = 0 en cada punto de salida: la interpolación debe
    // devolver la entrada tal cual (comparación exacta, sin tolerancia).
    rs.reset();
    for (let i = 0; i < src.length; i++) src[i] = i / 100;
    rs.push(src);
    const out2 = new Float32Array(n);
    expect(rs.produce(out2, 0, n)).toBe(n);
    for (let i = 0; i < n; i++) expect(out2[i]).toBe(src[i]);
  });

  it("50000→48000: 5000 muestras de 440 Hz producen 4800 con RMS similar", () => {
    const rs = new StreamingResampler(50000, 48000);
    const nIn = 5000; // 0,1 s a 50 kHz = 44 ciclos de 440 Hz
    const src = new Float32Array(nIn);
    for (let i = 0; i < nIn; i++) {
      src[i] = 0.8 * Math.sin((2 * Math.PI * 440 * i) / 50000);
    }
    rs.push(src);

    const out = new Float32Array(4800); // 0,1 s a 48 kHz
    const produced = rs.produce(out, 0, 4800);
    expect(produced).toBe(4800);
    for (let i = 0; i < produced; i++) {
      expect(Number.isFinite(out[i])).toBe(true);
    }

    // Una senoidal a A/√2 de RMS por ciclo; con ~44 ciclos en cada lado el
    // RMS de entrada y salida debe cuadrar con holgura (tolerancia: ±10 %).
    const rmsIn = rms(src, nIn);
    const rmsOut = rms(out, produced);
    expect(Math.abs(rmsOut - rmsIn) / rmsIn).toBeLessThanOrEqual(0.1);
  });

  it("produce() con poca entrada no mira más allá: devuelve menos de lo pedido y sin NaN", () => {
    const rs = new StreamingResampler(50000, 48000);
    const src = new Float32Array(10).fill(0.5);
    rs.push(src);

    const out = new Float32Array(100);
    const produced = rs.produce(out, 0, 100);
    expect(produced).toBeGreaterThan(0);
    expect(produced).toBeLessThan(100); // se para al agotar la entrada
    for (let i = 0; i < produced; i++) {
      expect(Number.isFinite(out[i])).toBe(true);
    }
  });

  it("neededFor(): con 0 de entrada pide >0; tras push suficiente, produce lo pedido", () => {
    const rs = new StreamingResampler(50000, 48000);

    const need = rs.neededFor(1024);
    expect(need).toBeGreaterThan(0);

    const src = new Float32Array(need).fill(0.5);
    rs.push(src);
    const out = new Float32Array(1024);
    expect(rs.produce(out, 0, 1024)).toBe(1024);
  });
});

describe("LevelWindow (RMS incremental)", () => {
  it("vacía: rmsDb() = -Infinity", () => {
    const w = new LevelWindow(100);
    expect(w.rmsDb()).toBe(-Infinity);
  });

  it("constante 0.5 → rmsDb ≈ -6.02 dB", () => {
    const w = new LevelWindow(100);
    w.push(new Float32Array(100).fill(0.5));
    // 20·log10(0.5) = -6,0206 dB. toBeCloseTo(x, 1) da una tolerancia de
    // 0,05 dB, dentro del 0,1 dB pedido.
    expect(w.rmsDb()).toBeCloseTo(-6.02, 1);
  });

  it("evacuación: ceros por toda la ventana llevan rmsDb por debajo de -40 dB", () => {
    const cap = 64;
    const w = new LevelWindow(cap);
    w.push(new Float32Array(cap).fill(0.5));
    expect(w.rmsDb()).toBeCloseTo(-6.02, 1); // sanity: llena a 0.5

    // 2× la ventana de ceros: la ventana ya solo contiene ceros.
    w.push(new Float32Array(cap * 2));
    expect(w.rmsDb()).toBeLessThan(-40);
  });

  it("longitud parcial: el RMS se calcula solo sobre lo escrito", () => {
    const w = new LevelWindow(100);
    w.push(new Float32Array(50).fill(0.5)); // media ventana llena

    // Si el denominador fuera la capacidad (100) en vez del nº real de
    // muestras (50) daría sqrt(10/100) = 0,316 → -10 dB. El -6,02 demuestra
    // que se divide por las 50 muestras efectivas.
    expect(w.rmsDb()).toBeCloseTo(-6.02, 1);
  });
});