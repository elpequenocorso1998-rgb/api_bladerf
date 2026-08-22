/* BladeRF Control Center — lógica del dashboard.
 *
 * Sustituye el polling HTTP de la versión original (fetch cada 60/700/1500 ms)
 * por Socket.IO: el servidor empuja "spectrum", "status", "audio" y
 * "station_found" en cuanto hay datos nuevos. También añade reproducción de
 * audio en el propio navegador (Web Audio API) — la versión original solo
 * sonaba por los altavoces del servidor.
 */
(() => {
  const $ = (id) => document.getElementById(id);

  // ---------------------------------------------------------------
  // Conexión / autenticación
  // ---------------------------------------------------------------
  let apiKey = "";

  function authHeaders(extra) {
    const headers = Object.assign({ "Content-Type": "application/json" }, extra || {});
    if (apiKey) headers["X-API-Key"] = apiKey;
    return headers;
  }

  async function post(url, body) {
    const res = await fetch(url, { method: "POST", headers: authHeaders(), body: JSON.stringify(body || {}) });
    if (!res.ok) console.warn("Error API", url, res.status, await res.text().catch(() => ""));
    return res.json().catch(() => ({}));
  }
  async function del(url) {
    const res = await fetch(url, { method: "DELETE", headers: authHeaders() });
    return res.json().catch(() => ({}));
  }
  async function get(url) {
    const res = await fetch(url, { headers: authHeaders() });
    return res.json().catch(() => ({}));
  }

  let socket = io({ auth: () => ({ api_key: apiKey }) });
  let authAttempted = false;

  socket.on("connect", () => setLed("led-link", "blue", true));
  socket.on("disconnect", () => setLed("led-link", "blue", false));
  socket.on("connect_error", () => {
    setLed("led-link", "blue", false);
    if (!authAttempted) {
      authAttempted = true;
      const key = window.prompt("Este servidor requiere una API key (cabecera X-API-Key). Introdúcela:");
      if (key) { apiKey = key; socket.connect(); }
    }
  });

  // ---------------------------------------------------------------
  // LEDs de estado
  // ---------------------------------------------------------------
  function setLed(id, color, on) {
    const el = $(id);
    if (!el) return;
    el.classList.remove("on--green", "on--amber", "on--red", "on--blue");
    if (on) el.classList.add(`on--${color}`);
  }

  // ---------------------------------------------------------------
  // Medidor S (S-meter) — elemento distintivo del panel
  // ---------------------------------------------------------------
  const DB_MIN = -100, DB_MAX = 0;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const CENTER = { x: 120, y: 120 };

  function angleForDb(db) {
    const t = Math.max(0, Math.min(1, (db - DB_MIN) / (DB_MAX - DB_MIN)));
    return -90 + t * 180;
  }
  function pointOnArc(angleDeg, r) {
    const rad = (angleDeg * Math.PI) / 180;
    return { x: CENTER.x + r * Math.sin(rad), y: CENTER.y - r * Math.cos(rad) };
  }

  function buildSMeterTicks() {
    const g = $("smeter-ticks");
    if (!g) return;
    [-100, -80, -60, -40, -20, 0].forEach((db) => {
      const angle = angleForDb(db);
      const p1 = pointOnArc(angle, 88), p2 = pointOnArc(angle, 100);
      const tick = document.createElementNS(SVG_NS, "line");
      tick.setAttribute("class", "smeter-tick");
      tick.setAttribute("x1", p1.x); tick.setAttribute("y1", p1.y);
      tick.setAttribute("x2", p2.x); tick.setAttribute("y2", p2.y);
      g.appendChild(tick);

      const lp = pointOnArc(angle, 74);
      const label = document.createElementNS(SVG_NS, "text");
      label.setAttribute("class", "smeter-tick-label");
      label.setAttribute("x", lp.x); label.setAttribute("y", lp.y + 3);
      label.textContent = db;
      g.appendChild(label);
    });
  }

  function updateSMeter(db) {
    const needle = $("smeter-needle");
    if (needle) needle.style.transform = `rotate(${angleForDb(db)}deg)`;
    const valueEl = $("rssi-value");
    if (valueEl) valueEl.textContent = db.toFixed(1);
  }

  // ---------------------------------------------------------------
  // Analizador de espectro + waterfall
  // ---------------------------------------------------------------
  const specCanvas = $("spectrum"), wfCanvas = $("waterfall");
  const sctx = specCanvas.getContext("2d"), wctx = wfCanvas.getContext("2d");
  let DMIN = -90, DMAX = -10;

  function fitCanvases() {
    [specCanvas, wfCanvas].forEach((c) => { c.width = c.clientWidth; c.height = c.clientHeight; });
  }
  window.addEventListener("resize", fitCanvases);
  fitCanvases();

  function traceColor(db) {
    const t = Math.max(0, Math.min(1, (db - DMIN) / (DMAX - DMIN)));
    const r = Math.floor(255 * Math.min(1, t * 1.6));
    const g = Math.floor(255 * Math.max(0, Math.min(1, (t - 0.35) * 1.7)));
    const b = Math.floor(255 * (Math.max(0, Math.min(1, (t - 0.75) * 4)) + (t < 0.3 ? (0.3 - t) * 1.5 : 0)));
    return `rgb(${r},${g},${b})`;
  }

  function drawSpectrum(p) {
    const w = specCanvas.width, h = specCanvas.height;
    sctx.clearRect(0, 0, w, h);
    sctx.strokeStyle = "#1a2130"; sctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) { const y = (h * i) / 4; sctx.beginPath(); sctx.moveTo(0, y); sctx.lineTo(w, y); sctx.stroke(); }
    sctx.strokeStyle = "#5eff9e"; sctx.lineWidth = 1.4; sctx.beginPath();
    for (let i = 0; i < p.length; i++) {
      const x = (i / (p.length - 1)) * w;
      const t = (p[i] - DMIN) / (DMAX - DMIN);
      const y = h - Math.max(0, Math.min(1, t)) * h;
      i ? sctx.lineTo(x, y) : sctx.moveTo(x, y);
    }
    sctx.stroke();
    sctx.strokeStyle = "#ffb45455"; sctx.beginPath();
    sctx.moveTo(w / 2, 0); sctx.lineTo(w / 2, h); sctx.stroke();
  }

  // Waterfall: se desplaza la imagen existente 1px hacia abajo con drawImage
  // (mucho más barato que el getImageData/putImageData de la v1) y solo se
  // pinta la fila nueva arriba.
  function pushWaterfall(p) {
    const w = wfCanvas.width, h = wfCanvas.height;
    if (h < 2) return;
    wctx.drawImage(wfCanvas, 0, 0, w, h - 1, 0, 1, w, h - 1);
    for (let x = 0; x < w; x++) {
      const i = Math.floor((x / w) * p.length);
      wctx.fillStyle = traceColor(p[i]);
      wctx.fillRect(x, 0, 1, 1);
    }
  }

  socket.on("spectrum", (msg) => {
    const p = msg.power_db;
    let mn = Infinity, mx = -Infinity;
    for (const v of p) { if (v < mn) mn = v; if (v > mx) mx = v; }
    DMIN = DMIN * 0.9 + mn * 0.1;
    DMAX = DMAX * 0.9 + (mx + 5) * 0.1;
    drawSpectrum(p);
    pushWaterfall(p);
    updateSMeter(msg.rssi_db);
    $("cap-min").textContent = `${DMIN.toFixed(0)} dB`;
    $("cap-max").textContent = `${DMAX.toFixed(0)} dB`;
    $("cap-center").textContent = `${msg.center_mhz.toFixed(3)} MHz (centro) · span 1 MHz`;
    setLed("led-squelch", "red", msg.rssi_db < msg.squelch_db);
  });

  // ---------------------------------------------------------------
  // Estado general (telemetría)
  // ---------------------------------------------------------------
  let scanning = false, muted = false, txOn = false, txPaused = false, currentMode = "fm_audio";

  function applyStatus(s) {
    $("backend-badge").textContent = s.hardware.backend;
    setLed("led-rx", "green", s.hardware.rx_enabled);
    setLed("led-tx", "amber", s.hardware.tx_enabled);
    setLed("led-scan", "green", s.rx_telemetry.is_scanning);

    if (document.activeElement !== $("rx_freq")) $("rx_freq").value = s.frequency_mhz.rx.toFixed(3);
    if (document.activeElement !== $("tx_freq")) $("tx_freq").value = s.frequency_mhz.tx.toFixed(3);

    $("rx_gain").value = s.gain_db.rx; $("rx_gain_v").textContent = `${s.gain_db.rx} dB`;
    $("tx_gain").value = s.gain_db.tx; $("tx_gain_v").textContent = `${s.gain_db.tx} dB`;
    $("sq").value = s.rx_telemetry.squelch_threshold_db; $("sq_v").textContent = `${s.rx_telemetry.squelch_threshold_db} dB`;

    scanning = s.rx_telemetry.is_scanning; $("btn-scan").classList.toggle("is-active", scanning);
    muted = s.rx_telemetry.muted; $("btn-mute").classList.toggle("is-active", muted);
    txOn = s.hardware.tx_enabled; $("btn-tx-power").classList.toggle("is-active", txOn);
    txPaused = s.tx_parameters.paused; $("btn-tx-pause").classList.toggle("is-active", txPaused);

    $("tx_amp").value = s.tx_parameters.amplitude; $("tx_amp_v").textContent = s.tx_parameters.amplitude.toFixed(2);

    if (currentMode !== s.tx_parameters.mode) {
      currentMode = s.tx_parameters.mode;
      document.querySelectorAll("#mode-grid button").forEach((b) => b.classList.toggle("is-active", b.dataset.mode === currentMode));
    }
  }
  socket.on("status", applyStatus);

  // ---------------------------------------------------------------
  // Emisoras descubiertas
  // ---------------------------------------------------------------
  const stationSet = new Map();
  function renderStations() {
    const c = $("stations");
    if (stationSet.size === 0) { c.innerHTML = '<div class="empty-hint">— sin resultados —</div>'; return; }
    const rows = [...stationSet.entries()].sort((a, b) => a[0] - b[0]);
    c.innerHTML = rows.map(([f, rssi]) =>
      `<div class="station-row" data-freq="${f}"><span>${f.toFixed(2)} MHz</span><span class="rssi">${rssi} dB</span></div>`
    ).join("");
    c.querySelectorAll(".station-row").forEach((row) => {
      row.addEventListener("click", () => { $("rx_freq").value = row.dataset.freq; rxTune(); });
    });
  }
  socket.on("station_found", (msg) => { stationSet.set(msg.freq_mhz, msg.rssi_db); renderStations(); });
  get("/api/rx/discovered").then((s) => {
    Object.entries(s.stations || {}).forEach(([f, rssi]) => stationSet.set(parseFloat(f), rssi));
    renderStations();
  });

  // ---------------------------------------------------------------
  // Audio en el navegador (Web Audio API), reproducción sin huecos
  // ---------------------------------------------------------------
  const AUDIO_RATE = 50000; // debe coincidir con SDR_AUDIO_RATE del servidor
  let audioCtx = null, audioEnabled = false, nextPlayTime = 0;

  function ensureAudioContext() {
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    return audioCtx;
  }

  function playPcm16(arrayBuffer) {
    if (!audioEnabled) return;
    const ctx = ensureAudioContext();
    const int16 = new Int16Array(arrayBuffer);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768;

    const buffer = ctx.createBuffer(1, float32.length, AUDIO_RATE);
    buffer.copyToChannel(float32, 0);

    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);

    const now = ctx.currentTime;
    if (nextPlayTime < now) nextPlayTime = now + 0.05; // pequeño colchón anti-cortes
    src.start(nextPlayTime);
    nextPlayTime += buffer.duration;
  }

  socket.on("audio", async (data) => {
    if (data instanceof Blob) data = await data.arrayBuffer();
    playPcm16(data);
  });

  $("btn-audio").addEventListener("click", () => {
    audioEnabled = !audioEnabled;
    if (audioEnabled) { ensureAudioContext().resume(); nextPlayTime = 0; }
    $("btn-audio").textContent = audioEnabled ? "🔈 Audio activado" : "🔈 Activar audio";
    $("btn-audio").classList.toggle("is-active", audioEnabled);
  });

  // ---------------------------------------------------------------
  // Controles RX
  // ---------------------------------------------------------------
  function rxTune() { post("/api/rx/tune", { freq: parseFloat($("rx_freq").value) }); }
  $("btn-rx-tune").addEventListener("click", rxTune);
  $("rx_gain").addEventListener("input", (e) => { $("rx_gain_v").textContent = `${e.target.value} dB`; post("/api/rx/gain", { gain: parseInt(e.target.value, 10) }); });
  $("sq").addEventListener("input", (e) => { $("sq_v").textContent = `${e.target.value} dB`; post("/api/rx/squelch", { threshold: parseFloat(e.target.value) }); });
  $("btn-mute").addEventListener("click", () => post("/api/rx/mute", { mute: !muted }));
  $("btn-scan").addEventListener("click", () => post("/api/rx/scan", { enable: !scanning }));
  $("btn-clear-stations").addEventListener("click", () => { del("/api/rx/discovered"); stationSet.clear(); renderStations(); });

  // ---------------------------------------------------------------
  // Controles TX
  // ---------------------------------------------------------------
  function txTune() { post("/api/tx/tune", { freq: parseFloat($("tx_freq").value) }); }
  $("btn-tx-tune").addEventListener("click", txTune);
  $("tx_gain").addEventListener("input", (e) => { $("tx_gain_v").textContent = `${e.target.value} dB`; post("/api/tx/gain", { gain: parseInt(e.target.value, 10) }); });
  $("tx_amp").addEventListener("input", (e) => { $("tx_amp_v").textContent = parseFloat(e.target.value).toFixed(2); post("/api/tx/params", { amplitude: parseFloat(e.target.value) }); });

  const paramField = (id, key, parser) => $(id).addEventListener("change", (e) => post("/api/tx/params", { [key]: parser(e.target.value) }));
  paramField("tone1", "tone_freq", parseFloat);
  paramField("tone2", "tone_freq2", parseFloat);
  paramField("amidx", "am_mod_index", parseFloat);
  paramField("sw0", "sweep_start", parseFloat);
  paramField("sw1", "sweep_stop", parseFloat);
  paramField("swt", "sweep_time", parseFloat);
  $("dev").addEventListener("change", (e) => post("/api/tx/deviation", { deviation: parseFloat(e.target.value) }));
  $("vol").addEventListener("change", (e) => post("/api/tx/volume", { volume: parseFloat(e.target.value) }));

  $("btn-play").addEventListener("click", () => post("/api/tx/play", { file: $("file").value }));
  $("btn-tx-power").addEventListener("click", () => post("/api/tx/state", { enable: !txOn }));
  $("btn-tx-pause").addEventListener("click", () => post("/api/tx/pause", { pause: !txPaused }));

  // ---------------------------------------------------------------
  // Rejilla de modos TX (construida a partir de /api/tx/modes)
  // ---------------------------------------------------------------
  get("/api/tx/modes").then((data) => {
    const grid = $("mode-grid");
    grid.innerHTML = "";
    (data.available || []).forEach((m) => {
      const btn = document.createElement("button");
      btn.textContent = m.id;
      btn.title = m.description;
      btn.dataset.mode = m.id;
      btn.classList.toggle("is-active", m.id === data.current);
      btn.addEventListener("click", () => post("/api/tx/mode", { mode: m.id }));
      grid.appendChild(btn);
    });
  });

  // ---------------------------------------------------------------
  // Arranque
  // ---------------------------------------------------------------
  buildSMeterTicks();
  get("/api/status").then(applyStatus).catch(() => {});
})();
