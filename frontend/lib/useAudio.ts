"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { io, type Socket } from "socket.io-client";
import { API_BASE } from "./api";

/**
 * Reproducción en el navegador del audio demodulado que el backend empuja por
 * Socket.IO en el evento "audio" (PCM16 little-endian mono a 50000 Hz).
 *
 * El AudioContext se crea en play() y NO en el mount: las políticas de autoplay
 * del navegador exigen un gesto del usuario (el clic en "Reproducir") para
 * arrancar audio. Por eso play() es la única puerta de entrada.
 *
 * Por qué ScriptProcessorNode y no AudioWorklet: el objetivo es que funcione a
 * la primera en cualquier navegador sin fricción de empaquetado. AudioWorklet
 * exige servir un módulo JS por URL (complejo con el path de build de Next.js)
 * y tiene diferencias entre navegadores. ScriptProcessorNode está deprecado
 * pero es universal y su onaudioprocess es síncrono y directo; para un monitor
 * de SDR su penalización de hilo no es un problema.
 */

const SOURCE_RATE = 50000; // Hz: SDR_AUDIO_RATE del backend (no configurable aquí)
const SQUELCH_THRESHOLD_DB = -60; // dBFS: por debajo de esto se considera "sin señal"
const SQUELCH_WINDOW_S = 0.5; // s: histórico de muestras para medir el RMS
const SQUELCH_SUSTAIN_MS = 1000; // ms: debe ir por debajo del umbral 1 s para cerrar
const METER_MIN_DB = -120; // suelo del medidor: evita mostrar -Infinity
const RING_CAPACITY = 32768; // muestras int16: ~0,65 s a 50 kHz de margen de red
const SCRIPT_BUFFER = 1024; // muestras por onaudioprocess (latencia ~20 ms)
const STATE_PUSH_MS = 100; // Hz: tope de re-renders (~10/s) para nivel y squelch

/**
 * Anillo de muestras int16. El handler del evento "audio" lo rellena (produtor)
 * y onaudioprocess lo vacía (consumidor). El anillo desacopla el ritmo de red
 * del ritmo del reloj de audio: si el socket llega por delante, se bufferiza;
 * si llega por detrás, se recorta por el final.
 */
// Las tres clases puras de este archivo (Int16Ring, StreamingResampler y
// LevelWindow) están exportadas para los tests unitarios de
// tests/audio-core.test.ts.
export class Int16Ring {
  private readonly buf: Int16Array;
  private head = 0; // índice de la muestra más antigua
  private count = 0;

  constructor(capacity: number) {
    this.buf = new Int16Array(capacity);
  }

  get size(): number {
    return this.count;
  }

  push(chunk: Int16Array): void {
    for (let i = 0; i < chunk.length; i++) {
      if (this.count === this.buf.length) {
        // Lleno: sobreescribe la más antigua. Se oye como un "clic", pero es el
        // último recurso si la red va por delante del reloj de audio.
        this.buf[this.head] = chunk[i];
        this.head = (this.head + 1) % this.buf.length;
      } else {
        this.buf[(this.head + this.count) % this.buf.length] = chunk[i];
        this.count++;
      }
    }
  }

  read(out: Int16Array, n: number): number {
    const avail = Math.min(n, this.count);
    for (let i = 0; i < avail; i++) {
      out[i] = this.buf[this.head];
      this.head = (this.head + 1) % this.buf.length;
    }
    this.count -= avail;
    return avail;
  }

  clear(): void {
    this.head = 0;
    this.count = 0;
  }
}

/**
 * Remuestreador lineal en streaming de SOURCE_RATE a la tasa REAL del contexto.
 * Solo se instancia cuando ctx.sampleRate !== 50000 (p. ej. Safari, que se
 * queda en 44100/48000 y devuelve una tasa distinta a la pedida).
 *
 * Por qué remuestrear y no tocar la fase: si se reprodujeran las muestras a la
 * tasa equivocada, el audio sonaría a velocidad/pitch incorrectos. El backend
 * ya tuvo un bug real por un diezmado fijo que no cuadraba con la tasa de
 * salida, así que aquí la razón se deriva de las tasas medidas, no asume.
 *
 * Mantiene la posición fraccionaria (outIndex) entre llamadas para que el lerp
 * no tenga saltos de fase en cada onaudioprocess.
 */
export class StreamingResampler {
  private readonly ratio: number; // muestras de entrada por muestra de salida
  private outIndex = 0; // muestra de salida global siguiente a producir
  private inBase = 0; // índice absoluto de entrada de inBuf[0]
  private inLen = 0; // nº de muestras válidas en inBuf
  private inBuf: Float32Array;

  constructor(sourceRate: number, targetRate: number) {
    this.ratio = targetRate / sourceRate;
    this.inBuf = new Float32Array(4096);
  }

  private ensure(len: number): void {
    if (this.inBuf.length >= len) return;
    const next = new Float32Array(Math.max(len, this.inBuf.length * 2));
    next.set(this.inBuf.subarray(0, this.inLen));
    this.inBuf = next;
  }

  push(src: Float32Array): void {
    this.ensure(this.inLen + src.length);
    this.inBuf.set(src, this.inLen);
    this.inLen += src.length;
  }

  /** Muestras de entrada que faltan para poder producir `count` de salida. */
  neededFor(count: number): number {
    return (
      Math.ceil((this.outIndex + count) * this.ratio) + 1 -
      (this.inBase + this.inLen)
    );
  }

  /** Produce hasta `count` muestras en `out` a partir de `start`. Devuelve nº. */
  produce(out: Float32Array, start: number, count: number): number {
    let produced = 0;
    while (produced < count) {
      const p = (this.outIndex + produced) * this.ratio;
      const i0 = Math.floor(p);
      const frac = p - i0;
      const a0 = i0 - this.inBase;
      const a1 = a0 + 1;
      if (a1 >= this.inLen) break; // aún no hay entrada suficiente
      out[start + produced] = this.inBuf[a0] * (1 - frac) + this.inBuf[a1] * frac;
      produced++;
    }
    // Descarta entrada ya consumida (deja 1 muestra de margen para el lerp).
    const keepFrom = Math.floor(this.outIndex * this.ratio);
    if (this.inBase < keepFrom) {
      const drop = keepFrom - this.inBase;
      this.inLen -= drop;
      this.inBuf.copyWithin(0, drop, drop + this.inLen);
      this.inBase = keepFrom;
    }
    this.outIndex += produced;
    return produced;
  }

  reset(): void {
    this.outIndex = 0;
    this.inBase = 0;
    this.inLen = 0;
  }
}

/**
 * Ventana deslizante de RMS sobre las últimas ~SQUELCH_WINDOW_S de muestras
 * EMITIDAS. Mantiene la suma de cuadrados incremental para que el RMS sea O(1)
 * por muestra nueva en vez de O(ventana) por consulta.
 */
export class LevelWindow {
  private readonly ring: Float32Array;
  private readonly cap: number;
  private head = 0;
  private count = 0;
  private sumSq = 0;

  constructor(cap: number) {
    this.cap = cap;
    this.ring = new Float32Array(cap);
  }

  push(data: Float32Array): void {
    for (let i = 0; i < data.length; i++) {
      const v = data[i];
      const idx = this.head;
      if (this.count === this.cap) {
        const old = this.ring[idx];
        this.sumSq -= old * old; // expulsa la más antigua de la ventana
      }
      this.ring[idx] = v;
      this.sumSq += v * v;
      this.head = (idx + 1) % this.cap;
      this.count = Math.min(this.count + 1, this.cap);
    }
  }

  rmsDb(): number {
    if (this.count === 0) return -Infinity;
    const rms = Math.sqrt(this.sumSq / this.count);
    if (rms <= 0) return -Infinity;
    return 20 * Math.log10(rms);
  }

  reset(): void {
    this.head = 0;
    this.count = 0;
    this.sumSq = 0;
  }
}

/** Estado completo del pipeline, para pasarlo de prop a los componentes. */
export type AudioState = ReturnType<typeof useAudio>;

export function useAudio() {
  const [playing, setPlaying] = useState(false);
  const [volume, setVolumeState] = useState(0.8);
  const [squelchOpen, setSquelchOpen] = useState(false);
  const [levelDb, setLevelDb] = useState(METER_MIN_DB);

  const ctxRef = useRef<AudioContext | null>(null);
  const gainRef = useRef<GainNode | null>(null);
  const scriptRef = useRef<ScriptProcessorNode | null>(null);
  const socketRef = useRef<Socket | null>(null);
  const ringRef = useRef<Int16Ring | null>(null);
  const resamplerRef = useRef<StreamingResampler | null>(null);
  const levelWindowRef = useRef<LevelWindow | null>(null);

  const volumeRef = useRef(0.8);
  const levelRef = useRef(METER_MIN_DB);
  const squelchRef = useRef(false);
  const belowSinceRef = useRef<number | null>(null);
  const lastPushRef = useRef(0);
  const playingRef = useRef(false);
  const disposedRef = useRef(false);

  // setVolume: estado (para el slider) + nodo de ganancia. setTargetAtTime hace
  // el cambio exponencial para no oír un "pop" al mover el slider a pelo.
  const setVolume = useCallback((v: number) => {
    const clamped = Math.min(1, Math.max(0, v));
    volumeRef.current = clamped;
    setVolumeState(clamped);
    const ctx = ctxRef.current;
    const gain = gainRef.current;
    if (ctx && gain) gain.gain.setTargetAtTime(clamped, ctx.currentTime, 0.02);
  }, []);

  // Desmonta grafo + socket. Con closeCtx=true cierra también el AudioContext
  // (al desmontar el componente); con false solo lo suspende (pausa).
  const stopAudio = useCallback((closeCtx: boolean) => {
    if (socketRef.current) {
      socketRef.current.disconnect();
      socketRef.current = null;
    }
    if (scriptRef.current) {
      scriptRef.current.onaudioprocess = null;
      scriptRef.current.disconnect();
      scriptRef.current = null;
    }
    if (gainRef.current) {
      gainRef.current.disconnect();
      gainRef.current = null;
    }
    if (ctxRef.current) {
      const c = ctxRef.current;
      // close()/suspend() pueden rechazar (p. ej. double-close); se ignora.
      if (closeCtx) {
        void c.close().catch(() => {});
        ctxRef.current = null;
      } else {
        void c.suspend().catch(() => {});
      }
    }
    ringRef.current = null;
    resamplerRef.current = null;
    levelWindowRef.current = null;
    squelchRef.current = false;
    belowSinceRef.current = null;
    levelRef.current = METER_MIN_DB;
    lastPushRef.current = 0;
  }, []);

  const play = useCallback(() => {
    if (playingRef.current || disposedRef.current) return;
    playingRef.current = true;
    setPlaying(true);

    // 1) AudioContext: se crea aquí (gesto del usuario) o se reanuda si ya
    //    existía de una sesión anterior. Pedimos 50000 Hz para que, si el
    //    navegador la acepta, no haya que remuestrear.
    let ctx = ctxRef.current;
    if (!ctx) {
      ctx = new AudioContext({ sampleRate: SOURCE_RATE });
      ctxRef.current = ctx;
    }
    void ctx.resume().catch((e: unknown) => {
      console.warn("[useAudio] no se pudo reanudar el AudioContext:", e);
    });

    // TRAMPA: no todos los navegadores soportan 50000 (Safari: 44100/48000).
    // El contexto devuelve la tasa REAL, que puede no ser la pedida.
    const rate = ctx.sampleRate;

    // 2) Grafo: ScriptProcessor -> Gain -> destino. El ScriptProcessor debe
    //    estar conectado al destino para que onaudioprocess dispare.
    const gain = ctx.createGain();
    gain.gain.value = volumeRef.current;
    gain.connect(ctx.destination);

    const script = ctx.createScriptProcessor(SCRIPT_BUFFER, 1, 1);
    script.connect(gain);

    // 3) Búferes de datos. Se crean nuevos (no se reutilizan los de la sesión
    //    anterior): al pausar el anillo se quedó con audio sin consumir que
    //    sonaría como un salto al reanudar.
    const ring = new Int16Ring(RING_CAPACITY);
    const levelWindow = new LevelWindow(Math.floor(SQUELCH_WINDOW_S * rate));
    let resampler: StreamingResampler | null = null;
    if (rate !== SOURCE_RATE) {
      // El contexto no va a 50000 Hz: remuestreamos linealmente al consumir.
      resampler = new StreamingResampler(SOURCE_RATE, rate);
    }
    ringRef.current = ring;
    levelWindowRef.current = levelWindow;
    resamplerRef.current = resampler;
    gainRef.current = gain;
    scriptRef.current = script;

    // 4) onaudioprocess: vacía el anillo, (remuestrea) y mide nivel/squelch.
    script.onaudioprocess = (e: AudioProcessingEvent) => {
      if (disposedRef.current) return;
      const out = e.outputBuffer.getChannelData(0);

      if (resampler) {
        // Lee solo lo que el remuestreador necesita para este bloque; el resto
        // se queda en el anillo para las siguientes llamadas (descouplado).
        const need = resampler.neededFor(out.length);
        if (need > 0) {
          const toRead = Math.min(need, ring.size);
          if (toRead > 0) {
            const tmp = new Int16Array(toRead);
            ring.read(tmp, toRead);
            const f32 = new Float32Array(toRead);
            for (let i = 0; i < toRead; i++) f32[i] = tmp[i] / 32768;
            resampler.push(f32);
          }
        }
        const produced = resampler.produce(out, 0, out.length);
        if (produced < out.length) out.fill(0, produced);
      } else {
        // Tasa nativa: conversión directa int16 -> float32 (-32768..32767 -> -1..1).
        const tmp = new Int16Array(out.length);
        const readN = ring.read(tmp, out.length);
        for (let i = 0; i < readN; i++) out[i] = tmp[i] / 32768;
        if (readN < out.length) out.fill(0, readN);
      }

      // 5) Medidor + squelch sobre lo EMITIDO (lo que de verdad suena).
      levelWindow.push(out);
      const db = levelWindow.rmsDb();
      levelRef.current = db;

      const now = performance.now();
      if (db >= SQUELCH_THRESHOLD_DB) {
        belowSinceRef.current = null;
        squelchRef.current = true; // sube -> abre al instante (sin retardo)
      } else if (belowSinceRef.current === null) {
        belowSinceRef.current = now; // empieza a contar el sostenimiento
      } else if (now - belowSinceRef.current >= SQUELCH_SUSTAIN_MS) {
        squelchRef.current = false; // lleva 1 s por debajo -> cierra
      }

      // Empuja a React a ~10 Hz como mucho: onaudioprocess dispara ~50/s y no
      // queremos re-renderizar a ese ritmo.
      if (now - lastPushRef.current >= STATE_PUSH_MS) {
        lastPushRef.current = now;
        setLevelDb(Math.max(db, METER_MIN_DB));
        setSquelchOpen(squelchRef.current);
      }
    };

    // 6) Socket: solo conectado mientras se reproduce. binaryType por defecto
    //    es "arraybuffer", así que el evento "audio" llega como ArrayBuffer.
    const socket = io(API_BASE);
    socketRef.current = socket;
    socket.on("audio", (evt: unknown) => {
      if (disposedRef.current) return;
      if (!(evt instanceof ArrayBuffer)) {
        // El backend emite pcm16.tobytes(); si llega otro tipo, no lo decodificamos.
        console.warn("[useAudio] paquete de audio no-ArrayBuffer descartado:", evt);
        return;
      }
      ring.push(new Int16Array(evt));
    });
    socket.on("connect_error", (err: Error) => {
      console.warn("[useAudio] error de conexión al backend:", err.message);
    });
  }, []);

  const pause = useCallback(() => {
    if (!playingRef.current) return;
    playingRef.current = false;
    setPlaying(false);
    stopAudio(false); // suspende el contexto (no lo cierra) para reanudar rápido
    setSquelchOpen(false);
    setLevelDb(METER_MIN_DB);
  }, [stopAudio]);

  // Limpieza al desmontar: desconecta todo y cierra el AudioContext. El flag
  // disposedRef evita que un callback asíncrono (socket/onaudioprocess) toque
  // estado o nodos que ya no existen, igual que el `alive` de usePolling.
  useEffect(() => {
    return () => {
      disposedRef.current = true;
      stopAudio(true);
    };
  }, [stopAudio]);

  return {
    play,
    pause,
    playing,
    volume,
    setVolume,
    squelchOpen,
    levelDb,
  };
}