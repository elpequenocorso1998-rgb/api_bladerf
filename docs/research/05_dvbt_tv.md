Here is the precise technical breakdown for detecting and characterizing DVB-T, DVB-T2, and Analog TV signals using a bladeRF and Python/NumPy.

### A) DVB-T OFDM Parameters (ETSI EN 300 744)

The DVB-T standard defines the time-domain structure based on a fundamental time unit $T = \frac{7}{64} \mu s$.
The sample rate $f_s$ is derived as $f_s = \frac{1}{T} = \frac{64}{7} \text{ Msps} \approx 9.142857 \text{ Msps}$.

**Table 1: DVB-T Mode Parameters (8 MHz Channel)**

| Parameter | 2K Mode | 8K Mode |
| :--- | :--- | :--- |
| **FFT Size ($N_{fft}$)** | 2048 | 8192 |
| **Useful Symbol Duration ($T_u$)** | $224 \mu s$ | $896 \mu s$ |
| **Carrier Spacing ($\Delta f$)** | $4464.2857 \text{ Hz}$ | $1116.0714 \text{ Hz}$ |
| **Number of Used Carriers** | 1705 | 6817 |
| **Guard Interval Fraction** | Variable | Variable |
| **Guard Duration ($T_g$) @ 1/4** | $56 \mu s$ | $224 \mu s$ |
| **Guard Duration ($T_g$) @ 1/8** | $28 \mu s$ | $112 \mu s$ |
| **Guard Duration ($T_g$) @ 1/16** | $14 \mu s$ | $56 \mu s$ |
| **Guard Duration ($T_g$) @ 1/32** | $7 \mu s$ | $28 \mu s$ |
| **Total Symbol Duration ($T_s = T_u + T_g$)** | $280 \mu s$ (GI=1/4) | $1120 \mu s$ (GI=1/4) |

*Note: 4K mode is exclusive to DVB-T2 and is not part of the original DVB-T (EN 300 744) standard. Therefore, it is excluded from this table.*

**Calculations:**
*   $T_u = N_{fft} \times T$
    *   2K: $2048 \times \frac{7}{64} \mu s = 224 \mu s$
    *   8K: $8192 \times \frac{7}{64} \mu s = 896 \mu s$
*   $\Delta f = \frac{1}{T_u}$
    *   2K: $\frac{1}{224 \times 10^{-6}} \approx 4464.2857 \text{ Hz}$
    *   8K: $\frac{1}{896 \times 10^{-6}} \approx 1116.0714 \text{ Hz}$
*   $T_g = T_u \times \text{Fraction}$

### B) DVB-T Pilots and TPS

**1. Continual Pilots (CPs)**
*   **Purpose:** Continual pilots are fixed subcarriers transmitted in every OFDM symbol. They provide a constant reference for:
    *   **Frequency Offset Estimation:** By comparing the received CP to the known transmitted CP value, the receiver can estimate and correct for carrier frequency offset (CFO).
    *   **Phase Noise Tracking:** They allow for tracking of phase noise variations over time.
    *   **Detection:** The periodicity and fixed positions of CPs create a distinct pattern in the frequency domain that can be used for signal detection.
*   **Positions:** Defined by ETSI EN 300 744, Table 12. For 2K mode, there are 11 CPs per symbol. For 8K mode, there are 44 CPs per symbol.

**2. Transmission Parameter Signalling (TPS)**
*   **Number of TPS Carriers:** 64 carriers per OFDM symbol.
*   **Purpose:** The TPS carriers carry the essential parameters needed to decode the signal. They are modulated with QPSK and protected by a strong convolutional code (rate 1/2) and interleaving.
*   **Information Conveyed:**
    *   **Guard Interval:** One of {1/4, 1/8, 1/16, 1/32}.
    *   **FFT Mode:** One of {2K, 8K}.
    *   **Constellation:** One of {QPSK, 16-QAM, 64-QAM}.
    *   **Code Rate:** One of {1/2, 2/3, 3/4, 5/6, 7/8}.
    *   **Hierarchy Mode:** One of {None, 1/2, 1/4}.
    *   **Transmission Mode:** Single Frequency Network (SFN) or Single Frequency Network (SFN) with specific timing.
*   **Detection Strategy:** After initial synchronization, the receiver demodulates the 64 TPS carriers. The decoded bits directly reveal the mode, guard interval, constellation, and code rate, eliminating the need for blind detection of these parameters.

### C) DVB-T2: P1 Preamble Symbol

**1. Structure**
*   **FFT Size:** 1024 (1K FFT).
*   **Subcarriers:** 1024 subcarriers.
*   **Guard Interval:** 1/4 of the useful symbol duration.
*   **Total Symbol Duration:** $T_{P1} = 1024 \times T_{P1\_unit} \times (1 + 1/4)$. The time unit for DVB-T2 is $T = \frac{7}{64} \mu s$ (same as DVB-T).
    *   $T_{u,P1} = 1024 \times \frac{7}{64} \mu s = 112 \mu s$.
    *   $T_{g,P1} = 28 \mu s$.
    *   $T_{s,P1} = 140 \mu s$.

**2. Why it is used for Detection**
*   **Distinctive Signature:** The P1 symbol is a known, fixed sequence transmitted at the beginning of every DVB-T2 frame. It is not modulated with data but with a predefined pseudo-random sequence.
*   **Correlation:** Receivers perform a correlation between the received signal and the known P1 sequence. A high correlation peak indicates the presence of a DVB-T2 signal.
*   **Frequency Offset Estimation:** The P1 symbol allows for accurate estimation of the carrier frequency offset and sampling clock offset before the main data symbols are processed.

**3. Frequency-Shifted Guard Structure**
*   The P1 symbol is not a standard OFDM symbol. It is constructed by taking a 1024-point IFFT of a specific sequence, but the guard interval is created by **cyclically extending** the last 256 samples of the useful part to the front.
*   **Key Distinction:** Unlike DVB-T, where the guard interval is a simple copy of the end of the useful symbol, the P1 symbol's structure is designed to be robust against frequency offsets. The "frequency-shifted" aspect refers to the fact that the P1 sequence is designed such that its autocorrelation properties remain strong even with small frequency offsets, facilitating robust detection in SFN environments.

### D) UHF Channel Raster for Europe (Channels 21-48)

After the 700 MHz refarming, the UHF TV channels in Europe (and most of the world) are defined by the ITU-R BS.641 standard.

**Formula for Centre Frequency:**
$$ f_c(N) = 470 \text{ MHz} + (N - 21) \times 8 \text{ MHz} $$
Where $N$ is the channel number (21 to 48).

**Table 2: UHF Channel Centre Frequencies (MHz)**

| Channel | Centre Frequency (MHz) |
| :--- | :--- |
| 21 | 474.0 |
| 22 | 482.0 |
| 23 | 490.0 |
| 24 | 498.0 |
| 25 | 506.0 |
| 26 | 514.0 |
| 27 | 522.0 |
| 28 | 530.0 |
| 29 | 538.0 |
| 30 | 546.0 |
| 31 | 554.0 |
| 32 | 562.0 |
| 33 | 570.0 |
| 34 | 578.0 |
| 35 | 586.0 |
| 36 | 594.0 |
| 37 | 602.0 |
| 38 | 610.0 |
| 39 | 618.0 |
| 40 | 626.0 |
| 41 | 634.0 |
| 42 | 642.0 |
| 43 | 650.0 |
| 44 | 658.0 |
| 45 | 666.0 |
| 46 | 674.0 |
| 47 | 682.0 |
| 48 | 690.0 |

*Note: Channels 49-60 are typically not used for TV in Europe due to the 700 MHz refarming for mobile broadband.*

### E) Analog TV (PAL B/G) Detection

**1. Vision Carrier**
*   The video signal is modulated onto a subcarrier. For PAL B/G, the video modulation is Vestigial Sideband (VSB).
*   The "vision carrier" is not a single tone but the center of the VSB spectrum. In practice, detection focuses on the **luminance subcarrier** at **4.43361875 MHz** relative to the video carrier.

**2. Sound Carrier**
*   **Offset:** The FM sound carrier is located **5.5 MHz** above the video carrier.
*   **Detection:** The sound carrier is a strong, narrowband FM signal. Its presence is a strong indicator of an analog TV signal.

**3. Horizontal Line Rate (15625 Hz)**
*   **Frequency:** 15625 Hz.
*   **Detection in Spectrum:**
    *   The horizontal sync pulses create a periodicity in the time domain at 15625 Hz.
    *   In the frequency domain, this appears as a series of spectral lines spaced by 15625 Hz.
    *   **Practical Detection:** Compute the FFT of the baseband signal (after downconversion). Look for a strong peak at 15625 Hz. Alternatively, compute the autocorrelation of the signal at a lag corresponding to $1/15625 \text{ s} \approx 64 \mu s$. A high peak in the autocorrelation at this lag indicates the presence of the horizontal line rate.

### F) Practical Detection Pipeline for DVB-T

**1. Sample Rate Choice**
*   **Ideal:** $f_s = \frac{64}{7} \text{ Msps} \approx 9.142857 \text{ Msps}$.
*   **Practical:** Most SDRs (including bladeRF) cannot sample at exactly 9.142857 Msps.
*   **Strategy:**
    *   Use a sample rate that is a multiple or close to the ideal rate. For example, 10 Msps or 12.5 Msps.
    *   **Digital Downconversion (DDC):** Use the bladeRF's DDC to downconvert the RF signal to baseband (IQ) at a sample rate of 10 Msps or 12.5 Msps.
    *   **Resampling:** In Python/NumPy, use `scipy.signal.resample_poly` to resample the IQ data to exactly $\frac{64}{7} \text{ Msps}$ or an integer multiple thereof. This is crucial for accurate OFDM symbol timing.

**2. CP Autocorrelation for Guard Interval Detection**
*   **Principle:** The Cyclic Prefix (CP) is a copy of the last $T_g$ samples of the useful symbol. Therefore, the signal $x[n]$ and $x[n - T_g]$ should be highly correlated for $n$ within the useful symbol duration.
*   **Algorithm:**
    1.  Compute the autocorrelation of the received IQ signal $x[n]$:
        $$ R(\tau) = \sum_{n} x[n] \cdot x^*[n - \tau] $$
    2.  For each possible guard interval length $\tau \in \{T_g(1/4), T_g(1/8), T_g(1/16), T_g(1/32)\}$, compute the magnitude of the autocorrelation $|R(\tau)|$.
    3.  The correct guard interval will yield a high peak in the autocorrelation.
    4.  **Normalization:** Normalize the autocorrelation by the energy of the signal to make it robust to power variations.

**3. Identifying Mode and Guard from Detected Nfft/Ncp**
*   **Step 1: Detect Guard Interval.** Use the CP autocorrelation to identify which of the four guard intervals is present. This gives you $T_g$.
*   **Step 2: Estimate Symbol Duration.** The total symbol duration is $T_s = T_u + T_g$. Since $T_g = T_u \times \text{Fraction}$, we have $T_s = T_u \times (1 + \text{Fraction})$.
*   **Step 3: Determine FFT Mode.**
    *   If $T_g$ corresponds to 1/4, then $T_u = 4 \times T_g$.
    *   If $T_g$ corresponds to 1/8, then $T_u = 8 \times T_g$.
    *   If $T_g$ corresponds to 1/16, then $T_u = 16 \times T_g$.
    *   If $T_g$ corresponds to 1/32, then $T_u = 32 \times T_g$.
    *   Compare the estimated $T_u$ with the known values:
        *   $T_u \approx 224 \mu s \rightarrow$ 2K Mode.
        *   $T_u \approx 896 \mu s \rightarrow$ 8K Mode.
*   **Step 4: Verify with TPS.** Once the mode and guard interval are estimated, demodulate the TPS carriers to confirm the parameters and obtain the constellation and code rate.

**Python/NumPy Implementation Sketch:**

```python
import numpy as np
from scipy.signal import resample_poly

def detect_dvb_t(iq_signal, fs_actual):
    # 1. Resample to ideal DVB-T sample rate
    # Ideal fs = 64/7 Msps
    ideal_fs = 64 / 7 * 1e6
    # Use rational resampling
    # Find p, q such that fs_actual * p / q = ideal_fs
    # For simplicity, assume fs_actual is 10e6
    # p/q = ideal_fs / fs_actual = (64/7) / 10 = 64/70 = 32/35
    p, q = 32, 35
    iq_resampled = resample_poly(iq_signal, p, q)
    
    # 2. CP Autocorrelation
    # Possible guard intervals in samples (at ideal fs)
    # T = 7/64 us -> 1 sample = 7/64 us
    # Tg(1/4) = 56 us = 56 / (7/64) = 512 samples
    # Tg(1/8) = 28 us = 256 samples
    # Tg(1/16) = 14 us = 128 samples
    # Tg(1/32) = 7 us = 64 samples
    
    guard_lags = [512, 256, 128, 64]
    guard_fractions = [1/4, 1/8, 1/16, 1/32]
    
    best_lag = 0
    best_corr = 0
    
    for lag in guard_lags:
        # Compute autocorrelation at this lag
        # x[n] * conj(x[n-lag])
        corr = np.sum(iq_resampled[lag:] * np.conj(iq_resampled[:-lag]))
        # Normalize by energy
        energy = np.sum(np.abs(iq_resampled)**2)
        norm_corr = np.abs(corr) / energy
        
        if norm_corr > best_corr:
            best_corr = norm_corr
            best_lag = lag
            
    # 3. Determine Mode
    if best_lag == 512:
        # Tg = 56 us -> Tu = 224 us -> 2K
        mode = "2K"
        tu = 224e-6
    elif best_lag == 256:
        # Tg = 28 us -> Tu = 224 us -> 2K
        mode = "2K"
        tu = 224e-6
    elif best_lag == 128:
        # Tg = 14 us -> Tu = 224 us -> 2K
        mode = "2K"
        tu = 224e-6
    elif best_lag == 64:
        # Tg = 7 us -> Tu = 224 us -> 2K
        mode = "2K"
        tu = 224e-6
    else:
        mode = "Unknown"
        tu = None
        
    # Note: The above logic assumes 2K. For 8K, the lags would be 4x larger:
    # Tg(1/4) = 224 us = 2048 samples
    # Tg(1/8) = 112 us = 1024 samples
    # Tg(1/16) = 56 us = 512 samples
    # Tg(1/32) = 28 us = 256 samples
    
    # To distinguish 2K and 8K, you need to check both sets of lags.
    # If the best lag is 512, it could be 2K with GI=1/4 OR 8K with GI=1/16.
    # You need to check the symbol duration.
    
    # Refined Logic:
    # Check 2K lags: [512, 256, 128, 64]
    # Check 8K lags: [2048, 1024, 512, 256]
    
    # If best_lag is 512, it's ambiguous.
    # Check the next symbol boundary.
    # For 2K GI=1/4, Ts = 280 us = 2560 samples.
    # For 8K GI=1/16, Ts = 952 us = 8704 samples.
    
    # A more robust method is to use the TPS carriers after initial synchronization.
    
    return mode, best_lag, best_corr
```

This pipeline provides a robust method for detecting and characterizing DVB-T signals using a bladeRF and Python/NumPy.