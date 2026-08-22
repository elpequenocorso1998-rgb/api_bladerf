This architecture is fundamentally broken for the target use case. You are trying to run a real-time, high-throughput DSP pipeline in Python using a blocking, single-threaded acquisition model. At 20-40 Msps, this will not just be "slow"; it will fail catastrophically with buffer overruns, data loss, and complete system lockups within seconds of operation.

Here is the specific breakdown of what breaks and how to fix it.

### 1. Throughput Ceiling and GIL Breakage

**The Reality:**
At 40 Msps (complex IQ, 16-bit), the data rate is:
$$40 \times 10^6 \text{ samples/s} \times 4 \text{ bytes/sample} = 160 \text{ MB/s}$$

**Where it breaks:**
1.  **GIL Serialization:** Your `rx_worker` thread holds the GIL while executing `sync_rx` (C extension, releases GIL briefly) but then immediately enters Python code for RSSI, FFT, and demod. The `threading.RLock` global state protection means that if *any* other thread (scanner, tx, or even Flask-SocketIO handling a websocket message) acquires the lock, your `rx_worker` blocks. If it blocks for >0.4ms (the time to fill a 16k buffer at 40Msps), the BladeRF hardware buffer overruns.
2.  **Python Loop Overhead:** Even if you use NumPy, the overhead of calling `np.fft.fft` on a 1024-point array is ~5-10µs. But you are doing this *after* a blocking `sync_rx`. The `sync_rx` call itself has significant Python-C boundary overhead.
3.  **Quantitative Failure Point:**
    *   BladeRF `sync_rx` with `num_transfers=8` and `buffer_size=16384` means the hardware can hold $8 \times 16384 = 131,072$ samples.
    *   At 40 Msps, this is $131,072 / 40,000,000 = 3.28$ ms of buffer headroom.
    *   Your Python thread must process 16,384 samples (0.41 ms of data) in <0.41 ms to keep up.
    *   A 1024-point FFT in NumPy takes ~5µs. RSSI calculation (mean square) takes ~2µs. FM demod (phase diff) takes ~2µs. Total compute: ~10µs.
    *   **However**, the `sync_rx` call itself, including context switches, GIL acquisition, and memory copying from C to Python, typically takes 50-200µs depending on system load.
    *   **The Killer:** The `threading.RLock`. If the `scanner_worker` or a Flask request handler holds the lock for even 1ms, your `rx_worker` misses 2-3 buffer deadlines. The BladeRF driver will report `BLADERF_ERR_TIMEOUT` or drop packets. You will see gaps in your data stream.

**Conclusion:** You cannot do inline demodulation in the same thread as acquisition at 40 Msps. The GIL and Python overhead make this impossible.

### 2. Buffer Configuration at 40 Msps

**Current:** `buffer_size=16384`, `num_buffers=16`, `num_transfers=8`.

**Problem:**
*   `num_transfers=8` is the number of DMA descriptors in flight. This is too low for high throughput. It limits the effective DMA queue depth.
*   `buffer_size=16384` is 64KB. At 40 Msps, this is 0.41 ms of data. This is too small to absorb jitter.

**Recommended Configuration:**
*   **`buffer_size`:** 65536 (256KB). This gives you 1.64 ms of data per buffer. Larger buffers reduce the frequency of `sync_rx` calls, lowering Python overhead.
*   **`num_transfers`:** 32 or 64. This increases the DMA queue depth, allowing the hardware to keep filling buffers while the CPU is processing. This is critical for USB3 stability.
*   **`num_buffers`:** 16-32. This is the number of user-space buffers. With `num_transfers=32`, you need at least 16 buffers to allow double-buffering and avoid stalls.

**USB3 Relationship:**
*   USB3 has a maximum packet size of 16KB (for bulk transfers, it's actually larger, but the effective throughput is limited by the host controller).
*   Larger `buffer_size` means fewer, larger USB transfers. This reduces the overhead of USB control messages and improves throughput.
*   **Latency:** Increasing `buffer_size` increases latency. 65536 samples at 40 Msps is 1.64 ms. This is acceptable for most analysis. If you need <1ms latency, use 32768 samples (0.82 ms).

**Why:**
*   At 40 Msps, you need to minimize the number of `sync_rx` calls per second.
*   Current: 16384 samples / 0.41 ms = 2.43 million calls/sec? No, 40e6 / 16384 = 2441 calls/sec.
*   New: 40e6 / 65536 = 610 calls/sec.
*   Reducing calls from 2441/sec to 610/sec reduces Python overhead by 4x.

### 3. Inline Demodulation is Fatal

**Why it's fatal:**
*   **Coupling:** Acquisition and processing are coupled. If processing is slow (e.g., a GC pause, a lock contention, a slow FFT), acquisition stalls.
*   **No Backpressure:** There is no mechanism to drop data if the consumer is slow. The hardware buffer overruns.
*   **GIL Contention:** The demodulation code holds the GIL, blocking other threads.

**Correct Architecture:**
1.  **Acquisition Thread:** Runs `sync_rx` in a tight loop. It does *nothing* but copy data into a pre-allocated ring buffer. It releases the GIL during `sync_rx`.
2.  **Ring Buffer:** A lock-free or mutex-protected ring buffer of IQ samples. Size: 100-500 ms of data (4-20 MB).
3.  **Processing Thread(s):** One or more threads that read from the ring buffer. They can drop data if they fall behind (drop policy: discard oldest).
4.  **Decoupling:** The acquisition thread never blocks on processing. The processing thread never blocks acquisition.

**Drop Policy:**
*   If the processing thread is slower than the acquisition rate, it should discard the oldest data in the ring buffer. This ensures the most recent data is always available.
*   Implement this by maintaining a `read_index` and `write_index`. If `write_index - read_index > max_size`, advance `read_index` to `write_index - max_size`.

### 4. Websocket FFT Saturation

**Problem:**
*   At 40 Msps, if you emit a 1024-point FFT every 0.41 ms, that's 2441 FFTs/sec.
*   Each FFT is 1024 complex floats = 8KB.
*   Total data rate: 2441 * 8KB = 19.5 MB/s.
*   This will saturate the browser's JavaScript engine and the websocket connection.

**Strategy:**
1.  **Decimation:** Do not emit every FFT. Emit every 10th or 100th FFT.
2.  **Throttling:** Limit the websocket emission rate to 10-50 Hz.
3.  **Downsampling:** Instead of a 1024-point FFT, use a 256-point FFT. This reduces data size by 4x.
4.  **Binary Protocol:** Use binary websocket messages instead of JSON. JSON overhead is significant.
5.  **Client-Side Aggregation:** Let the browser aggregate multiple FFTs and display a waterfall or spectrum.

**Recommended:**
*   Emit a 256-point FFT every 10 ms (100 Hz).
*   Data rate: 100 * 256 * 8 bytes = 204 KB/s. This is manageable.

### 5. Snapshot/Capture-to-Buffer Mode

**Design:**
1.  **Capture Mode:** When the user requests an analysis (e.g., LTE cell search), the system enters "capture mode."
2.  **Buffer Allocation:** Allocate a contiguous buffer of N ms of IQ data (e.g., 100 ms = 4 MB at 40 Msps).
3.  **Acquisition:** The acquisition thread writes into this buffer. If the buffer is full, it wraps around or stops (depending on requirements).
4.  **Analysis Thread:** A separate thread reads from this buffer and performs the analysis. It does not block acquisition.
5.  **Streaming Continuation:** During capture, streaming can continue to the ring buffer for real-time display, or it can be paused if the analysis requires exclusive access.

**Implementation:**
*   Use a `CaptureBuffer` class with a `start_capture(duration_ms)` method.
*   The acquisition thread checks if a capture is active. If so, it writes to the capture buffer *and* the ring buffer (or just the capture buffer, depending on requirements).
*   The analysis thread waits for the capture to complete, then processes the buffer.

### 6. NumPy Performance Advice

**Avoiding Copies:**
*   Use `np.frombuffer` with `dtype=np.complex64` or `np.int16` to avoid copying data from the C buffer.
*   Preallocate arrays: Do not create new arrays in the loop. Reuse the same array.
*   In-place operations: Use `np.fft.fft(x, out=x)` if possible.

**`np.frombuffer` vs Preallocated:**
*   `np.frombuffer` is fast but creates a new view each time. If you are calling it in a tight loop, the overhead of creating the view can be significant.
*   **Better:** Use a preallocated `np.ndarray` and use `np.copyto` or direct memory access if possible. However, `sync_rx` returns a Python buffer, so you must copy it into a NumPy array.
*   **Optimization:** Use `memoryview` to avoid copying if possible. But `sync_rx` returns a `bytes` object, so you must copy.

**`scipy.signal.lfilter` vs FFT-based Filtering:**
*   `lfilter` is O(N*M) where N is the signal length and M is the filter length.
*   FFT-based filtering (overlap-save) is O(N log N + M log M).
*   **Crossover Point:** For filter lengths M > 100, FFT-based filtering is faster. For M < 100, `lfilter` is faster due to lower overhead.
*   **At 40 Msps:** If you are filtering with a long FIR filter (e.g., 1024 taps), use FFT-based filtering. If you are using a short filter (e.g., 10 taps), use `lfilter`.

**Specific Advice:**
*   Use `np.fft.rfft` for real signals, `np.fft.fft` for complex.
*   Use `np.fft.irfft` for inverse FFT.
*   Precompute the FFT of the filter kernel.
*   Use `np.multiply` for point-wise multiplication in the frequency domain.

### Summary of Changes

1.  **Decouple Acquisition and Processing:** Use a ring buffer.
2.  **Increase Buffer Size:** `buffer_size=65536`, `num_transfers=32`.
3.  **Remove Global Lock:** Use lock-free ring buffer or fine-grained locks.
4.  **Throttle Websocket:** Emit 10-50 Hz, use binary protocol.
5.  **Implement Capture Mode:** For heavy analysis.
6.  **Optimize NumPy:** Preallocate, use in-place ops, choose filtering method based on filter length.

This architecture will allow you to handle 40 Msps reliably. The current design will not.