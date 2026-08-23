"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { usePolling } from "@/lib/usePolling";
import { IconTower } from "@/components/icons";

/** Lista de emisoras encontradas por el escáner, clic para sintonizar. */
export function StationList({ onTuned }: { onTuned: () => void }) {
  // El backend va encontrando emisoras en vivo: 2 s es el compromiso entre
  // "se actualiza solo" y no martillear al backend que ya trabaja a tope.
  const { data, error } = usePolling(() => api.discovered(), 2000);
  const [msg, setMsg] = useState<{ text: string; kind: "ok" | "err" } | null>(
    null,
  );

  // La clave es la frecuencia en MHz como string; la normalizamos a 3
  // decimales para que "94.9" y "94.90" no muestren dos anchos distintos.
  // RSSI descendente: el operador pulsa la más fuerte sin leer la lista.
  const stations = data
    ? Object.entries(data.stations)
        .map(([key, rssi]) => ({ key, freq: parseFloat(key), rssi }))
        .sort((a, b) => b.rssi - a.rssi)
    : [];

  const clear = async () => {
    try {
      const r = await api.clearDiscovered();
      setMsg({ text: r.message, kind: "ok" });
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), kind: "err" });
    }
  };

  const scanning = data?.status === "scanning";

  return (
    <div className="panel col-6">
      <h2><IconTower /> Emisoras encontradas</h2>

      <div className="row" style={{ marginBottom: 10 }}>
        <span className={`chip ${scanning ? "ok" : ""}`}>
          {scanning ? "escaneando" : "escáner parado"}
        </span>
        <span className="chip">{data?.total_found ?? 0} emisoras</span>
        <button onClick={clear}>Limpiar lista</button>
      </div>

      {stations.length === 0 ? (
        <p className="muted">
          Sin emisoras todavía. Pulsa «Escanear FM» en el panel de control.
        </p>
      ) : (
        <div className="scroll">
          {stations.map((s) => (
            <div
              key={s.key}
              className="list-item"
              onClick={() =>
                api.tune(s.freq).then(onTuned).catch(() => {})
              }
            >
              <span>{s.freq.toFixed(3)} MHz</span>
              <span className="muted">{s.rssi.toFixed(1)} dBFS</span>
            </div>
          ))}
        </div>
      )}

      {msg && <div className={`msg ${msg.kind}`}>{msg.text}</div>}
      {error && (
        <div className="msg err" style={{ fontSize: 11 }}>
          {error}
        </div>
      )}
    </div>
  );
}