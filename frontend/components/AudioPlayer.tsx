"use client";

import { useAudio } from "@/lib/useAudio";
import type { Status } from "@/lib/api";
import { IconMic } from "@/components/icons";

/**
 * Receptor de audio en vivo: el botón play/pausa es el GESTO que arranca el
 * AudioContext (política de autoplay del navegador), por eso el hook no crea
 * el contexto hasta que se pulsa.
 *
 * `status` es opcional (puede llegar null antes de la primera lectura): el
 * componente debe renderizar igual, mostrando solo lo que no depende de él.
 */
export function AudioPlayer({ status }: { status: Status | null }) {
  const { play, pause, playing, volume, setVolume, squelchOpen, levelDb } =
    useAudio();

  const toggle = () => (playing ? pause() : play());

  return (
    <div className="panel col-6">
      <h2><IconMic /> Audio RX</h2>

      <div className="row">
        <button className={playing ? "" : "primary"} onClick={toggle}>
          {playing ? "Pausar" : "Reproducir"}
        </button>
      </div>

      {/* Con el mute el backend no emite frames de audio en absoluto: sin
          esta advertencia el usuario oye silencio sin saber por qué. */}
      {status?.rx_telemetry.muted && (
        <div className="msg err" style={{ marginTop: 10 }}>
          El RX está silenciado: no llegará audio hasta pulsar «Quitar
          silencio» en el panel de control de recepción.
        </div>
      )}

      <div className="field">
        {/* El backend ya aplica el squelch (envía bloques a cero al cortarla);
            esto solo refleja el estado que el hook deduce del nivel recibido. */}
        <span className={squelchOpen ? "chip ok" : "chip danger"}>
          {squelchOpen ? "señal presente" : "squelch: sin señal"}
        </span>
      </div>

      <div className="field">
        <label>
          Volumen <span className="mono">{Math.round(volume * 100)}%</span>
        </label>
        <input
          type="range"
          min={0}
          max={1}
          step={0.01}
          value={volume}
          onChange={(e) => setVolume(Number(e.target.value))}
        />
      </div>

      <div className="field">
        <label>Nivel (dBFS)</label>
        {/* dBFS mono del audio emitido (ventana ~0,5 s). -120 = silencio. */}
        <div className="mono">{levelDb.toFixed(1)} dB</div>
      </div>

      {/* Solo si hay telemetría: umbral de squelch y estado de mute del RX. */}
      {status !== null && (
        <dl className="kv">
          <dt>Umbral squelch</dt>
          <dd>{status.rx_telemetry.squelch_threshold_db.toFixed(1)} dB</dd>
          <dt>Mute</dt>
          <dd>{status.rx_telemetry.muted ? "activo" : "no"}</dd>
        </dl>
      )}
    </div>
  );
}