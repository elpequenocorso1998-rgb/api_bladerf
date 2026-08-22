This is a complex DSP architecture problem. To achieve stateful processing across blocks without clicks, we must treat the entire receiver as a **Linear Time-Invariant (LTI) system** where the state is defined by the filter history (Zi) and the phase-locked loop (PLL) integrators.

Below is the precise specification for a 2 Msps input sample rate ($f_s = 2,000,000$ Hz).

### 0. Global Architecture & Stateful Decimation Strategy

**The Golden Rule:** You cannot simply `np.resize` or `scipy.signal.decimate` a block independently if you want zero-latency, stateful processing. `scipy.signal.decimate` uses a windowed FIR filter internally but resets state every call.

**The Solution: Polyphase Decomposition with `lfilter`**

1.  **Filtering Before Decimation:** Anti-aliasing filters must run at the input rate ($f_s$). If you decimate first, you lose the high-frequency information needed to reconstruct the baseband correctly, and you alias noise into the band of interest.
2.  **State Management:** Use `scipy.signal.lfilter` with the `zi` parameter.
    *   `b, a = scipy.signal.butter(N, Wn, btype='low', output='ba')`
    *   `y, zi_new = scipy.signal.lfilter(b, a, x, zi=zi_old)`
    *   **Complex Signals:** `lfilter` handles complex inputs natively. The `zi` vector will also be complex. You must initialize `zi` with zeros of the same shape as the filter order (for complex, `dtype=complex`).
3.  **Decimation:** After filtering at $f_s$, you can safely decimate by taking every $M$-th sample. Since the filter is stateful, the "state" of the *decimated* signal is implicitly carried by the fact that the next block of input samples continues the time sequence. However, if you want to decimate *inside* the filter chain (e.g., for the 19 kHz pilot), you must use a **Polyphase FIR** structure.

**Simplification for this Spec:**
For clarity and robustness in Python, I will specify **FIR filters** (via `scipy.signal.firwin` or `kaiserord`) for anti-aliasing. FIR filters have no feedback poles, so `a = [1]`. The state `zi` is simply the last $N-1$ samples of the input.

**Helper Function for Stateful FIR:**
```python
import numpy as np
from scipy.signal import lfilter, firwin

def stateful_fir_filter(x, b, zi):
    """
    x: input block (complex or real)
    b: FIR coefficients
    zi: initial state (length len(b)-1, complex if x is complex)
    Returns: y (filtered), zi_new (state for next block)
    """
    y, zi_new = lfilter(b, [1.0], x, zi=zi)
    return y, zi_new
```

---

### 1. WFM Mono (Broadcast FM)

**Parameters:**
*   Input: 2 Msps Complex IQ.
*   Channel BW: 200 kHz.
*   Audio BW: 15 kHz.
*   De-emphasis: 75 $\mu$s (Europe).

**Processing Chain:**

1.  **Channel Filter (Anti-Alias for FM Demod):**
    *   We need to limit noise before demodulation.
    *   Cutoff: 100 kHz (half of 200 kHz channel).
    *   Filter: FIR, order 100, cutoff 100 kHz @ 2 Msps.
    *   `b_ch = firwin(101, 100e3/1e6, window='hamming')` (Normalized freq: $100k/1M = 0.1$).
    *   **State:** `zi_ch` (length 100, complex).

2.  **FM Demodulation:**
    *   Use the quadrature detector: $y[n] = \text{Im}(x[n] \cdot x^*[n-1])$.
    *   This is a 1-sample delay. **State:** `x_prev` (last sample of previous block, complex).
    *   Output is instantaneous frequency deviation. Scale factor: $f_s / (2\pi)$.

3.  **Low-Pass Audio Filter:**
    *   Cutoff: 15 kHz.
    *   Filter: FIR, order 50, cutoff 15 kHz @ 2 Msps.
    *   `b_audio = firwin(51, 15e3/1e6, window='hamming')`.
    *   **State:** `zi_audio` (length 50, real).

4.  **De-emphasis (75 $\mu$s):**
    *   Transfer function: $H(z) = \frac{1}{1 + s\tau}$ where $\tau = 75 \times 10^{-6}$.
    *   Discretize using Bilinear Transform or simple IIR.
    *   $T = 1/f_s = 0.5 \mu s$.
    *   $\alpha = \frac{T}{2\tau + T} = \frac{0.5}{150 + 0.5} \approx 0.00332$.
    *   IIR Coeffs: $b = [1-\alpha]$, $a = [1, -\alpha]$.
    *   **State:** `zi_deemph` (length 1, real).

**State Vector for WFM Mono:**
*   `zi_ch` (100 complex)
*   `x_prev` (1 complex)
*   `zi_audio` (50 real)
*   `zi_deemph` (1 real)

---

### 2. WFM Stereo (19 kHz Pilot & 38 kHz Subcarrier)

**Parameters:**
*   Pilot: 19 kHz, amplitude ~0.15 of peak deviation.
*   Subcarrier: 38 kHz (DSB-SC).
*   Audio: L/R 15 kHz.

**Processing Chain:**

1.  **Channel Filter:** Same as WFM Mono (100 kHz cutoff).
2.  **FM Demodulation:** Same as WFM Mono. Output: `fm_out` (real, 2 Msps).
3.  **Pilot Extraction (19 kHz):**
    *   Bandpass filter centered at 19 kHz, BW 1 kHz.
    *   `b_pilot = firwin(101, [18.5e3, 19.5e3]/1e6, window='hamming')`.
    *   **State:** `zi_pilot` (100 real).
4.  **Pilot PLL (2nd Order):**
    *   We need to regenerate a clean 19 kHz sine wave to lock onto the pilot.
    *   **PLL Structure:**
        *   Phase Detector: Multiply `pilot_signal` with `sin(2\pi f_pilot t + \phi)`.
        *   Loop Filter: 2nd order.
        *   NCO: Update phase $\phi$.
    *   **Concrete Coefficients:**
        *   Let $f_p = 19000$, $f_s = 2e6$.
        *   Loop bandwidth $B_L = 100$ Hz (slow to reject noise).
        *   Damping ratio $\zeta = 0.707$.
        *   Discrete Loop Filter Coeffs (for a 2nd order loop with integrators):
            *   $K_p = 2 \zeta B_L / f_s$
            *   $K_i = (2 B_L)^2 / f_s$
            *   *Note: This is a simplified digital PLL. For robustness, use a standard 2nd order loop filter:*
            *   $H(z) = \frac{K_p z + (K_i - K_p)}{z^2 - 2z + 1}$
            *   Implement as:
                ```python
                # State: phi (phase), err_prev, err_prev2
                # err = pilot_signal * sin(phi)  # Phase detector
                # err_filt = K_p * err + (K_i - K_p) * err_prev - K_i * err_prev2
                # phi += err_filt
                ```
    *   **State:** `phi_pilot` (float), `err_prev` (float), `err_prev2` (float).
5.  **38 kHz Subcarrier Regeneration:**
    *   Square the locked 19 kHz signal: $\sin^2(\theta) = \frac{1}{2}(1 - \cos(2\theta))$.
    *   This generates a 38 kHz carrier.
    *   **State:** None (derived from `phi_pilot`).
6.  **L-R Extraction:**
    *   Multiply `fm_out` (which contains the 38 kHz DSB-SC) with the regenerated 38 kHz carrier.
    *   Low-pass filter at 15 kHz to extract L-R.
    *   `b_lr = firwin(51, 15e3/1e6, window='hamming')`.
    *   **State:** `zi_lr` (50 real).
7.  **Matrix Recovery:**
    *   $L = \frac{1}{2}(M + (L-R))$
    *   $R = \frac{1}{2}(M - (L-R))$
    *   Where $M$ is the mono audio (from step 3 of WFM Mono, but without de-emphasis yet? No, standard practice: De-emphasize M and L-R separately or after matrix? Usually, de-emphasis is applied to the final L and R).
    *   **Correction:** Apply de-emphasis to $M$ and $(L-R)$ before matrix, or apply to $L$ and $R$ after. Standard is to de-emphasize the final L and R.

**State Vector for Stereo:**
*   `zi_ch`, `x_prev`, `zi_audio` (from Mono)
*   `zi_pilot` (100 real)
*   `phi_pilot`, `err_prev`, `err_prev2` (PLL state)
*   `zi_lr` (50 real)
*   `zi_deemph_L`, `zi_deemph_R` (1 real each)

---

### 3. RDS (57 kHz, 3x Pilot)

**Parameters:**
*   Carrier: 57 kHz.
*   Modulation: BPSK, 1187.5 bps.
*   Coding: Differential Manchester.
*   Block: 26 bits.

**Processing Chain:**

1.  **Pilot Extraction:** Reuse the 19 kHz pilot signal from Stereo.
2.  **57 kHz Regeneration:**
    *   Triple the phase: $\phi_{57} = 3 \times \phi_{19}$.
    *   Generate $\cos(3\phi_{19})$ and $\sin(3\phi_{19})$.
3.  **RDS Demodulation:**
    *   Multiply `fm_out` with $\cos(\phi_{57})$ and $\sin(\phi_{57})$.
    *   Low-pass filter at 1 kHz (since symbol rate is ~1.2 kbps).
    *   `b_rds = firwin(201, 1e3/1e6, window='hamming')` (Long filter for sharp cutoff).
    *   **State:** `zi_rds_i`, `zi_rds_q` (200 real each).
4.  **Symbol Detection:**
    *   Sample at 1187.5 Hz. Since $f_s = 2$ Msps, the sample interval is $2e6 / 1187.5 \approx 1684.21$ samples.
    *   **State:** `rds_sample_counter` (int), `rds_phase_acc` (float).
    *   Use a phase accumulator to sample the filtered I/Q at the correct instants.
5.  **Differential Manchester Decoding:**
    *   Each bit is 2 symbols.
    *   Bit 0: Transition in middle of bit period.
    *   Bit 1: No transition.
    *   **State:** `prev_symbol` (int).
6.  **26-bit Block Structure:**
    *   4 groups of 6 bits.
    *   Group 1: Offset Word 1 (0xAAAA or 0x5555).
    *   Group 2: Data 1 (PI code, etc.).
    *   Group 3: Data 2 (PS name, etc.).
    *   Group 4: Offset Word 2 (0xAAAA or 0x5555).
    *   **State:** `rds_bit_buffer` (list of 26 bits), `rds_group_count` (int).

**State Vector for RDS:**
*   `phi_pilot` (from Stereo)
*   `zi_rds_i`, `zi_rds_q` (200 real each)
*   `rds_sample_counter`, `rds_phase_acc`
*   `prev_symbol`
*   `rds_bit_buffer`, `rds_group_count`

---

### 4. NFM (Narrowband FM)

**Parameters:**
*   Channel: 12.5 kHz or 25 kHz.
*   Deviation: 5 kHz.
*   Audio: 3 kHz.
*   Squelch: Noise in 3-4 kHz band.

**Processing Chain:**

1.  **Channel Filter:**
    *   Cutoff: 6.25 kHz (for 12.5 kHz channel) or 12.5 kHz (for 25 kHz).
    *   `b_nfm = firwin(51, 6.25e3/1e6, window='hamming')`.
    *   **State:** `zi_nfm` (50 complex).
2.  **FM Demodulation:** Same as WFM.
3.  **Audio Filter:**
    *   Cutoff: 3 kHz.
    *   `b_nfm_audio = firwin(51, 3e3/1e6, window='hamming')`.
    *   **State:** `zi_nfm_audio` (50 real).
4.  **Squelch:**
    *   Bandpass filter 3-4 kHz on the *demodulated* signal (before audio LPF).
    *   `b_squelch = firwin(101, [3e3, 4e3]/1e6, window='hamming')`.
    *   **State:** `zi_squelch` (100 real).
    *   Calculate RMS of `squelch_out`. If RMS < threshold, mute audio.
    *   **State:** `squelch_rms` (float, use exponential moving average).

**State Vector for NFM:**
*   `zi_nfm` (50 complex)
*   `x_prev` (1 complex)
*   `zi_nfm_audio` (50 real)
*   `zi_squelch` (100 real)
*   `squelch_rms` (float)

---

### 5. AM (Envelope & Synchronous)

**Parameters:**
*   Carrier: $f_c$.
*   Modulation: DSB-FC (AM) or DSB-SC (SSB/DSB).

**Processing Chain:**

1.  **Channel Filter:**
    *   Cutoff: 5 kHz (typical AM audio).
    *   `b_am = firwin(51, 5e3/1e6, window='hamming')`.
    *   **State:** `zi_am` (50 complex).
2.  **Envelope Detection (Simple):**
    *   $y = \sqrt{I^2 + Q^2}$.
    *   Subtract DC offset (mean).
    *   **State:** `am_dc_offset` (float, EMA).
3.  **Synchronous AM (Costas Loop):**
    *   For DSB-SC or weak carrier AM.
    *   **Costas Loop Structure:**
        *   Multiply input $x[n]$ with $\cos(\phi)$ and $\sin(\phi)$.
        *   Low-pass filter I and Q.
        *   Phase Error: $e = I \sin(\phi) - Q \cos(\phi)$.
        *   Loop Filter: 2nd order (same as Stereo PLL).
        *   Update $\phi$.
    *   **State:** `phi_am` (float), `err_prev`, `err_prev2`, `zi_am_i`, `zi_am_q` (50 real each).

**State Vector for AM:**
*   `zi_am` (50 complex)
*   `am_dc_offset` (float)
*   `phi_am`, `err_prev`, `err_prev2` (Costas state)
*   `zi_am_i`, `zi_am_q` (50 real each)

---

### 6. SSB (USB/LSB) via Weaver Method

**Parameters:**
*   Audio: 3 kHz.
*   Carrier: $f_c$.
*   Shift: $f_c$ for USB, $-f_c$ for LSB.

**Weaver Method Structure:**

1.  **Split Signal:**
    *   $x_I = x$
    *   $x_Q = \text{Hilbert}(x)$
2.  **Modulate:**
    *   $y_I = x_I \cos(\phi) + x_Q \sin(\phi)$
    *   $y_Q = -x_I \sin(\phi) + x_Q \cos(\phi)$
    *   Where $\phi = 2\pi f_c t$.
3.  **Combine:**
    *   $y = y_I + j y_Q$.
4.  **Frequency Shift:**
    *   For USB: Shift by $+f_c$.
    *   For LSB: Shift by $-f_c$.
    *   **State:** `phi_ssb` (float), `hilbert_state` (for Hilbert transform).

**Hilbert Transform Stateful Implementation:**
*   Use a FIR Hilbert transformer.
*   `b_hilb = firwin(101, 0.5, window='hamming')` (Approximate).
*   Better: Use `scipy.signal.hilbert` on the whole block? No, must be stateful.
*   Use a FIR filter with coefficients for a 90-degree phase shift.
*   **State:** `zi_hilb` (100 complex).

**State Vector for SSB:**
*   `zi_hilb` (100 complex)
*   `phi_ssb` (float)
*   `zi_ssb_i`, `zi_ssb_q` (if further filtering is applied)

---

### Critical: Stateful Decimation & Complex `lfilter`

**Why Filtering Before Decimation?**
If you decimate first, you alias high-frequency noise into the baseband. The anti-alias filter must remove frequencies above $f_s / (2M)$ *before* the sample rate is reduced.

**How to Use `lfilter` with `zi` for Complex Signals:**

1.  **Initialization:**
    ```python
    # For a complex signal, zi must be complex
    zi = np.zeros(len(b) - 1, dtype=complex)
    ```
2.  **Processing:**
    ```python
    y, zi_new = lfilter(b, [1.0], x_complex, zi=zi)
    ```
3.  **Decimation:**
    After filtering, decimate by taking every $M$-th sample:
    ```python
    y_decimated = y[::M]
    ```
    **Crucial:** The `zi_new` from the filter is the state for the *next* block of input samples at the original rate. You do **not** decimate the `zi`. The `zi` represents the last $N-1$ samples of the *filtered* signal at the original rate. When you process the next block, you feed it into the same filter with `zi_new`. The decimation is just a selection of output samples.

**Polyphase FIR for Efficiency (Optional but Recommended):**
For large decimation factors, use `scipy.signal.upfirdn` or implement a polyphase structure. However, for this spec, the simple `lfilter` + decimation is sufficient and easier to manage state for.

### Summary of State Vectors

| Mode | State Variables |
| :--- | :--- |
| **WFM Mono** | `zi_ch` (100c), `x_prev` (1c), `zi_audio` (50r), `zi_deemph` (1r) |
| **WFM Stereo** | All Mono + `zi_pilot` (100r), `phi_pilot` (f), `err_prev` (f), `err_prev2` (f), `zi_lr` (50r), `zi_deemph_L` (1r), `zi_deemph_R` (1r) |
| **RDS** | `phi_pilot` (f), `zi_rds_i` (200r), `zi_rds_q` (200r), `rds_sample_counter` (i), `rds_phase_acc` (f), `prev_symbol` (i), `rds_bit_buffer` (list), `rds_group_count` (i) |
| **NFM** | `zi_nfm` (50c), `x_prev` (1c), `zi_nfm_audio` (50r), `zi_squelch` (100r), `squelch_rms` (f) |
| **AM** | `zi_am` (50c), `am_dc_offset` (f), `phi_am` (f), `err_prev` (f), `err_prev2` (f), `zi_am_i` (50r), `zi_am_q` (50r) |
| **SSB** | `zi_hilb` (100c), `phi_ssb` (f) |

This architecture ensures that all filters and PLLs maintain their state across block boundaries, preventing clicks and discontinuities.