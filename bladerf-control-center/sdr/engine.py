"""
Motor de radio: conecta el backend de hardware (HAL), el DSP y los
generadores de forma de onda, y los orquesta en hilos.

Comparado con la clase original `SDRFullDuplex`, este motor:
  - No conoce Flask ni sockets: expone callbacks (`on_spectrum`, `on_status`,
    `on_audio_frame`, `on_station_found`) para que la capa web se enganche
    sin acoplar el motor a la capa de transporte.
  - Usa `logging` en vez de `print`, y nunca traga excepciones en silencio
    (`except Exception: pass`) sin dejar rastro en el log.
  - Guarda/recupera sus parámetros con `sdr.state` para sobrevivir a un reinicio.
  - Es testeable sin hardware gracias a `SimulatedBackend`.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from sdr import bandplan
from sdr import state as state_store
from sdr.analyzers import build_default_analyzers
from sdr.dsp import AMDemodulator, FMDemodulator, SpectrumAnalyzer, rssi_dbfs
from sdr.hal import RadioBackend
from sdr.recorder import Recorder
from sdr.waveforms import MODE_DESCRIPTIONS, WaveformGenerator

logger = logging.getLogger(__name__)

# Tipo de los callbacks opcionales que la capa web puede registrar.
SpectrumHook = Callable[[np.ndarray, float], None]           # (psd_db, rssi_db)
StatusHook = Callable[[dict], None]                          # (status dict)
AudioHook = Callable[[np.ndarray], None]                     # (bloque de audio float32)
StationHook = Callable[[float, float], None]                 # (freq_mhz, rssi_db)


@dataclass
class ScannerConfig:
    enabled: bool = False
    min_hz: float = 88.0e6
    max_hz: float = 108.0e6
    step_hz: float = 0.2e6


class RadioEngine:
    def __init__(self, backend: RadioBackend, *, settings_path: Path,
                 sample_rate: int = 1_000_000, audio_rate: int = 50_000,
                 buffer_size: int = 16384,
                 freq_limits_mhz: tuple[float, float] = (47.0, 6000.0),
                 gain_limits_db: tuple[int, int] = (0, 60),
                 dsp_device: str = "auto"):
        self.backend = backend
        self.settings_path = settings_path
        self.sample_rate = sample_rate
        self.audio_rate = audio_rate
        self.buffer_size = buffer_size
        self.dsp_device = dsp_device
        self._gpu = None  # GpuRxPipeline si el DSP va a CUDA; None = CPU
        self.freq_min_hz, self.freq_max_hz = freq_limits_mhz[0] * 1e6, freq_limits_mhz[1] * 1e6
        self.gain_min_db, self.gain_max_db = gain_limits_db

        # --- Estado protegido por locks ---
        self._lock = threading.RLock()
        self.rx_freq_hz = 0
        self.tx_freq_hz = 0
        self.rx_gain_db = 0
        self.tx_gain_db = 0
        self.rx_hardware_enabled = False
        self.tx_hardware_enabled = False
        self.rx_muted = False
        self.current_rssi_db = -100.0
        self.squelch_threshold_db = -45.0
        self.scanner = ScannerConfig()
        self.discovered_stations: dict[float, float] = {}

        self.waveform = WaveformGenerator(sample_rate, audio_rate)
        self.fm_demod = FMDemodulator(audio_rate, sample_rate)
        self.am_demod = AMDemodulator(audio_rate, decim=sample_rate // audio_rate)
        self.spectrum = SpectrumAnalyzer(fft_size=1024)

        self._demod_mode = "fm"  # demodulación de RX: "fm" o "am"

        self._running = False
        self._threads: list[threading.Thread] = []

        # --- Hooks para la capa web (websockets, etc.) ---
        self.on_spectrum: Optional[SpectrumHook] = None
        self.on_status: Optional[StatusHook] = None
        self.on_audio_frame: Optional[AudioHook] = None
        self.on_station_found: Optional[StationHook] = None

        self._last_status_push = 0.0
        self.status_push_interval = 0.3

        # --- Análisis de señal ---
        # El hilo de RX va dejando aquí los bloques más recientes. Los
        # analizadores trabajan sobre esta instantánea en vez de pedirle
        # muestras al hardware, así que analizar nunca compite con la
        # adquisición ni la interrumpe.
        self.analyzers = build_default_analyzers()
        self._snapshot: deque[np.ndarray] = deque(maxlen=max(1, 2_000_000 // buffer_size))
        self._snapshot_lock = threading.Lock()

        # Si es True, se permite emitir fuera de las bandas marcadas como
        # libres en `sdr.bandplan`. Responsabilidad del operador.
        self.tx_override_bandplan = False

        # Grabador del audio demodulado. Se alimenta del mismo flujo que va
        # al navegador, así que grabar no cuesta ninguna captura extra.
        self.recorder = Recorder(settings_path.parent / "recordings", audio_rate)
        self._build_gpu_pipeline(sample_rate)

    def _build_gpu_pipeline(self, sample_rate: int) -> None:
        """Construye (o reconstruye) el DSP de GPU según `self.dsp_device`.

        'auto' baja a CPU sin ruidos si no hay CUDA; 'cuda' sin GPU también
        (con aviso). Un fallo de construcción no debe tumbar el arranque: se
        queda el camino de CPU, que es el de referencia.
        """
        from sdr.gpu_dsp import GpuRxPipeline, resolve_device

        self._gpu = None
        device = resolve_device(self.dsp_device)
        if device != "cuda":
            if self.dsp_device == "cuda":
                logger.warning("SDR_DSP_DEVICE=cuda pero no hay CUDA disponible: el DSP queda en CPU.")
            return
        try:
            self._gpu = GpuRxPipeline(self.audio_rate, sample_rate,
                                      self.buffer_size, device="cuda")
            logger.info("DSP del RX en GPU (CUDA).")
        except Exception:
            logger.exception("No se pudo construir el DSP de GPU; el RX usa CPU.")
            self._gpu = None

    # =====================================================
    #  CICLO DE VIDA
    # =====================================================
    def start(self, *, initial_freq_hz: int, initial_rx_gain: int, initial_tx_gain: int) -> None:
        self.backend.connect(self.sample_rate, self.buffer_size)

        saved = state_store.load_settings(self.settings_path)
        self.rx_freq_hz = int(saved.get("rx_freq_hz", initial_freq_hz))
        self.tx_freq_hz = int(saved.get("tx_freq_hz", initial_freq_hz))
        self.rx_gain_db = int(saved.get("rx_gain_db", initial_rx_gain))
        self.tx_gain_db = int(saved.get("tx_gain_db", initial_tx_gain))
        self.squelch_threshold_db = float(saved.get("squelch_threshold_db", self.squelch_threshold_db))
        try:
            self.waveform.set_mode(saved.get("tx_mode", "fm_audio"))
        except ValueError:
            pass
        self.waveform.configure(**saved.get("tx_params", {}))

        self.backend.set_rx_frequency(self.rx_freq_hz)
        self.backend.set_tx_frequency(self.tx_freq_hz)
        self.backend.set_rx_gain(self.rx_gain_db)
        self.backend.set_tx_gain(self.tx_gain_db)
        self.set_rx_hardware(True)
        try:
            self.set_tx_hardware(bool(saved.get("tx_hardware_enabled", False)))
        except ValueError as exc:
            # Un TX guardado en una banda prohibida no debe impedir arrancar:
            # se deja apagado y se avisa.
            logger.warning("No se restaura el estado de TX: %s", exc)
            self.tx_hardware_enabled = False

        self._running = True
        self._threads = [
            threading.Thread(target=self._rx_worker, name="rx-worker", daemon=True),
            threading.Thread(target=self._tx_worker, name="tx-worker", daemon=True),
            threading.Thread(target=self._scanner_worker, name="scanner-worker", daemon=True),
        ]
        for t in self._threads:
            t.start()
        logger.info("Motor de radio iniciado (backend=%s).", type(self.backend).__name__)

    def stop(self) -> None:
        self._running = False
        for t in self._threads:
            t.join(timeout=2.0)
        self._persist()
        self.backend.close()
        logger.info("Motor de radio detenido.")

    def _persist(self) -> None:
        state_store.save_settings(self.settings_path, {
            "rx_freq_hz": self.rx_freq_hz,
            "tx_freq_hz": self.tx_freq_hz,
            "rx_gain_db": self.rx_gain_db,
            "tx_gain_db": self.tx_gain_db,
            "squelch_threshold_db": self.squelch_threshold_db,
            "tx_hardware_enabled": self.tx_hardware_enabled,
            "tx_mode": self.waveform.mode_name,
            "tx_params": {"amplitude": self.waveform.amplitude, "volume": self.waveform.audio_source.volume},
        })

    # =====================================================
    #  CONTROLES (llamados desde la API)
    # =====================================================
    def _clamp_freq_hz(self, freq_hz: float) -> int:
        return int(np.clip(freq_hz, self.freq_min_hz, self.freq_max_hz))

    def _clamp_gain(self, gain_db: int) -> int:
        return int(np.clip(gain_db, self.gain_min_db, self.gain_max_db))

    def set_rx_hardware(self, state: bool) -> None:
        with self._lock:
            self.backend.enable_rx(state)
            self.rx_hardware_enabled = state

    def set_tx_hardware(self, state: bool) -> None:
        if state:
            allowed, reason = self.check_tx_allowed(self.tx_freq_hz)
            if not allowed:
                raise ValueError(f"TX bloqueado: {reason}")
        with self._lock:
            self.backend.enable_tx(state)
            self.tx_hardware_enabled = state

    def set_rx_gain(self, gain_db: int) -> int:
        gain_db = self._clamp_gain(gain_db)
        with self._lock:
            self.backend.set_rx_gain(gain_db)
            self.rx_gain_db = gain_db
        return gain_db

    def set_tx_gain(self, gain_db: int) -> int:
        gain_db = self._clamp_gain(gain_db)
        with self._lock:
            self.backend.set_tx_gain(gain_db)
            self.tx_gain_db = gain_db
        return gain_db

    def set_rx_frequency(self, freq_mhz: float) -> float:
        freq_hz = self._clamp_freq_hz(freq_mhz * 1e6)
        with self._lock:
            self.scanner.enabled = False
            self.backend.set_rx_frequency(freq_hz)
            self.rx_freq_hz = freq_hz
        return freq_hz / 1e6

    def check_tx_allowed(self, freq_hz: float) -> tuple[bool, str]:
        """¿Permite el plan de bandas emitir aquí?

        Con `tx_override_bandplan` activo se deja pasar cualquier frecuencia,
        pero se registra en el log: la responsabilidad legal es de quien opera
        el equipo.
        """
        allowed, reason = bandplan.tx_is_allowed(freq_hz)
        if allowed or self.tx_override_bandplan:
            if not allowed:
                logger.warning(
                    "TX permitido por override explícito en %.4f MHz. %s",
                    freq_hz / 1e6, reason,
                )
            return True, reason
        return False, reason

    def set_tx_frequency(self, freq_mhz: float) -> float:
        freq_hz = self._clamp_freq_hz(freq_mhz * 1e6)
        allowed, reason = self.check_tx_allowed(freq_hz)
        if not allowed:
            raise ValueError(f"TX bloqueado: {reason}")
        with self._lock:
            self.backend.set_tx_frequency(freq_hz)
            self.tx_freq_hz = freq_hz
        return freq_hz / 1e6

    def set_sample_rate(self, sample_rate: int) -> int:
        """Cambia el sample rate de RX (para analizar señales anchas).

        Los demoduladores se reconstruyen porque sus factores de diezmado
        dependen del sample rate.
        """
        with self._lock:
            effective = int(self.backend.set_sample_rate(int(sample_rate)))
            self.sample_rate = effective
            self.fm_demod = FMDemodulator(self.audio_rate, effective)
            self.am_demod = AMDemodulator(
                self.audio_rate, decim=max(1, effective // self.audio_rate))
            # El pipeline GPU también depende de la tasa (diezmados/IFFT),
            # así que se reconstruye con la tasa efectiva, no la pedida.
            if self._gpu is not None:
                self._build_gpu_pipeline(effective)
            with self._snapshot_lock:
                self._snapshot.clear()
        return effective

    # =====================================================
    #  BARRIDO GSM
    # =====================================================
    def scan_gsm(self, band: str = "GSM900", blocks: int = 24) -> dict:
        """Recorre los ARFCN de una banda GSM buscando el tono FCCH.

        A diferencia de /api/analyze (que mira solo la frecuencia ya
        sintonizada), esto retunea el hardware canal a canal: es lo que hace
        falta para encontrar qué ARFCN están activos sin saberlo de antemano.
        Cambia el sample rate a 1 Msps (el mínimo para resolver el tono de
        67,7 kHz) y lo deja así al terminar.

        `blocks=24` da ~390 ms por canal a 1 Msps (con buffer_size=16384):
        con menos (probado con 8, ~130 ms) la ventana no siempre alcanza a
        ver una ráfaga FCCH completa y el barrido pierde canales que
        /api/analyze sí detecta con más muestras. Verificado en campo:
        ARFCN46 (944.2 MHz) con 350 000 muestras (~350 ms) da confianza 0.59.
        """
        from sdr.analyzers.gsm import GSM_CHANNEL_HZ, GSMAnalyzer, arfcn_for_frequency
        from sdr.bandplan import gsm900_downlink_channels, gsm1800_downlink_channels

        channels = (gsm900_downlink_channels() if band == "GSM900"
                   else gsm1800_downlink_channels())
        if not channels:
            return {"error": f"Banda desconocida: {band!r}"}

        analyzer = GSMAnalyzer()
        gsm_sample_rate = 1_000_000       # mínimo para resolver ±67,7 kHz

        with self._lock:
            prev_freq, prev_sr, prev_gain = self.rx_freq_hz, self.sample_rate, self.rx_gain_db
            self.set_sample_rate(gsm_sample_rate)

        # No se reutiliza la ganancia que hubiera guardada: una BTS de GSM900
        # cercana puede ser MUY fuerte, y una ganancia adecuada para FM o para
        # una emisora lejana satura por completo un canal GSM local. Medido
        # en campo: a 45 dB, ARFCN46 saturaba al 32 % y la detección
        # desaparecía por completo (el mismo fallo que con DVB-T: los
        # canales más fuertes son los que se pierden). Se sintoniza el canal
        # central de la banda y se deja que auto_gain encuentre un punto de
        # trabajo razonable antes de barrer el resto.
        with self._lock:
            self.backend.set_rx_frequency(int(channels[len(channels) // 2].center_hz))
        self._drain_snapshot(blocks=6)
        gain_result = self.auto_gain(target_dbfs=-20.0)

        found = []
        try:
            for ch in channels:
                self.backend.set_rx_frequency(int(ch.center_hz))
                # Hay que esperar a que se acumulen los `blocks` pedidos, no
                # solo unos pocos: pedir 24 bloques tras esperar solo 3
                # devolvía ~50 ms de IQ en vez de los ~390 ms necesarios para
                # ver una ráfaga FCCH completa, y el barrido no detectaba
                # nada que /api/analyze sí veía con más muestras.
                self._drain_snapshot(blocks=blocks)
                iq = self.get_snapshot(blocks * self.buffer_size)
                if len(iq) < analyzer.min_samples:
                    continue
                for det in analyzer.analyze(iq, gsm_sample_rate, ch.center_hz):
                    # `det.details` ya trae su propio "arfcn" (el dict de
                    # arfcn_for_frequency completo); no se duplica la clave.
                    found.append({
                        "freq_mhz": round(ch.center_hz / 1e6, 4),
                        "confidence": det.confidence,
                        **det.details,
                    })
        finally:
            # Se deja la radio como estaba: un barrido no debe cambiar
            # silenciosamente lo que el usuario tenía sintonizado ni con qué
            # ganancia.
            with self._lock:
                self.set_sample_rate(prev_sr)
                self.backend.set_rx_frequency(prev_freq)
                self.rx_freq_hz = prev_freq
                self.set_rx_gain(prev_gain)

        found.sort(key=lambda d: -d["confidence"])
        return {
            "band": band, "channels_scanned": len(channels), "found": found,
            "scan_gain_db": gain_result.get("gain_db"),
        }

    # =====================================================
    #  ANÁLISIS DE SEÑAL
    # =====================================================
    def get_snapshot(self, max_samples: int = 1_000_000) -> np.ndarray:
        """Concatena los bloques IQ más recientes capturados por el hilo RX."""
        with self._snapshot_lock:
            blocks = list(self._snapshot)
        if not blocks:
            return np.empty(0, dtype=np.complex64)
        iq = np.concatenate(blocks)
        return iq[-max_samples:] if len(iq) > max_samples else iq

    def auto_gain(self, target_dbfs: float = -20.0,
                  max_clipping: float = 0.001) -> dict:
        """Busca la ganancia de RX que mejor aprovecha el ADC.

        Existe por un fallo medido en hardware: con la señal saturada, la
        autocorrelación del prefijo cíclico deja de encontrar nada, así que
        los canales MÁS fuertes eran justo los que no se detectaban. Un 4,7 %
        de muestras saturadas bastaba. Pero quedarse corto de ganancia tampoco
        vale: a 20 dB faltaba SNR y tampoco se detectaba. El punto bueno es
        una ventana estrecha, y encontrarla a mano es incómodo.

        Estrategia: bajar primero hasta que no haya saturación (la saturación
        es descalificatoria, no negociable) y después acercarse a
        `target_dbfs` en pasos proporcionales al error, ya que la ganancia del
        AD9361 es aproximadamente lineal en dB.
        """
        from sdr.analyzers.standards import clipping_fraction

        # El AGC vive en el backend, no en el motor: con el AGC activo el
        # AD9361 decide la ganancia y set_gain() no hace nada, así que este
        # ajuste no tendría ningún efecto.
        if getattr(self.backend, "rx_agc", False):
            return {"error": "Desactiva el AGC antes de ajustar la ganancia a mano."}

        history: list[dict] = []
        gain = self.rx_gain_db

        for _ in range(8):
            self.set_rx_gain(gain)
            # Tras cambiar la ganancia hay que dejar pasar bloques: el primero
            # todavía sale con el ajuste anterior.
            self._drain_snapshot(blocks=6)
            iq = self.get_snapshot(200_000)
            if len(iq) < 4096:
                return {"error": "No hay muestras suficientes; deja el RX activo un momento."}

            clip = clipping_fraction(iq)
            power = float(np.mean(np.abs(iq) ** 2))
            level = 10.0 * np.log10(power + 1e-20)
            history.append({"gain_db": gain, "level_dbfs": round(level, 2),
                            "clipping": round(clip, 5)})

            # La ganancia del AD9361 es aproximadamente lineal en dB, así que
            # el error de nivel en dB sirve directamente como paso. Se acota a
            # +-20 dB por iteración para no rebotar de un extremo al otro: la
            # primera versión escalaba el paso con la saturación y saltaba de
            # 60 dB a 0 de una vez.
            error = target_dbfs - level
            step = int(round(max(-20.0, min(20.0, error))))

            if clip > max_clipping:
                # Saturando: hay que bajar sí o sí, y al menos 6 dB, aunque el
                # nivel medio parezca correcto. Con la señal recortada la
                # media engaña: son los picos los que se salen de escala.
                step = min(step, -6)
            elif abs(error) <= 2.0:
                break

            nxt = self._clamp_gain(gain + step)

            if nxt == gain:
                break
            gain = nxt

        return {
            "gain_db": self.rx_gain_db,
            "target_dbfs": target_dbfs,
            "steps": history,
            "message": (
                f"Ganancia ajustada a {self.rx_gain_db} dB "
                f"(nivel {history[-1]['level_dbfs']} dBFS, "
                f"saturación {history[-1]['clipping'] * 100:.2f} %)"
            ),
        }

    def _drain_snapshot(self, blocks: int = 6) -> None:
        """Descarta los bloques ya capturados y espera a que lleguen otros.

        Necesario tras cambiar frecuencia o ganancia: la instantánea todavía
        contiene muestras tomadas con el ajuste anterior.
        """
        with self._snapshot_lock:
            self._snapshot.clear()
        deadline = time.time() + 2.0
        while time.time() < deadline:
            with self._snapshot_lock:
                if len(self._snapshot) >= blocks:
                    return
            time.sleep(0.02)

    def analyze_signal(self, max_samples: int = 1_000_000) -> dict:
        """Pasa la instantánea actual por todos los analizadores."""
        from sdr.analyzers.standards import clipping_fraction

        iq = self.get_snapshot(max_samples)
        if len(iq) < 8192:
            return {
                "error": "No hay muestras suficientes todavía; deja el RX activo un momento.",
                "samples": int(len(iq)),
            }

        clip = clipping_fraction(iq)
        detections = []
        for analyzer in self.analyzers:
            try:
                for det in analyzer.analyze(iq, self.sample_rate, self.rx_freq_hz):
                    detections.append(det.as_dict())
            except Exception:
                logger.exception("Fallo en el analizador %s", analyzer.name)

        detections.sort(key=lambda d: -d["confidence"])
        band = bandplan.band_for(self.rx_freq_hz)

        result = {
            "samples": int(len(iq)),
            "sample_rate": self.sample_rate,
            "center_freq_mhz": round(self.rx_freq_hz / 1e6, 6),
            "rssi_db": round(self.current_rssi_db, 2),
            "clipping_fraction": round(clip, 5),
            "band": band.as_dict() if band else None,
            "detections": detections,
        }
        if clip > 0.01:
            result["warning"] = (
                f"{clip*100:.1f} % de muestras saturadas: baja la ganancia de RX. "
                "La saturación destruye la correlación del prefijo cíclico y hace "
                "que señales fuertes pasen desapercibidas."
            )
        return result

    def set_squelch(self, threshold_db: float) -> None:
        with self._lock:
            self.squelch_threshold_db = float(threshold_db)

    def set_mute(self, mute: bool) -> None:
        with self._lock:
            self.rx_muted = bool(mute)

    def set_scanner(self, enabled: bool, min_mhz: float | None, max_mhz: float | None,
                     step_mhz: float | None) -> None:
        with self._lock:
            if min_mhz is not None:
                self.scanner.min_hz = min_mhz * 1e6
            if max_mhz is not None:
                self.scanner.max_hz = max_mhz * 1e6
            if step_mhz is not None:
                self.scanner.step_hz = step_mhz * 1e6
            self.scanner.enabled = enabled

    def clear_discovered(self) -> None:
        with self._lock:
            self.discovered_stations.clear()

    def set_tx_mode(self, mode: str) -> None:
        with self._lock:
            self.waveform.set_mode(mode)

    def set_tx_params(self, **kwargs) -> None:
        with self._lock:
            self.waveform.configure(**kwargs)

    def set_tx_volume(self, volume: float) -> None:
        with self._lock:
            self.waveform.audio_source.volume = max(0.0, volume)

    def set_fm_deviation(self, deviation_hz: float) -> None:
        with self._lock:
            self.waveform.configure(fm_deviation=deviation_hz)

    def set_tx_paused(self, paused: bool) -> None:
        with self._lock:
            self.waveform.audio_source.paused = bool(paused)

    def load_audio_file(self, path_or_url: str) -> None:
        """Carga un archivo de audio para los modos *_audio. Se ejecuta en un
        hilo aparte porque decodificar audio puede tardar."""
        try:
            from pydub import AudioSegment
            segment = AudioSegment.from_file(path_or_url)
            segment = segment.set_channels(1).set_sample_width(2).set_frame_rate(self.audio_rate)
            raw = segment.get_array_of_samples()
            samples = np.array(raw, dtype=np.float32) / 32768.0
            with self._lock:
                self.waveform.audio_source.load(samples, path_or_url)
            logger.info("Audio cargado: %s (%d muestras)", path_or_url, len(samples))
        except Exception:
            logger.exception("No se pudo cargar el archivo de audio: %s", path_or_url)

    # =====================================================
    #  ESTADO / TELEMETRÍA
    # =====================================================
    def get_status(self) -> dict:
        with self._lock:
            return {
                "hardware": {
                    "rx_enabled": self.rx_hardware_enabled,
                    "tx_enabled": self.tx_hardware_enabled,
                    "backend": type(self.backend).__name__,
                },
                "frequency_mhz": {
                    "rx": round(self.rx_freq_hz / 1e6, 4),
                    "tx": round(self.tx_freq_hz / 1e6, 4),
                },
                "limits_mhz": {"min": self.freq_min_hz / 1e6, "max": self.freq_max_hz / 1e6},
                "gain_db": {
                    "rx": self.rx_gain_db, "tx": self.tx_gain_db,
                    "min": self.gain_min_db, "max": self.gain_max_db,
                },
                "rx_telemetry": {
                    "current_rssi_db": round(self.current_rssi_db, 2),
                    "squelch_threshold_db": self.squelch_threshold_db,
                    "is_scanning": self.scanner.enabled,
                    "muted": self.rx_muted,
                },
                "scanner": {
                    "min_mhz": self.scanner.min_hz / 1e6,
                    "max_mhz": self.scanner.max_hz / 1e6,
                    "step_mhz": self.scanner.step_hz / 1e6,
                    "stations_found": len(self.discovered_stations),
                },
                "tx_parameters": {
                    "mode": self.waveform.mode_name,
                    "available_modes": self.waveform.available_modes,
                    "mode_descriptions": MODE_DESCRIPTIONS,
                    "amplitude": self.waveform.amplitude,
                    "volume": self.waveform.audio_source.volume,
                    "paused": self.waveform.audio_source.paused,
                    "file": self.waveform.audio_source.filename,
                },
            }

    def get_discovered_stations(self) -> dict[float, float]:
        with self._lock:
            return dict(sorted(self.discovered_stations.items()))

    # =====================================================
    #  HILOS DE TRABAJO
    # =====================================================
    def _rx_worker(self) -> None:
        while self._running:
            if not self.rx_hardware_enabled:
                time.sleep(0.1)
                continue
            try:
                iq = self.backend.sync_rx(self.buffer_size)

                with self._snapshot_lock:
                    self._snapshot.append(iq)

                # Camino caliente: si hay GPU y el modo es FM, el demodulador,
                # el espectro y el RSSI se hacen en una sola subida a CUDA.
                # (AM se queda en CPU: su path es trivial y no justifica GPU.)
                if self._gpu is not None and self._demod_mode == "fm":
                    audio, psd, rssi = self._gpu.process(iq)
                    self.spectrum.psd_db = psd  # la REST /api/rx/spectrum la lee
                    self.current_rssi_db = rssi
                else:
                    self.current_rssi_db = rssi_dbfs(iq)
                    psd = self.spectrum.update(iq)
                    if self._demod_mode == "am":
                        audio = self.am_demod.process(iq)
                    else:
                        audio = self.fm_demod.process(iq)

                if self.on_spectrum:
                    self.on_spectrum(psd, self.current_rssi_db)

                if self.recorder.active:
                    # Se graba SIEMPRE la señal demodulada, aunque el squelch
                    # la esté cortando o esté silenciada: el mute y el squelch
                    # son para los altavoces, no deben mutilar la grabación.
                    try:
                        self.recorder.write(audio)
                    except Exception:
                        logger.exception("Error escribiendo la grabación")

                if not self.rx_muted and self.on_audio_frame:
                    if self.current_rssi_db >= self.squelch_threshold_db:
                        self.on_audio_frame(audio)
                    else:
                        self.on_audio_frame(np.zeros_like(audio))

                self._maybe_push_status()
            except Exception:
                logger.exception("Error en rx_worker")
                time.sleep(0.05)

    def _tx_worker(self) -> None:
        n_synth = int(self.sample_rate * 0.05)
        n_audio = int(self.audio_rate * 0.1)
        while self._running:
            if not self.tx_hardware_enabled:
                time.sleep(0.1)
                continue
            try:
                with self._lock:
                    iq = self.waveform.generate(n_synth, n_audio)
                self.backend.sync_tx(iq)
            except Exception:
                logger.exception("Error en tx_worker")
                time.sleep(0.05)

    def _scanner_worker(self) -> None:
        while self._running:
            if self.scanner.enabled and self.rx_hardware_enabled:
                if self.current_rssi_db < self.squelch_threshold_db:
                    next_freq = self.rx_freq_hz + self.scanner.step_hz
                    if next_freq > self.scanner.max_hz:
                        next_freq = self.scanner.min_hz
                    try:
                        with self._lock:
                            self.backend.set_rx_frequency(int(next_freq))
                            self.rx_freq_hz = int(next_freq)
                    except Exception:
                        logger.exception("Error sintonizando durante el escaneo")
                    time.sleep(0.15)
                else:
                    freq_mhz = round(self.rx_freq_hz / 1e6, 2)
                    rssi_val = round(self.current_rssi_db, 2)
                    is_new = freq_mhz not in self.discovered_stations
                    if is_new or rssi_val > self.discovered_stations[freq_mhz]:
                        self.discovered_stations[freq_mhz] = rssi_val
                        if self.on_station_found:
                            self.on_station_found(freq_mhz, rssi_val)
                    time.sleep(0.5)
            else:
                time.sleep(0.5)

    def _maybe_push_status(self) -> None:
        now = time.time()
        if self.on_status and (now - self._last_status_push) >= self.status_push_interval:
            self._last_status_push = now
            self.on_status(self.get_status())
