"use client";

import { useState } from "react";
import { api, type Job } from "@/lib/api";
import { IconTower } from "@/components/icons";

/**
 * Detección de GSM (2G) por el tono FCCH.
 *
 * La ráfaga de corrección de frecuencia son 148 bits a cero, que en GMSK
 * producen un tono puro desplazado +67,7 kHz sobre la portadora — la firma
 * que usa el propio móvil para engancharse. Verificado sobre el aire: ARFCN46
 * de GSM900 (944.2 MHz) da confianza ~0.57-0.63 de forma repetible.
 *
 * El barrido completo de una banda tarda minutos (retunea canal a canal y
 * espera suficientes muestras en cada uno), así que va por la misma cola de
 * trabajos que el Estudio: se encola y se sondea.
 */

interface GsmHit {
  freq_mhz: number;
  confidence: number;
  tone_fraction: number;
  offset_hz: number;
  offset_error_pct: number;
  arfcn?: { arfcn: number; band: string } | null;
}

interface ScanResult {
  band: string;
  channels_scanned: number;
  scan_gain_db: number;
  found: GsmHit[];
}

export function GsmPanel({ onTuned }: { onTuned: () => void }) {
  const [band, setBand] = useState<"GSM900" | "DCS1800">("GSM900");
  const [scanning, setScanning] = useState(false);
  const [progress, setProgress] = useState("");
  const [result, setResult] = useState<ScanResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const scan = async () => {
    setScanning(true);
    setError(null);
    setResult(null);
    try {
      const job = await api.gsmScan(band);
      // El barrido en campo tarda ~3-4 minutos: no hay una barra de progreso
      // real que dar (la cola no reporta avance intermedio), así que se avisa
      // con franqueza en vez de fingir una barra que no significa nada.
      setProgress("Retuneando canal a canal (~3-4 minutos para GSM900)…");
      for (let i = 0; i < 400; i++) {
        const state: Job = await api.aiJob(job.id);
        if (state.status === "done") {
          setResult(state.result as ScanResult);
          setProgress("");
          onTuned();
          return;
        }
        if (state.status === "error") {
          setError(state.error ?? "Error desconocido");
          setProgress("");
          return;
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
      setError("El barrido tarda demasiado; míralo en /api/ai/jobs");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setScanning(false);
      setProgress("");
    }
  };

  return (
    <>
      <div className="panel col-5">
        <div className="panel-head">
          <h2>
            <IconTower /> Barrido GSM (2G)
          </h2>
        </div>

        <p className="muted" style={{ fontSize: 12, lineHeight: 1.6, marginTop: 0 }}>
          Busca el tono de corrección de frecuencia (FCCH) que emite cada BTS:
          148 bits a cero en GMSK producen un tono puro a{" "}
          <span className="mono">+67,7 kHz</span> de la portadora. Es la misma
          firma que usa tu móvil para engancharse a la red.
        </p>

        <div className="field">
          <label>Banda</label>
          <div className="row">
            <button
              className={band === "GSM900" ? "primary" : ""}
              disabled={scanning}
              onClick={() => setBand("GSM900")}
            >
              GSM900 (935-960 MHz)
            </button>
            <button
              className={band === "DCS1800" ? "primary" : ""}
              disabled={scanning}
              onClick={() => setBand("DCS1800")}
            >
              DCS1800 (1805-1880 MHz)
            </button>
          </div>
        </div>

        <button className="primary" style={{ width: "100%" }} disabled={scanning} onClick={scan}>
          {scanning ? "Escaneando…" : `Buscar en ${band}`}
        </button>

        {progress && (
          <div className="msg" style={{ color: "var(--text-dim)" }}>
            <span className="spinner" /> {progress}
          </div>
        )}
        {error && <div className="msg err">{error}</div>}

        {result && (
          <div className="row" style={{ marginTop: 12 }}>
            <span className="chip">{result.channels_scanned} canales</span>
            <span className="chip ok">{result.found.length} con FCCH</span>
            <span className="chip">ganancia {result.scan_gain_db} dB</span>
          </div>
        )}
      </div>

      <div className="panel col-7">
        <h2>Resultados</h2>
        {!result ? (
          <p className="muted" style={{ fontSize: 12 }}>
            Sin datos todavía. Lanza un barrido para ver qué ARFCN de la banda
            elegida están activos ahora mismo.
          </p>
        ) : result.found.length === 0 ? (
          <p className="muted" style={{ fontSize: 12 }}>
            No se encontró ningún tono FCCH. Puede que no haya cobertura de
            2G aquí (muchos operadores lo están apagando), o que la ganancia
            elegida automáticamente no fuera la adecuada para tu entorno.
          </p>
        ) : (
          <div className="scroll">
            {result.found.map((h) => (
              <div
                key={h.freq_mhz}
                className="list-item gsm-hit"
                onClick={() => api.tune(h.freq_mhz).then(onTuned).catch(() => {})}
              >
                <span className="gsm-arfcn">
                  ARFCN {h.arfcn?.arfcn ?? "?"}
                  <small>{h.arfcn?.band}</small>
                </span>
                <span className="mono">{h.freq_mhz.toFixed(1)} MHz</span>
                <span className="tag-bar" style={{ flex: "0 1 80px" }}>
                  <div style={{ width: `${Math.min(100, h.confidence * 100)}%` }} />
                </span>
                <span className="mono muted" style={{ fontSize: 11 }}>
                  {(h.confidence * 100).toFixed(0)}%
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
