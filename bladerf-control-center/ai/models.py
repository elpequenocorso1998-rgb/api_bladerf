"""
Modelos de Hugging Face para tratar el audio recibido.

Todos se cargan de forma PEREZOSA y se quedan en memoria: cargar Whisper
tarda ~16 s y AST ~9 s, así que hacerlo en cada petición sería inaceptable.
La primera llamada a cada modelo paga ese coste; las siguientes, no.

Sobre `torchaudio`
------------------
NO se puede usar. La versión instalada no es compatible con torch 2.10 y ni
siquiera importa (`libtorchaudio.abi3.so` no carga), lo que descarta
speechbrain, demucs y DeepFilterNet. Se desinstaló a propósito: con
torchaudio ausente, transformers usa `soundfile`, y entonces sí funcionan
Whisper, EnCodec y AST. Si alguien lo reinstala, EnCodec vuelve a romperse.

Modelos y para qué sirve cada uno (medidos en una RTX 4080):

| Modelo                    | Tarea                        | Carga | VRAM    |
|---------------------------|------------------------------|-------|---------|
| openai/whisper-small      | transcribir voz              | ~16 s | 0,5 GB  |
| facebook/encodec_24khz    | restaurar/limpiar audio      | ~8 s  | 0,1 GB  |
| MIT/ast-finetuned-audioset| etiquetar (música/voz/ruido) | ~9 s  | 0,4 GB  |
"""
from __future__ import annotations

import logging
import threading

import numpy as np

logger = logging.getLogger(__name__)

WHISPER_MODEL = "openai/whisper-small"
ENCODEC_MODEL = "facebook/encodec_24khz"
AST_MODEL = "MIT/ast-finetuned-audioset-10-10-0.4593"

#: Cada modelo se carga una vez. El lock evita que dos peticiones simultáneas
#: intenten cargar el mismo modelo a la vez y se duplique en la VRAM.
_cache: dict[str, object] = {}
_lock = threading.Lock()


def _device() -> int:
    import torch
    return 0 if torch.cuda.is_available() else -1


def describe() -> dict:
    """Qué modelos hay, para qué sirven y cuáles están ya cargados."""
    import torch

    return {
        "cuda": torch.cuda.is_available(),
        "device": (torch.cuda.get_device_name(0)
                   if torch.cuda.is_available() else "cpu"),
        "vram_gb": (round(torch.cuda.memory_allocated() / 1e9, 2)
                    if torch.cuda.is_available() else None),
        "models": [
            {"id": WHISPER_MODEL, "task": "transcribe",
             "description": "Transcribe voz a texto (Whisper).",
             "loaded": "whisper" in _cache},
            {"id": ENCODEC_MODEL, "task": "enhance",
             "description": "Recodifica el audio con un códec neuronal; "
                            "atenúa lo que no encaja en audio real.",
             "loaded": "encodec" in _cache},
            {"id": AST_MODEL, "task": "classify",
             "description": "Etiqueta el audio entre 527 clases de AudioSet "
                            "(música, voz, estática...).",
             "loaded": "ast" in _cache},
        ],
    }


def _get(key: str, build):
    if key not in _cache:
        with _lock:
            if key not in _cache:
                logger.info("Cargando modelo %s...", key)
                _cache[key] = build()
                logger.info("Modelo %s listo.", key)
    return _cache[key]


def whisper():
    def build():
        import torch
        from transformers import pipeline
        return pipeline(
            "automatic-speech-recognition", model=WHISPER_MODEL,
            device=_device(),
            dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
        )
    return _get("whisper", build)


def ast_classifier():
    def build():
        from transformers import pipeline
        return pipeline("audio-classification", model=AST_MODEL, device=_device())
    return _get("ast", build)


def encodec():
    def build():
        import torch
        from transformers import AutoProcessor, EncodecModel
        model = EncodecModel.from_pretrained(ENCODEC_MODEL)
        if torch.cuda.is_available():
            model = model.to("cuda")
        return model.eval(), AutoProcessor.from_pretrained(ENCODEC_MODEL)
    return _get("encodec", build)


# ---------------------------------------------------------------------------
# Tareas
# ---------------------------------------------------------------------------
def transcribe(audio: np.ndarray, sample_rate: int, language: str = "spanish") -> dict:
    """Transcribe voz. Whisper espera 16 kHz mono.

    Antes de transcribir se comprueba con AST si hay voz. Whisper ALUCINA con
    audio sin voz: sobre 25 s de música de FM real devolvió "Subtítulos en
    español de la Iglesia de Jesucristo..." repetido en bucle, con total
    aplomo. Como el texto inventado no se distingue a simple vista de uno
    bueno, la respuesta incluye `speech_detected` y un aviso; el resultado se
    entrega igualmente, pero marcado.
    """
    audio = _to_mono_16k(audio, sample_rate)

    speech_score = 0.0
    try:
        for tag in classify(audio, 16000, top_k=10):
            if any(h in tag["label"].lower() for h in SPEECH_HINTS):
                speech_score = max(speech_score, tag["score"])
    except Exception:                                   # noqa: BLE001
        logger.exception("No se pudo comprobar si hay voz; se transcribe igual")
        speech_score = -1.0                             # desconocido

    result = whisper()(
        audio,
        return_timestamps=True,
        generate_kwargs={"language": language},
    )
    warning = None
    if 0.0 <= speech_score < 0.05:
        warning = (
            f"AST no detecta voz en este audio (confianza {speech_score:.3f}). "
            "Whisper inventa texto con aplomo cuando no hay voz, así que trata "
            "la transcripción como poco fiable."
        )

    return {
        "text": result.get("text", "").strip(),
        "speech_detected": None if speech_score < 0 else speech_score >= 0.05,
        "speech_score": None if speech_score < 0 else round(speech_score, 4),
        "warning": warning,
        "language": language,
        "chunks": [
            {"start": c["timestamp"][0], "end": c["timestamp"][1],
             "text": c["text"].strip()}
            for c in result.get("chunks", [])
            if c.get("timestamp") and c["timestamp"][0] is not None
        ],
    }


def classify(audio: np.ndarray, sample_rate: int, top_k: int = 6) -> list[dict]:
    """Etiquetas de AudioSet del bloque completo."""
    audio = _to_mono_16k(audio, sample_rate)
    return [
        {"label": d["label"], "score": round(float(d["score"]), 4)}
        for d in ast_classifier()(audio, top_k=top_k)
    ]


def segment(audio: np.ndarray, sample_rate: int,
            window_s: float = 3.0, hop_s: float = 1.5) -> list[dict]:
    """Clasifica el audio por ventanas para ver cómo evoluciona.

    Es lo que permite encontrar dónde empieza y acaba una canción dentro de
    una grabación larga: se mira la etiqueta dominante de cada ventana.
    """
    audio = _to_mono_16k(audio, sample_rate)
    sr = 16000
    win, hop = int(window_s * sr), int(hop_s * sr)
    if len(audio) < win:
        return [{"start": 0.0, "end": len(audio) / sr,
                 "labels": classify(audio, sr, top_k=3)}]

    clf = ast_classifier()
    out = []
    for start in range(0, len(audio) - win + 1, hop):
        chunk = audio[start:start + win]
        labels = clf(chunk, top_k=3)
        out.append({
            "start": round(start / sr, 2),
            "end": round((start + win) / sr, 2),
            "labels": [{"label": d["label"], "score": round(float(d["score"]), 4)}
                       for d in labels],
        })
    return out


#: Etiquetas de AudioSet que cuentan como música. AudioSet distingue muchos
#: instrumentos y géneros, así que buscar solo "Music" se dejaría fuera casi
#: todo; se acepta cualquier etiqueta que contenga estas palabras.
MUSIC_HINTS = ("music", "singing", "guitar", "piano", "drum", "bass",
               "instrument", "song", "melody", "orchestra", "violin",
               "synthesizer", "percussion")
SPEECH_HINTS = ("speech", "narration", "conversation", "speaking", "monologue")


def find_music_segments(segments: list[dict], min_score: float = 0.08) -> list[dict]:
    """Une ventanas consecutivas con música en tramos continuos.

    Devuelve los tramos ordenados de más largo a más corto: el primero suele
    ser la canción entera.
    """
    def is_music(seg: dict) -> bool:
        return any(
            any(h in lab["label"].lower() for h in MUSIC_HINTS)
            and lab["score"] >= min_score
            for lab in seg["labels"]
        )

    runs, current = [], None
    for seg in segments:
        if is_music(seg):
            if current is None:
                current = {"start": seg["start"], "end": seg["end"]}
            else:
                current["end"] = seg["end"]
        elif current is not None:
            runs.append(current)
            current = None
    if current is not None:
        runs.append(current)

    for r in runs:
        r["duration"] = round(r["end"] - r["start"], 2)
    return sorted(runs, key=lambda r: -r["duration"])


def enhance(audio: np.ndarray, sample_rate: int, bandwidth: float = 6.0) -> tuple[np.ndarray, int]:
    """Pasa el audio por EnCodec (codificar + decodificar).

    No es un denoiser entrenado para quitar ruido: es un códec neuronal. Al
    reconstruir desde una representación compacta aprendida sobre audio real,
    atenúa lo que no se parece a audio real. La mejora es modesta y honesta:
    +1,3 dB de SNR medidos sobre una mezcla sintética con ruido blanco.
    `bandwidth` más bajo comprime más (limpia más, pero degrada más).
    """
    import torch

    model, proc = encodec()
    target_sr = model.config.sampling_rate
    audio = _resample(_to_mono(audio), sample_rate, target_sr)

    inputs = proc(raw_audio=audio, sampling_rate=target_sr, return_tensors="pt")
    if torch.cuda.is_available():
        inputs = {k: v.to("cuda") for k, v in inputs.items()}

    with torch.no_grad():
        enc = model.encode(inputs["input_values"], inputs["padding_mask"],
                           bandwidth=bandwidth)
        out = model.decode(enc.audio_codes, enc.audio_scales,
                           inputs["padding_mask"])[0]

    result = out.squeeze().detach().cpu().numpy()[:len(audio)]
    peak = float(np.max(np.abs(result))) or 1.0
    return (result / peak * 0.95).astype(np.float32), target_sr


# ---------------------------------------------------------------------------
# Utilidades de audio
# ---------------------------------------------------------------------------
def _to_mono(audio: np.ndarray) -> np.ndarray:
    audio = np.asarray(audio, dtype=np.float32)
    return audio.mean(axis=1) if audio.ndim > 1 else audio


def _resample(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Remuestreo lineal.

    Basta para lo que se hace aquí (los modelos tienen su propio front-end
    robusto) y evita depender de librosa o torchaudio.
    """
    if src_sr == dst_sr:
        return audio
    n_dst = int(round(len(audio) * dst_sr / src_sr))
    return np.interp(
        np.linspace(0, len(audio) - 1, n_dst),
        np.arange(len(audio)),
        audio,
    ).astype(np.float32)


def _to_mono_16k(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    return _resample(_to_mono(audio), sample_rate, 16000)
