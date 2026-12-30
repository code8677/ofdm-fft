"""
Generate publication-quality Matplotlib figures strictly from REAL simulation,
verification, ablation, OFDM, and FPGA synthesis/P&R result files.

Outputs (saved under results/plots/):
  1. fft_input_vs_output.png
  2. fft_magnitude_spectrum.png
  3. float_vs_fixed_error.png
  4. precision_and_rounding_ablation.png
  5. ofdm_ber_vs_snr.png
  6. ofdm_multipath_constellation.png
  7. hardware_resources_comparison.png   (generated when synthesis_summary.json exists)
  8. latency_throughput_comparison.png   (generated when synthesis_summary.json exists)
"""

from __future__ import annotations

import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from fixed_point_model import q_to_float, read_hex_vectors

ROOT = Path(__file__).resolve().parent.parent
IN_DIR = ROOT / "simulation" / "input_vectors"
OUT_DIR = ROOT / "simulation" / "output_vectors"
ACC_DIR = ROOT / "results" / "accuracy"
SYN_DIR = ROOT / "results" / "synthesis"
PLOT_DIR = ROOT / "results" / "plots"

plt.rcParams.update({
    "figure.dpi": 140,
    "font.size": 10,
    "axes.grid": True,
    "grid.alpha": 0.3,
    "axes.spines.top": False,
    "axes.spines.right": False,
})


def plot_fft_input_vs_output() -> None:
    xr, xi = read_hex_vectors(IN_DIR / "fft_sinusoid_q15.mem", 16)
    yr, yi = read_hex_vectors(OUT_DIR / "fft_sinusoid_q15.mem", 16)
    x = q_to_float(xr, xi, 16)
    y = q_to_float(yr, yi, 16)
    idx = np.arange(64)

    fig, axes = plt.subplots(2, 1, figsize=(9.5, 6.2))
    axes[0].plot(idx, np.real(x), "-o", ms=3.5, lw=1.4, label="Real I[n]", color="#1f77b4")
    axes[0].plot(idx, np.imag(x), "--s", ms=3.0, lw=1.2, label="Imag Q[n]", color="#ff7f0e")
    axes[0].set_title("Test 3: Single-Bin Complex Sinusoid Input (k0 = 7, A = 0.5, Q1.15)")
    axes[0].set_xlabel("Time Sample Index n")
    axes[0].set_ylabel("Amplitude")
    axes[0].legend(loc="upper right")

    axes[1].stem(idx, np.abs(y) * 64.0, linefmt="#2ca02c", markerfmt="o", basefmt="gray")
    axes[1].set_title("RTL 64-Point SDF FFT Output Magnitude (scaled ×64 back to DFT units)")
    axes[1].set_xlabel("Frequency Bin Index k")
    axes[1].set_ylabel("|X[k]|")
    axes[1].annotate(f"Peak at bin k={int(np.argmax(np.abs(y)))}\n|X[7]| = {np.max(np.abs(y))*64:.4f}",
                     xy=(7, np.max(np.abs(y))*64), xytext=(15, 25),
                     arrowprops=dict(arrowstyle="->", color="#2ca02c"))

    fig.tight_layout()
    fig.savefig(PLOT_DIR / "fft_input_vs_output.png")
    plt.close(fig)


def plot_fft_magnitude_spectrum() -> None:
    cases = [
        ("fft_impulse", "Test 1: Impulse x[0]=0.5"),
        ("fft_constant", "Test 2: Constant DC x[n]=0.5"),
        ("fft_sinusoid", "Test 3: Complex Tone k0=7"),
        ("fft_random", "Test 4: Random Complex Input"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.8))
    idx = np.arange(64)
    colors = ["#1f77b4", "#ff7f0e", "#2ca02c", "#9467bd"]

    for ax, (cname, title), col in zip(axes.flat, cases, colors):
        yr, yi = read_hex_vectors(OUT_DIR / f"{cname}_q15.mem", 16)
        y_rtl = q_to_float(yr, yi, 16) * 64.0
        xr, xi = read_hex_vectors(IN_DIR / f"{cname}_q15.mem", 16)
        y_np = np.fft.fft(q_to_float(xr, xi, 16))
        ax.stem(idx, np.abs(y_rtl), linefmt=col, markerfmt="o", basefmt="gray", label="RTL Q1.15")
        ax.plot(idx, np.abs(y_np), "k.", ms=3.0, alpha=0.65, label="NumPy Float64")
        ax.set_title(title)
        ax.set_xlabel("FFT Bin k")
        ax.set_ylabel("|X[k]| (×64)")
        ax.legend(fontsize=8, loc="upper right")

    fig.suptitle("RTL 64-Point SDF FFT Magnitude Spectra vs NumPy Reference", fontweight="bold")
    fig.tight_layout()
    fig.savefig(PLOT_DIR / "fft_magnitude_spectrum.png")
    plt.close(fig)


def plot_float_vs_fixed_error() -> None:
    xr16, xi16 = read_hex_vectors(IN_DIR / "fft_random_q15.mem", 16)
    yr16, yi16 = read_hex_vectors(OUT_DIR / "fft_random_q15.mem", 16)
    xr24, xi24 = read_hex_vectors(IN_DIR / "fft_random_q23.mem", 24)
    yr24, yi24 = read_hex_vectors(OUT_DIR / "fft_random_q23.mem", 24)

    ref16 = np.fft.fft(q_to_float(xr16, xi16, 16)) / 64.0
    rtl16 = q_to_float(yr16, yi16, 16)
    ref24 = np.fft.fft(q_to_float(xr24, xi24, 24)) / 64.0
    rtl24 = q_to_float(yr24, yi24, 24)

    err16 = np.abs(rtl16 - ref16)
    err24 = np.abs(rtl24 - ref24)
    idx = np.arange(64)

    fig, axes = plt.subplots(2, 1, figsize=(10, 6.5))
    axes[0].plot(idx, np.real(ref16), "k-", lw=1.6, label="Float64 Reference (Re)")
    axes[0].plot(idx, np.real(rtl16), "o", ms=4.0, alpha=0.8, color="#1f77b4", label="RTL 16-bit Q1.15 (Re)")
    axes[0].plot(idx, np.real(rtl24), "x", ms=4.5, alpha=0.8, color="#d62728", label="RTL 24-bit Q1.23 (Re)")
    axes[0].set_title("Random Complex Frame: Floating-Point vs RTL Fixed-Point Output (1/64 scaled)")
    axes[0].set_xlabel("FFT Bin k")
    axes[0].set_ylabel("Real Component")
    axes[0].legend(fontsize=8.5)

    axes[1].semilogy(idx, np.maximum(err16, 1e-10), "-o", ms=3.5, lw=1.2,
                     color="#1f77b4", label=f"16-bit Q1.15 |err| (max={np.max(err16):.2e})")
    axes[1].semilogy(idx, np.maximum(err24, 1e-10), "-s", ms=3.0, lw=1.2,
                     color="#d62728", label=f"24-bit Q1.23 |err| (max={np.max(err24):.2e})")
    axes[1].set_title("Per-Bin Complex Quantization Error Magnitude (Log Scale)")
    axes[1].set_xlabel("FFT Bin k")
    axes[1].set_ylabel("|X_rtl[k] - X_float[k]|")
    axes[1].legend(fontsize=8.5)

    fig.tight_layout()
    fig.savefig(PLOT_DIR / "float_vs_fixed_error.png")
    plt.close(fig)


def plot_ablations(summary: dict) -> None:
    ab = summary["ablations"]
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7.6))

    # 1. Precision: 16 vs 24 bit
    p_labels = ["16-bit\nQ1.15", "24-bit\nQ1.23"]
    p_sqnr = [
        ab["precision_16_vs_24"]["16bit_Q1_15_scaled_1_64"]["sqnr_db"],
        ab["precision_16_vs_24"]["24bit_Q1_23_scaled_1_64"]["sqnr_db"],
    ]
    bars = axes[0, 0].bar(p_labels, p_sqnr, color=["#1f77b4", "#2ca02c"], width=0.55)
    axes[0, 0].bar_label(bars, fmt="%.1f dB", padding=3)
    axes[0, 0].set_title("Precision Comparison (100 frames, 1/64 scaled)")
    axes[0, 0].set_ylabel("SQNR (dB)")
    axes[0, 0].set_ylim(0, max(p_sqnr) * 1.2)

    # 2. Rounding modes
    r_labels = ["Truncation", "Half-Up", "Half-to-Even\n(RTL Default)"]
    r_sqnr = [
        ab["rounding_modes_16bit"]["truncation"]["sqnr_db"],
        ab["rounding_modes_16bit"]["round_half_up"]["sqnr_db"],
        ab["rounding_modes_16bit"]["round_half_to_even"]["sqnr_db"],
    ]
    bars = axes[0, 1].bar(r_labels, r_sqnr, color=["#7f7f7f", "#ff7f0e", "#1f77b4"], width=0.58)
    axes[0, 1].bar_label(bars, fmt="%.2f dB", padding=3)
    axes[0, 1].set_title("Rounding Mode SQNR (16-bit Q1.15, 100 frames)")
    axes[0, 1].set_ylabel("SQNR (dB)")
    axes[0, 1].set_ylim(0, max(r_sqnr) * 1.22)

    # 3. Saturation vs Wraparound (EVM %)
    sw_labels = ["Saturation\n(RTL Default)", "Wraparound\n(Unsafe)"]
    sw_evm = [
        ab["saturation_vs_wraparound_16bit_high_amp"]["saturation"]["evm_rms_pct"],
        ab["saturation_vs_wraparound_16bit_high_amp"]["wraparound"]["evm_rms_pct"],
    ]
    sw_sqnr = [
        ab["saturation_vs_wraparound_16bit_high_amp"]["saturation"]["sqnr_db"],
        ab["saturation_vs_wraparound_16bit_high_amp"]["wraparound"]["sqnr_db"],
    ]
    bars = axes[1, 0].bar(sw_labels, sw_sqnr, color=["#2ca02c", "#d62728"], width=0.55)
    axes[1, 0].bar_label(bars, labels=[f"{s:.1f} dB\n(EVM {e:.2f}%)" for s, e in zip(sw_sqnr, sw_evm)], padding=3)
    axes[1, 0].set_title("Saturation vs Wraparound (High-Amp 0.9, 9 overflows)")
    axes[1, 0].set_ylabel("SQNR (dB)")
    axes[1, 0].set_ylim(0, max(sw_sqnr) * 1.32)

    # 4. Scaling strategies (low amplitude 0.008)
    sc_labels = ["Full 1/64\n(6'b111111)", "Half 1/8\n(6'b101010)", "Unscaled\n(6'b000000)"]
    sc_sqnr = [
        ab["scaling_strategies_16bit_low_amp"]["full_1_64_111111"]["sqnr_db"],
        ab["scaling_strategies_16bit_low_amp"]["half_1_8_101010"]["sqnr_db"],
        ab["scaling_strategies_16bit_low_amp"]["unscaled_000000"]["sqnr_db"],
    ]
    bars = axes[1, 1].bar(sc_labels, sc_sqnr, color=["#9467bd", "#17becf", "#2ca02c"], width=0.58)
    axes[1, 1].bar_label(bars, fmt="%.1f dB", padding=3)
    axes[1, 1].set_title("Scaling Strategy SQNR (16-bit, Low-Amp Input)")
    axes[1, 1].set_ylabel("SQNR (dB)")
    axes[1, 1].set_ylim(0, max(sc_sqnr) * 1.22)

    fig.suptitle("Fixed-Point Design Ablation Experiments (100 Random 64-pt Frames)", fontweight="bold")
    fig.tight_layout()
    fig.savefig(PLOT_DIR / "precision_and_rounding_ablation.png")
    plt.close(fig)


def plot_ofdm(summary: dict) -> None:
    ofdm = summary["ofdm"]
    snr = np.array(ofdm["snr_db"])

    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.8))
    floor = 1e-5
    axes[0].semilogy(snr, np.maximum(ofdm["ber_theory_qpsk"], floor), "k--", lw=1.6, label="Theoretical QPSK AWGN")
    axes[0].semilogy(snr, np.maximum(ofdm["ber_float"], floor), "o-", ms=5, lw=1.4, label="Float64 OFDM")
    axes[0].semilogy(snr, np.maximum(ofdm["ber_q15_e2e"], floor), "s-", ms=4.5, lw=1.2, label="Fixed-Point 16-bit Q1.15 E2E")
    axes[0].semilogy(snr, np.maximum(ofdm["ber_q23_e2e"], floor), "^:", ms=4.5, lw=1.3, label="Fixed-Point 24-bit Q1.23 E2E")
    axes[0].set_title("64-Subcarrier OFDM (802.11a-style, CP=16) BER vs SNR")
    axes[0].set_xlabel("Time-Domain Channel SNR (dB)")
    axes[0].set_ylabel("Bit Error Rate (BER, floored at 1e-5)")
    axes[0].legend(fontsize=8)

    axes[1].plot(snr, ofdm["evm_float_db"], "o-", ms=5, lw=1.4, label="Float64")
    axes[1].plot(snr, ofdm["evm_q15_db"], "s-", ms=4.5, lw=1.2, label="16-bit Q1.15 E2E")
    axes[1].plot(snr, ofdm["evm_q23_db"], "^:", ms=4.5, lw=1.3, label="24-bit Q1.23 E2E")
    axes[1].set_title("Equalized Data-Subcarrier EVM vs SNR")
    axes[1].set_xlabel("Time-Domain Channel SNR (dB)")
    axes[1].set_ylabel("RMS EVM (dB)")
    axes[1].legend(fontsize=8.5)

    fig.tight_layout()
    fig.savefig(PLOT_DIR / "ofdm_ber_vs_snr.png")
    plt.close(fig)

    # Multipath constellation before/after 1-tap equalizer
    npz_path = ACC_DIR / "ofdm_multipath_constellations.npz"
    if npz_path.exists():
        data = np.load(npz_path)
        mp = ofdm["multipath_demo"]
        fig, axes = plt.subplots(1, 2, figsize=(10.2, 4.6))
        axes[0].scatter(np.real(data["no_eq"]), np.imag(data["no_eq"]), s=8, alpha=0.45, color="#d62728")
        axes[0].scatter(np.real(data["ideal"][:40]), np.imag(data["ideal"][:40]), s=60, marker="x", color="black", label="Ideal QPSK")
        axes[0].set_title(f"Before 1-Tap EQ (Multipath, SNR=20 dB)\nBER = {mp['ber_no_eq']:.5f}")
        axes[0].set_xlabel("In-Phase (I)")
        axes[0].set_ylabel("Quadrature (Q)")
        axes[0].axis("equal")
        axes[0].legend(fontsize=8)

        axes[1].scatter(np.real(data["with_eq"]), np.imag(data["with_eq"]), s=8, alpha=0.45, color="#2ca02c")
        axes[1].scatter(np.real(data["ideal"][:40]), np.imag(data["ideal"][:40]), s=60, marker="x", color="black", label="Ideal QPSK")
        axes[1].set_title(f"After 1-Tap Zero-Forcing EQ (Q1.15)\nBER = {mp['ber_with_1tap_eq']:.5f}")
        axes[1].set_xlabel("In-Phase (I)")
        axes[1].set_ylabel("Quadrature (Q)")
        axes[1].axis("equal")
        axes[1].legend(fontsize=8)

        fig.suptitle("4-Tap Multipath Channel Equalization with CP=16 (64-pt Q1.15 OFDM)", fontweight="bold")
        fig.tight_layout()
        fig.savefig(PLOT_DIR / "ofdm_multipath_constellation.png")
        plt.close(fig)


def plot_synthesis() -> None:
    syn_path = SYN_DIR / "synthesis_summary.json"
    if not syn_path.exists():
        print("Skipping synthesis plots (synthesis_summary.json not found yet).")
        return

    syn = json.loads(syn_path.read_text(encoding="utf-8"))
    xil = syn["xilinx_xc7_yosys"]
    order = [
        ("fft64_16b_4mult_nat", "16b 4-mult\nNatural"),
        ("fft64_16b_gauss_nat", "16b Gauss\nNatural"),
        ("fft64_16b_4mult_bitrev", "16b 4-mult\nBit-Rev"),
        ("fft64_24b_4mult_nat", "24b 4-mult\nNatural"),
        ("fft_ifft_top_16b_4mult_nat", "Top FFT/IFFT\n16b Natural"),
    ]
    labels = [lbl for k, lbl in order if k in xil]
    luts = [xil[k]["luts"] for k, _ in order if k in xil]
    ffs = [xil[k]["ffs"] for k, _ in order if k in xil]
    dsps = [xil[k]["dsp48e1"] for k, _ in order if k in xil]

    x = np.arange(len(labels))
    fig, axes = plt.subplots(1, 3, figsize=(13.2, 4.5))
    b1 = axes[0].bar(x, luts, color="#1f77b4", width=0.6)
    axes[0].bar_label(b1, padding=2, fontsize=8.5)
    axes[0].set_xticks(x); axes[0].set_xticklabels(labels, fontsize=8.2)
    axes[0].set_title("LUTs (LUT1–LUT6)")
    axes[0].set_ylabel("Count")
    axes[0].set_ylim(0, max(luts) * 1.18)

    b2 = axes[1].bar(x, ffs, color="#ff7f0e", width=0.6)
    axes[1].bar_label(b2, padding=2, fontsize=8.5)
    axes[1].set_xticks(x); axes[1].set_xticklabels(labels, fontsize=8.2)
    axes[1].set_title("Flip-Flops (FD*)")
    axes[1].set_ylim(0, max(ffs) * 1.18)

    b3 = axes[2].bar(x, dsps, color="#2ca02c", width=0.6)
    axes[2].bar_label(b3, padding=2, fontsize=8.5)
    axes[2].set_xticks(x); axes[2].set_xticklabels(labels, fontsize=8.2)
    axes[2].set_title("DSP48E1 Slices")
    axes[2].set_ylim(0, max(max(dsps), 1) * 1.25)

    fig.suptitle("Xilinx Artix-7 Resource Estimates (Yosys 0.72 synth_xilinx -family xc7, Post-Synthesis)", fontweight="bold")
    fig.tight_layout()
    fig.savefig(PLOT_DIR / "hardware_resources_comparison.png")
    plt.close(fig)

    # Latency & Throughput comparison (ECP5 post-P&R Fmax + simulated cycle counts)
    ecp = syn.get("ecp5_nextpnr", {})
    e_order = [
        ("fft64_16b_4mult_nat", "16b 4-mult\nNatural\n(143 cyc lat)"),
        ("fft64_16b_gauss_nat", "16b Gauss\nNatural\n(143 cyc lat)"),
        ("fft64_16b_4mult_bitrev", "16b 4-mult\nBit-Rev\n(78 cyc lat)"),
        ("fft64_24b_4mult_nat", "24b 4-mult\nNatural\n(143 cyc lat)"),
    ]
    e_labels = [lbl for k, lbl in e_order if k in ecp and ecp[k].get("fmax_mhz")]
    fmax = [ecp[k]["fmax_mhz"] for k, _ in e_order if k in ecp and ecp[k].get("fmax_mhz")]
    mframes = [ecp[k]["throughput_mframes_s"] for k, _ in e_order if k in ecp and ecp[k].get("fmax_mhz")]

    if e_labels:
        ex = np.arange(len(e_labels))
        fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.6))
        bf = axes[0].bar(ex, fmax, color="#9467bd", width=0.58)
        axes[0].bar_label(bf, fmt="%.1f MHz", padding=3)
        axes[0].set_xticks(ex); axes[0].set_xticklabels(e_labels, fontsize=8.5)
        axes[0].set_title("Achieved Fmax (ECP5-85F Post-P&R, nextpnr-ecp5)")
        axes[0].set_ylabel("Fmax (MHz) = Throughput (MSPS)")
        axes[0].set_ylim(0, max(fmax) * 1.22)

        # Compare against analytical single-butterfly iterative reference (192 cycles/frame at same Fmax)
        iter_mframes = [f / 192.0 for f in fmax]
        w = 0.35
        bp1 = axes[1].bar(ex - w / 2, mframes, width=w, color="#2ca02c", label="Pipelined SDF (64 cyc/frame)")
        bp2 = axes[1].bar(ex + w / 2, iter_mframes, width=w, color="#7f7f7f", label="Iterative 1-BF ref (192 cyc/frame)")
        axes[1].bar_label(bp1, fmt="%.2f", padding=2, fontsize=8)
        axes[1].bar_label(bp2, fmt="%.2f", padding=2, fontsize=8)
        axes[1].set_xticks(ex); axes[1].set_xticklabels(e_labels, fontsize=8.5)
        axes[1].set_title("Frame Throughput: Pipelined SDF vs Analytical 1-BF Ref")
        axes[1].set_ylabel("Million 64-pt FFT Frames / sec")
        axes[1].set_ylim(0, max(mframes) * 1.25)
        axes[1].legend(fontsize=8)

        fig.suptitle("Post-P&R Timing and Streaming Throughput (Lattice ECP5-85F, Out-of-Context)", fontweight="bold")
        fig.tight_layout()
        fig.savefig(PLOT_DIR / "latency_throughput_comparison.png")
        plt.close(fig)


def main() -> None:
    PLOT_DIR.mkdir(parents=True, exist_ok=True)
    summary = json.loads((ACC_DIR / "verification_summary.json").read_text(encoding="utf-8"))
    plot_fft_input_vs_output()
    plot_fft_magnitude_spectrum()
    plot_float_vs_fixed_error()
    plot_ablations(summary)
    plot_ofdm(summary)
    plot_synthesis()
    produced = sorted(p.name for p in PLOT_DIR.glob("*.png"))
    print(f"Generated {len(produced)} plots in {PLOT_DIR}:")
    for name in produced:
        print(f"  - {name}")


if __name__ == "__main__":
    main()
