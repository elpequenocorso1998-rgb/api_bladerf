"use client";

import { useEffect, useState } from "react";
import { api, API_BASE } from "@/lib/api";
import { usePolling } from "@/lib/usePolling";
import { useAudio } from "@/lib/useAudio";
import { SpectrumChart } from "@/components/SpectrumChart";
import { ControlPanel } from "@/components/ControlPanel";
import { AnalyzePanel } from "@/components/AnalyzePanel";
import { BandBrowser } from "@/components/BandBrowser";
import { TxPanel } from "@/components/TxPanel";
import { AudioPlayer } from "@/components/AudioPlayer";
import { StationList } from "@/components/StationList";
import { StudioPanel } from "@/components/StudioPanel";
import { GsmPanel } from "@/components/GsmPanel";
import {
  IconWave, IconSearch, IconRadio, IconMic, IconTower,
  IconBroadcast as IconBroadcastTx, IconKeyboard,
} from "@/components/icons";
import { ShortcutsOverlay } from "@/components/ShortcutsOverlay";
import { SignalBars } from "@/components/SignalBars";

/**
 * Las pestañas existen porque hay siete paneles y todos juntos en una
 * cuadrícula plana no dejaban ver nada: el espectro competía por espacio con
 * controles que solo se usan de vez en cuando. Ahora el espectro manda
 * (ocupa todo el ancho, siempre visible) y lo demás se agrupa por tarea.
 */
const TABS = [
  { id: "rx", label: "Recepción", icon: IconRadio },
  { id: "analyze", label: "Análisis", icon: IconSearch },
  { id: "gsm", label: "2G · GSM", icon: IconTower },
  { id: "bands", label: "Bandas", icon: IconWave },
  { id: "studio", label: "Estudio · IA", icon: IconMic },
  { id: "tx", label: "Emisión", icon: IconBroadcastTx },
] as const;

type TabId = (typeof TABS)[number]["id"];

/**
 * Reloj de la cabecera. UTC a propósito: en radiocomunicaciones las
 * comparaciones de logs, GPS y repetidores se hacen en UTC, y un operador
 * que ve dos horas distintas (la del reloj y la del log) pierde confianza
 * en el instrumento.
 */
function UtcClock() {
  // El tiempo se rellena SOLO en cliente: si el servidor metiera su hora en
  // el HTML, al hidratar el cliente (un segundo después) vería otro valor y
  // React fallaría con un hydration mismatch (error #418).
  const [now, setNow] = useState<string | null>(null);

  useEffect(() => {
    const tick = () => setNow(new Date().toISOString().slice(11, 19));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  return (
    <div className="stat">
      <span className="stat-label">UTC</span>
      <span className="stat-value">{now ?? "--:--:--"}</span>
    </div>
  );
}

export default function Dashboard() {
  const [tab, setTab] = useState<TabId>("rx");

  // El espectro se refresca rápido; el estado no necesita tanto ritmo.
  const { data: spectrum } = usePolling(() => api.spectrum(), 250);
  const { data: status, error, refresh } = usePolling(() => api.status(), 700);

  // El audio vive aquí (y no en <AudioPlayer>): el Dashboard nunca se
  // desmonta, así que seguir oyendo la RX mientras se cambia a otra pestaña
  // (p. ej. a Emisión) no corta el socket ni el AudioContext.
  const audio = useAudio();

  const online = !error && status !== null;

  const [showShortcuts, setShowShortcuts] = useState(false);

  // Atajos de teclado: 1-6 cambian de pestaña, "?" muestra la chuleta.
  // Como en cualquier instrumento con varias páginas de menú: hay que poder
  // moverse sin ratón, y hay que poder DESCUBRIR que se puede.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return;
      if (e.key === "?") { setShowShortcuts((v) => !v); return; }
      if (e.key === "Escape") { setShowShortcuts(false); return; }
      const idx = Number(e.key) - 1;
      if (idx >= 0 && idx < TABS.length) setTab(TABS[idx].id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const scanning = status?.rx_telemetry.is_scanning ?? false;

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-icon">
            <IconRadio />
          </span>
          <div>
            <strong>receptorFM</strong>
            <span>BladeRF 2.0 micro xA9</span>
          </div>
        </div>

        <div className="stats">
          <div className="stat">
            <span className="stat-label">Frecuencia</span>
            <span className="stat-value accent">
              {status ? status.frequency_mhz.rx.toFixed(3) : "—"}
              <small> MHz</small>
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">RSSI</span>
            <span className="stat-value" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {status ? status.rx_telemetry.current_rssi_db.toFixed(1) : "—"}
              <small> dBFS</small>
              {status && <SignalBars dbfs={status.rx_telemetry.current_rssi_db} />}
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Ganancia</span>
            <span className="stat-value">
              {status ? status.gain_db.rx : "—"}
              <small> dB</small>
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Estado</span>
            <span className="stat-value status-line">
              <span className={`dot ${online ? "live" : "down"}`} />
              {online
                ? status?.hardware.backend.replace("Backend", "")
                : "sin conexión"}
            </span>
          </div>
          <UtcClock />
        </div>
      </header>

      {error && (
        <div className="msg err banner">
          <strong>No se puede hablar con el backend.</strong> Llamando a{" "}
          <span className="mono">{API_BASE}</span> — {error}
          <br />
          Compruébalo con{" "}
          <span className="mono">curl {API_BASE}/api/health</span>. El backend
          corre en el host (no en Docker, porque necesita acceso USB), así que
          tiene que estar levantado con <span className="mono">make backend</span>.
          Si abres el dashboard desde otro equipo y esa URL dice
          «localhost», reconstruye con{" "}
          <span className="mono">NEXT_PUBLIC_API_URL=http://IP-DEL-HOST:5000 make run</span>.
        </div>
      )}

      {/* El espectro manda: ancho completo y siempre visible, cambies de
          pestaña o no. Es la razón de ser de un receptor. */}
      <div className="grid" style={{ marginBottom: 16 }}>
        <SpectrumChart spectrum={spectrum} onTuned={refresh} />
      </div>

      <nav className="tabs" role="tablist">
        {TABS.map((t, i) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            className={`tab ${tab === t.id ? "active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            <t.icon />
            {t.label}
            <kbd>{i + 1}</kbd>
            {t.id === "rx" && scanning && <span className="dot live tab-dot" />}
          </button>
        ))}
      </nav>

      <div className="grid">
        {tab === "rx" && (
          <>
            <ControlPanel status={status} onChanged={refresh} />
            <AudioPlayer status={status} audio={audio} />
            <StationList onTuned={refresh} />
          </>
        )}
        {tab === "analyze" && <AnalyzePanel />}
        {tab === "bands" && <BandBrowser onTuned={refresh} />}
        {tab === "gsm" && <GsmPanel onTuned={refresh} />}
        {tab === "studio" && <StudioPanel />}
        {tab === "tx" && <TxPanel status={status} />}
      </div>

      <button
        className="shortcuts-hint"
        onClick={() => setShowShortcuts(true)}
        title="Atajos de teclado"
      >
        <IconKeyboard /> ?
      </button>

      {showShortcuts && <ShortcutsOverlay tabs={TABS} onClose={() => setShowShortcuts(false)} />}
    </div>
  );
}
