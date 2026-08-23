"use client";

import { useEffect, useState } from "react";
import { api, type Status } from "@/lib/api";
import { IconBroadcast } from "@/components/icons";

/** Fallback para cuando status aún no ha llegado (backend caído): solo para
 *  que el <select> pueda renderizar; en cuanto llega status manda el backend. */
const FALLBACK_MODES = ["fm_audio", "am_audio", "carrier"];
const DEFAULT_DEVIATION_HZ = 75_000;

interface BandCheck {
  /** Frecuencia sobre la que aplica esta verificación: si el input no
   *  coincide, la banda verificada no vale y hay que repetir el check. */
  freqMhz: number;
  allowed: boolean;
  reason: string;
  bandName: string | null;
  checking: boolean;
}

export function TxPanel({ status }: { status: Status | null }) {
  const [freq, setFreq] = useState("100.0");
  const [gain, setGain] = useState(0);
  const [mode, setMode] = useState(FALLBACK_MODES[0]);
  const [dev, setDev] = useState(String(DEFAULT_DEVIATION_HZ));
  // Última desviación realmente enviada: el blur se dispara también al hacer
  // clic en cualquier otro botón, y reenviar el mismo valor solo serviría para
  // pisar el mensaje de la operación que el usuario acaba de lanzar.
  const [devApplied, setDevApplied] = useState(DEFAULT_DEVIATION_HZ);
  const [band, setBand] = useState<BandCheck | null>(null);
  const [msg, setMsg] = useState<{ text: string; kind: "ok" | "err" } | null>(null);
  // Solo para deshabilitar el botón mientras la operación en curso. El estado
  // real de emisión SIEMPRE se lee de status.hardware.tx_enabled: mantener un
  // "emitiendo" local podría desincronizarse del hardware si la llamada falla
  // a medias (p. ej. txTune ok, txState 400).
  const [busy, setBusy] = useState(false);

  const checkBand = async (freqMhz: number): Promise<BandCheck> => {
    setBand({
      freqMhz,
      allowed: false,
      reason: "Comprobando banda…",
      bandName: null,
      checking: true,
    });
    try {
      const r = await api.lookup(freqMhz);
      const done: BandCheck = {
        freqMhz,
        allowed: r.tx_allowed,
        reason: r.tx_reason,
        bandName: r.band?.name ?? null,
        checking: false,
      };
      setBand(done);
      return done;
    } catch {
      // Un lookup fallido (backend caído) se trata como "no permitido": la
      // verificación de banda es la última línea de defensa y no puede
      // asumirse en verde.
      const done: BandCheck = {
        freqMhz,
        allowed: false,
        reason: "No se pudo verificar la banda (¿backend caído?).",
        bandName: null,
        checking: false,
      };
      setBand(done);
      return done;
    }
  };

  // Sincroniza los controles con el estado real del backend. Las dependencias
  // son los VALORES concretos, no el objeto status (que cambia de identidad en
  // cada poll de 700 ms): así el input solo se reescribe cuando el backend ha
  // cambiado de verdad, y no se pisa lo que el usuario está escribiendo.
  useEffect(() => {
    if (!status) return;
    setFreq(status.frequency_mhz.tx.toFixed(3));
    setGain(status.gain_db.tx);
    setMode(status.tx_parameters.mode);
    // La verificación inicial se hace sobre la frecuencia real del backend
    // (no sobre el valor por defecto del input): la banda verificada tiene
    // que ser siempre la que tendría efecto al emitir.
    if (!band) checkBand(status.frequency_mhz.tx);
  }, [status?.frequency_mhz.tx, status?.gain_db.tx, status?.tx_parameters.mode]);

  const run = async (fn: () => Promise<{ message?: string }>) => {
    try {
      const r = await fn();
      setMsg({ text: r.message ?? "OK", kind: "ok" });
    } catch (e) {
      // ApiError.message ya es el texto explicativo del backend (p. ej.
      // "TX bloqueado por el plan de bandas…"): se muestra tal cual.
      setMsg({ text: e instanceof Error ? e.message : String(e), kind: "err" });
    }
  };

  const parseFreq = (): number | null => {
    const f = parseFloat(freq);
    if (!Number.isFinite(f) || f <= 0) {
      setMsg({ text: "Frecuencia no válida.", kind: "err" });
      return null;
    }
    return f;
  };

  const handleTune = async () => {
    const f = parseFreq();
    if (f === null) return;
    // Sintonizar y verificar van unidos: al cambiar la frecuencia hay que
    // saber de inmediato si esa banda permite emitir.
    checkBand(f);
    await run(() => api.txTune(f));
  };

  const commitDeviation = async () => {
    const hz = Number(dev);
    if (dev === "" || !Number.isFinite(hz) || hz < 0) {
      setMsg({ text: "Desviación no válida.", kind: "err" });
      return;
    }
    if (hz === devApplied) return;
    setDevApplied(hz);
    await run(() => api.txDeviation(hz));
  };

  const txOn = status?.hardware.tx_enabled ?? false;

  const handleToggleTx = async () => {
    const enable = !txOn;
    setBusy(true);
    try {
      const f = parseFloat(freq);
      if (!Number.isFinite(f) || f <= 0) {
        setMsg({ text: "Frecuencia no válida.", kind: "err" });
        return;
      }
      // Redoble de seguridad: si el usuario editó la frecuencia sin
      // confirmarla (sin Enter ni botón de sintonizar), la última verificación
      // corresponde a otra frecuencia; se repite antes de abrir la etapa.
      if (!band || band.checking || band.freqMhz !== f) {
        const fresh = await checkBand(f);
        if (!fresh.allowed) return; // el motivo queda en el mensaje rojo de banda
      }
      if (enable) {
        // Primero la frecuencia y luego el interruptor: cuando se abre la
        // etapa, el sintetizador ya está en el canal correcto.
        await api.txTune(f);
        await api.txState(true);
        setMsg({ text: "Emisión activada.", kind: "ok" });
      } else {
        await api.txState(false);
        setMsg({ text: "Emisión detenida.", kind: "ok" });
      }
    } catch (e) {
      // Si alguna llamada devuelve 400 (p. ej. TX bloqueado por el plan de
      // bandas) se muestra el mensaje del backend tal cual, y el botón vuelve
      // a reflejar el estado real leído de status: no hay "emitiendo" que el
      // hardware no haya confirmado.
      setMsg({ text: e instanceof Error ? e.message : String(e), kind: "err" });
    } finally {
      setBusy(false);
    }
  };

  // El plan de bandas solo bloquea EMPEZAR a emitir: el botón de parar nunca
  // se deshabilita, o no se podría cortar una emisión en curso.
  const bandBlocksStart = !band || band.checking || !band.allowed;
  const buttonDisabled = busy || (!txOn && bandBlocksStart);

  const modes = status?.tx_parameters.available_modes ?? FALLBACK_MODES;
  // Si el backend devolviera un modo fuera de su propia lista, se incluye
  // igualmente para que el <select> controlado no quede sin opción válida.
  const modeOptions = modes.includes(mode) ? modes : [mode, ...modes];
  const modeDescription = status?.tx_parameters.mode_descriptions[mode] ?? "";

  return (
    <div className="panel col-6">
      <h2><IconBroadcast /> Panel de emisión (TX)</h2>

      {/* Aviso permanente: no es un resultado de operación, por eso no
          comparte el área de mensajes y se pinta siempre. */}
      <div className="msg warn">Emitir sin licencia es ilegal. Usa siempre una antena o carga adecuada: emitir sin ella puede dañar la etapa de salida.</div>

      <div className="field">
        <label>Frecuencia TX (MHz)</label>
        <div className="row">
          <input
            type="number"
            step="0.1"
            value={freq}
            onChange={(e) => setFreq(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") handleTune();
            }}
          />
          <button className="primary" onClick={handleTune}>
            Sintonizar TX
          </button>
        </div>

        {band?.checking && <span className="chip warn">Comprobando banda…</span>}
        {band && !band.checking && band.allowed && (
          <span className="chip ok">
            TX permitido{band.bandName ? ` · ${band.bandName}` : ""}
          </span>
        )}
        {band && !band.checking && !band.allowed && (
          <div className="msg err">{band.reason}</div>
        )}
      </div>

      <div className="row" style={{ marginBottom: 13, alignItems: "center" }}>
        <button
          className={txOn ? "primary" : ""}
          disabled={buttonDisabled}
          onClick={handleToggleTx}
        >
          {txOn ? "Parar emisión" : "Emitir"}
        </button>
        <span className={txOn ? "chip ok" : "chip"} style={{ flex: "0 0 auto" }}>
          {txOn ? "emitiendo" : "no emitiendo"}
        </span>
      </div>

      <div className="field">
        <label>
          Ganancia TX · <span className="mono">{gain} dB</span>
        </label>
        <input
          type="range"
          min={status?.gain_db.min ?? 0}
          max={status?.gain_db.max ?? 60}
          value={gain}
          onChange={(e) => setGain(Number(e.target.value))}
          onMouseUp={() => run(() => api.txGain(gain))}
          onTouchEnd={() => run(() => api.txGain(gain))}
        />
      </div>

      <div className="field">
        <label>Modo de emisión</label>
        <select
          value={mode}
          onChange={(e) => {
            setMode(e.target.value);
            run(() => api.txMode(e.target.value));
          }}
        >
          {modeOptions.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
        {modeDescription && (
          <div className="muted" style={{ fontSize: 12, marginTop: 6, lineHeight: 1.5 }}>
            {modeDescription}
          </div>
        )}
      </div>

      <div className="field">
        <label>Desviación FM (Hz)</label>
        <input
          type="number"
          value={dev}
          onChange={(e) => setDev(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") commitDeviation();
          }}
          onBlur={commitDeviation}
        />
      </div>

      {msg && <div className={`msg ${msg.kind}`}>{msg.text}</div>}
    </div>
  );
}