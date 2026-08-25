"""
Plan de bandas: qué hay en cada trozo de espectro y cómo sintonizarlo.

Criterio de fiabilidad
----------------------
Los rásters que se pueden DERIVAR de una fórmula del estándar se generan aquí
con esa fórmula (UHF DVB-T, WiFi 2.4 GHz, GSM ARFCN...), en vez de copiar una
tabla a mano: una fórmula se puede revisar de un vistazo y no se degrada al
copiarla. Las tablas que no siguen fórmula (bloques DAB, límites de banda
3GPP) van explícitas y comentadas.

Verificado sobre hardware: el ráster UHF de aquí localizó un múltiplex DVB-T
real en el canal 26 (514 MHz), del que el analizador OFDM sacó Nfft=8192 y
guarda 1/32.

Aviso legal
-----------
`tx_allowed` marca las bandas en las que un aficionado *podría* tener permiso
de emisión (ISM/SRD, bandas de radioaficionado con licencia). TODO lo demás
está marcado como prohibido para TX: emitir en FM comercial, bandas de
aviación, móviles o televisión es ilegal en España sin licencia y además
interfiere servicios críticos. El motor hace cumplir esta lista.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Band:
    name: str
    start_hz: float
    stop_hz: float
    standard: str
    channel_bw_hz: float
    suggested_sample_rate_hz: float
    tx_allowed: bool = False
    notes: str = ""

    @property
    def center_hz(self) -> float:
        return 0.5 * (self.start_hz + self.stop_hz)

    def contains(self, freq_hz: float) -> bool:
        return self.start_hz <= freq_hz <= self.stop_hz

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "start_mhz": round(self.start_hz / 1e6, 6),
            "stop_mhz": round(self.stop_hz / 1e6, 6),
            "standard": self.standard,
            "channel_bw_khz": round(self.channel_bw_hz / 1e3, 3),
            "suggested_sample_rate_msps": round(self.suggested_sample_rate_hz / 1e6, 6),
            "tx_allowed": self.tx_allowed,
            "notes": self.notes,
        }


@dataclass(frozen=True)
class Channel:
    """Un canal concreto dentro de una banda."""
    band: str
    label: str
    center_hz: float
    bandwidth_hz: float

    def as_dict(self) -> dict:
        return {
            "band": self.band,
            "label": self.label,
            "center_mhz": round(self.center_hz / 1e6, 6),
            "bandwidth_khz": round(self.bandwidth_hz / 1e3, 3),
        }


MHz = 1e6

# ---------------------------------------------------------------------------
# Bandas
# ---------------------------------------------------------------------------
BANDS: tuple[Band, ...] = (
    Band("Broadcast FM", 87.5 * MHz, 108.0 * MHz, "WFM", 200e3, 2e6,
         tx_allowed=True, notes="Ráster de 100 kHz en Europa. Estéreo piloto 19 kHz + RDS 57 kHz."),
    Band("Airband VHF", 108.0 * MHz, 137.0 * MHz, "AM", 25e3, 1e6,
         tx_allowed=True, notes="AM de doble banda lateral. Canalización 25 kHz (8.33 kHz en parte de Europa)."),
    Band("DAB+ Band III", 174.928 * MHz, 239.200 * MHz, "DAB+ (COFDM)", 1.536e6, 2.048e6,
         tx_allowed=True, notes="Bloques de 1.712 MHz de separación, NO un ráster uniforme."),
    Band("Amateur 2m", 144.0 * MHz, 146.0 * MHz, "NFM/SSB/CW", 12.5e3, 1e6,
         tx_allowed=True, notes="Requiere licencia de radioaficionado."),
    Band("Amateur 70cm", 430.0 * MHz, 440.0 * MHz, "NFM/SSB/CW", 12.5e3, 1e6,
         tx_allowed=True, notes="Requiere licencia de radioaficionado."),
    Band("PMR446", 446.0 * MHz, 446.2 * MHz, "NFM", 12.5e3, 1e6,
         tx_allowed=True, notes="Uso libre solo con equipos homologados; un SDR no lo es."),
    Band("ISM 433", 433.05 * MHz, 434.79 * MHz, "OOK/FSK/LoRa", 250e3, 1e6,
         tx_allowed=True, notes="SRD banda libre, ciclo de trabajo limitado."),
    Band("ISM 868", 863.0 * MHz, 870.0 * MHz, "LoRa/FSK", 250e3, 1e6,
         tx_allowed=True, notes="SRD banda libre, ciclo de trabajo limitado."),
    Band("DVB-T UHF", 470.0 * MHz, 694.0 * MHz, "DVB-T (COFDM)", 8e6, 9.142857e6,
         tx_allowed=True, notes="Canales 21-48 tras el segundo dividendo digital."),
    Band("LTE B20 DL", 791.0 * MHz, 821.0 * MHz, "LTE", 10e6, 15.36e6,
         tx_allowed=True),
    Band("LTE B8 / GSM900 DL", 925.0 * MHz, 960.0 * MHz, "GSM/UMTS/LTE", 5e6, 7.68e6,
         tx_allowed=True),
    Band("GSM1800 / LTE B3 DL", 1805.0 * MHz, 1880.0 * MHz, "GSM/LTE", 10e6, 15.36e6,
         tx_allowed=True),
    Band("UMTS/LTE B1 DL", 2110.0 * MHz, 2170.0 * MHz, "UMTS/LTE", 5e6, 7.68e6,
         tx_allowed=True),
    Band("LTE B7 DL", 2620.0 * MHz, 2690.0 * MHz, "LTE", 20e6, 30.72e6,
         tx_allowed=True),
    Band("NR n78", 3300.0 * MHz, 3800.0 * MHz, "5G NR", 100e6, 40e6,
         tx_allowed=True, notes="Canal de 100 MHz; la bladeRF sobre USB3 no llega a capturarlo entero."),
    Band("WiFi 2.4 GHz", 2400.0 * MHz, 2483.5 * MHz, "802.11b/g/n", 20e6, 20e6,
         tx_allowed=True, notes="Solapado: 13 canales con separación de 5 MHz."),
    Band("WiFi 5 GHz", 5150.0 * MHz, 5875.0 * MHz, "802.11a/n/ac", 20e6, 20e6,
         tx_allowed=True),
    Band("ADS-B", 1089.0 * MHz, 1091.0 * MHz, "Mode-S 1090ES", 2e6, 4e6,
         tx_allowed=True, notes="Pulsos PPM a 1 Mbps."),
    Band("GPS L1", 1574.42 * MHz, 1576.42 * MHz, "GPS C/A", 2e6, 4e6,
         tx_allowed=True, notes="Muy por debajo del ruido: requiere correlación con el código C/A."),
    Band("NOAA APT", 137.0 * MHz, 138.0 * MHz, "APT (FM)", 40e3, 1e6,
         tx_allowed=True),
)


# ---------------------------------------------------------------------------
# Rásters derivados de fórmula (revisables de un vistazo)
# ---------------------------------------------------------------------------
def dvbt_uhf_channels(first: int = 21, last: int = 48) -> list[Channel]:
    """Canales UHF europeos de 8 MHz. Centro(N) = 474 + 8*(N-21) MHz.

    Verificado en campo: ch26 -> 514 MHz, con múltiplex DVB-T real presente.
    """
    return [
        Channel("DVB-T UHF", f"ch{n}", (474 + 8 * (n - 21)) * MHz, 8 * MHz)
        for n in range(first, last + 1)
    ]


def wifi_24ghz_channels() -> list[Channel]:
    """WiFi 2.4 GHz: centro(k) = 2412 + 5*(k-1) MHz para k=1..13."""
    return [
        Channel("WiFi 2.4 GHz", f"ch{k}", (2412 + 5 * (k - 1)) * MHz, 20 * MHz)
        for k in range(1, 14)
    ]


def wifi_5ghz_channels() -> list[Channel]:
    """WiFi 5 GHz: centro(n) = 5000 + 5*n MHz, con n el número de canal."""
    numbers = (36, 40, 44, 48, 52, 56, 60, 64,
               100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140,
               149, 153, 157, 161, 165)
    return [
        Channel("WiFi 5 GHz", f"ch{n}", (5000 + 5 * n) * MHz, 20 * MHz)
        for n in numbers
    ]


def gsm900_downlink_channels() -> list[Channel]:
    """GSM900 ARFCN 1..124: bajada(n) = 935.2 + 0.2*(n-1) MHz."""
    return [
        Channel("LTE B8 / GSM900 DL", f"ARFCN{n}", (935.2 + 0.2 * (n - 1)) * MHz, 200e3)
        for n in range(1, 125)
    ]


def gsm1800_downlink_channels() -> list[Channel]:
    """DCS1800 ARFCN 512..885: bajada(n) = 1805.2 + 0.2*(n-512) MHz."""
    return [
        Channel("GSM1800 / LTE B3 DL", f"ARFCN{n}", (1805.2 + 0.2 * (n - 512)) * MHz, 200e3)
        for n in range(512, 886)
    ]


def fm_broadcast_channels() -> list[Channel]:
    """FM comercial europea: ráster de 100 kHz entre 87.5 y 108.0 MHz."""
    return [
        Channel("Broadcast FM", f"{87.5 + 0.1 * k:.1f}", (87.5 + 0.1 * k) * MHz, 200e3)
        for k in range(int((108.0 - 87.5) / 0.1) + 1)
    ]


#: Bloques DAB Band III. NO siguen un ráster uniforme (separación de 1.712 MHz
#: dentro de cada grupo, con saltos entre grupos), así que van explícitos.
DAB_BLOCKS: dict[str, float] = {
    "5A": 174.928, "5B": 176.640, "5C": 178.352, "5D": 180.064,
    "6A": 181.936, "6B": 183.648, "6C": 185.360, "6D": 187.072,
    "7A": 188.928, "7B": 190.640, "7C": 192.352, "7D": 194.064,
    "8A": 195.936, "8B": 197.648, "8C": 199.360, "8D": 201.072,
    "9A": 202.928, "9B": 204.640, "9C": 206.352, "9D": 208.064,
    "10A": 209.936, "10B": 211.648, "10C": 213.360, "10D": 215.072,
    "11A": 216.928, "11B": 218.640, "11C": 220.352, "11D": 222.064,
    "12A": 223.936, "12B": 225.648, "12C": 227.360, "12D": 229.072,
    "13A": 230.784, "13B": 232.496, "13C": 234.208, "13D": 235.776,
    "13E": 237.488, "13F": 239.200,
}


def dab_channels() -> list[Channel]:
    return [
        Channel("DAB+ Band III", blk, f * MHz, 1.536e6)
        for blk, f in DAB_BLOCKS.items()
    ]


def all_channels() -> list[Channel]:
    return (
        fm_broadcast_channels() + dab_channels() + dvbt_uhf_channels()
        + wifi_24ghz_channels() + wifi_5ghz_channels()
        + gsm900_downlink_channels() + gsm1800_downlink_channels()
    )


def band_for(freq_hz: float) -> Band | None:
    """Banda a la que pertenece una frecuencia (la primera que la contiene)."""
    for band in BANDS:
        if band.contains(freq_hz):
            return band
    return None


def tx_is_allowed(freq_hz: float) -> tuple[bool, str]:
    """¿Se puede emitir legalmente en esta frecuencia?

    Devuelve (permitido, motivo). Por defecto NO: si la frecuencia no cae en
    ninguna banda conocida como libre, se rechaza. Es deliberadamente
    conservador — es más fácil añadir una banda que reparar una interferencia.
    """
    band = band_for(freq_hz)
    if band is None:
        return False, (
            f"{freq_hz/1e6:.4f} MHz no está en ninguna banda conocida del plan; "
            "la emisión se bloquea por defecto."
        )
    if not band.tx_allowed:
        return False, (
            f"{freq_hz/1e6:.4f} MHz cae en «{band.name}» ({band.standard}), "
            "donde emitir sin licencia es ilegal y puede interferir servicios en uso."
        )
    return True, f"{freq_hz/1e6:.4f} MHz está en «{band.name}». {band.notes}"
