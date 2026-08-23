"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type Job,
  type MusicRun,
  type Recording,
  type Tag,
  type TranscriptResult,
} from "@/lib/api";
import { usePolling } from "@/lib/usePolling";
import { IconMic, IconWave, IconChip } from "@/components/icons";

/**
 * Estudio: graba lo que se está recibiendo y le pasa los modelos de
 * Hugging Face que corren en la GPU del propio equipo.
 *
 * Los trabajos de IA no se resuelven en la petición HTTP (cargar Whisper la
 * primera vez tarda ~16 s): el backend responde 202 con un identificador y
 * aquí se sondea hasta que termina.
 */

const POLL_MS = 1200;

function fmt(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function StudioPanel() {
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ text: string; kind: "ok" | "err" | "warn" } | null>(null);
  const [result, setResult] = useState<{ kind: string; data: unknown } | null>(null);
  const [recName, setRecName] = useState("");
  const [recSeconds, setRecSeconds] = useState(30);

  const { data: rec, refresh: refreshRec } = usePolling(() => api.recStatus(), 1000);
  const { data: list, refresh: refreshList } = usePolling(() => api.recList(), 4000);
  const { data: models } = usePolling(() => api.aiModels(), 8000);

  const recordings = list?.recordings ?? [];

  // Si la grabación seleccionada desaparece (borrada), se limpia la selección
  // para no dejar botones apuntando a un fichero que ya no existe.
  useEffect(() => {
    if (selected && !recordings.some((r) => r.file === selected)) {
      setSelected(recordings[0]?.file ?? null);
    } else if (!selected && recordings.length) {
      setSelected(recordings[0].file);
    }
  }, [recordings, selected]);

  /** Lanza un trabajo de IA y espera a que la cola lo termine. */
  const runJob = useCallback(
    async (kind: string, start: () => Promise<Job>) => {
      setBusy(kind);
      setMsg(null);
      setResult(null);
      try {
        const job = await start();
        // Sondeo hasta que la cola lo resuelve. Sin límite de tiempo duro:
        // la primera ejecución de cada modelo incluye su carga.
        for (let i = 0; i < 300; i++) {
          const state = await api.aiJob(job.id);
          if (state.status === "done") {
            setResult({ kind, data: state.result });
            setMsg({ text: `${kind} terminado en ${state.elapsed_s} s`, kind: "ok" });
            refreshList();
            return;
          }
          if (state.status === "error") {
            setMsg({ text: state.error ?? "Error desconocido", kind: "err" });
            return;
          }
          await new Promise((r) => setTimeout(r, POLL_MS));
        }
        setMsg({ text: "El trabajo tarda demasiado; míralo en /api/ai/jobs", kind: "err" });
      } catch (e) {
        setMsg({ text: e instanceof Error ? e.message : String(e), kind: "err" });
      } finally {
        setBusy(null);
      }
    },
    [refreshList],
  );

  /** Ejecuta una acción y muestra su mensaje, o el error del backend.
   *  Acepta cualquier respuesta: unas traen `message` y otras (grabar,
   *  detener) devuelven el estado de la grabación. */
  const act = async (fn: () => Promise<unknown>) => {
    try {
      const r = (await fn()) as { message?: string } | null;
      setMsg({ text: r?.message ?? "Hecho", kind: "ok" });
      refreshRec();
      refreshList();
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), kind: "err" });
    }
  };

  const recording = rec?.active ?? false;

  return (
    <>
      {/* ---------------- Grabación ---------------- */}
      <div className="panel col-4">
        <h2><IconMic /> Grabar</h2>

        {recording ? (
          <div className="rec-live">
            <span className="dot live" />
            <div>
              <div className="rec-time">{fmt(rec?.seconds ?? 0)}</div>
              <div className="muted mono" style={{ fontSize: 11 }}>
                {rec?.file}
                {rec?.meta?.freq_mhz != null && ` · ${rec.meta.freq_mhz} MHz`}
              </div>
            </div>
          </div>
        ) : (
          <>
            <div className="field">
              <label>Nombre (opcional)</label>
              <input
                type="text"
                value={recName}
                placeholder="p. ej. cadena100"
                onChange={(e) => setRecName(e.target.value)}
              />
            </div>
            <div className="field">
              <label>
                Duración máxima · <span className="mono">{recSeconds} s</span>
              </label>
              <input
                type="range"
                min={5}
                max={300}
                step={5}
                value={recSeconds}
                onChange={(e) => setRecSeconds(Number(e.target.value))}
              />
            </div>
          </>
        )}

        <div className="row">
          {recording ? (
            <button className="primary" onClick={() => act(() => api.recStop())}>
              Detener
            </button>
          ) : (
            <button
              className="primary"
              onClick={() => act(() => api.recStart(recName || undefined, recSeconds))}
            >
              Grabar
            </button>
          )}
        </div>

        <p className="muted" style={{ fontSize: 11, marginBottom: 0 }}>
          Se graba la señal demodulada aunque el squelch la esté cortando: el
          squelch y el silencio son para los altavoces, no para la grabación.
        </p>

        {models && (
          <div style={{ marginTop: 14, borderTop: "1px solid var(--border)", paddingTop: 12 }}>
            <div className="row" style={{ marginBottom: 8 }}>
              <span className={`chip ${models.cuda ? "ok" : "warn"}`}>
                {models.cuda ? models.device : "CPU (sin GPU)"}
              </span>
              {models.vram_gb != null && (
                <span className="chip">{models.vram_gb} GB VRAM</span>
              )}
            </div>
            {models.models.map((m) => (
              <div key={m.id} className="model-row" title={m.description}>
                <span className={`dot ${m.loaded ? "live" : ""}`} />
                <span className="mono">{m.id.split("/")[1]}</span>
                <span className="muted">{m.loaded ? "cargado" : "en frío"}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* ---------------- Grabaciones ---------------- */}
      <div className="panel col-4">
        <h2><IconWave /> Grabaciones ({recordings.length})</h2>
        {recordings.length === 0 ? (
          <p className="muted" style={{ fontSize: 12 }}>
            Todavía no hay ninguna. Graba algo con el panel de la izquierda.
          </p>
        ) : (
          <div className="scroll">
            {recordings.map((r: Recording) => (
              <div
                key={r.file}
                className={`list-item ${selected === r.file ? "selected" : ""}`}
                onClick={() => setSelected(r.file)}
              >
                <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
                  {r.file.replace(/^\d{8}-\d{6}-?/, "") || r.file}
                </span>
                <span className="muted" style={{ flex: "0 0 auto" }}>
                  {fmt(r.seconds)} · {r.size_kb} kB
                </span>
              </div>
            ))}
          </div>
        )}

        {selected && (
          <>
            <audio
              controls
              src={api.recAudioUrl(selected)}
              style={{ width: "100%", marginTop: 12 }}
            />
            <div className="row" style={{ marginTop: 8 }}>
              <a
                className="chip"
                href={api.recAudioUrl(selected)}
                download={selected}
                style={{ textDecoration: "none" }}
              >
                Descargar
              </a>
              <button
                onClick={() => act(() => api.recDelete(selected))}
                style={{ flex: "0 0 auto" }}
              >
                Borrar
              </button>
            </div>
          </>
        )}
      </div>

      {/* ---------------- Modelos ---------------- */}
      <div className="panel col-4">
        <h2><IconChip /> Procesar con IA</h2>

        {!selected ? (
          <p className="muted" style={{ fontSize: 12 }}>
            Elige una grabación para procesarla.
          </p>
        ) : (
          <>
            <p className="mono muted" style={{ fontSize: 11, marginTop: 0 }}>
              {selected}
            </p>

            <div className="ai-actions">
              <button
                disabled={busy !== null}
                onClick={() => runJob("classify", () => api.aiClassify(selected))}
              >
                {busy === "classify" ? "Clasificando…" : "Qué se oye"}
              </button>
              <button
                disabled={busy !== null}
                onClick={() => runJob("segments", () => api.aiSegments(selected))}
              >
                {busy === "segments" ? "Buscando…" : "Buscar música"}
              </button>
              <button
                disabled={busy !== null}
                onClick={() => runJob("transcribe", () => api.aiTranscribe(selected))}
              >
                {busy === "transcribe" ? "Transcribiendo…" : "Transcribir"}
              </button>
              <button
                disabled={busy !== null}
                onClick={() => runJob("enhance", () => api.aiEnhance(selected))}
              >
                {busy === "enhance" ? "Limpiando…" : "Limpiar audio"}
              </button>
            </div>

            {busy && (
              <div className="msg" style={{ color: "var(--text-dim)" }}>
                La primera vez que se usa un modelo hay que cargarlo (Whisper
                tarda ~16 s). Las siguientes son mucho más rápidas.
              </div>
            )}

            {msg && <div className={`msg ${msg.kind}`}>{msg.text}</div>}

            <ResultView
              result={result}
              file={selected}
              onCut={(start, end) =>
                act(() => api.aiCut(selected, start, end))
              }
            />
          </>
        )}
      </div>
    </>
  );
}

/** Presentación del resultado, distinta según el modelo que lo produjo. */
function ResultView({
  result,
  onCut,
}: {
  result: { kind: string; data: unknown } | null;
  file: string;
  onCut: (start: number, end: number) => void;
}) {
  if (!result) return null;

  if (result.kind === "classify") {
    const tags = result.data as Tag[];
    return (
      <div style={{ marginTop: 12 }}>
        {tags.map((t) => (
          <div key={t.label} className="tag-row">
            <span>{t.label}</span>
            <div className="tag-bar">
              <div style={{ width: `${Math.min(100, t.score * 100)}%` }} />
            </div>
            <span className="mono muted">{(t.score * 100).toFixed(0)}%</span>
          </div>
        ))}
      </div>
    );
  }

  if (result.kind === "segments") {
    const data = result.data as { music: MusicRun[]; segments: unknown[] };
    if (!data.music.length) {
      return (
        <div className="msg" style={{ color: "var(--text-dim)" }}>
          No se ha encontrado música en esta grabación.
        </div>
      );
    }
    return (
      <div style={{ marginTop: 12 }}>
        <p className="muted" style={{ fontSize: 11, margin: "0 0 8px" }}>
          Tramos con música, del más largo al más corto. «Cortar» guarda el
          tramo como WAV aparte.
        </p>
        {data.music.map((m, i) => (
          <div key={i} className="list-item" style={{ cursor: "default" }}>
            <span className="mono">
              {fmt(m.start)} → {fmt(m.end)}
            </span>
            <span className="row" style={{ flex: "0 0 auto", gap: 6 }}>
              <span className="chip ok">{m.duration}s</span>
              <button
                style={{ padding: "3px 10px", fontSize: 11 }}
                onClick={() => onCut(m.start, m.end)}
              >
                Cortar
              </button>
            </span>
          </div>
        ))}
      </div>
    );
  }

  if (result.kind === "transcribe") {
    const t = result.data as TranscriptResult;
    return (
      <div style={{ marginTop: 12 }}>
        {/* Whisper inventa texto con total aplomo cuando no hay voz: el aviso
            es lo único que distingue una transcripción real de una fabricada. */}
        {t.warning && <div className="msg warn">{t.warning}</div>}
        {t.speech_detected && (
          <span className="chip ok">
            voz detectada ({((t.speech_score ?? 0) * 100).toFixed(0)}%)
          </span>
        )}
        <p
          style={{
            fontSize: 13,
            lineHeight: 1.6,
            marginTop: 10,
            opacity: t.warning ? 0.55 : 1,
          }}
        >
          {t.text || <span className="muted">(sin texto)</span>}
        </p>
      </div>
    );
  }

  if (result.kind === "enhance") {
    const d = result.data as { file: string; seconds: number };
    return (
      <div className="msg ok">
        Guardado como <span className="mono">{d.file}</span> ({d.seconds}s).
        Aparece en la lista de grabaciones para compararlo con el original.
      </div>
    );
  }

  return null;
}
