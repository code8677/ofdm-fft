# Performance, Accuracy, and FPGA Synthesis Analysis

All numerical results in this document come directly from actual tool runs in this repository. Tool roles are explicitly separated:
- **Functional & Cycle-Count Metrics**: Icarus Verilog 14.0 (`vvp`) simulation against bit-exact Python golden vectors.
- **Mathematical Accuracy & OFDM Link Metrics**: Python / NumPy / SciPy (`results/accuracy/verification_summary.json`).
- **Xilinx Artix-7 (`xc7`) Resource Estimates**: Yosys 0.72 `synth_xilinx -family xc7` post-synthesis mapping (`results/synthesis/*_xilinx.log`). *(Xilinx Vivado is not installed in this environment; these are post-synthesis estimates, not Vivado post-implementation results.)*
- **Post-Place-and-Route Timing & Fmax**: Yosys 0.72 `synth_ecp5` + `nextpnr-ecp5` targeting Lattice ECP5-85F (`CABGA381`, `--out-of-context`, 50 MHz constraint) (`results/synthesis/*_ecp5_pnr.log`).

---

## 1. RTL Verification Summary (Icarus Verilog 14.0)

Every testbench configuration passed with **0 errors** and **0 bit mismatches** against the Python fixed-point reference:

| Testbench / Config | Checks | Status | Notes |
| --- | :---: | :---: | :--- |
| `tb_complex_multiplier` (16-bit) | 208 vectors | PASS | Both 4-mult and 3-mult Gauss bit-exact, stalls + corner cases |
| `tb_butterfly` (16-bit) | 105 vectors | PASS | Scaled (`÷2`) & unscaled, convergent tie rounding + saturation |
| `tb_fft_64` (`Q1.15`, 4-mult, natural) | 7 tests | PASS | Latency `143` cyc, streaming `64` cyc/frame (`1.00` sample/clk) |
| `tb_fft_64` (`Q1.15`, 3-mult Gauss) | 7 tests | PASS | Bit-exact match with 4-mult and Python golden |
| `tb_fft_64` (`Q1.15`, `BIT_REV_OUT=1`) | 1 frame | PASS | Measured core latency = **`78` clock cycles**, 0 errors |
| `tb_ifft_64` (`Q1.15`, natural) | 3 tests | PASS | DC→Impulse, Single-bin `k=7`, OFDM QPSK frame bit-exact |
| `tb_fft_ifft_top` (`Q1.15`) | Mixed + Recon | PASS | Back-to-back `FFT→IFFT→FFT→IFFT` + backpressure + `IFFT(FFT(x))` |
| `tb_fft_64` (`Q1.23`, 4-mult, natural) | 7 tests | PASS | Bit-exact 24-bit Q1.23 verification |
| `tb_ifft_64` (`Q1.23`, natural) | 3 tests | PASS | Bit-exact 24-bit Q1.23 verification |
| `tb_fft_ifft_top` (`Q1.23`) | Mixed + Recon | PASS | Bit-exact 24-bit mixed-mode + `IFFT(FFT(x))` |

---

## 2. RTL Output Accuracy vs. NumPy Float64 Reference

| Test Case | Q1.15 Mismatches vs Golden | Q1.15 SQNR (dB) | Q1.15 EVM (%) | Q1.15 Max Err | Q1.23 Mismatches vs Golden | Q1.23 SQNR (dB) | Q1.23 EVM (%) | Q1.23 Max Err |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `fft_impulse` | 0 | `inf` | `0.0000` | `0.000e+00` | 0 | `inf` | `0.0000` | `0.000e+00` |
| `fft_constant` | 0 | `inf` | `0.0000` | `0.000e+00` | 0 | `inf` | `0.0000` | `0.000e+00` |
| `fft_sinusoid` (`k=7`) | 0 | `93.01` | `0.0022` | `8.209e-06` | 0 | `140.50` | `0.0000` | `2.221e-08` |
| `fft_random` | 0 | `66.56` | `0.0470` | `3.921e-05` | 0 | `114.41` | `0.0002` | `1.778e-07` |
| `ifft_dc` | 0 | `inf` | `0.0000` | `0.000e+00` | 0 | `inf` | `0.0000` | `0.000e+00` |
| `ifft_tone` (`k=7`) | 0 | `57.12` | `0.1393` | `2.182e-05` | 0 | `102.51` | `0.0007` | `9.298e-08` |
| `ifft_ofdm` (802.11a) | 0 | `73.10` | `0.0221` | `3.793e-05` | 0 | `121.02` | `0.0001` | `1.810e-07` |
| `IFFT(FFT(x))` recon | — | `54.68` | `0.1846` | `16 LSB` | — | `102.40` | `0.0008` | `13 LSB` |

*(For `fft_*`, RTL outputs `FFT(x) / 64`, so accuracy is measured against `np.fft.fft(x) / 64`. For `ifft_*`, accuracy is measured directly against `np.fft.ifft(x)`.)*

---

## 3. Fixed-Point Design Ablation Experiments (100 Random Frames)

### Precision: 16-bit Q1.15 vs. 24-bit Q1.23 (`SCALE_SCHED = 6'b111111`)

| Format | SQNR (dB) | EVM (%) | RMSE | Overflows |
| --- | :---: | :---: | :---: | :---: |
| 16-bit Q1.15 | **65.96** | 0.05033 | `2.041e-05` | 0 |
| 24-bit Q1.23 | **114.21** | 0.00019 | `7.897e-08` | 0 |

Delta: **`+48.25 dB` SQNR**, closely matching the theoretical `8 × 6.02 = 48.16 dB` dynamic-range gain.

### Rounding Mode (16-bit Q1.15)

| Mode | SQNR (dB) | Mean Bias (Re) | Mean Bias (Im) |
| --- | :---: | :---: | :---: |
| Truncation | 60.92 | `-1.836e-05` | `-1.873e-05` |
| Round-half-up | 62.65 | `+1.488e-05` | `+1.510e-05` |
| **Round-half-to-even (RTL Default)** | **65.96** | **`-1.113e-07`** | **`-2.066e-07`** |

Convergent rounding improves SQNR by **`+5.04 dB`** over truncation and removes DC bias by two orders of magnitude!

### Saturation vs. Wraparound (16-bit Q1.15, High-Amp 0.9)

| Mode | SQNR (dB) | EVM (%) | Overflow Events |
| --- | :---: | :---: | :---: |
| **Saturation (RTL Default)** | **45.51** | **0.530%** | 9 |
| Wraparound | 16.81 | 14.440% | 9 |

Saturation prevents a **`28.70 dB`** SQNR collapse caused by MSB wraparound glitches.

### Scaling Strategies (16-bit Q1.15, Low-Amp 0.008)

| Schedule | Total Gain | SQNR (dB) | EVM (%) | Overflows |
| --- | :---: | :---: | :---: | :---: |
| Full (`6'b111111`) | `1/64` | 32.07 | 2.4908% | 0 |
| Half (`6'b101010`) | `1/8` | 46.18 | 0.4909% | 0 |
| Unscaled (`6'b000000`) | `1` | **52.89** | **0.2267%** | 0 |

---

## 4. End-to-End OFDM Performance (IEEE 802.11a-Style, CP = 16)

- AWGN sweep (0 to 14 dB, 200 symbols = 19,200 bits/SNR point): Both **16-bit Q1.15** and **24-bit Q1.23** end-to-end links overlap the floating-point and theoretical QPSK AWGN BER curves (`results/plots/ofdm_ber_vs_snr.png`).
- **4-tap multipath channel** (`h = [0.8, 0.35-0.2j, -0.18+0.15j, 0.08+0.06j]`, SNR = 20 dB, Q1.15):
  - Without equalization: `BER = 0.02222`
  - With 1-tap zero-forcing frequency-domain equalizer: **`BER = 0.00000`**

---

## 5. FPGA Synthesis & Place-and-Route Comparison

### Xilinx Artix-7 (`xc7`) Post-Synthesis Estimates (Yosys 0.72 `synth_xilinx`)

| Configuration | LUTs (incl. INV) | Flip-Flops (`FDRE`) | DSP48E1 | `CARRY4` | BRAM | LUTRAM |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `fft_64`: 16-bit, 4-mult, natural order | 5,354 | 7,208 | **16** | 357 | 0 | 0 |
| `fft_64`: 16-bit, 3-mult Gauss, natural order | 5,358 | 7,212 | **12 (-25%)** | 357 | 0 | 0 |
| `fft_64`: 16-bit, 4-mult, bit-reversed out | **2,931 (-45%)** | **3,059 (-58%)** | 16 | 355 | 0 | 0 |
| `fft_64`: 16-bit, 4-mult, unscaled (`6'b000000`) | 5,330 | 7,208 | 16 | **237 (-34%)** | 0 | 0 |
| `fft_64`: 24-bit, 4-mult, natural order | 7,845 (+47%) | 11,100 (+54%) | **32 (2×)** | 539 | 0 | 0 |
| `fft_ifft_top`: 16-bit, 4-mult, natural order | 5,492 (+2.6%) | 7,229 (+0.3%) | 16 (+0) | 372 | 0 | 0 |

### Lattice ECP5-85F (`CABGA381`) Post-P&R Timing & Utilization (`nextpnr-ecp5`)

| Configuration | `TRELLIS_COMB` | `TRELLIS_FF` | `MULT18X18D` | `DP16KD` | Fmax (MHz) | Crit. Path (ns) | 50 MHz Check | Streaming Throughput |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 16-bit, 4-mult, natural | 8,214 | 7,880 | 16 | 0 | **71.53** | **13.980** | PASS | **71.53 MSPS** (1.12 MFrames/s) |
| 16-bit, 3-mult Gauss, natural | 8,426 | 7,772 | **12** | 0 | 66.12 | 15.124 | PASS | 66.12 MSPS (1.03 MFrames/s) |
| 16-bit, 4-mult, bit-reversed | **4,534** | **3,731** | 16 | 0 | 70.86 | 14.112 | PASS | 70.86 MSPS (1.11 MFrames/s) |
| 24-bit, 4-mult, natural | 12,935 | 11,652 | **64** | 0 | 40.85 | 24.480 | FAIL | 40.85 MSPS (0.64 MFrames/s) |

*(Note: ECP5 `MULT18X18D` is 18×18, so a 24×24 multiply needs 4 slices each = 64 total, whereas Xilinx DSP48E1 is 25×18 and uses only 2 slices each = 32 total.)*

---

## 6. Key Engineering Takeaways & Identified Optimizations

1. **Pipelined SDF vs. Single-Butterfly Iterative Reference (Analytical)**:
   - Pipelined SDF sustains **1 sample/clock (64 cycles/frame)** after pipeline fill — **3× higher frame throughput** than an ideal 1-butterfly iterative FFT (`192` butterfly cycles/frame, assuming 1 butterfly/cycle).
2. **Gauss 3-Mult Trade-off**:
   - Saves **4 DSP slices (-25%)** for virtually identical LUT/FF count (`+4 LUTs, +4 FFs`), but lowers Fmax by **7.6%** (`71.53 → 66.12 MHz`) because the critical path now runs through the pre-adder into `MULT18X18D`.
3. **Why BRAM/LUTRAM = 0 (Actionable Next Optimization)**:
   - Both `delay_line.v` and `bit_reverse_reorder.v` reset every memory element in a `for` loop on synchronous `rst`. That forces register arrays (`FDRE`), inflating `bit_reverse_reorder` to **2,423 LUTs and 4,149 FFs** (45% of LUTs / 58% of FFs). Removing reset on the data array (resetting only pointers and valid flags) enables **LUTRAM/BRAM inference**, dramatically reducing area.
4. **Critical Path Insight (Actionable Speedup)**:
   - In 4-mult configurations, `nextpnr-ecp5` reports the critical path through Stage 0's combinational butterfly into the overflow shadow delay (`gen_stage[0].u_stage.u_ovf_delay`). Pipelining the overflow flag or registering Stage 0's butterfly before `u_ovf_delay` would push Fmax substantially higher.
