# 64-Point Pipelined OFDM FFT/IFFT Accelerator

A modular, synthesizable, bit-exact verified **64-point Radix-2 DIF Single-path Delay Feedback (SDF) pipelined FFT/IFFT accelerator** in Verilog-2005, integrated with a complete **64-subcarrier QPSK OFDM baseband system** (IEEE 802.11a-style allocation, Cyclic Prefix `CP=16`, AWGN/multipath channel, and one-tap equalizer) in Python.

---

## Key Highlights

- **Streaming Throughput**: **1 complex sample/clock** (1 64-point frame every **64 cycles**) after pipeline fill — verified in Icarus Verilog simulation.
- **Measured Latency**: **78 cycles** (bit-reversed core, `BIT_REV_OUT=1`) and **143 cycles** (natural-order output with double-buffered ping-pong reorder, `BIT_REV_OUT=0`).
- **Bit-Exact Verification**: **0 bit mismatches** across all **9 RTL testbench configurations** (16-bit Q1.15, 16-bit 3-mult Gauss, 24-bit Q1.23, FFT, IFFT, dynamic mixed-mode `FFT→IFFT→FFT→IFFT`, bubbles, backpressure, and mid-frame reset recovery).
- **Minimal Hardware Footprint**: Only **6 butterflies**, **63 complex delay words**, **4 non-trivial complex multipliers** (Stage 4 uses exact `±j` rotation; Stage 5 is unity passthrough), and **32-entry twiddle ROM**.
- **Real Open-Source FPGA Synthesis & P&R**: Xilinx Artix-7 (`xc7`) post-synthesis estimates via Yosys 0.72 and Lattice ECP5-85F post-P&R timing (`71.53 MHz` Fmax, `13.98 ns` critical path) via `nextpnr-ecp5`.

---

## System & RTL Architecture

```text
OFDM Transmitter (Python)               Hardware Accelerator (Verilog RTL)                OFDM Receiver (Python)
Random Bits -> QPSK -> Subcarriers ---> [ in_conj | S0(L=32) -> S1(L=16) -> S2(L=8)  ---> CP Remove -> FFT -> 1-Tap EQ
(802.11a: 48 data, 4 pilot, 12 null)    |         | S3(L=4)  -> S4(L=2,±j) -> S5(L=1)|    QPSK Demap -> Recovered Bits
                                        |         | -> Ping-Pong Bit-Rev -> out_conj ]
```

Detailed theory, derivations, stage schedules, and fixed-point proofs live in:
- [docs/system_architecture.md](docs/system_architecture.md)
- [docs/fft_theory.md](docs/fft_theory.md)
- [docs/sdf_architecture.md](docs/sdf_architecture.md)
- [docs/fixed_point_design.md](docs/fixed_point_design.md)
- [docs/performance_analysis.md](docs/performance_analysis.md)

---

## Repository Structure

```text
ofdm-fft-accelerator/
├── README.md
├── docs/                  # Architecture, FFT math, SDF schedule, fixed-point & synthesis docs
├── python/                # Reference FFT/IFFT, bit-exact fixed-point model, twiddle gen, OFDM, plots
├── rtl/                   # 13 modular Verilog-2005 files (fxp_*, complex_*, butterfly, sdf_stage, fft/ifft/top)
├── testbench/             # 5 self-checking testbenches (unit + FFT + IFFT + mixed-mode top)
├── coefficients/          # Auto-generated Q1.15 & Q1.23 .mem twiddle ROMs + CSV audit table
├── simulation/            # Generated input/output vectors, VCD waveforms, compiled .vvp builds
├── scripts/               # Reproducible verification, simulation, and synthesis scripts
└── results/               # Accuracy JSON, synthesis logs/JSON, and 8 Matplotlib PNG plots
```

---

## Quick Start (Reproducible Commands)

Requirements: Python 3 (`numpy`, `scipy`, `matplotlib`) and OSS CAD Suite (`iverilog`, `vvp`, `yosys`, `nextpnr-ecp5`, optional `gtkwave`).

```bash
# 1. Generate twiddle factor ROMs (Q1.15 & Q1.23) + audit table
python python/twiddle_generator.py

# 2. Generate RTL stimulus & golden fixed-point vectors
python python/verification.py generate

# 3. Compile & run all 9 self-checking RTL testbench configurations
python scripts/run_verification.py

# 4. Run RTL-vs-Python error analysis, ablations & OFDM BER simulation
python python/verification.py analyze

# 5. Run Yosys (Xilinx xc7) + nextpnr-ecp5 synthesis & P&R benchmarks
python scripts/run_synthesis.py

# 6. Generate all 8 publication-quality plots from measured outputs
python python/performance_plots.py
```

On Linux/macOS/WSL/Git Bash, `bash scripts/run_simulation.sh` runs steps 1–4 and 6 end-to-end.

To inspect waveforms visually in GTKWave:
```bash
gtkwave simulation/waveforms/tb_fft_64.vcd
gtkwave simulation/waveforms/tb_fft_ifft_top.vcd
```

---

## Verification & Synthesis Results

### RTL vs. NumPy Reference (0 Bit Mismatches vs. Python Golden)

| Test Case | Q1.15 SQNR (dB) | Q1.15 EVM (%) | Q1.23 SQNR (dB) | Q1.23 EVM (%) |
| --- | :---: | :---: | :---: | :---: |
| Impulse (`x[0]=0.5`) | `inf` | `0.0000` | `inf` | `0.0000` |
| Constant DC (`x[n]=0.5`) | `inf` | `0.0000` | `inf` | `0.0000` |
| Complex Tone (`k=7`) | `93.01` | `0.0022` | `140.50` | `0.0000` |
| Random Complex | `66.56` | `0.0470` | `114.41` | `0.0002` |
| IFFT OFDM QPSK | `73.10` | `0.0221` | `121.02` | `0.0001` |
| `IFFT(FFT(x))` Recon | `54.68` | `0.1846` | `102.40` | `0.0008` |

### Fixed-Point Ablation Highlights (100 Random Frames, Q1.15)

- **Convergent rounding vs. truncation**: `65.96 dB` vs. `60.92 dB` (**`+5.04 dB`**, near-zero DC bias `-1.11e-7`).
- **Saturation vs. wraparound (high-amp `0.9`, 9 overflows)**: `45.51 dB` (`0.53%` EVM) vs. `16.81 dB` (`14.44%` EVM) — **`+28.70 dB` protection**.
- **OFDM 4-tap multipath (`CP=16`, SNR = 20 dB)**: `BER` drops from `0.02222` (unequalized) to **`0.00000`** with 1-tap zero-forcing equalization.

### FPGA Synthesis & P&R Summary

| Design Variant | Xilinx `xc7` LUTs* | FFs* | DSP48E1* | ECP5-85F Fmax** | Throughput** |
| --- | :---: | :---: | :---: | :---: | :---: |
| `fft_64` 16-bit, 4-mult, natural | 5,354 | 7,208 | 16 | **71.53 MHz** | **71.53 MSPS** (1.12 MFrames/s) |
| `fft_64` 16-bit, 3-mult Gauss, natural | 5,358 | 7,212 | **12 (-25%)** | 66.12 MHz | 66.12 MSPS (1.03 MFrames/s) |
| `fft_64` 16-bit, 4-mult, bit-reversed | **2,931 (-45%)** | **3,059 (-58%)** | 16 | 70.86 MHz | 70.86 MSPS (1.11 MFrames/s) |
| `fft_64` 24-bit, 4-mult, natural | 7,845 | 11,100 | 32 | 40.85 MHz† | 40.85 MSPS (0.64 MFrames/s) |
| `fft_ifft_top` 16-bit, 4-mult, natural | 5,492 | 7,229 | 16 | — | — |

*\*Post-synthesis estimates from Yosys 0.72 `synth_xilinx -family xc7` (Vivado not installed).*
*\*\*Post-P&R timing from `nextpnr-ecp5` on Lattice ECP5-85F (`CABGA381`, `--out-of-context`, 50 MHz target).*
*†Failed 50 MHz target (`40.85 MHz < 50 MHz`) due to cascaded 24×24 DSP/carry paths.*

---

## Plots

### FFT Magnitude Spectra vs. NumPy Reference
![FFT Magnitude Spectra](results/plots/fft_magnitude_spectrum.png)

### Fixed-Point Design Ablations (100 Random Frames)
![Precision, Rounding, Saturation, and Scaling Ablations](results/plots/precision_and_rounding_ablation.png)

### OFDM BER & EVM vs. SNR (IEEE 802.11a-Style, CP = 16)
![OFDM BER vs SNR](results/plots/ofdm_ber_vs_snr.png)

### Multipath Channel Equalization Constellation (Q1.15, SNR = 20 dB)
![OFDM Multipath Constellation](results/plots/ofdm_multipath_constellation.png)

### FPGA Resource Utilization (Yosys `xc7` Post-Synthesis Estimates)
![Hardware Resource Comparison](results/plots/hardware_resources_comparison.png)

### Post-P&R Timing & Streaming Throughput (Lattice ECP5-85F)
![Latency and Throughput Comparison](results/plots/latency_throughput_comparison.png)

Additional figures in `results/plots/`:
- `fft_input_vs_output.png` — Single-bin sinusoid input vs. RTL FFT peak
- `float_vs_fixed_error.png` — Float64 vs. Q1.15 vs. Q1.23 and log-scale quantization error

---

## Limitations & Future Improvements

1. **Vivado Implementation**: Open-source Yosys + `nextpnr-ecp5` were used because Xilinx Vivado is not installed; porting to Vivado with `.xdc` constraints will provide true Artix-7/Zynq post-route timing and power reports.
2. **BRAM / LUTRAM Inference**: Removing synchronous reset loops from the memory arrays in `delay_line.v` and `bit_reverse_reorder.v` will let synthesis infer distributed RAM/BRAM instead of flip-flops, significantly lowering area.
3. **Critical Path Pipelining**: Registering Stage 0's butterfly output before `u_ovf_delay` removes the current ECP5 critical path.
4. **Full RTL OFDM Baseband**: Extending RTL to include QPSK mapper/demapper, CP inserter/remover, and 1-tap equalizer for a fully hardware-accelerated transceiver.
5. **Runtime Block Floating-Point (BFP)**: Adding adaptive per-frame exponent scaling to combine 16-bit hardware cost with wider dynamic range.
