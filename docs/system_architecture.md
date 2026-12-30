# System Architecture: 64-Point Pipelined OFDM FFT/IFFT Accelerator

## 1. Overview

This project implements a modular, synthesizable, simulation-verified **64-point Radix-2 Single-path Delay Feedback (SDF) pipelined FFT/IFFT accelerator** in Verilog, embedded within an end-to-end **64-subcarrier OFDM baseband reference system** written in Python.

The architecture follows an industry-standard hardware/software co-design partition:
- **RTL Hardware Domain (`rtl/`)**: Fixed-point streaming 64-point FFT, IFFT, and unified top-level accelerator (`fft_ifft_top.v`) with configurable precision (`16-bit Q1.15` default, `24-bit Q1.23` / wider comparison), configurable per-stage scaling, overflow detection, natural-order bit-reversal reordering, synchronous reset, and streaming `valid`/`ready` flow control.
- **Python Golden Reference Domain (`python/`)**: Floating-point FFT/IFFT reference, bit-exact fixed-point emulator matching RTL arithmetic cycle-for-cycle and bit-for-bit, automatic twiddle ROM generator, QPSK OFDM transmitter/receiver with Cyclic Prefix (`CP = 16`), AWGN and optional multipath channel with one-tap frequency-domain equalization, verification harness, and plotting scripts.

---

## 2. End-to-End OFDM Baseband System

```mermaid
flowchart LR
    subgraph TX["OFDM Transmitter (Python)"]
        B["Random Bits"] --> M["QPSK Mapper"]
        M --> SC["Subcarrier Allocation (64 bins)"]
        SC --> IFFT["64-pt IFFT (RTL / Golden)"]
        IFFT --> CP["Insert CP (16 samples -> 80 total)"]
    end

    subgraph CH["Channel (Python)"]
        CP --> AWGN["AWGN / Multipath Channel"]
    end

    subgraph RX["OFDM Receiver (Python + RTL)"]
        AWGN --> RCP["Remove CP (80 -> 64 samples)"]
        RCP --> FFT["64-pt FFT (RTL / Golden)"]
        FFT --> EQ["1-Tap Freq-Domain Equalizer"]
        EQ --> DM["QPSK Demapper"]
        DM --> RB["Recovered Bits / BER"]
    end
```

### Subcarrier Allocation Modes

Two configurable subcarrier mapping schemes are supported in Python (`python/ofdm_transmitter.py`):

1. **Full-Data QPSK Mode (`mode="full"`)**:
   - All 64 subcarriers carry independent QPSK data symbols (`128` raw bits per OFDM symbol).
   - Useful for verifying pure FFT/IFFT loading and theoretical AWGN BER curves without pilot overhead.

2. **IEEE 802.11a-Style Mode (`mode="80211a"`)**:
   - Follows the classic 64-subcarrier FFT bin layout (centered using `fftshift` convention so DC is at bin `0`):
     - **48 Data subcarriers** (`96` bits/symbol): logical indices `[-26..-22, -20..-8, -6..-1, 1..6, 8..20, 22..26]`, mapped via `fft_bin = idx % 64` to `[38..42, 44..56, 58..63, 1..6, 8..20, 22..26]`.
     - **4 Pilot subcarriers**: logical indices `[-21, -7, +7, +21]`, mapped to FFT bins `[43, 57, 7, 21]`, carrying known BPSK pilots `[+1, +1, +1, -1]` (matching 802.11a polarity basis).
     - **12 Null subcarriers**:
       - DC null: logical `0` -> FFT bin `0` (1 subcarrier).
       - Guard bands: logical `[-32..-27]` (bins `32..37`, 6 subcarriers) and `[+27..+31]` (bins `27..31`, 5 subcarriers).
     - Total: `48 + 4 + 12 = 64` subcarriers.

### Cyclic Prefix (CP)

- FFT symbol duration: `N = 64` samples.
- Cyclic Prefix length: `N_cp = 16` samples (`N/4`, mirroring IEEE 802.11a's 16/64 ratio).
- Transmitted OFDM symbol: `[x[48], x[49], ..., x[63], x[0], x[1], ..., x[63]]` (`80` complex samples).
- Why CP works: It turns linear convolution with a multipath channel of length `L_h <= N_cp + 1` into **circular convolution**, so after discarding the first 16 samples at the receiver, the 64-point FFT diagonalizes the channel into 64 independent scalar multiplications `Y[k] = H[k] * X[k] + W[k]`. A **one-tap equalizer** `X_hat[k] = Y[k] / H[k]` then cancels multipath ISI completely.

---

## 3. RTL Hardware Architecture (`fft_ifft_top.v`)

```mermaid
flowchart LR
    IN["in_re/im, in_valid, in_ready"] --> MODE["Optional Input Conjugation (IFFT: im = -im)"]
    MODE --> S0["Stage 0: SDF L=32 (W_64^k)"]
    S0 --> S1["Stage 1: SDF L=16 (W_32^k)"]
    S1 --> S2["Stage 2: SDF L=8 (W_16^k)"]
    S2 --> S3["Stage 3: SDF L=4 (W_8^k)"]
    S3 --> S4["Stage 4: SDF L=2 (trivial +/-j)"]
    S4 --> S5["Stage 5: SDF L=1 (no mult)"]
    S5 --> BR["Ping-Pong Bit-Reversal Reorder (opt.)"]
    BR --> OUTC["Optional Output Conjugation (IFFT: im = -im)"]
    OUTC --> OUT["out_re/im, out_valid, out_ready, overflow"]
```

### Interface Specification

| Signal | Direction | Width | Description |
| --- | --- | --- | --- |
| `clk` | Input | 1 | System clock (rising edge) |
| `rst` | Input | 1 | Active-high synchronous reset |
| `inverse` | Input | 1 | `0` = FFT, `1` = IFFT (conjugation property; sample at idle/frame start) |
| `in_re`, `in_im` | Input | `DATA_W` signed | Complex input sample (Q1.15 when `DATA_W=16`, Q1.23 when `DATA_W=24`) |
| `in_valid` | Input | 1 | Input sample valid handshake |
| `in_ready` | Output | 1 | Core ready to accept input sample (backpressure propagation) |
| `out_re`, `out_im` | Output | `DATA_W` signed | Complex output sample |
| `out_valid` | Output | 1 | Output sample valid handshake |
| `out_ready` | Input | 1 | Downstream ready handshake |
| `out_frame_start` | Output | 1 | High on sample `0` of each 64-sample output frame |
| `out_frame_last` | Output | 1 | High on sample `63` of each 64-sample output frame |
| `overflow` | Output | 1 | High if any stage/arithmetic unit saturated on the current cycle |

### Key Design Decisions and Trade-offs

| Decision | Chosen Option | Alternative | Rationale |
| --- | --- | --- | --- |
| FFT Decomposition | Radix-2 DIF | Radix-2 DIT / Radix-4 | DIF places the twiddle multiplier *after* the butterfly/delay line with natural-order input; stage-wise schedules are simple and easy to verify. |
| Hardware Structure | Radix-2 SDF | MDC / Parallel / Iterative | SDF achieves 100% butterfly utilization? Actually 50% butterfly active time per stage (1 sample/clk continuous throughput) with **minimal memory** (`N-1 = 63` complex words) and only **4 non-trivial complex multipliers** for `N = 64`. |
| IFFT Implementation | Conjugation property: `conj(FFT(conj(X)))/64` | Signed twiddle negation inside stages | Reuses the exact same `fft_64` core with zero extra muxes in the critical path or twiddle ROM. Combined with 1-bit-per-stage scaling (`1/2^6 = 1/64`), IFFT normalization is built-in. |
| Complex Multiplier | Configurable 4-mult (default) or 3-mult Gauss | Shared single multiplier | 4-mult maps directly to 4 DSP48E1 slices with minimal pre-adder width/latency; 3-mult Gauss (`USE_GAUSS_MULT=1`) trades extra adders for 1 fewer DSP slice per stage and is benchmarked in synthesis. |
| Stage 4 Twiddle (`W_4`) | Exact trivial rotator (`1`, `-j`) | General ROM + multiplier | `W_4^0 = 1`, `W_4^1 = -j`: `(a+jb)*(-j) = b - ja`. Zero DSP slices, zero quantization error. |
| Stage 5 Twiddle (`W_2`) | Direct passthrough (`1`) | General ROM + multiplier | `W_2^0 = 1`: saves an entire complex multiplier and ROM lookup. |
| Output Ordering | Ping-pong double-buffered bit-reversal (optional bypass) | Raw bit-reversed output only | Delivers natural-order frames continuously at 1 sample/clock with zero inter-frame gap while keeping `BIT_REV_OUT=1` available for raw-output comparison. |
| Flow Control | FIFO delay lines + global stall enable (`en`) | Fixed free-running shift registers | Handles continuous streaming, single frames, inter-frame gaps, intra-frame `in_valid` bubbles, and downstream `out_ready` backpressure cleanly without sample loss or misalignment. |
