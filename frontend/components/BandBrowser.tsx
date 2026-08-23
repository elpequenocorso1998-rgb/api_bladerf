"use client";

import { useEffect, useState } from "react";
import { api, type Band, type Channel } from "@/lib/api";
import { IconWave } from "@/components/icons";

/** Navegador del plan de bandas: elige banda -> canal -> sintoniza. */
export function BandBrowser({ onTuned }: { onTuned: () => void }) {
  const [bands, setBands] = useState<Band[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [channels, setChannels] = useState<Channel[]>([]);

  useEffect(() => {
    api.bands().then((r) => setBands(r.bands)).catch(() => {});
  }, []);

  useEffect(() => {
    if (!selected) return setChannels([]);
    api
      .channels(selected)
      .then((r) => setChannels(r.channels))
      .catch(() => setChannels([]));
  }, [selected]);

  const band = bands.find((b) => b.name === selected);

  return (
    <div className="panel col-6">
      <h2><IconWave /> Plan de bandas</h2>

      <div className="field">
        <select value={selected} onChange={(e) => setSelected(e.target.value)}>
          <option value="">Elegir banda…</option>
          {bands.map((b) => (
            <option key={b.name} value={b.name}>
              {b.name} — {b.start_mhz}–{b.stop_mhz} MHz
            </option>
          ))}
        </select>
      </div>

      {band && (
        <>
          <div className="row" style={{ marginBottom: 10 }}>
            <span className="chip">{band.standard}</span>
            <span className="chip">
              {band.suggested_sample_rate_msps.toFixed(3)} Msps
            </span>
            <span className={`chip ${band.tx_allowed ? "ok" : "danger"}`}>
              TX {band.tx_allowed ? "permitido" : "bloqueado"}
            </span>
          </div>
          {band.notes && (
            <p className="muted" style={{ fontSize: 11, marginTop: 0 }}>
              {band.notes}
            </p>
          )}
        </>
      )}

      {channels.length > 0 && (
        <div className="scroll">
          {channels.map((c) => (
            <div
              key={c.label}
              className="list-item"
              onClick={() =>
                api.tune(c.center_mhz).then(onTuned).catch(() => {})
              }
            >
              <span>{c.label}</span>
              <span className="muted">{c.center_mhz.toFixed(3)} MHz</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
