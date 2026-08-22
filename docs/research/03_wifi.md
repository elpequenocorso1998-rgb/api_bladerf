Here are the exact specifications and implementation details for detecting and characterizing 802.11a/g/n transmissions using raw IQ data at 20 Msps.

### 1. 802.11a/g/n OFDM Preamble Structure

The preamble consists of the Short Training Field (L-STF) and the Long Training Field (L-LTF).

#### L-STF (Short Training Field)
*   **Time Domain Structure:** 10 repetitions of a 0.8 µs sequence.
*   **Total Duration:** $10 \times 0.8 \mu s = 8.0 \mu s$.
*   **Cyclic Prefix (CP):** The first 0.8 µs is a CP for the first symbol, but effectively, the periodicity starts immediately. The standard defines 10 short symbols.
*   **Frequency Domain Values:**
    *   The 52 active subcarriers (indices -26 to +26, excluding 0) are modulated with a constant phase.
    *   **Exact Values:** All 52 non-zero subcarriers have a value of **1** (or $e^{j\phi}$, where $\phi$ is a constant phase offset, typically 0 for detection purposes).
    *   **Null Subcarriers:** Subcarrier 0 (DC) and the 4 guard subcarriers (indices -28, -27, 27, 28) are **0**.
    *   **Note:** In practice, the phase may vary slightly due to hardware, but the magnitude is constant. For detection, we assume $X[k] = 1$ for $k \in \{-26..-1, 1..26\}$ and $X[0]=0$.

#### L-LTF (Long Training Field)
*   **Time Domain Structure:** 2 repetitions of a 3.2 µs symbol, each with a 1.6 µs CP.
*   **Total Duration:** $2 \times (3.2 \mu s + 1.6 \mu s) = 9.6 \mu s$.
*   **Frequency Domain Sequence:**
    *   The 52 active subcarriers are modulated with a specific pseudo-random sequence.
    *   **Exact 53-element sequence (indices -26 to +26):**
        The standard defines the sequence $S[k]$ for $k = -26, \dots, 26$.
        The values are:
        $$
        \begin{aligned}
        S[-26] &= 1, & S[-25] &= 1, & S[-24] &= -1, & S[-23] &= -1, & S[-22] &= 1, & S[-21] &= 1, & S[-20] &= -1, & S[-19] &= 1, \\
        S[-18] &= 1, & S[-17] &= -1, & S[-16] &= -1, & S[-15] &= 1, & S[-14] &= 1, & S[-13] &= -1, & S[-12] &= 1, & S[-11] &= -1, \\
        S[-10] &= -1, & S[-9] &= 1, & S[-8] &= 1, & S[-7] &= -1, & S[-6] &= -1, & S[-5] &= 1, & S[-4] &= -1, & S[-3] &= 1, \\
        S[-2] &= 1, & S[-1] &= -1, & S[0] &= 0, & S[1] &= 1, & S[2] &= -1, & S[3] &= 1, & S[4] &= -1, & S[5] &= 1, \\
        S[6] &= -1, & S[7] &= -1, & S[8] &= 1, & S[9] &= 1, & S[10] &= -1, & S[11] &= 1, & S[12] &= -1, & S[13] &= 1, \\
        S[14] &= 1, & S[15] &= -1, & S[16] &= -1, & S[17] &= 1, & S[18] &= 1, & S[19] &= -1, & S[20] &= 1, & S[21] &= -1, \\
        S[22] &= 1, & S[23] &= 1, & S[24] &= -1, & S[25] &= 1, & S[26] &= 1
        \end{aligned}
        $$
    *   **Note:** This sequence is symmetric: $S[k] = S[-k]$. The DC subcarrier (index 0) is 0.

---

### 2. Schmidl-Cox Style Autocorrelation Detector for L-STF

#### Formula
Given raw IQ samples $x[n]$ at 20 Msps, the autocorrelation metric $M(d)$ is:
$$
M(d) = \frac{\left| \sum_{k=0}^{L-1} x[d+k] \cdot x^*[d+k+L] \right|^2}{\left( \sum_{k=0}^{L-1} |x[d+k+L]|^2 \right)^2}
$$
*   **$L$ (Lag):** The period of the L-STF in samples.
    *   Symbol duration = 0.8 µs.
    *   Sample rate $f_s = 20$ Msps.
    *   $L = 0.8 \mu s \times 20 \text{ Msps} = 16$ samples.
*   **$d$:** The candidate start index of the L-STF.

#### Plateau Explanation
*   The L-STF consists of 10 identical 0.8 µs segments.
*   When the lag $L=16$ aligns with the periodic structure, the numerator becomes large (constructive interference), and the denominator normalizes for power.
*   **Plateau Length:** The metric $M(d)$ will be close to 1 (theoretical max) for a duration equal to the length of the L-STF minus the lag.
    *   L-STF length = $10 \times 16 = 160$ samples.
    *   Plateau width $\approx 160 - 16 = 144$ samples.
    *   In practice, due to noise and channel effects, the plateau is slightly shorter and less than 1.

#### Thresholding
*   **Ideal Threshold:** $M(d) > 0.5$ is a common starting point for high SNR.
*   **Adaptive Threshold:** Use a moving average of $M(d)$ over a window larger than the plateau (e.g., 200 samples) to estimate noise floor $\sigma^2$. Set threshold $T = \alpha \cdot \sigma^2$, where $\alpha \in [0.3, 0.5]$.
*   **False Alarm Rate (FAR):**
    *   At SNR = 10 dB, a threshold of 0.5 yields a FAR of approximately $10^{-3}$ to $10^{-4}$ per sample.
    *   To reduce FAR, use a **peak detection** algorithm: find local maxima in $M(d)$ that exceed the threshold and are separated by at least the L-STF duration (160 samples).

---

### 3. L-LTF Cross-Correlation for Timing and CFO

#### Precise Symbol Timing
*   Use the **first** L-LTF symbol (3.2 µs + 1.6 µs CP).
*   Cross-correlate the received signal with the known L-LTF time-domain sequence.
*   The peak of the cross-correlation indicates the start of the L-LTF symbol.
*   **Timing Offset:** The start of the data field is at the end of the second L-LTF symbol.
    *   L-LTF duration = $2 \times (3.2 + 1.6) \mu s = 9.6 \mu s$.
    *   Data start = L-LTF start + 9.6 µs.

#### CFO Estimation
CFO (Carrier Frequency Offset) causes a phase rotation between the two L-LTF symbols.

**Formula:**
$$
\hat{\Delta f} = \frac{1}{2\pi T_{sym}} \angle \left( \sum_{k=0}^{N-1} r_1[k] \cdot r_2^*[k] \right)
$$
*   $r_1[k]$: First L-LTF symbol (excluding CP).
*   $r_2[k]$: Second L-LTF symbol (excluding CP).
*   $T_{sym}$: Symbol duration in seconds.
    *   For L-LTF: $T_{sym} = 3.2 \mu s = 3.2 \times 10^{-6}$ s.
    *   For L-STF: $T_{sym} = 0.8 \mu s = 0.8 \times 10^{-6}$ s.

**Unambiguous Range:**
The unambiguous range of CFO estimation is $\pm \frac{1}{2 T_{sym}}$.

1.  **Using L-STF (L=16 samples, $T_{sym} = 0.8 \mu s$):**
    *   $\Delta f_{max} = \frac{1}{2 \times 0.8 \times 10^{-6}} = 625$ kHz.
    *   **Unambiguous Range:** $\pm 625$ kHz.

2.  **Using L-LTF (L=64 samples, $T_{sym} = 3.2 \mu s$):**
    *   $\Delta f_{max} = \frac{1}{2 \times 3.2 \times 10^{-6}} = 156.25$ kHz.
    *   **Unambiguous Range:** $\pm 156.25$ kHz.

**Recommendation:** Use L-STF for coarse CFO estimation (wider range), then L-LTF for fine CFO estimation (higher accuracy, narrower range).

---

### 4. OFDM Parameters (802.11a/g/n 20 MHz)

*   **FFT Size ($N_{fft}$):** 64
*   **Cyclic Prefix (CP):** 16 samples (1/4 of FFT size)
*   **Subcarrier Spacing ($\Delta f$):** $\frac{f_s}{N_{fft}} = \frac{20 \text{ Msps}}{64} = 312.5$ kHz.
*   **Channel Bandwidth:** 20 MHz.

#### Subcarrier Allocation (Indices -32 to +31)
*   **Total Subcarriers:** 64.
*   **Guard Subcarriers:** 4 (indices -32, -31, 31, 32? No, indices are 0-63 or -32 to 31).
    *   Standard mapping: Indices 0 to 63.
    *   **Null Subcarriers:** 0, 1, 2, 3, 32, 61, 62, 63. (8 nulls total: 4 guard, 1 DC, 3 guard).
    *   **Pilot Subcarriers:** 4 pilots at indices 7, 21, 43, 57.
    *   **Data Subcarriers:** 48 data subcarriers.
    *   **Total Active:** 48 data + 4 pilots = 52 active subcarriers.

**Exact Indices (0-based, 0 to 63):**
*   **Nulls:** 0, 1, 2, 3, 32, 61, 62, 63.
*   **Pilots:** 7, 21, 43, 57.
*   **Data:** All other indices (48 subcarriers).

---

### 5. Center Frequencies

#### 2.4 GHz Channels (1-13)
Formula: $f_c = 2400 \text{ MHz} + 5 \text{ MHz} \times (ch - 1)$

| Channel | Center Frequency (MHz) |
| :--- | :--- |
| 1 | 2412 |
| 2 | 2417 |
| 3 | 2422 |
| 4 | 2427 |
| 5 | 2432 |
| 6 | 2437 |
| 7 | 2442 |
| 8 | 2447 |
| 9 | 2452 |
| 10 | 2457 |
| 11 | 2462 |
| 12 | 2467 |
| 13 | 2472 |

#### 5 GHz UNII Channels
Formula: $f_c = 5000 \text{ MHz} + 5 \text{ MHz} \times (ch - 36)$ for UNII-1/2/2e.

| Channel | Center Frequency (MHz) |
| :--- | :--- |
| 36 | 5180 |
| 40 | 5190 |
| 44 | 5200 |
| 48 | 5210 |
| 52 | 5220 |
| 56 | 5230 |
| 60 | 5240 |
| 64 | 5250 |
| 100 | 5280 |
| 104 | 5290 |
| 108 | 5300 |
| 112 | 5310 |
| 116 | 5320 |
| 120 | 5330 |
| 124 | 5340 |
| 128 | 5350 |
| 132 | 5360 |
| 136 | 5370 |
| 140 | 5380 |
| 149 | 5745 |
| 153 | 5755 |
| 157 | 5765 |
| 161 | 5775 |
| 165 | 5785 |

*Note: Channels 149-165 are in the UNII-3 band, spaced by 10 MHz.*

---

### 6. Distinguishing 802.11b DSSS from OFDM

802.11b uses DSSS (Direct Sequence Spread Spectrum) with a Barker-11 sequence. It has **no** OFDM preamble.

#### Barker-11 Sequence
*   **Sequence:** $[+1, +1, -1, -1, +1, +1, +1, -1, +1, -1, -1]$
*   **Chip Rate:** 11 Mchips/s.
*   **Symbol Rate:** 1 Msymbol/s (for 1 Mbps) or 2 Msymbol/s (for 2 Mbps).

#### Detector for Barker-11
1.  **Correlate** the received signal with the Barker-11 sequence.
2.  **Peak Detection:** The autocorrelation of the Barker-11 sequence has a sharp peak at zero lag and low sidelobes.
3.  **Algorithm:**
    *   Compute the cross-correlation $C[d] = \sum_{k=0}^{10} x[d+k] \cdot b[k]$, where $b[k]$ is the Barker-11 sequence.
    *   Look for peaks in $|C[d]|$ that exceed a threshold.
    *   **Key Difference:** The Barker-11 correlation peak is **narrow** (11 chips wide) and **isolated**. The OFDM L-STF autocorrelation plateau is **wide** (144 samples) and **flat**.
4.  **Decision Logic:**
    *   If a wide plateau is detected in the autocorrelation (Schmidl-Cox), it is **OFDM** (802.11a/g/n).
    *   If a narrow, sharp peak is detected in the Barker-11 cross-correlation, it is **802.11b**.
    *   **Note:** 802.11b signals may also be present in the 2.4 GHz band. You must run both detectors in parallel.

#### Implementation Tip
*   For 802.11b, the chip rate is 11 Mchips/s. At 20 Msps, each chip is $\approx 1.818$ samples. You may need to interpolate or use a matched filter with fractional delay to align the Barker-11 correlation.
*   A simpler approach: Downsample the IQ signal to 11 Msps (or use a polyphase filter) to match the chip rate, then correlate with the Barker-11 sequence.