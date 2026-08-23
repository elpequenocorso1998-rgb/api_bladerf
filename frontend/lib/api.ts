/**
 * Cliente tipado del backend BladeRF Control Center.
 *
 * Todas las llamadas van del NAVEGADOR al backend directamente (no pasan por
 * el servidor de Next.js), porque el backend corre en el host -fuera de
 * Docker- ya que necesita acceso USB a la placa. Por eso el backend habilita
 * CORS para /api/*.
 *
 * Si añades un endpoint nuevo en el backend, añade aquí su tipo y su función.
 * Esta es la única capa que conoce las URLs: los componentes solo llaman a
 * estas funciones.
 */

/**
 * URL del backend.
 *
 * Si `NEXT_PUBLIC_API_URL` está definida, manda (caso de un backend en otra
 * máquina o en otro puerto). Si no, se deriva del host desde el que se ha
 * cargado la página.
 *
 * Por qué derivarla y no fijar "localhost": `NEXT_PUBLIC_*` se incrusta en el
 * bundle durante el BUILD, así que un "http://localhost:5000" horneado en la
 * imagen sirve solo si el navegador corre en la misma máquina que la SDR. Al
 * abrir el dashboard desde otro equipo (http://192.168.1.50:3000), ese
 * "localhost" pasa a apuntar al equipo del navegador y no hay backend ahí:
 * la interfaz carga pero ninguna llamada funciona.
 *
 * Derivándola del hostname de la página, la misma imagen vale para todos los
 * casos sin reconstruir nada.
 */
function resolveApiBase(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL;
  if (configured && configured.length > 0) return configured;
  if (typeof window !== "undefined" && window.location.hostname) {
    return `${window.location.protocol}//${window.location.hostname}:5000`;
  }
  return "http://localhost:5000";
}

export const API_BASE = resolveApiBase();

// ---------------------------------------------------------------------------
// Tipos (espejo de lo que devuelve el backend)
// ---------------------------------------------------------------------------

export interface Status {
  hardware: { rx_enabled: boolean; tx_enabled: boolean; backend: string };
  frequency_mhz: { rx: number; tx: number };
  limits_mhz: { min: number; max: number };
  gain_db: { rx: number; tx: number; min: number; max: number };
  rx_telemetry: {
    current_rssi_db: number;
    squelch_threshold_db: number;
    is_scanning: boolean;
    muted: boolean;
  };
  scanner: {
    min_mhz: number;
    max_mhz: number;
    step_mhz: number;
    stations_found: number;
  };
  tx_parameters: {
    mode: string;
    available_modes: string[];
    mode_descriptions: Record<string, string>;
    amplitude: number;
    volume: number;
    paused: boolean;
    file: string | null;
  };
}


// --- Grabación e IA ---

export interface RecStatus {
  active: boolean;
  file: string | null;
  seconds: number;
  sample_rate: number;
  max_seconds: number | null;
  meta: { freq_mhz?: number; gain_db?: number };
}

export interface Recording {
  file: string;
  seconds: number;
  sample_rate: number;
  size_kb: number;
  modified: number;
}

export interface AiModelInfo {
  id: string;
  task: string;
  description: string;
  loaded: boolean;
}

export interface AiModels {
  cuda: boolean;
  device: string;
  vram_gb: number | null;
  models: AiModelInfo[];
}

export interface Job {
  id: string;
  kind: string;
  status: "pending" | "running" | "done" | "error";
  detail: string;
  elapsed_s: number;
  result: unknown;
  error: string | null;
}

export interface Tag {
  label: string;
  score: number;
}

export interface MusicRun {
  start: number;
  end: number;
  duration: number;
}

export interface TranscriptResult {
  text: string;
  /** AST no ha visto voz: Whisper inventa texto en ese caso. */
  speech_detected: boolean | null;
  speech_score: number | null;
  warning: string | null;
  chunks: { start: number; end: number; text: string }[];
}

export interface Spectrum {
  center_mhz: number;
  span_hz: number;
  bins: number;
  rssi_db: number;
  squelch_db: number;
  power_db: number[];
}

export interface Detection {
  standard: string;
  confidence: number;
  center_freq_mhz: number;
  bandwidth_khz: number;
  snr_db: number | null;
  details: Record<string, unknown>;
}

export interface Band {
  name: string;
  start_mhz: number;
  stop_mhz: number;
  standard: string;
  channel_bw_khz: number;
  suggested_sample_rate_msps: number;
  tx_allowed: boolean;
  notes: string;
}

export interface AnalyzeResult {
  samples: number;
  sample_rate: number;
  center_freq_mhz: number;
  rssi_db: number;
  /** Fracción de muestras saturadas. Si > 0.01, baja la ganancia: la
   *  saturación destruye la detección de OFDM. */
  clipping_fraction: number;
  band: Band | null;
  detections: Detection[];
  warning?: string;
  error?: string;
}

export interface Channel {
  band: string;
  label: string;
  center_mhz: number;
  bandwidth_khz: number;
}

// ---------------------------------------------------------------------------
// Transporte
// ---------------------------------------------------------------------------

class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
    cache: "no-store",
  });

  const text = await res.text();
  const body = text ? JSON.parse(text) : {};

  if (!res.ok) {
    // El backend responde {"error": "..."} en los 400 (p. ej. TX bloqueado
    // por el plan de bandas). Ese mensaje es útil: hay que mostrarlo tal cual.
    throw new ApiError(body.error ?? `HTTP ${res.status}`, res.status);
  }
  return body as T;
}

const post = <T,>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body) });

// ---------------------------------------------------------------------------
// Endpoints
// ---------------------------------------------------------------------------

export const api = {
  health: () => request<{ status: string }>("/health"),
  status: () => request<Status>("/status"),
  spectrum: () => request<Spectrum>("/rx/spectrum"),
  analyze: (samples?: number) =>
    request<AnalyzeResult>(`/analyze${samples ? `?samples=${samples}` : ""}`),

  // --- RX ---
  tune: (freqMhz: number) =>
    post<{ freq_mhz: number; message: string }>("/rx/tune", { freq: freqMhz }),
  setGain: (gainDb: number) =>
    post<{ gain_db: number; message: string }>("/rx/gain", { gain: gainDb }),
  /** Ajusta la ganancia al mejor punto: aprovecha el ADC sin saturar. */
  autoGain: (targetDbfs?: number) =>
    post<{
      gain_db: number;
      target_dbfs: number;
      steps: { gain_db: number; level_dbfs: number; clipping: number }[];
      message: string;
      error?: string;
    }>("/rx/autogain", targetDbfs === undefined ? {} : { target_dbfs: targetDbfs }),
  setAgc: (enable: boolean) =>
    post<{ agc: boolean; message: string }>("/rx/agc", { enable }),
  setSampleRate: (sampleRate: number) =>
    post<{ sample_rate: number; message: string }>("/rx/sample_rate", {
      sample_rate: sampleRate,
    }),
  setSquelch: (threshold: number) =>
    post<{ message: string }>("/rx/squelch", { threshold }),
  setMute: (mute: boolean) => post<{ message: string }>("/rx/mute", { mute }),
  scan: (opts: {
    enable: boolean;
    min_mhz?: number;
    max_mhz?: number;
    step_mhz?: number;
  }) => post<{ message: string }>("/rx/scan", opts),
  // Las claves de `stations` son la frecuencia en MHz (string) y el valor,
  // su RSSI en dBFS. `status` dice si el escáner sigue activo.
  discovered: () =>
    request<{ status: string; total_found: number; stations: Record<string, number> }>(
      "/rx/discovered",
    ),
  clearDiscovered: () =>
    request<{ message: string }>("/rx/discovered", { method: "DELETE" }),

  // --- Bandas ---
  bands: () => request<{ bands: Band[] }>("/bands"),
  channels: (band?: string) =>
    request<{ count: number; channels: Channel[] }>(
      `/bands/channels${band ? `?band=${encodeURIComponent(band)}` : ""}`,
    ),
  lookup: (freqMhz: number) =>
    request<{
      freq_mhz: number;
      band: Band | null;
      tx_allowed: boolean;
      tx_reason: string;
    }>(`/bands/lookup?freq_mhz=${freqMhz}`),

  // --- TX ---
  txTune: (freqMhz: number) =>
    post<{ freq_mhz: number; message: string }>("/tx/tune", { freq: freqMhz }),
  txState: (enable: boolean) =>
    post<{ message: string }>("/tx/state", { enable }),
  txGain: (gainDb: number) => post<{ message: string }>("/tx/gain", { gain: gainDb }),
  txMode: (mode: string) => post<{ message: string }>("/tx/mode", { mode }),
  txDeviation: (deviationHz: number) =>
    post<{ message: string }>("/tx/deviation", { deviation: deviationHz }),
  txVolume: (volume: number) => post<{ message: string }>("/tx/volume", { volume }),
  txPlay: (file: string) => post<{ message: string }>("/tx/play", { file }),
  txPause: (pause: boolean) => post<{ message: string }>("/tx/pause", { pause }),

  // --- Grabación ---
  recStatus: () => request<RecStatus>("/rec/status"),
  recStart: (name?: string, maxSeconds?: number) =>
    post<RecStatus>("/rec/start", { name, max_seconds: maxSeconds }),
  recStop: () => post<RecStatus>("/rec/stop", {}),
  recList: () => request<{ recordings: Recording[] }>("/rec/list"),
  recDelete: (file: string) =>
    request<{ message: string }>(`/rec/${encodeURIComponent(file)}`, {
      method: "DELETE",
    }),
  /** URL directa del WAV, para <audio src> o para descargarlo. */
  recAudioUrl: (file: string) =>
    `${API_BASE}/api/rec/${encodeURIComponent(file)}/audio`,

  // --- IA (modelos de Hugging Face) ---
  aiModels: () => request<AiModels>("/ai/models"),
  aiJobs: () => request<{ jobs: Job[] }>("/ai/jobs"),
  aiJob: (id: string) => request<Job>(`/ai/jobs/${id}`),
  aiTranscribe: (file: string, language = "spanish") =>
    post<Job>("/ai/transcribe", { file, language }),
  aiClassify: (file: string) => post<Job>("/ai/classify", { file }),
  aiSegments: (file: string) => post<Job>("/ai/segments", { file }),
  aiEnhance: (file: string, bandwidth = 6.0) =>
    post<Job>("/ai/enhance", { file, bandwidth }),
  // --- GSM (2G) ---
  gsmScan: (band: "GSM900" | "DCS1800" = "GSM900") =>
    post<Job>(`/gsm/scan?band=${band}`, {}),

  aiCut: (file: string, start: number, end: number) =>
    post<{ file: string; seconds: number; message: string }>("/ai/cut", {
      file, start, end,
    }),
};

export { ApiError };
