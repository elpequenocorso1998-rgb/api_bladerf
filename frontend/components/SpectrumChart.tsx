"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Spectrum } from "@/lib/api";

/**
 * Espectro + cascada (waterfall), interactivos.
 *
 * Se dibuja en <canvas> y no con una librería de gráficas: son ~1024 puntos
 * refrescándose varias veces por segundo más una cascada con histórico, y
 * un canvas lo hace sin recrear miles de nodos del DOM en cada frame.
 *
 * Interacción (lo que convierte esto en un receptor usable):
 *   - Clic sobre el espectro o la cascada  -> sintoniza esa frecuencia
 *   - Rueda del ratón                      -> desplaza la sintonía
 *   - Mover el cursor                      -> lee frecuencia y nivel
 *   - Retención de pico (peak hold)        -> muestra el máximo acumulado
 *
 * Detalle importante: los datos que se dibujan viven en refs, no en estado
 * de React. El espectro llega ~4 veces por segundo y la cascada guarda 140
 * filas; meter eso en useState provocaría un re-render del árbol entero en
 * cada trama. El canvas se repinta directamente y React solo se entera de
 * lo que sale por pantalla en texto (la lectura del cursor).
 */

const WATERFALL_ROWS = 160;
const SPEC_HEIGHT = 240;
const FALL_HEIGHT = 190;

/** dBFS -> color. Escala tipo "inferno": negro -> azul -> magenta -> ámbar. */
function colorFor(db: number, min: number, max: number): [number, number, number] {
  const t = Math.max(0, Math.min(1, (db - min) / (max - min)));
  if (t < 0.25) {
    const u = t / 0.25;
    return [Math.round(10 + 20 * u), Math.round(12 + 30 * u), Math.round(30 + 80 * u)];
  }
  if (t < 0.5) {
    const u = (t - 0.25) / 0.25;
    return [Math.round(30 + 90 * u), Math.round(42 - 10 * u), Math.round(110 + 40 * u)];
  }
  if (t < 0.75) {
    const u = (t - 0.5) / 0.25;
    return [Math.round(120 + 120 * u), Math.round(32 + 40 * u), Math.round(150 - 90 * u)];
  }
  const u = (t - 0.75) / 0.25;
  return [Math.round(240 + 15 * u), Math.round(72 + 160 * u), Math.round(60 + 130 * u)];
}

/** Frecuencia (MHz) correspondiente a una posición horizontal 0..1. */
function freqAt(spectrum: Spectrum, fraction: number): number {
  return spectrum.center_mhz + (fraction - 0.5) * (spectrum.span_hz / 1e6);
}

export function SpectrumChart({
  spectrum,
  onTuned,
}: {
  spectrum: Spectrum | null;
  onTuned?: () => void;
}) {
  const specRef = useRef<HTMLCanvasElement>(null);
  const fallRef = useRef<HTMLCanvasElement>(null);
  const rowsRef = useRef<number[][]>([]);
  const peakRef = useRef<number[] | null>(null);
  const hoverRef = useRef<number | null>(null);

  const [peakHold, setPeakHold] = useState(false);
  const [readout, setReadout] = useState<{ mhz: number; db: number } | null>(null);
  const [tuning, setTuning] = useState(false);

  // El span se guarda en una ref para que los manejadores de rueda y clic
  // puedan usar el valor actual sin volver a suscribirse en cada trama.
  const specDataRef = useRef<Spectrum | null>(null);
  specDataRef.current = spectrum;

  // Al desactivar la retención de pico hay que olvidar lo acumulado, si no
  // el siguiente encendido arrastra un máximo viejo que ya no significa nada.
  useEffect(() => {
    if (!peakHold) peakRef.current = null;
  }, [peakHold]);

  const tuneTo = useCallback(
    async (mhz: number) => {
      setTuning(true);
      try {
        await api.tune(Number(mhz.toFixed(4)));
        rowsRef.current = [];       // la cascada anterior ya no corresponde
        peakRef.current = null;
        onTuned?.();
      } catch {
        // El panel de control ya informa de los errores de sintonía.
      } finally {
        setTuning(false);
      }
    },
    [onTuned],
  );

  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLCanvasElement>) => {
      const spec = specDataRef.current;
      if (!spec) return;
      const rect = e.currentTarget.getBoundingClientRect();
      tuneTo(freqAt(spec, (e.clientX - rect.left) / rect.width));
    },
    [tuneTo],
  );

  const handleWheel = useCallback(
    (e: React.WheelEvent<HTMLCanvasElement>) => {
      const spec = specDataRef.current;
      if (!spec) return;
      // Un paso por muesca; con Shift, pasos de 1 MHz para moverse rápido.
      const step = e.shiftKey ? 1.0 : 0.1;
      tuneTo(spec.center_mhz + (e.deltaY < 0 ? step : -step));
    },
    [tuneTo],
  );

  const handleMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const spec = specDataRef.current;
    if (!spec?.power_db?.length) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const f = (e.clientX - rect.left) / rect.width;
    hoverRef.current = f;
    const idx = Math.max(0, Math.min(spec.power_db.length - 1, Math.round(f * (spec.power_db.length - 1))));
    setReadout({ mhz: freqAt(spec, f), db: spec.power_db[idx] });
  }, []);

  const handleLeave = useCallback(() => {
    hoverRef.current = null;
    setReadout(null);
  }, []);

  // ---------------------------------------------------------------------
  // Pintado
  // ---------------------------------------------------------------------
  useEffect(() => {
    if (!spectrum?.power_db?.length) return;

    const data = spectrum.power_db;
    const n = data.length;

    // Retención de pico: máximo muestra a muestra desde que se activó.
    if (peakHold) {
      if (!peakRef.current || peakRef.current.length !== n) {
        peakRef.current = [...data];
      } else {
        const p = peakRef.current;
        for (let i = 0; i < n; i++) if (data[i] > p[i]) p[i] = data[i];
      }
    }

    // Rango dinámico por percentiles: un pico aislado no debe aplastar la
    // escala entera.
    const sorted = [...data].sort((a, b) => a - b);
    const min = sorted[Math.floor(n * 0.05)] - 4;
    const max = Math.max(sorted[Math.floor(n * 0.999)] + 6, min + 22);
    const spanMhz = spectrum.span_hz / 1e6;

    // Índice del pico, para marcarlo.
    let peakIdx = 0;
    for (let i = 1; i < n; i++) if (data[i] > data[peakIdx]) peakIdx = i;

    // ---------- Espectro ----------
    const canvas = specRef.current;
    if (canvas) {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth;
      const h = SPEC_HEIGHT;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      canvas.style.height = `${h}px`;
      const ctx = canvas.getContext("2d")!;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      ctx.fillStyle = "#080b11";
      ctx.fillRect(0, 0, w, h);

      const yOf = (db: number) =>
        h - ((db - min) / (max - min)) * h;

      // Rejilla horizontal cada 10 dB.
      ctx.strokeStyle = "#161d29";
      ctx.fillStyle = "#4a5666";
      ctx.font = "10px ui-monospace, monospace";
      ctx.lineWidth = 1;
      for (let db = Math.ceil(min / 10) * 10; db <= max; db += 10) {
        const y = yOf(db);
        ctx.beginPath();
        ctx.moveTo(34, y);
        ctx.lineTo(w, y);
        ctx.stroke();
        ctx.fillText(`${db}`, 4, y + 3);
      }

      // Rejilla vertical con etiquetas de frecuencia.
      for (let i = 0; i <= 8; i++) {
        const x = 34 + (i / 8) * (w - 34);
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, h - 14);
        ctx.stroke();
        if (i > 0 && i < 8) {
          const f = spectrum.center_mhz + (i / 8 - 0.5) * spanMhz;
          const label = f.toFixed(spanMhz < 2 ? 3 : 2);
          ctx.fillText(label, x - ctx.measureText(label).width / 2, h - 3);
        }
      }

      const xOf = (i: number) => 34 + (i / (n - 1)) * (w - 34);

      // Umbral de squelch, si cae dentro de la escala.
      if (spectrum.squelch_db > min && spectrum.squelch_db < max) {
        const y = yOf(spectrum.squelch_db);
        ctx.strokeStyle = "rgba(255,180,84,0.55)";
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        ctx.moveTo(34, y);
        ctx.lineTo(w, y);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = "rgba(255,180,84,0.85)";
        ctx.fillText("squelch", w - 52, y - 4);
      }

      // Retención de pico por detrás de la traza viva.
      if (peakHold && peakRef.current) {
        const p = peakRef.current;
        ctx.beginPath();
        for (let i = 0; i < n; i++) {
          const y = Math.max(0, Math.min(h, yOf(p[i])));
          i === 0 ? ctx.moveTo(xOf(i), y) : ctx.lineTo(xOf(i), y);
        }
        ctx.strokeStyle = "rgba(255,180,84,0.75)";
        ctx.lineWidth = 1;
        ctx.stroke();
      }

      // Traza rellena.
      const grad = ctx.createLinearGradient(0, 0, 0, h);
      grad.addColorStop(0, "rgba(53,240,160,0.42)");
      grad.addColorStop(1, "rgba(53,240,160,0.015)");

      ctx.beginPath();
      ctx.moveTo(34, h);
      for (let i = 0; i < n; i++) {
        ctx.lineTo(xOf(i), Math.max(0, Math.min(h, yOf(data[i]))));
      }
      ctx.lineTo(w, h);
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();

      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const y = Math.max(0, Math.min(h, yOf(data[i])));
        i === 0 ? ctx.moveTo(xOf(i), y) : ctx.lineTo(xOf(i), y);
      }
      ctx.strokeStyle = "#35f0a0";
      ctx.lineWidth = 1.4;
      ctx.stroke();

      // Marcador del pico.
      const px = xOf(peakIdx);
      const py = yOf(data[peakIdx]);
      ctx.fillStyle = "#ffb454";
      ctx.beginPath();
      ctx.arc(px, py, 3, 0, Math.PI * 2);
      ctx.fill();
      const peakMhz = spectrum.center_mhz + (peakIdx / (n - 1) - 0.5) * spanMhz;
      const peakLabel = `${peakMhz.toFixed(3)} · ${data[peakIdx].toFixed(0)} dB`;
      const tw = ctx.measureText(peakLabel).width;
      ctx.fillStyle = "rgba(255,180,84,0.95)";
      ctx.fillText(peakLabel, Math.min(px + 7, w - tw - 3), Math.max(11, py - 6));

      // Centro sintonizado.
      const cx = 34 + (w - 34) / 2;
      ctx.strokeStyle = "rgba(88,166,255,0.55)";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(cx, 0);
      ctx.lineTo(cx, h - 14);
      ctx.stroke();
      ctx.setLineDash([]);

      // Cursor.
      if (hoverRef.current !== null) {
        const hx = 34 + hoverRef.current * (w - 34);
        ctx.strokeStyle = "rgba(230,237,243,0.35)";
        ctx.beginPath();
        ctx.moveTo(hx, 0);
        ctx.lineTo(hx, h - 14);
        ctx.stroke();
      }
    }

    // ---------- Cascada ----------
    rowsRef.current.push(data);
    if (rowsRef.current.length > WATERFALL_ROWS) rowsRef.current.shift();

    const fall = fallRef.current;
    if (fall) {
      const dpr = window.devicePixelRatio || 1;
      const w = fall.clientWidth;
      fall.width = w * dpr;
      fall.height = FALL_HEIGHT * dpr;
      fall.style.height = `${FALL_HEIGHT}px`;
      const ctx = fall.getContext("2d")!;
      ctx.setTransform(1, 0, 0, 1, 0, 0);

      const rows = rowsRef.current;
      const img = ctx.createImageData(n, rows.length);
      for (let r = 0; r < rows.length; r++) {
        const row = rows[rows.length - 1 - r];
        for (let i = 0; i < n; i++) {
          const [cr, cg, cb] = colorFor(row[i], min, max);
          const o = (r * n + i) * 4;
          img.data[o] = cr;
          img.data[o + 1] = cg;
          img.data[o + 2] = cb;
          img.data[o + 3] = 255;
        }
      }
      // Se pinta a tamaño nativo en un canvas auxiliar y se escala: mucho
      // más rápido que hacer putImageData píxel a píxel ya escalado.
      const tmp = document.createElement("canvas");
      tmp.width = n;
      tmp.height = rows.length;
      tmp.getContext("2d")!.putImageData(img, 0, 0);

      ctx.fillStyle = "#080b11";
      ctx.fillRect(0, 0, fall.width, fall.height);
      ctx.imageSmoothingEnabled = false;
      // Se reserva el mismo margen izquierdo que el espectro para que las
      // dos gráficas queden alineadas en frecuencia.
      const left = 34 * dpr;
      ctx.drawImage(tmp, left, 0, fall.width - left, fall.height);

      ctx.strokeStyle = "rgba(88,166,255,0.4)";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      const cx = left + (fall.width - left) / 2;
      ctx.moveTo(cx, 0);
      ctx.lineTo(cx, fall.height);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }, [spectrum, peakHold]);

  return (
    <div className="panel col-12 spectrum-panel">
      <div className="panel-head">
        <h2>Espectro</h2>
        <div className="spectrum-meta">
          {spectrum ? (
            <>
              <span className="chip">{spectrum.center_mhz.toFixed(3)} MHz</span>
              <span className="chip">span {(spectrum.span_hz / 1e6).toFixed(2)} MHz</span>
              <span className="chip">{spectrum.rssi_db.toFixed(1)} dBFS</span>
            </>
          ) : (
            <span className="chip">esperando datos…</span>
          )}
          <button
            className={peakHold ? "primary" : ""}
            onClick={() => setPeakHold((v) => !v)}
            title="Muestra el máximo acumulado en cada frecuencia"
          >
            Peak hold
          </button>
        </div>
      </div>

      <div className="spectrum-readout">
        {readout ? (
          <>
            <strong>{readout.mhz.toFixed(3)}</strong> MHz ·{" "}
            <strong>{readout.db.toFixed(1)}</strong> dBFS
            <span className="muted"> · clic para sintonizar</span>
          </>
        ) : (
          <span className="muted">
            Clic para sintonizar · rueda para desplazar (Shift = 1 MHz)
            {tuning && " · sintonizando…"}
          </span>
        )}
      </div>

      <canvas
        ref={specRef}
        className="clickable"
        onClick={handleClick}
        onWheel={handleWheel}
        onMouseMove={handleMove}
        onMouseLeave={handleLeave}
      />
      <div style={{ height: 5 }} />
      <canvas
        ref={fallRef}
        className="clickable"
        onClick={handleClick}
        onWheel={handleWheel}
        onMouseMove={handleMove}
        onMouseLeave={handleLeave}
      />
    </div>
  );
}
