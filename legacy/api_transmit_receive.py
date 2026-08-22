import sys
import time
import queue
import threading
import numpy as np
import sounddevice as sd
import bladerf
from scipy.signal import resample_poly, butter, lfilter
from flask import Flask, request, jsonify
from flasgger import Swagger

# --- HACK PARA ENUMS DE BLADERF ---
class MockEnum:
    def __init__(self, val):
        self.value = val

BLADERF_RX_X1 = 0
BLADERF_TX_X1 = 1
BLADERF_FORMAT_SC16_Q11 = 0

class FMFullDuplex:
    def __init__(self, freq_mhz, gain_rx, gain_tx):
        # 1. Parámetros de Frecuencia y Ganancia
        self.tx_freq = int(freq_mhz * 1e6)
        self.rx_freq = int(freq_mhz * 1e6)
        self.gain_rx = gain_rx
        self.gain_tx = gain_tx
        
        # 2. Parámetros Acústicos y de Emisión
        self.tx_volume = 1.0           
        self.fm_deviation = 75000.0    
        
        # 3. Escáner, Squelch y Memoria
        self.current_rssi = -100.0         
        self.squelch_threshold = -45.0     
        self.is_scanning = False
        self.scan_min = 88.0 * 1e6         
        self.scan_max = 108.0 * 1e6        
        self.scan_step = 0.2 * 1e6         
        self.discovered_stations = {}      # Memoria del escáner en vivo
        
        # 4. Buffers y Tiempos
        self.sample_rate = 1_000_000
        self.audio_rate = 50_000
        self.buffer_size = 16384
        
        # 5. Estados y Control de Hilos
        self.rx_hardware_enabled = False
        self.tx_hardware_enabled = False
        self.rx_muted = False
        self.tx_paused = False
        
        self.running_threads = False
        self.audio_queue = queue.Queue(maxsize=100)
        self.sdr = None
        
        # 6. Variables de Audio TX
        self.audio_file = None
        self.samples_all = np.array([], dtype=np.float32)
        self.total_samples = 0
        self.idx = 0
        self.audio_lock = threading.Lock()

        # --- 7. FILTROS DE AUDIO RX (DSP) ---
        # Filtro pasa-baja a 15 kHz (Corta el tono estéreo de 19kHz y ruido RDS)
        nyquist = self.audio_rate / 2.0
        self.b_lpf, self.a_lpf = butter(4, 15000.0 / nyquist, btype='low')
        
        # Filtro de De-énfasis (50 microsegundos para Europa)
        tau_us = 50e-6
        dt = 1.0 / self.audio_rate
        alpha = dt / (tau_us + dt)
        self.b_deemp = [alpha]
        self.a_deemp = [1.0, -(1.0 - alpha)]
        
        # Estados iniciales de los filtros para transiciones suaves entre chunks
        self.zi_lpf = np.zeros(max(len(self.b_lpf), len(self.a_lpf)) - 1)
        self.zi_deemp = np.zeros(max(len(self.b_deemp), len(self.a_deemp)) - 1)

    def setup_sdr(self):
        print("[DEBUG] Inicializando BladeRF...")
        try:
            self.sdr = bladerf.BladeRF()
        except Exception as e:
            print(f"[ERROR CRÍTICO] Falló al conectar: {e}")
            return False

        # CONFIGURACIÓN RX
        self.ch_rx = self.sdr.Channel(bladerf.CHANNEL_RX(1))
        self.ch_rx.frequency = self.rx_freq
        self.ch_rx.sample_rate = self.sample_rate
        self.ch_rx.bandwidth = self.sample_rate / 2
        self.ch_rx.gain = self.gain_rx
        self.sdr.sync_config(layout=MockEnum(BLADERF_RX_X1), fmt=MockEnum(BLADERF_FORMAT_SC16_Q11),
                             num_buffers=16, buffer_size=self.buffer_size, num_transfers=8, stream_timeout=3500)

        # CONFIGURACIÓN TX
        self.ch_tx = self.sdr.Channel(bladerf.CHANNEL_TX(0))
        self.ch_tx.frequency = self.tx_freq
        self.ch_tx.sample_rate = self.sample_rate
        self.ch_tx.bandwidth = self.sample_rate / 2
        self.ch_tx.gain = self.gain_tx
        self.sdr.sync_config(layout=MockEnum(BLADERF_TX_X1), fmt=MockEnum(BLADERF_FORMAT_SC16_Q11),
                             num_buffers=16, buffer_size=16384, num_transfers=8, stream_timeout=3500)

        self.set_rx_hardware(True)
        self.set_tx_hardware(True)
        return True

    # --- CONTROLES HARDWARE DINÁMICOS ---
    def set_rx_hardware(self, state: bool):
        if self.sdr:
            self.ch_rx.enable = state
            self.rx_hardware_enabled = state

    def set_tx_hardware(self, state: bool):
        if self.sdr:
            self.ch_tx.enable = state
            self.tx_hardware_enabled = state

    def set_gain_rx(self, gain: int):
        self.gain_rx = gain
        if self.sdr: self.ch_rx.gain = gain

    def set_gain_tx(self, gain: int):
        self.gain_tx = gain
        if self.sdr: self.ch_tx.gain = gain

    def change_tx_frequency(self, freq_mhz):
        self.tx_freq = int(freq_mhz * 1e6)
        if self.sdr: self.ch_tx.frequency = self.tx_freq

    def change_rx_frequency(self, freq_mhz):
        self.rx_freq = int(freq_mhz * 1e6)
        if self.sdr: self.ch_rx.frequency = self.rx_freq

    def set_tx_volume(self, volume: float): self.tx_volume = max(0.0, volume)
    def set_fm_deviation(self, dev_hz: float): self.fm_deviation = max(0.0, dev_hz)

    def load_audio(self, audio_file):
        try:
            from pydub import AudioSegment
            audio_segment = AudioSegment.from_file(audio_file)
            audio_segment = audio_segment.set_channels(1).set_sample_width(2).set_frame_rate(self.audio_rate)
            raw_data = audio_segment.get_array_of_samples()
            with self.audio_lock:
                self.samples_all = np.array(raw_data, dtype=np.float32) / 32768.0
                self.total_samples = len(self.samples_all)
                self.idx = 0
                self.audio_file = audio_file
                self.tx_paused = False 
        except Exception as e:
            print(f"[ERROR] No se pudo cargar audio: {e}")

    # --- WORKERS (HILOS DEL SDR) ---
    def scanner_worker(self):
        """Gestiona el salto de frecuencias y guarda descubrimientos."""
        while self.running_threads:
            if self.is_scanning and self.rx_hardware_enabled:
                if self.current_rssi < self.squelch_threshold:
                    next_freq = self.rx_freq + self.scan_step
                    if next_freq > self.scan_max:
                        next_freq = self.scan_min
                    
                    try:
                        self.change_rx_frequency(next_freq / 1e6)
                    except Exception: pass
                    time.sleep(0.15) # Tiempo para estabilizar el PLL
                else:
                    # Guardar emisora en memoria JSON
                    freq_mhz = round(self.rx_freq / 1e6, 2)
                    rssi_val = round(self.current_rssi, 2)
                    if freq_mhz not in self.discovered_stations or rssi_val > self.discovered_stations[freq_mhz]:
                        self.discovered_stations[freq_mhz] = rssi_val
                        
                    time.sleep(0.5) # Frenar el escáner mientras la señal dure
            else:
                time.sleep(0.5)

    def rx_worker(self):
        """Demodula WFM, aplica filtros DSP, calcula RSSI y gestiona Squelch."""
        buf = bytearray(self.buffer_size * 4)
        last_iq = 0j
        while self.running_threads:
            if not self.rx_hardware_enabled:
                time.sleep(0.1)
                continue
            try:
                self.sdr.sync_rx(buf, self.buffer_size)
                samples = np.frombuffer(buf, dtype=np.int16)
                iq = (samples[0::2] + 1j * samples[1::2]) / 2048.0
                
                # Cálculo de Potencia (RSSI)
                power = np.mean(np.abs(iq)**2)
                self.current_rssi = 10 * np.log10(power + 1e-12)
                
                iq = iq - np.mean(iq)
                iq_dec = iq[::5] 
                delayed_iq = np.insert(iq_dec[:-1], 0, last_iq)
                last_iq = iq_dec[-1]
                
                fm_demod = np.angle(iq_dec * np.conj(delayed_iq))
                audio_raw = fm_demod[::4]
                
                # --- APLICACIÓN DE FILTROS DSP ---
                # 1. Filtro De-énfasis (recupera los graves y aplaca agudos estridentes)
                audio_filtered, self.zi_deemp = lfilter(self.b_deemp, self.a_deemp, audio_raw, zi=self.zi_deemp)
                
                # 2. Filtro Low-Pass (elimina ruido ultrasónico y subportadoras > 15kHz)
                audio_filtered, self.zi_lpf = lfilter(self.b_lpf, self.a_lpf, audio_filtered, zi=self.zi_lpf)
                
                # 3. Bloqueo de DC y normalización de ganancia
                audio = audio_filtered - np.mean(audio_filtered)
                audio = audio * 5.0  # Multiplicador para compensar la atenuación del filtrado
                
                if not self.audio_queue.full() and not self.rx_muted:
                    if self.current_rssi >= self.squelch_threshold:
                        self.audio_queue.put(audio.astype(np.float32))
                    else:
                        self.audio_queue.put(np.zeros_like(audio, dtype=np.float32))
            except Exception: pass

    def tx_worker(self):
        """Aplica volumen, evita clipping y modula WFM."""
        chunk_size_audio = int(self.audio_rate * 0.1)
        last_phase = 0.0

        while self.running_threads:
            if not self.tx_hardware_enabled:
                time.sleep(0.1)
                continue

            with self.audio_lock:
                if self.total_samples == 0 or self.tx_paused:
                    audio_chunk = np.zeros(chunk_size_audio, dtype=np.float32)
                else:
                    if self.idx >= self.total_samples: self.idx = 0 
                    end_idx = min(self.idx + chunk_size_audio, self.total_samples)
                    raw_chunk = self.samples_all[self.idx:end_idx] * self.tx_volume
                    audio_chunk = np.clip(raw_chunk, -1.0, 1.0)
                    self.idx = end_idx
                    if len(audio_chunk) < chunk_size_audio:
                        audio_chunk = np.pad(audio_chunk, (0, chunk_size_audio - len(audio_chunk)))

            audio_resampled = resample_poly(audio_chunk, self.sample_rate, self.audio_rate)
            phase_step = 2.0 * np.pi * self.fm_deviation / self.sample_rate
            phase = np.cumsum(audio_resampled * phase_step) + last_phase
            last_phase = phase[-1] % (2.0 * np.pi)

            iq = np.exp(1j * phase)
            i = np.clip(np.real(iq) * 2047, -2048, 2047).astype(np.int16)
            q = np.clip(np.imag(iq) * 2047, -2048, 2047).astype(np.int16)

            samples = np.empty(len(i) * 2, dtype=np.int16)
            samples[0::2] = i
            samples[1::2] = q

            try: self.sdr.sync_tx(samples.tobytes(), len(i))
            except Exception: pass

    def audio_worker(self):
        """Inyecta el sonido a los altavoces locales."""
        def callback(outdata, frames, time_info, status):
            try:
                data = self.audio_queue.get_nowait()
                if len(data) > frames: data = data[:frames]
                elif len(data) < frames: data = np.pad(data, (0, frames - len(data)), 'constant')
                outdata[:] = data.reshape(-1, 1)
            except queue.Empty: outdata.fill(0)

        with sd.OutputStream(samplerate=self.audio_rate, channels=1, blocksize=819, callback=callback):
            while self.running_threads: sd.sleep(100)

    def start(self):
        if not self.setup_sdr(): return False
        self.running_threads = True
        threading.Thread(target=self.rx_worker, daemon=True).start()
        threading.Thread(target=self.tx_worker, daemon=True).start()
        threading.Thread(target=self.scanner_worker, daemon=True).start()
        threading.Thread(target=self.audio_worker, daemon=True).start()
        return True


# ==========================================
# CONFIGURACIÓN FLASK + SWAGGER
# ==========================================

app = Flask(__name__)

swagger_config = {
    "headers": [],
    "specs": [{"endpoint": 'apispec', "route": '/apispec.json', "rule_filter": lambda r: True, "model_filter": lambda t: True}],
    "swagger_ui": True,
    "specs_route": "/apidocs/",
    "title": "BladeRF Control Center API",
    "description": "API REST Profesional SDR (Escáner, Squelch, Telemetría, Memoria TX/RX)",
    "swagger_ui_bundle_js": "https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/4.15.5/swagger-ui-bundle.min.js",
    "swagger_ui_standalone_preset_js": "https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/4.15.5/swagger-ui-standalone-preset.min.js",
    "jquery_js": "https://code.jquery.com/jquery-3.6.4.min.js",
    "swagger_ui_css": "https://cdnjs.cloudflare.com/ajax/libs/swagger-ui/4.15.5/swagger-ui.min.css"
}

swagger = Swagger(app, config=swagger_config)

# Instanciamos el SDR en 92.2 MHz por defecto
radio = FMFullDuplex(freq_mhz=92.2, gain_rx=0, gain_tx=15)

# --- ENDPOINTS GENERALES ---

@app.route('/api/status', methods=['GET'])
def get_status():
    """
    Estado general y telemetría del SDR
    ---
    responses:
      200:
        description: Devuelve métricas en tiempo real.
    """
    return jsonify({
        "hardware": {"rx_enabled": radio.rx_hardware_enabled, "tx_enabled": radio.tx_hardware_enabled},
        "frequency_mhz": {"rx": round(radio.rx_freq / 1e6, 3), "tx": round(radio.tx_freq / 1e6, 3)},
        "gain_db": {"rx": radio.gain_rx, "tx": radio.gain_tx},
        "rx_telemetry": {
            "current_rssi_db": round(radio.current_rssi, 2),
            "squelch_threshold_db": radio.squelch_threshold,
            "is_scanning": radio.is_scanning,
            "muted": radio.rx_muted
        },
        "tx_parameters": {
            "volume": radio.tx_volume,
            "fm_deviation_hz": radio.fm_deviation,
            "paused": radio.tx_paused,
            "file": radio.audio_file
        }
    })

# --- ENDPOINTS RECEPCIÓN (RX) Y ESCÁNER ---

@app.route('/api/rx/tune', methods=['POST'])
def rx_tune():
    """
    Sintonizar frecuencia de RECEPCIÓN (RX)
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { freq: { type: number, example: 98.5 } } }
    responses:
      200:
        description: OK
    """
    radio.is_scanning = False 
    freq = float(request.json['freq'])
    radio.change_rx_frequency(freq)
    return jsonify({"message": f"RX sintonizado a {freq} MHz. Escáner detenido."})

@app.route('/api/rx/gain', methods=['POST'])
def rx_gain():
    """
    Ajustar Ganancia del Receptor (Sensibilidad)
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { gain: { type: integer, example: 5 } } }
    responses:
      200:
        description: OK
    """
    gain = int(request.json['gain'])
    radio.set_gain_rx(gain)
    return jsonify({"message": f"Ganancia RF RX ajustada a {gain} dB"})

@app.route('/api/rx/squelch', methods=['POST'])
def rx_squelch():
    """
    Ajustar umbral del Silenciador (Squelch) en dB
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { threshold: { type: number, example: -45.0 } } }
    responses:
      200:
        description: OK
    """
    thresh = float(request.json['threshold'])
    radio.squelch_threshold = thresh
    return jsonify({"message": f"Squelch ajustado a {thresh} dB"})

@app.route('/api/rx/mute', methods=['POST'])
def rx_mute():
    """
    Mutear o desmutear los altavoces de tu PC
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { mute: { type: boolean, example: true } } }
    responses:
      200:
        description: OK
    """
    radio.rx_muted = request.json['mute']
    return jsonify({"message": f"Altavoces RX {'Silenciados' if radio.rx_muted else 'Activados'}"})

@app.route('/api/rx/scan', methods=['POST'])
def rx_scan():
    """
    Activar/Desactivar el Escáner de Frecuencias
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            enable: { type: boolean, example: true }
            min_mhz: { type: number, example: 88.0 }
            max_mhz: { type: number, example: 108.0 }
            step_mhz: { type: number, example: 0.2 }
    responses:
      200:
        description: OK
    """
    data = request.json
    radio.is_scanning = data.get('enable', False)
    if radio.is_scanning:
        if 'min_mhz' in data: radio.scan_min = float(data['min_mhz']) * 1e6
        if 'max_mhz' in data: radio.scan_max = float(data['max_mhz']) * 1e6
        if 'step_mhz' in data: radio.scan_step = float(data['step_mhz']) * 1e6
        return jsonify({"message": "Escáner ACTIVADO. Buscando señales..."})
    return jsonify({"message": "Escáner DESACTIVADO."})

@app.route('/api/rx/discovered', methods=['GET'])
def rx_discovered():
    """
    Obtener el JSON con las emisoras descubiertas
    ---
    responses:
      200:
        description: Devuelve el listado de frecuencias encontradas.
    """
    sorted_stations = dict(sorted(radio.discovered_stations.items()))
    return jsonify({
        "status": "scanning" if radio.is_scanning else "stopped",
        "total_found": len(sorted_stations),
        "stations": sorted_stations
    })

@app.route('/api/rx/discovered', methods=['DELETE'])
def rx_clear_discovered():
    """
    Borrar la memoria del escáner
    ---
    responses:
      200:
        description: Limpia la lista de emisoras.
    """
    radio.discovered_stations.clear()
    return jsonify({"message": "Memoria de emisoras reiniciada."})


# --- ENDPOINTS EMISIÓN (TX) ---

@app.route('/api/tx/tune', methods=['POST'])
def tx_tune():
    """
    Sintonizar frecuencia de EMISIÓN (TX)
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { freq: { type: number, example: 98.5 } } }
    responses:
      200:
        description: OK
    """
    freq = float(request.json['freq'])
    radio.change_tx_frequency(freq)
    return jsonify({"message": f"TX sintonizado a {freq} MHz"})

@app.route('/api/tx/state', methods=['POST'])
def tx_state():
    """
    Encender o Apagar la emisión de Radiofrecuencia
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { enable: { type: boolean, example: true } } }
    responses:
      200:
        description: OK
    """
    state = request.json['enable']
    radio.set_tx_hardware(state)
    return jsonify({"message": f"Hardware TX {'Activado' if state else 'Desactivado'}"})

@app.route('/api/tx/gain', methods=['POST'])
def tx_gain():
    """
    Ajustar Ganancia de Radiofrecuencia (Alcance)
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { gain: { type: integer, example: 20 } } }
    responses:
      200:
        description: OK
    """
    gain = int(request.json['gain'])
    radio.set_gain_tx(gain)
    return jsonify({"message": f"Ganancia RF TX ajustada a {gain} dB"})

@app.route('/api/tx/volume', methods=['POST'])
def tx_volume():
    """
    Ajustar Volumen Digital de la canción (Multiplicador)
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { volume: { type: number, example: 1.5 } } }
    responses:
      200:
        description: OK
    """
    vol = float(request.json['volume'])
    radio.set_tx_volume(vol)
    return jsonify({"message": f"Volumen digital TX ajustado a x{vol}"})

@app.route('/api/tx/deviation', methods=['POST'])
def tx_deviation():
    """
    Ajustar Desviación FM (75000 WFM, 5000 NFM)
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { deviation: { type: number, example: 75000 } } }
    responses:
      200:
        description: OK
    """
    dev = float(request.json['deviation'])
    radio.set_fm_deviation(dev)
    return jsonify({"message": f"Desviación FM ajustada a {dev} Hz"})

@app.route('/api/tx/play', methods=['POST'])
def tx_play():
    """
    Cargar archivo de audio para emitir
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { file: { type: string, example: "cancion.mp3" } } }
    responses:
      200:
        description: OK
    """
    threading.Thread(target=radio.load_audio, args=(request.json['file'],)).start()
    return jsonify({"message": "Procesando audio..."})

@app.route('/api/tx/pause', methods=['POST'])
def tx_pause():
    """
    Pausar o Reanudar el audio de emisión
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema: { type: object, properties: { pause: { type: boolean, example: true } } }
    responses:
      200:
        description: OK
    """
    radio.tx_paused = request.json['pause']
    return jsonify({"message": f"Audio TX {'Pausado' if radio.tx_paused else 'Reanudado'}"})

if __name__ == '__main__':
    print("\n[*] Arrancando Motor BladeRF...")
    if radio.start():
        print("[*] ¡SDR Activo! Accede a Swagger UI en: http://127.0.0.1:5000/apidocs/")
        app.run(host='0.0.0.0', port=5000, debug=False, use_reloader=False)