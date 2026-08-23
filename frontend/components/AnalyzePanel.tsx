"use client";

import { useState } from "react";
import { api, type AnalyzeResult } from "@/lib/api";
import { IconSearch } from "@/components/icons";

/**
 * Identificación del estándar de la señal sintonizada.
 *
 * El backend detecta OFDM por autocorrelación del prefijo cíclico y lo
 * identifica por la separación entre subportadoras. Ese `spacing_error_pct`
 * es la medida de calidad que más dice: sobre un DVB-T real da 0,0 %.
 */
export function AnalyzePanel() {
  const [result, setResult] = useState<AnalyzeResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const analyze = async () => {
    setBusy(true);
    setErr(null);
    try {
      setResult(await api.analyze());
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="panel col-6">
      <h2><IconSearch /> Análisis de señal</h2>

      <button className="primary" onClick={analyze} disabled={busy}>
        {busy ? "Analizando…" : "Identificar estándar"}
      </button>

      {err && <div className="msg err">{err}</div>}

      {result?.warning && <div className="msg warn">{result.warning}</div>}

      {result && (
        <>
          <div style={{ marginTop: 14 }} className="row">
            <span className="chip">{result.samples.toLocaleString()} muestras</span>
            <span className="chip">{(result.sample_rate / 1e6).toFixed(3)} Msps</span>
            <span className={`chip ${result.clipping_fraction > 0.01 ? "warn" : "ok"}`}>
              saturación {(result.clipping_fraction * 100).toFixed(2)} %
            </span>
            {result.band && <span className="chip">{result.band.name}</span>}
          </div>

          {result.detections.length === 0 ? (
            <div className="msg" style={{ color: "var(--text-dim)" }}>
              Sin detecciones. La señal no es OFDM, o no se parece a ningún
              estándar conocido. Si la saturación está alta, baja la ganancia.
            </div>
          ) : (
            <div style={{ marginTop: 12, display: "grid", gap: 10 }}>
              {result.detections.map((d, i) => (
                <div
                  key={i}
                  style={{
                    background: "var(--bg-elevated)",
                    border: "1px solid var(--border-bright)",
                    borderRadius: 8,
                    padding: 12,
                  }}
                >
                  <div className="row" style={{ marginBottom: 9 }}>
                    <strong style={{ fontSize: 15, color: "var(--accent)" }}>
                      {d.standard}
                    </strong>
                    <span className="chip ok" style={{ flex: "0 0 auto" }}>
                      {(d.confidence * 100).toFixed(0)} % confianza
                    </span>
                  </div>
                  <dl className="kv">
                    {d.details.n_fft != null && (
                      <>
                        <dt>Nfft</dt>
                        <dd>{String(d.details.n_fft)}</dd>
                      </>
                    )}
                    {d.details.guard_fraction_snapped != null && (
                      <>
                        <dt>Guarda</dt>
                        <dd>{String(d.details.guard_fraction_snapped)}</dd>
                      </>
                    )}
                    {d.details.subcarrier_spacing_hz != null && (
                      <>
                        <dt>Separación</dt>
                        <dd>{Number(d.details.subcarrier_spacing_hz).toFixed(2)} Hz</dd>
                      </>
                    )}
                    {d.details.spacing_error_pct != null && (
                      <>
                        <dt>Error vs estándar</dt>
                        <dd
                          style={{
                            color:
                              Number(d.details.spacing_error_pct) < 1
                                ? "var(--accent)"
                                : "var(--warn)",
                          }}
                        >
                          {Number(d.details.spacing_error_pct).toFixed(2)} %
                        </dd>
                      </>
                    )}
                    <dt>Ancho ocupado</dt>
                    <dd>{(d.bandwidth_khz / 1000).toFixed(2)} MHz</dd>
                  </dl>
                  {typeof d.details.notes === "string" && (
                    <p className="muted" style={{ fontSize: 11, margin: "9px 0 0" }}>
                      {d.details.notes}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
