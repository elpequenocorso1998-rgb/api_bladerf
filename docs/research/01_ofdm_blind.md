Here is the precise algorithm specification for blind OFDM parameter estimation using the bladeRF 2.0 micro xA9.

### 1. Cyclic Prefix Autocorrelation Algorithm

**Input:** Complex IQ vector $x[n]$ of length $L$, sample rate $f_s$.
**Goal:** Estimate $N_{fft}$ (useful symbol length) and $N_{cp}$ (cyclic prefix length).

#### 1.1 Metric Definition
Compute the normalized cyclic prefix autocorrelation metric $M(\tau)$ for lag $\tau$:

$$
M(\tau) = \frac{\left| \sum_{n=0}^{N_{search}-1} x[n] \cdot x^*[n+\tau] \right|^2}{\left( \sum_{n=0}^{N_{search}-1} |x[n]|^2 \right) \left( \sum_{n=0}^{N_{search}-1} |x[n+\tau]|^2 \right)}
$$

*   **Normalization:** This is the squared magnitude of the normalized cross-correlation. It is invariant to amplitude scaling.
*   **Search Range:** $\tau \in [1, \tau_{max}]$.
    *   $\tau_{min} = 1$
    *   $\tau_{max} = \min(L/2, 1024)$ (Assuming max FFT size is 1024 or 2048; adjust based on hardware limits).
*   **$N_{search}$:** The number of samples used for the correlation sum. To ensure statistical reliability, $N_{search}$ must be at least $2 \times N_{fft}$ if possible, but practically, you compute this for a fixed window size $W$ (e.g., $W=1024$ or $2048$) sliding across the buffer, or simply use the entire available buffer if $L$ is large. For a single symbol estimate, $N_{search} \approx N_{fft}$. For robustness, average over multiple symbols.

#### 1.2 Peak Detection
1.  Compute $M(\tau)$ for all $\tau$ in the search range.
2.  Identify the global maximum: $\tau_{peak} = \arg\max_{\tau} M(\tau)$.
3.  **Interpretation:**
    *   The peak occurs at $\tau = N_{fft}$ because the CP is a copy of the last $N_{cp}$ samples of the useful symbol. The correlation between $x[n]$ and $x[n+N_{fft}]$ is high for $n$ in the range where the CP overlaps with the useful part.
    *   *Correction:* Strictly speaking, the CP autocorrelation peak is at $\tau = N_{fft}$. The correlation is non-zero for $\tau \in [N_{fft}, N_{fft} + N_{cp}]$. The *maximum* correlation magnitude typically occurs at $\tau = N_{fft}$ because the overlap length is $N_{cp}$, and the energy is concentrated there. However, due to noise, the peak might be slightly shifted.
    *   **Refinement:** Find the local maximum around $\tau_{peak}$. Let $\tau_{est}$ be the integer lag with the highest $M(\tau)$.
    *   **$N_{fft}$ Estimation:** $N_{fft} \approx \tau_{est}$.
    *   **$N_{cp}$ Estimation:** The width of the correlation peak above a threshold (e.g., 0.5 * max) gives an estimate of $N_{cp}$. Alternatively, if the standard CP lengths are known (e.g., 1/4, 1/8, 1/16 of $N_{fft}$), select the one that best fits the peak width.

#### 1.3 Statistical Threshold
*   **Noise-Only Distribution:** If $x[n]$ is pure AWGN (no OFDM structure), the normalized autocorrelation $M(\tau)$ follows a distribution related to the **Rayleigh** distribution for the magnitude of the complex correlation, or **Exponential** for the power.
    *   Specifically, for $N_{search}$ samples, the normalized correlation coefficient $r$ has a distribution that approaches a Gaussian with mean 0 and variance $1/N_{search}$ for large $N_{search}$.
    *   The squared magnitude $|r|^2$ follows an **Exponential** distribution with mean $1/N_{search}$.
*   **Detection Threshold:**
    *   Set a false alarm probability $P_{fa}$.
    *   For an exponential distribution with mean $\mu = 1/N_{search}$, the threshold $T$ is:
        $$
        T = -\frac{\mu}{\ln(1 - P_{fa})} \approx \frac{\mu}{P_{fa}} \quad (\text{for small } P_{fa})
        $$
    *   Example: If $N_{search} = 1024$ and $P_{fa} = 10^{-3}$, $T \approx 10^{-3} / (1/1024) = 1.024$. Wait, this is incorrect.
    *   **Correct Derivation:**
        Let $Z = \sum x[n]x^*[n+\tau]$. Under H0 (noise), $Z \sim \mathcal{CN}(0, \sigma^4 N_{search})$.
        The normalized metric $M(\tau) = |Z|^2 / (E_1 E_2)$.
        Under H0, $M(\tau)$ is approximately exponentially distributed with mean $1/N_{search}$.
        The CDF is $P(M < t) = 1 - e^{-t / \mu}$.
        To achieve $P_{fa}$, set $T$ such that $P(M > T) = P_{fa}$.
        $e^{-T/\mu} = P_{fa} \implies T = -\mu \ln(P_{fa})$.
        With $\mu = 1/N_{search}$, $T = -\frac{\ln(P_{fa})}{N_{search}}$.
        For $P_{fa} = 10^{-3}$, $T \approx 6.9 / N_{search}$.
        For $N_{search} = 1024$, $T \approx 0.0067$.
    *   **Practical Threshold:** In practice, due to non-Gaussianity and finite samples, a threshold of **0.1 to 0.2** of the maximum possible value (which is 1.0) is often used, or a fixed absolute threshold based on SNR. A more robust method is to use the **peak-to-average ratio** of the $M(\tau)$ profile.

### 2. Subcarrier Spacing and Bandwidth Calculation

Given $N_{fft}$ and sample rate $f_s$:

1.  **Subcarrier Spacing ($\Delta f$):**
    $$
    \Delta f = \frac{f_s}{N_{fft}}
    $$
    *Note: This assumes the FFT size equals the number of subcarriers. In practice, $N_{fft}$ is the FFT size. The occupied bandwidth depends on the number of active subcarriers $N_{active}$.*

2.  **Total Occupied Bandwidth ($B_{occ}$):**
    $$
    B_{occ} = N_{active} \cdot \Delta f
    $$
    *   For LTE: $N_{active} = 12 \cdot N_{RB}$, where $N_{RB}$ is the number of resource blocks.
    *   For 5G NR: $N_{active}$ depends on the bandwidth part configuration.
    *   For WiFi: $N_{active}$ is typically 48 (20 MHz) or 100 (40 MHz) etc.
    *   **Blind Estimation:** You cannot blindly determine $N_{active}$ from CP autocorrelation alone. You must assume a standard or use additional spectral analysis. However, $\Delta f$ is directly derived from $N_{fft}$ and $f_s$.

### 3. Carrier Frequency Offset (CFO) Estimation

#### 3.1 Fractional CFO
The CP correlation introduces a phase shift due to CFO. Let $\hat{f}_{cfo}$ be the CFO in Hz.

The phase difference between $x[n]$ and $x[n+N_{fft}]$ is:
$$
\phi = 2\pi \hat{f}_{cfo} \frac{N_{fft}}{f_s}
$$

From the complex autocorrelation sum $Z = \sum x[n] x^*[n+N_{fft}]$:
$$
\hat{f}_{cfo, frac} = \frac{f_s}{2\pi N_{fft}} \angle Z
$$

*   **Range:** This estimates the fractional part of the CFO within $\pm f_s / (2 N_{fft}) = \pm \Delta f / 2$.

#### 3.2 Integer CFO
The integer part of the CFO (in units of $\Delta f$) cannot be estimated from a single symbol's CP correlation because the phase wraps around.
*   **Method:** Use the **phase difference between consecutive symbols**.
    *   Let $\phi_k$ be the phase from the $k$-th symbol.
    *   $\Delta \phi = \phi_{k+1} - \phi_k = 2\pi \hat{f}_{cfo} \frac{T_{sym}}{f_s} = 2\pi \hat{f}_{cfo} \frac{N_{fft} + N_{cp}}{f_s}$.
    *   This still has ambiguity.
    *   **Better Method:** Use the **FFT of the received signal** after CP removal. The integer CFO shifts the subcarriers. You can estimate the integer shift by finding the peak of the FFT magnitude spectrum and comparing it to the expected DC subcarrier position (if known) or by using the **phase rotation between symbols** over a longer time.
    *   **Practical Approach:** For blind estimation, assume the CFO is small (within $\pm \Delta f$) or use a **search algorithm** over integer CFO candidates $k \in [-K, K]$. For each $k$, correct the signal by $e^{-j 2\pi k n / N_{fft}}$ and re-estimate the fractional CFO. The correct $k$ will minimize the fractional CFO estimate (closest to 0).

### 4. Numeric Expected Values

| Standard | Mode | $f_s$ (Msps) | $N_{fft}$ | $N_{cp}$ | $\Delta f$ (kHz) | $T_{sym}$ ($\mu$s) | $B_{occ}$ (MHz) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **LTE** | 10 MHz | 30.72 | 2048 | 160 (1/16) | 15.0 | 66.67 | 10.0 |
| **LTE** | 20 MHz | 30.72 | 2048 | 160 (1/16) | 15.0 | 66.67 | 20.0 |
| **5G NR** | $\mu=0$ | 30.72 | 2048 | 160 (1/16) | 15.0 | 66.67 | 100 (max) |
| **5G NR** | $\mu=1$ | 30.72 | 1024 | 80 (1/16) | 30.0 | 33.33 | 100 (max) |
| **WiFi** | 802.11a/g/n 20M | 20.0 | 64 | 16 (1/4) | 312.5 | 3.2 | 20.0 |
| **DVB-T** | 2K | 9.14 | 2048 | 512 (1/4) | 4.46 | 224.2 | 8.0 |
| **DVB-T** | 8K | 9.14 | 8192 | 2048 (1/4) | 1.11 | 896.8 | 8.0 |

*Notes:*
*   LTE/5G: $N_{fft}=2048$ for $\mu=0$, $N_{fft}=1024$ for $\mu=1$. CP length is typically 1/16 of $N_{fft}$ for normal CP.
*   WiFi 802.11a/g/n: $N_{fft}=64$, CP=16 samples (1/4). $\Delta f = 20 \text{ MHz} / 64 = 312.5 \text{ kHz}$.
*   DVB-T: $N_{fft}=2048$ (2K) or $8192$ (8K). CP is typically 1/4 of $N_{fft}$ for robustness. $\Delta f = f_s / N_{fft}$.

### 5. Pitfalls and Mitigations

| Pitfall | Effect on CP Autocorrelation | Mitigation |
| :--- | :--- | :--- |
| **Multipath** | Creates multiple peaks in $M(\tau)$ at $\tau = N_{fft} + \Delta \tau_i$, where $\Delta \tau_i$ are delay spreads. The main peak may be reduced in amplitude. | Use **peak averaging** over multiple symbols. The main peak at $N_{fft}$ will be consistent, while multipath peaks will vary. Use a **windowing function** to reduce sidelobes. |
| **Sample Rate Mismatch** | Causes a linear phase ramp in the correlation, reducing the peak magnitude and shifting the peak location. | Estimate and correct for **sampling frequency offset (SFO)** using the phase slope of the CP correlation over multiple symbols. |
| **DC Spur** | Adds a constant offset to $x[n]$, reducing the correlation peak magnitude. | Apply **DC removal** (subtract mean) before correlation. |
| **IQ Imbalance** | Creates a mirror image of the spectrum, reducing the correlation peak magnitude. | Calibrate IQ imbalance using known reference signals or blind calibration algorithms. |

### 6. Quantitative Averaging Requirement

To achieve a reliable estimate at a given SNR, the number of symbols $K$ to average must satisfy:

$$
K \geq \frac{1}{\text{SNR} \cdot \epsilon^2}
$$

Where $\epsilon$ is the desired relative error in $N_{fft}$ estimation.

*   **Example:** For SNR = 10 dB (10:1 linear), and desired error $\epsilon = 0.01$ (1% error in $N_{fft}$):
    $$
    K \geq \frac{1}{10 \cdot (0.01)^2} = \frac{1}{0.001} = 1000 \text{ symbols}
    $$
*   **Practical Rule:** Average over **at least 100 symbols** for SNR > 10 dB. For SNR < 0 dB, averaging may not be sufficient, and you may need to use **pilot-based** estimation or increase the observation window.

**Implementation Note for bladeRF:**
*   Use `libbladeRF` to capture a large buffer (e.g., 100,000 samples).
*   In Python, use `numpy.correlate` or `scipy.signal.correlate` for the CP autocorrelation.
*   Normalize the result as specified in Section 1.1.
*   Use `numpy.argmax` to find the peak.
*   Refine the peak using **parabolic interpolation** around the integer peak for sub-sample accuracy.