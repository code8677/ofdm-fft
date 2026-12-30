"""
Verification vector generator, RTL-vs-Python comparator, fixed-point ablation
experiments, and end-to-end 64-subcarrier QPSK OFDM evaluation.

Subcommands:
    python verification.py generate   # Create all RTL input/golden vectors
    python verification.py analyze    # Verify RTL outputs + run ablations & OFDM
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
import numpy as np
from scipy.special import erfc

from awgn_channel import add_awgn, apply_multipath_channel, channel_freq_response
from fft_reference import compute_metrics, fft_radix2_dif, ifft_via_conjugation
from fixed_point_model import (
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    ROUND_TRUNC,
    float_to_q,
    fxp_fft_64,
    fxp_ifft_64,
    q_to_float,
    read_hex_vectors,
    write_hex_vectors,
)
from ofdm_receiver import compute_ber, ofdm_receive
from ofdm_transmitter import allocate_subcarriers, ofdm_transmit, qpsk_modulate
from twiddle_generator import generate_twiddles

ROOT = Path(__file__).resolve().parent.parent
IN_DIR = ROOT / "simulation" / "input_vectors"
OUT_DIR = ROOT / "simulation" / "output_vectors"
ACC_DIR = ROOT / "results" / "accuracy"


def generate_vectors() -> None:
    """Generate test vectors & golden expected outputs for Q1.15 (16-bit) and Q1.23 (24-bit)."""
    generate_twiddles()
    IN_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ACC_DIR.mkdir(parents=True, exist_ok=True)

    n = 64
    rng = np.random.default_rng(2026)

    # Test 1: Impulse x[0] = 0.5 (clean exact power-of-2 value, zero saturation)
    x_imp = np.zeros(n, dtype=np.complex128)
    x_imp[0] = 0.5

    # Test 2: Constant DC signal x[n] = 0.5
    x_const = np.full(n, 0.5 + 0.0j, dtype=np.complex128)

    # Test 3: Single-bin complex sinusoid at k0 = 7, amplitude = 0.5
    nn = np.arange(n)
    x_sine = 0.5 * np.exp(1j * 2.0 * np.pi * 7 * nn / n)

    # Test 4: Random complex signal bounded inside radius 0.65 (safe across stages)
    x_rand = (rng.uniform(-0.45, 0.45, n) + 1j * rng.uniform(-0.45, 0.45, n))

    # Test 5: Reconstruction input (keep spectrum headroom so FFT * 64 does not clip!)
    X_recon_spec = np.zeros(n, dtype=np.complex128)
    qpsk_bins = rng.choice([-0.5, 0.5], 48) + 1j * rng.choice([-0.5, 0.5], 48)
    # Place energy across 48 bins then inverse-FFT so time-domain peak is realistic
    X_recon_spec[1:25] = qpsk_bins[:24]
    X_recon_spec[40:64] = qpsk_bins[24:]
    x_recon = ifft_via_conjugation(X_recon_spec)
    # Normalize so both time-domain |x| and frequency-domain |FFT(x)| stay <= 0.75
    # (prevents Q1.15 wraparound when testing scaled-FFT -> <<6 -> IFFT round-trip!)
    norm_factor = max(float(np.max(np.abs(x_recon))), float(np.max(np.abs(X_recon_spec))))
    x_recon = x_recon * (0.75 / norm_factor)

    # IFFT test vectors
    X_dc = np.full(n, 0.5 + 0.0j, dtype=np.complex128)
    X_tone = np.zeros(n, dtype=np.complex128)
    X_tone[7] = 0.5
    X_ofdm = allocate_subcarriers(
        qpsk_modulate(rng.integers(0, 2, size=96), amplitude=0.5),
        mode="80211a",
        pilot_amp=0.5,
    )

    # Streaming 4-frame FFT test
    strm_frames = [x_imp, x_const, x_sine, x_rand]
    # Mixed-mode 4-frame test: FFT, IFFT, FFT, IFFT
    mix_frames = [x_sine, X_ofdm, x_rand, X_tone]
    mix_modes = [0, 1, 0, 1]

    for width, tag in [(16, "q15"), (24, "q23")]:
        fft_cases = {
            "fft_impulse": x_imp,
            "fft_constant": x_const,
            "fft_sinusoid": x_sine,
            "fft_random": x_rand,
        }
        for cname, arr in fft_cases.items():
            xr, xi = float_to_q(arr, width)
            yr, yi = fxp_fft_64(xr, xi, data_w=width, tw_w=width, scale_sched=0b111111)
            write_hex_vectors(IN_DIR / f"{cname}_{tag}.mem", xr, xi, width)
            write_hex_vectors(IN_DIR / f"{cname}_exp_{tag}.mem", yr, yi, width)

        ifft_cases = {
            "ifft_dc": X_dc,
            "ifft_tone": X_tone,
            "ifft_ofdm": X_ofdm,
        }
        for cname, arr in ifft_cases.items():
            Xr, Xi = float_to_q(arr, width)
            yr, yi = fxp_ifft_64(Xr, Xi, data_w=width, tw_w=width, scale_sched=0b111111)
            write_hex_vectors(IN_DIR / f"{cname}_{tag}.mem", Xr, Xi, width)
            write_hex_vectors(IN_DIR / f"{cname}_exp_{tag}.mem", yr, yi, width)

        # Streaming 4-frame FFT
        sr_all, si_all, er_all, ei_all = [], [], [], []
        for arr in strm_frames:
            xr, xi = float_to_q(arr, width)
            yr, yi = fxp_fft_64(xr, xi, data_w=width, tw_w=width, scale_sched=0b111111)
            sr_all.append(xr); si_all.append(xi)
            er_all.append(yr); ei_all.append(yi)
        write_hex_vectors(IN_DIR / f"fft_stream4_{tag}.mem", np.concatenate(sr_all), np.concatenate(si_all), width)
        write_hex_vectors(IN_DIR / f"fft_stream4_exp_{tag}.mem", np.concatenate(er_all), np.concatenate(ei_all), width)

        # Mixed-mode 4-frame top test
        mr_all, mi_all, mer_all, mei_all = [], [], [], []
        for arr, mode in zip(mix_frames, mix_modes):
            xr, xi = float_to_q(arr, width)
            if mode == 0:
                yr, yi = fxp_fft_64(xr, xi, data_w=width, tw_w=width, scale_sched=0b111111)
            else:
                yr, yi = fxp_ifft_64(xr, xi, data_w=width, tw_w=width, scale_sched=0b111111)
            mr_all.append(xr); mi_all.append(xi)
            mer_all.append(yr); mei_all.append(yi)
        write_hex_vectors(IN_DIR / f"top_mixed4_{tag}.mem", np.concatenate(mr_all), np.concatenate(mi_all), width)
        write_hex_vectors(IN_DIR / f"top_mixed4_exp_{tag}.mem", np.concatenate(mer_all), np.concatenate(mei_all), width)

        # Reconstruction input
        rxr, rxi = float_to_q(x_recon, width)
        write_hex_vectors(IN_DIR / f"recon_x_{tag}.mem", rxr, rxi, width)

    print(f"Generated RTL stimulus and golden vectors in {IN_DIR}")


def run_rtl_comparison() -> dict:
    """Compare simulated RTL output files against Python golden and NumPy float references."""
    report = {}
    for width, tag in [(16, "q15"), (24, "q23")]:
        tag_res = {}
        for cname in ["fft_impulse", "fft_constant", "fft_sinusoid", "fft_random"]:
            in_path = IN_DIR / f"{cname}_{tag}.mem"
            exp_path = IN_DIR / f"{cname}_exp_{tag}.mem"
            rtl_path = OUT_DIR / f"{cname}_{tag}.mem"
            if not rtl_path.exists():
                continue

            xr, xi = read_hex_vectors(in_path, width)
            er, ei = read_hex_vectors(exp_path, width)
            gr, gi = read_hex_vectors(rtl_path, width)

            bit_exact_diffs = int(np.sum((gr != er) | (gi != ei)))
            x_f = q_to_float(xr, xi, width)
            rtl_f = q_to_float(gr, gi, width)
            np_ref_scaled = np.fft.fft(x_f) / 64.0
            metrics_vs_np = compute_metrics(np_ref_scaled, rtl_f)

            tag_res[cname] = {
                "rtl_vs_python_fxp_mismatches": bit_exact_diffs,
                "vs_numpy_scaled": metrics_vs_np,
            }

        for cname in ["ifft_dc", "ifft_tone", "ifft_ofdm"]:
            in_path = IN_DIR / f"{cname}_{tag}.mem"
            exp_path = IN_DIR / f"{cname}_exp_{tag}.mem"
            rtl_path = OUT_DIR / f"{cname}_{tag}.mem"
            if not rtl_path.exists():
                continue
            xr, xi = read_hex_vectors(in_path, width)
            er, ei = read_hex_vectors(exp_path, width)
            gr, gi = read_hex_vectors(rtl_path, width)
            bit_exact_diffs = int(np.sum((gr != er) | (gi != ei)))
            x_f = q_to_float(xr, xi, width)
            rtl_f = q_to_float(gr, gi, width)
            metrics_vs_np = compute_metrics(np.fft.ifft(x_f), rtl_f)
            tag_res[cname] = {
                "rtl_vs_python_fxp_mismatches": bit_exact_diffs,
                "vs_numpy": metrics_vs_np,
            }

        rec_in_path = IN_DIR / f"recon_x_{tag}.mem"
        rec_out_path = OUT_DIR / f"recon_out_{tag}.mem"
        if rec_in_path.exists() and rec_out_path.exists():
            orig_r, orig_i = read_hex_vectors(rec_in_path, width)
            got_r, got_i = read_hex_vectors(rec_out_path, width)
            tag_res["ifft_of_fft_reconstruction"] = compute_metrics(
                q_to_float(orig_r, orig_i, width),
                q_to_float(got_r, got_i, width),
            )
            tag_res["ifft_of_fft_reconstruction"]["max_lsb_err"] = int(
                np.max(np.maximum(np.abs(got_r - orig_r), np.abs(got_i - orig_i)))
            )

        report[tag] = tag_res
    return report


def run_ablation_experiments() -> dict:
    """Evaluate precision (16 vs 24 bit), rounding modes, saturation, and scaling strategies."""
    rng = np.random.default_rng(777)
    n_frames = 100
    n = 64

    # 100 random frames with amplitude bounded to 0.55 to avoid scaling overflow in baseline
    frames_mid = [(rng.uniform(-0.4, 0.4, n) + 1j * rng.uniform(-0.4, 0.4, n)) for _ in range(n_frames)]
    # 100 high-amplitude frames to test saturation vs wraparound & scaling strategies
    frames_high = [(rng.uniform(-0.9, 0.9, n) + 1j * rng.uniform(-0.9, 0.9, n)) for _ in range(n_frames)]
    # 100 low-amplitude frames (0.01 scale) to test unscaled vs half-scaled vs full-scaled
    frames_low = [0.02 * f for f in frames_mid]

    def eval_cfg(frames, data_w, tw_w, scale_sched, round_mode, sat_en):
        gain = 1.0 / (2 ** bin(scale_sched).count("1"))
        refs, tests = [], []
        ovf_total = 0
        for f in frames:
            xr, xi = float_to_q(f, data_w)
            yr, yi, st = fxp_fft_64(
                xr, xi, data_w=data_w, tw_w=tw_w,
                scale_sched=scale_sched, round_mode=round_mode,
                sat_en=sat_en, return_stats=True,
            )
            ovf_total += st["overflow_count"]
            refs.append(fft_radix2_dif(f) * gain)
            tests.append(q_to_float(yr, yi, data_w))
        ref_all = np.concatenate(refs)
        test_all = np.concatenate(tests)
        m = compute_metrics(ref_all, test_all)
        m["mean_bias_re"] = float(np.mean(np.real(test_all - ref_all)))
        m["mean_bias_im"] = float(np.mean(np.imag(test_all - ref_all)))
        m["overflow_events"] = ovf_total
        return m

    results = {
        "precision_16_vs_24": {
            "16bit_Q1_15_scaled_1_64": eval_cfg(frames_mid, 16, 16, 0b111111, ROUND_HALF_EVEN, True),
            "24bit_Q1_23_scaled_1_64": eval_cfg(frames_mid, 24, 24, 0b111111, ROUND_HALF_EVEN, True),
        },
        "rounding_modes_16bit": {
            "truncation": eval_cfg(frames_mid, 16, 16, 0b111111, ROUND_TRUNC, True),
            "round_half_up": eval_cfg(frames_mid, 16, 16, 0b111111, ROUND_HALF_UP, True),
            "round_half_to_even": eval_cfg(frames_mid, 16, 16, 0b111111, ROUND_HALF_EVEN, True),
        },
        "saturation_vs_wraparound_16bit_high_amp": {
            "saturation": eval_cfg(frames_high, 16, 16, 0b111111, ROUND_HALF_EVEN, True),
            "wraparound": eval_cfg(frames_high, 16, 16, 0b111111, ROUND_HALF_EVEN, False),
        },
        "scaling_strategies_16bit_low_amp": {
            "full_1_64_111111": eval_cfg(frames_low, 16, 16, 0b111111, ROUND_HALF_EVEN, True),
            "half_1_8_101010": eval_cfg(frames_low, 16, 16, 0b101010, ROUND_HALF_EVEN, True),
            "unscaled_000000": eval_cfg(frames_low, 16, 16, 0b000000, ROUND_HALF_EVEN, True),
        },
    }
    return results


def run_ofdm_evaluation() -> dict:
    """Run end-to-end 64-subcarrier QPSK OFDM BER vs SNR (AWGN + Multipath 1-tap EQ)."""
    snr_db_list = list(range(0, 15, 2))
    num_symbols = 200  # 200 * 96 = 19,200 bits/SNR in 802.11a mode
    cp_len = 16
    mode = "80211a"

    ber_theory = []
    ber_float = []
    ber_q15 = []
    ber_q23 = []
    evm_float_db = []
    evm_q15_db = []
    evm_q23_db = []

    for idx, snr_db in enumerate(snr_db_list):
        # For QPSK with Gray coding and CP overhead (80/64), Es/N0 on subcarriers:
        #   SNR_subcarrier = SNR_time * (N + CP) / N? Actually time-domain AWGN power
        #   spreads equally across all 64 FFT bins while signal energy lies in 52 active bins!
        #   Compute exact theoretical QPSK BER at the *data subcarrier* Eb/N0.
        rng_tx = np.random.default_rng(1000 + idx)
        tx = ofdm_transmit(num_symbols=num_symbols, mode=mode, cp_len=cp_len,
                           use_fixed_point=False, sym_amp=0.5, rng=rng_tx)
        rng_ch = np.random.default_rng(2000 + idx)
        # Apply AWGN using exact time-domain Es/N0 (measured active-subcarrier SNR)
        p_tx = float(np.mean(np.abs(tx["time_frames"]) ** 2))
        rx_wave = add_awgn(tx["tx_waveform"], snr_db=snr_db, rng=rng_ch, sig_power=p_tx)

        rx_f = ofdm_receive(rx_wave, num_symbols, mode=mode, cp_len=cp_len, use_fixed_point=False)
        rx_16 = ofdm_receive(rx_wave, num_symbols, mode=mode, cp_len=cp_len,
                             use_fixed_point=True, data_w=16, tw_w=16, rx_fft_scale_comp=64.0)
        rx_24 = ofdm_receive(rx_wave, num_symbols, mode=mode, cp_len=cp_len,
                             use_fixed_point=True, data_w=24, tw_w=24, rx_fft_scale_comp=64.0)

        # Also test TX fixed-point -> AWGN -> RX fixed-point!
        tx_16 = ofdm_transmit(num_symbols=num_symbols, mode=mode, cp_len=cp_len,
                              use_fixed_point=True, data_w=16, tw_w=16, sym_amp=0.5,
                              rng=np.random.default_rng(1000 + idx))
        rx_wave_16 = add_awgn(tx_16["tx_waveform"], snr_db=snr_db,
                              rng=np.random.default_rng(2000 + idx), sig_power=p_tx)
        rx_16_e2e = ofdm_receive(rx_wave_16, num_symbols, mode=mode, cp_len=cp_len,
                                 use_fixed_point=True, data_w=16, tw_w=16, rx_fft_scale_comp=64.0)

        tx_24 = ofdm_transmit(num_symbols=num_symbols, mode=mode, cp_len=cp_len,
                              use_fixed_point=True, data_w=24, tw_w=24, sym_amp=0.5,
                              rng=np.random.default_rng(1000 + idx))
        rx_wave_24 = add_awgn(tx_24["tx_waveform"], snr_db=snr_db,
                              rng=np.random.default_rng(2000 + idx), sig_power=p_tx)
        rx_24_e2e = ofdm_receive(rx_wave_24, num_symbols, mode=mode, cp_len=cp_len,
                                 use_fixed_point=True, data_w=24, tw_w=24, rx_fft_scale_comp=64.0)

        data_bins = tx["subcarrier_map"]["data"]
        tx_data_syms = tx["freq_frames"][:, data_bins]

        _, _, bf = compute_ber(tx["bits"], rx_f["bits"])
        _, _, b16 = compute_ber(tx_16["bits"], rx_16_e2e["bits"])
        _, _, b24 = compute_ber(tx_24["bits"], rx_24_e2e["bits"])

        # Subcarrier Es/N0 = time_SNR * (64 / 52) since 52 of 64 bins carry energy; Eb/N0 = Es/N0 / 2
        es_n0_lin = (10.0 ** (snr_db / 10.0)) * (64.0 / 52.0)
        eb_n0_lin = es_n0_lin / 2.0
        bt = float(0.5 * erfc(math.sqrt(eb_n0_lin)))

        mf = compute_metrics(tx_data_syms, rx_f["data_syms"])
        m16 = compute_metrics(tx_data_syms, rx_16_e2e["data_syms"])
        m24 = compute_metrics(tx_data_syms, rx_24_e2e["data_syms"])

        ber_theory.append(bt)
        ber_float.append(bf)
        ber_q15.append(b16)
        ber_q23.append(b24)
        evm_float_db.append(-mf["sqnr_db"])
        evm_q15_db.append(-m16["sqnr_db"])
        evm_q23_db.append(-m24["sqnr_db"])

    # Multipath channel demonstration (4-tap Rayleigh-like static CIR, length 4 <= CP+1 = 17)
    taps = np.array([0.8 + 0.0j, 0.35 - 0.2j, -0.18 + 0.15j, 0.08 + 0.06j], dtype=np.complex128)
    H = channel_freq_response(taps, n_fft=64)
    rng_mp = np.random.default_rng(555)
    tx_mp = ofdm_transmit(num_symbols=60, mode=mode, cp_len=cp_len,
                          use_fixed_point=True, data_w=16, tw_w=16, sym_amp=0.5, rng=rng_mp)
    rx_mp_wave = apply_multipath_channel(tx_mp["tx_waveform"], taps, snr_db=20.0, rng=rng_mp)
    rx_no_eq = ofdm_receive(rx_mp_wave, 60, mode=mode, cp_len=cp_len, channel_H=None,
                            use_fixed_point=True, data_w=16, tw_w=16, rx_fft_scale_comp=64.0)
    rx_with_eq = ofdm_receive(rx_mp_wave, 60, mode=mode, cp_len=cp_len, channel_H=H,
                              use_fixed_point=True, data_w=16, tw_w=16, rx_fft_scale_comp=64.0)

    _, _, ber_mp_no_eq = compute_ber(tx_mp["bits"], rx_no_eq["bits"])
    _, _, ber_mp_eq = compute_ber(tx_mp["bits"], rx_with_eq["bits"])

    # Save constellation sample arrays for plotting
    np.savez(
        ACC_DIR / "ofdm_multipath_constellations.npz",
        no_eq=rx_no_eq["data_syms"].reshape(-1),
        with_eq=rx_with_eq["data_syms"].reshape(-1),
        ideal=tx_mp["freq_frames"][:, tx_mp["subcarrier_map"]["data"]].reshape(-1),
    )

    return {
        "mode": mode,
        "cp_len": cp_len,
        "num_symbols_per_snr": num_symbols,
        "bits_per_snr": num_symbols * 96,
        "snr_db": snr_db_list,
        "ber_theory_qpsk": ber_theory,
        "ber_float": ber_float,
        "ber_q15_e2e": ber_q15,
        "ber_q23_e2e": ber_q23,
        "evm_float_db": evm_float_db,
        "evm_q15_db": evm_q15_db,
        "evm_q23_db": evm_q23_db,
        "multipath_demo": {
            "taps_re": [float(t.real) for t in taps],
            "taps_im": [float(t.imag) for t in taps],
            "snr_db": 20.0,
            "ber_no_eq": ber_mp_no_eq,
            "ber_with_1tap_eq": ber_mp_eq,
        },
    }


def analyze_all() -> None:
    ACC_DIR.mkdir(parents=True, exist_ok=True)
    rtl_cmp = run_rtl_comparison()
    ablations = run_ablation_experiments()
    ofdm = run_ofdm_evaluation()

    summary = {
        "rtl_verification": rtl_cmp,
        "ablations": ablations,
        "ofdm": ofdm,
    }
    out_json = ACC_DIR / "verification_summary.json"
    out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("=== RTL vs Python Verification ===")
    for tag, cases in rtl_cmp.items():
        print(f"  [{tag}]")
        for cname, data in cases.items():
            if "rtl_vs_python_fxp_mismatches" in data:
                m = data.get("vs_numpy_scaled") or data.get("vs_numpy")
                print(f"    {cname:16s}: bit_mismatches={data['rtl_vs_python_fxp_mismatches']}, "
                      f"SQNR={m['sqnr_db']:.2f} dB, EVM={m['evm_rms_pct']:.4f}%, max_err={m['max_abs_err']:.3e}")
            else:
                print(f"    {cname:16s}: SQNR={data['sqnr_db']:.2f} dB, EVM={data['evm_rms_pct']:.4f}%, "
                      f"max_lsb_err={data['max_lsb_err']}")

    print("\n=== Precision Comparison (100 random frames, 1/64 scaled) ===")
    for k, v in ablations["precision_16_vs_24"].items():
        print(f"  {k:26s}: SQNR={v['sqnr_db']:.2f} dB, EVM={v['evm_rms_pct']:.5f}%, RMSE={v['rmse']:.3e}, ovf={v['overflow_events']}")

    print("\n=== Rounding Modes (16-bit Q1.15, 100 frames) ===")
    for k, v in ablations["rounding_modes_16bit"].items():
        print(f"  {k:26s}: SQNR={v['sqnr_db']:.2f} dB, bias_re={v['mean_bias_re']:+.3e}, bias_im={v['mean_bias_im']:+.3e}")

    print("\n=== Saturation vs Wraparound (16-bit high-amp 0.9, 100 frames) ===")
    for k, v in ablations["saturation_vs_wraparound_16bit_high_amp"].items():
        print(f"  {k:26s}: SQNR={v['sqnr_db']:.2f} dB, EVM={v['evm_rms_pct']:.3f}%, ovf={v['overflow_events']}")

    print("\n=== Scaling Strategies (16-bit low-amp 0.008, 100 frames) ===")
    for k, v in ablations["scaling_strategies_16bit_low_amp"].items():
        print(f"  {k:26s}: SQNR={v['sqnr_db']:.2f} dB, EVM={v['evm_rms_pct']:.4f}%, ovf={v['overflow_events']}")

    print("\n=== OFDM 802.11a-style Multipath + 1-Tap Equalizer (Q1.15, SNR=20 dB) ===")
    mp = ofdm["multipath_demo"]
    print(f"  BER without EQ : {mp['ber_no_eq']:.5f}")
    print(f"  BER with 1-tap : {mp['ber_with_1tap_eq']:.5f}")
    print(f"\nSaved full metrics to {out_json}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd == "generate":
        generate_vectors()
    elif cmd == "analyze":
        analyze_all()
    else:
        generate_vectors()
        analyze_all()
