"""
Estimación ciega de parámetros OFDM a partir del prefijo cíclico (CP).

Idea
----
En OFDM cada símbolo transmitido es [CP | cuerpo], donde el CP es una copia
literal de las últimas `Ncp` muestras del cuerpo de `Nfft` muestras. Por
tanto, para *todo* n dentro de un CP se cumple x[n] == x[n + Nfft]. La señal
está correlada consigo misma con un retardo exactamente igual a `Nfft`.

Si calculamos la autocorrelación normalizada del registro completo

    rho(tau) = |sum_n x[n] conj(x[n+tau])| / sqrt(sum|x[n]|^2 sum|x[n+tau]|^2)

aparece un pico en tau = Nfft. Además su altura es predecible: solo las
`Ncp` muestras de cada símbolo (de un total de `Nfft+Ncp`) contribuyen
coherentemente, así que

    rho(Nfft) ~= Ncp / (Nfft + Ncp)

lo que permite despejar la longitud del prefijo cíclico:

    Ncp ~= Nfft * rho / (1 - rho)

Con `Nfft` y el sample rate salen el resto de parámetros: separación entre
subportadoras (fs/Nfft), duración del símbolo útil (Nfft/fs) y del símbolo
total, y la fracción de guarda (Ncp/Nfft).

Implementación
--------------
rho(tau) para todos los tau se calcula de una vez con FFT (teorema de
Wiener-Khinchin) en O(N log N) en lugar de O(N^2).

El umbral de detección no es un número mágico: el estadístico de ruido se
estima con la mediana y la desviación absoluta mediana (MAD) de la propia
curva rho(tau), que es robusta frente a los pocos picos reales presentes.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from sdr.analyzers.base import Detection, SignalAnalyzer


@dataclass
class OFDMParameters:
    """Parámetros OFDM estimados a partir del CP."""

    n_fft: int
    n_cp: int
    sample_rate: float
    correlation: float             # rho en el pico
    confidence: float              # 0..1, derivado del margen sobre el ruido

    @property
    def subcarrier_spacing_hz(self) -> float:
        return self.sample_rate / self.n_fft

    @property
    def useful_symbol_time_s(self) -> float:
        return self.n_fft / self.sample_rate

    @property
    def guard_time_s(self) -> float:
        return self.n_cp / self.sample_rate

    @property
    def symbol_time_s(self) -> float:
        return (self.n_fft + self.n_cp) / self.sample_rate

    @property
    def guard_fraction(self) -> float:
        return self.n_cp / self.n_fft

    def as_dict(self) -> dict:
        return {
            "n_fft": self.n_fft,
            "n_cp": self.n_cp,
            "subcarrier_spacing_hz": round(self.subcarrier_spacing_hz, 3),
            "useful_symbol_time_us": round(self.useful_symbol_time_s * 1e6, 4),
            "guard_time_us": round(self.guard_time_s * 1e6, 4),
            "symbol_time_us": round(self.symbol_time_s * 1e6, 4),
            "guard_fraction": round(self.guard_fraction, 5),
            "correlation": round(self.correlation, 4),
            "confidence": round(self.confidence, 4),
        }


def cyclic_autocorrelation(iq: np.ndarray, max_lag: int) -> np.ndarray:
    """rho(tau) para tau = 0..max_lag-1, vía FFT.

    Devuelve la autocorrelación normalizada en magnitud, de forma que
    rho(0) == 1 y rho(tau) ~ 0 para señal sin estructura.
    """
    x = np.asarray(iq, dtype=np.complex128)
    x = x - x.mean()
    n = len(x)
    if max_lag >= n:
        max_lag = n - 1

    # Autocorrelación circular -> lineal con zero-padding a >= 2n.
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    spec = np.fft.fft(x, nfft)
    acf = np.fft.ifft(spec * np.conj(spec))[:max_lag]

    # Normalización: rho(0) = sum|x|^2. Se divide por él para dejar rho(0)=1.
    energy = np.abs(acf[0])
    if energy <= 0:
        return np.zeros(max_lag)
    return np.abs(acf) / energy


def estimate_ofdm_parameters(
    iq: np.ndarray,
    sample_rate: float,
    *,
    candidate_nfft: tuple[int, ...] = (64, 128, 256, 512, 1024, 2048, 4096, 8192),
    min_confidence: float = 0.35,
) -> OFDMParameters | None:
    """Estima (Nfft, Ncp) de una señal OFDM. Devuelve None si no hay OFDM.

    Solo se prueban tamaños de FFT potencia de dos, que es lo que usan todos
    los estándares soportados (LTE, NR, WiFi, DVB-T).
    """
    x = np.asarray(iq, dtype=np.complex128)
    if len(x) < 4 * max(candidate_nfft):
        # Sin al menos unos pocos símbolos completos la estimación no es fiable.
        usable = [c for c in candidate_nfft if 4 * c <= len(x)]
        if not usable:
            return None
        candidate_nfft = tuple(usable)

    max_lag = min(len(x) - 1, 2 * max(candidate_nfft) + 2)
    rho = cyclic_autocorrelation(x, max_lag)

    # Estadístico de ruido robusto: mediana y MAD sobre los lags > 8, para no
    # dejar que el pico trivial en tau=0 (y su falda) contamine la referencia.
    tail = rho[8:]
    if len(tail) == 0:
        return None
    med = float(np.median(tail))
    mad = float(np.median(np.abs(tail - med))) + 1e-12
    # 1.4826*MAD ~= sigma para una distribución normal.
    sigma = 1.4826 * mad

    best: OFDMParameters | None = None
    best_score = -np.inf
    for n_fft in candidate_nfft:
        if n_fft >= max_lag:
            continue
        # El pico puede desplazarse una muestra por errores de temporización.
        window = rho[max(0, n_fft - 2): n_fft + 3]
        if len(window) == 0:
            continue
        peak = float(window.max())

        # PROMINENCIA LOCAL, no altura sobre el ruido global.
        #
        # Una señal de banda estrecha sobremuestreada (p. ej. FM: 200 kHz
        # dentro de una ventana de 2 MHz) está correlada consigo misma en
        # TODOS los retardos cortos, así que rho decae suavemente y su valor
        # en cualquier Nfft pequeño queda muy por encima de la mediana
        # global. Comparar solo contra esa mediana daba falsos positivos:
        # sobre FM real llegó a declarar "5G NR" con Nfft=64.
        #
        # El prefijo cíclico produce un pico AISLADO exactamente en Nfft, así
        # que lo que hay que medir es cuánto sobresale respecto de sus
        # propios vecinos, no respecto del ruido de fondo.
        half = max(8, n_fft // 8)
        lo = max(1, n_fft - half)
        hi = min(len(rho), n_fft + half + 1)
        neighbourhood = np.concatenate([
            rho[lo: max(lo, n_fft - 3)],
            rho[min(hi, n_fft + 4): hi],
        ])
        if len(neighbourhood) < 8:
            continue
        local_med = float(np.median(neighbourhood))
        local_mad = float(np.median(np.abs(neighbourhood - local_med))) + 1e-12
        local_sigma = 1.4826 * local_mad

        score = min((peak - med) / sigma, (peak - local_med) / local_sigma)
        if score > best_score:
            # Ncp despejado de rho ~= Ncp/(Nfft+Ncp).
            r = min(max(peak, 1e-6), 0.95)
            n_cp = int(round(n_fft * r / (1.0 - r)))
            best_score = score
            best = OFDMParameters(
                n_fft=n_fft,
                n_cp=n_cp,
                sample_rate=sample_rate,
                correlation=peak,
                confidence=0.0,
            )

    if best is None:
        return None

    # Confianza: se satura el z-score. 6 sigma o más -> prácticamente seguro.
    confidence = float(np.clip(best_score / 12.0, 0.0, 1.0))
    best.confidence = confidence
    if confidence < min_confidence:
        return None

    # Refina Ncp midiendo el periodo del símbolo (mucho menos sesgado que
    # deducirlo de la altura del pico).
    refined = refine_cp_length(x, best.n_fft)
    if refined is not None:
        best.n_cp = refined
    return best


def refine_cp_length(iq: np.ndarray, n_fft: int,
                     max_guard_fraction: float = 0.30) -> int | None:
    """Estima `Ncp` con precisión, conocido ya `Nfft`.

    Estimar Ncp de la altura del pico (Ncp ~= Nfft*rho/(1-rho)) funciona pero
    está sesgado a la baja: el ruido reduce `rho` y por tanto el Ncp deducido.
    Sobre DVB-T 8K real llegó a dar 158 donde el estándar manda 256.

    Aquí se mide el PERIODO del símbolo en vez de la altura del pico. La
    secuencia p[d] = x[d]*conj(x[d+Nfft]) tiene módulo grande solo cuando `d`
    cae dentro de un prefijo cíclico, así que |p| es periódica con periodo
    T = Nfft + Ncp. Autocorrelando |p| y buscando su primer pico en el rango
    de guardas plausibles sale T directamente, y Ncp = T - Nfft.

    Esta medida depende del *periodo*, no de la amplitud, así que no se
    degrada con el SNR de la misma forma.
    """
    x = np.asarray(iq, dtype=np.complex128)
    if len(x) < 4 * n_fft:
        return None

    env = np.abs(x[: len(x) - n_fft] * np.conj(x[n_fft:]))
    env = env - env.mean()
    if not np.any(env):
        return None

    nfft2 = 1 << int(np.ceil(np.log2(2 * len(env))))
    spec = np.fft.fft(env, nfft2)
    acf = np.fft.ifft(spec * np.conj(spec)).real

    lo = int(n_fft * 1.005)                      # guarda mínima ~ 1/200
    hi = int(n_fft * (1.0 + max_guard_fraction))
    if hi >= len(acf) or lo >= hi:
        return None

    # Primero se prueban los periodos que corresponden a las fracciones de
    # guarda estándar. Tomar directamente el argmax global es frágil: sobre
    # DVB-T real la autocorrelación tiene picos secundarios en múltiplos del
    # periodo verdadero y el argmax se enganchaba a ellos (se veían Ncp de
    # 1208 o 1473 donde el valor correcto era 256).
    best_period = None
    best_value = -np.inf
    for frac in STANDARD_GUARD_FRACTIONS:
        period = int(round(n_fft * (1.0 + frac)))
        if not (lo <= period < hi):
            continue
        # Ventana de +-0.5 % para absorber el error de sample rate.
        span = max(2, int(0.005 * n_fft))
        seg = acf[max(lo, period - span): min(hi, period + span + 1)]
        if len(seg) and seg.max() > best_value:
            best_value = float(seg.max())
            best_period = period - span + int(np.argmax(seg)) + max(0, lo - (period - span))

    if best_period is not None:
        n_cp = best_period - n_fft
        if 0 < n_cp <= n_fft * max_guard_fraction:
            return n_cp

    # Sin candidato estándar plausible se recurre al argmax global (OFDM
    # genérico, no perteneciente a ninguno de los estándares soportados).
    period = lo + int(np.argmax(acf[lo:hi]))
    n_cp = period - n_fft
    return n_cp if 0 < n_cp <= n_fft * max_guard_fraction else None


#: Fracciones de guarda que usan los estándares soportados.
STANDARD_GUARD_FRACTIONS = (1 / 4, 1 / 8, 1 / 16, 1 / 32)


def snap_guard_fraction(n_fft: int, n_cp: int,
                        tolerance: float = 0.35) -> tuple[float, int] | None:
    """Ajusta Ncp a la fracción de guarda estándar más cercana.

    Devuelve (fraccion, Ncp_ajustado) o None si no cae razonablemente cerca
    de ninguna fracción estándar.
    """
    frac = n_cp / n_fft
    best = min(STANDARD_GUARD_FRACTIONS, key=lambda g: abs(g - frac))
    if abs(best - frac) / best > tolerance:
        return None
    return best, int(round(best * n_fft))


def estimate_cfo_from_cp(iq: np.ndarray, sample_rate: float,
                         n_fft: int, n_cp: int) -> float:
    """Offset de frecuencia portadora (Hz) a partir de la fase del CP.

    La correlación R = sum_n x[n+Nfft] * conj(x[n]) tiene fase
    2*pi*fo*Nfft/fs, así que fo = angle(R) * fs / (2*pi*Nfft).

    OJO con el rango: como se estima a partir de una fase, solo es válido
    mientras |angle| < pi, es decir

        |fo| < fs / (2*Nfft) = media separación entre subportadoras.

    Fuera de ese rango la estimación se pliega (aliasing de fase) y devuelve
    un valor sin sentido. Es el clásico "fractional CFO": la parte entera
    (múltiplos de la separación entre subportadoras) hay que resolverla en
    frecuencia, no aquí. `cfo_unambiguous_range_hz` da el límite.
    """
    x = np.asarray(iq, dtype=np.complex128)
    x = x - x.mean()
    if len(x) <= n_fft:
        return 0.0
    # np.vdot(a, b) = sum(conj(a) * b) -> con a=x[:-N], b=x[N:] queda
    # sum conj(x[n]) * x[n+N], que es exactamente R.
    r = np.vdot(x[: len(x) - n_fft], x[n_fft:])
    return float(np.angle(r) * sample_rate / (2 * np.pi * n_fft))


def cfo_unambiguous_range_hz(sample_rate: float, n_fft: int) -> float:
    """Máximo |CFO| que `estimate_cfo_from_cp` puede medir sin plegarse."""
    return sample_rate / (2.0 * n_fft)


class OFDMAnalyzer(SignalAnalyzer):
    """Detector genérico de OFDM: dice si hay OFDM y con qué parámetros."""

    name = "ofdm"
    min_samples = 32768

    def analyze(self, iq: np.ndarray, sample_rate: float,
                center_freq_hz: float) -> list[Detection]:
        params = estimate_ofdm_parameters(self._normalize(iq), sample_rate)
        if params is None:
            return []
        cfo = estimate_cfo_from_cp(iq, sample_rate, params.n_fft, params.n_cp)
        details = params.as_dict()
        details["cfo_hz"] = round(cfo, 2)
        return [
            Detection(
                standard="OFDM",
                confidence=params.confidence,
                center_freq_hz=center_freq_hz,
                bandwidth_hz=self.occupied_bandwidth(iq, sample_rate),
                details=details,
            )
        ]
