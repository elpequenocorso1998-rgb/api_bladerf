"use client";

import type { AudioState } from "@/lib/useAudio";
import type { Status } from "@/lib/api";
import { IconMic } from "@/components/icons";

/**
 * Receptor de audio en vivo: el botón play/pausa es el GESTO que arranca el
 * AudioContext (política de autoplay del navegador), por eso el hook no crea
 * el contexto hasta que se pulsa.
 *
 * El pipeline (socket + AudioContext) vive en `useAudio()` montado en el
 * Dashboard, NO aquí: si viviera en este componente, cambiar de pestaña
 * (Rx -> Emisión, por ejemplo) lo desmontaría y cortarían el audio justo
 * cuando se quiere escuchar mientras se opera otra cosa. Por eso el estado
 * llega por prop (`audio`) y este componente solo lo muestra.
 *
 * `status` es opcional (puede llegar null antes de la primera lectura): el
 * componente debe renderizar igual, mostrando solo lo que no depende de él.
 */
export function AudioPlayer({
  status,
  audio,
}: {
  status: Status | null;
  audio: AudioState;
}) {
  const { play, pause, playing, volume, setVolume, squelchOpen, levelDb } =
    audio;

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