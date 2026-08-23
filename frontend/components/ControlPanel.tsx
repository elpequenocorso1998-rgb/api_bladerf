"use client";

import { useEffect, useState } from "react";
import { api, type Status } from "@/lib/api";
import { IconRadio } from "@/components/icons";

/** Presets de sample rate: cada estándar necesita ver todo su canal. */
const SAMPLE_RATES = [
  { label: "FM / banda estrecha", value: 2_000_000 },
  { label: "DVB-T (64/7 Msps)", value: 9_142_857 },
  { label: "DAB+", value: 2_048_000 },
  { label: "LTE 10 MHz", value: 15_360_000 },
  { label: "WiFi 20 MHz", value: 20_000_000 },
];

export function ControlPanel({
  status,
  onChanged,
}: {
  status: Status | null;
  onChanged: () => void;
}) {
  const [freq, setFreq] = useState("94.9");
  const [gain, setGain] = useState(45);
  const [agc, setAgc] = useState(false);
  // Estado propio del <select>: sin él, re-elegir el mismo preset no
  // dispara onChange (el valor del select no cambia) y el placeholder
  // no reaparece.
  const [rate, setRate] = useState("");
  const [squelch, setSquelch] = useState(-45);
  const [autoBusy, setAutoBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; kind: "ok" | "err" } | null>(null);

  // Sincroniza los controles con el estado real del backend la primera vez
  // que llega (y cuando cambie por fuera, p. ej. desde el escáner).
  useEffect(() => {
    if (status) {
      setFreq(status.frequency_mhz.rx.toFixed(3));
      setGain(status.gain_db.rx);
      setSquelch(status.rx_telemetry.squelch_threshold_db);
    }
  }, [status?.frequency_mhz.rx, status?.gain_db.rx, status?.rx_telemetry.squelch_threshold_db]);

  const run = async (fn: () => Promise<{ message?: string }>) => {
    try {
      const r = await fn();
      setMsg({ text: r.message ?? "OK", kind: "ok" });
      onChanged();
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), kind: "err" });
    }
  };

  return (
    <div className="panel col-4">
      <h2><IconRadio /> Control de recepción</h2>

      <div className="field">
        <label>Frecuencia (MHz)</label>
        <div className="row">
          <input
            type="number"
            step="0.1"
            value={freq}
            onChange={(e) => setFreq(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") run(() => api.tune(parseFloat(freq)));
            }}
          />
          <button
            className="primary"
            onClick={() => run(() => api.tune(parseFloat(freq)))}
          >
            Sintonizar
          </button>
        </div>
      </div>

      <div className="field">
        <label>
          Ganancia RX · <span className="mono">{gain} dB</span>
          {agc && <span className="muted"> (el AGC la ignora)</span>}
        </label>
        <input
          type="range"
          min={status?.gain_db.min ?? 0}
          max={status?.gain_db.max ?? 60}
          value={gain}
          disabled={agc}
          onChange={(e) => setGain(Number(e.target.value))}
          onMouseUp={() => run(() => api.setGain(gain))}
          onTouchEnd={() => run(() => api.setGain(gain))}
        />
      </div>

      {/* Encontrar la ganancia buena a mano es incómodo y equivocarse tiene
          consecuencias silenciosas: saturado, el análisis OFDM deja de
          detectar justo las señales más fuertes. */}
      <div className="field">
        <button
          style={{ width: "100%" }}
          disabled={agc || autoBusy}
          onClick={async () => {
            setAutoBusy(true);
            try {
              const r = await api.autoGain();
              setMsg({
                text: r.error ?? r.message,
                kind: r.error ? "err" : "ok",
              });
              onChanged();
            } catch (e) {
              setMsg({ text: e instanceof Error ? e.message : String(e), kind: "err" });
            } finally {
              setAutoBusy(false);
            }
          }}
          title="Busca el nivel que mejor aprovecha el ADC sin saturar"
        >
          {autoBusy ? "Ajustando…" : "Ganancia automática"}
        </button>
      </div>

      <div className="field">
        <label>Modo de ganancia</label>
        <div className="row">
          <button
            className={!agc ? "primary" : ""}
            onClick={() => {
              setAgc(false);
              run(() => api.setAgc(false));
            }}
          >
            Manual
          </button>
          <button
            className={agc ? "primary" : ""}
            onClick={() => {
              setAgc(true);
              run(() => api.setAgc(true));
            }}
          >
            AGC
          </button>
        </div>
      </div>

      <div className="field">
        <label>Sample rate</label>
        <select
          value={rate}
          onChange={(e) => {
            // A "" tras aplicar para que "Elegir preset…" vuelva a mostrarse.
            setRate("");
            run(() => api.setSampleRate(Number(e.target.value)));
          }}
        >
          <option value="" disabled>
            Elegir preset…
          </option>
          {SAMPLE_RATES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label} — {(s.value / 1e6).toFixed(3)} Msps
            </option>
          ))}
        </select>
      </div>

      <div className="field">
        <label>
          Squelch · <span className="mono">{squelch} dB</span>
        </label>
        <input
          type="range"
          min={-100}
          max={-20}
          step={1}
          value={squelch}
          onChange={(e) => setSquelch(Number(e.target.value))}
          onMouseUp={() => run(() => api.setSquelch(squelch))}
          onTouchEnd={() => run(() => api.setSquelch(squelch))}
        />
      </div>

      {/* Con el mute activo el motor NO envía frames de audio (no son
          ceros, sino que no emite): sin este control el usuario se queda sin
          sonido sin forma de recuperarlo desde esta UI. */}
      <div className="row">
        <button
          className={status?.rx_telemetry.muted ? "primary" : ""}
          onClick={() =>
            run(() => api.setMute(!(status?.rx_telemetry.muted ?? false)))
          }
        >
          {status?.rx_telemetry.muted ? "Quitar silencio" : "Silenciar"}
        </button>
      </div>

      <div className="row">
        <button onClick={() => run(() => api.scan({ enable: true, min_mhz: 88, max_mhz: 108, step_mhz: 0.1 }))}>
          Escanear FM
        </button>
        <button onClick={() => run(() => api.scan({ enable: false }))}>
          Parar
        </button>
      </div>

      {msg && <div className={`msg ${msg.kind}`}>{msg.text}</div>}
    </div>
  );
}
