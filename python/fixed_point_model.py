"""
Bit-exact fixed-point arithmetic and 64-point Radix-2 SDF FFT/IFFT emulator.

Every operation mirrors the Verilog RTL modules exactly:
  - fxp_round_shift()    <-> rtl/fxp_round.v
  - fxp_saturate()       <-> rtl/fxp_saturate.v
  - fxp_butterfly()      <-> rtl/butterfly.v (complex_add_sub.v + fxp_scale.v)
  - fxp_complex_mult()   <-> rtl/complex_multiplier.v
  - fxp_fft_64()         <-> rtl/fft_64.v
  - fxp_ifft_64()        <-> rtl/ifft_64.v
"""

from __future__ import annotations

from pathlib import Path
import numpy as np

from fft_reference import (
    compute_metrics,
    fft_radix2_dif,
    ifft_via_conjugation,
    reorder_bit_reversed,
)
from twiddle_generator import COEFF_DIR, generate_twiddles, load_twiddles_from_mem, to_twos_hex

ROUND_TRUNC = 0      # Arithmetic floor truncation (>>> S)
ROUND_HALF_UP = 1    # Round half toward +infinity
ROUND_HALF_EVEN = 2  # Convergent banker's rounding (default, unbiased)


def signed_wrap(val: int, width: int) -> int:
    """Wrap integer to signed two's-complement `width`-bit representation."""
    mask = (1 << width) - 1
    u = int(val) & mask
    if u & (1 << (width - 1)):
        return u - (1 << width)
    return u


def fxp_saturate(val: int, width: int, sat_en: bool = True) -> tuple[int, bool]:
    """Signed saturation (or wraparound) to `width` bits with overflow flag."""
    v = int(val)
    q_min = -(1 << (width - 1))
    q_max = (1 << (width - 1)) - 1
    ovf = (v > q_max) or (v < q_min)
    if sat_en:
        if v > q_max:
            return q_max, True
        if v < q_min:
            return q_min, True
        return v, False
    return signed_wrap(v, width), ovf


def fxp_round_shift(val: int, shift: int, round_mode: int = ROUND_HALF_EVEN) -> int:
    """
    Right-shift signed integer `val` by `shift` bits matching rtl/fxp_round.v.
    """
    v = int(val)
    if shift <= 0:
        return v << (-shift)

    if round_mode == ROUND_TRUNC:
        return v >> shift  # Python >> on ints is arithmetic floor shift (== Verilog >>>)

    half = 1 << (shift - 1)
    if round_mode == ROUND_HALF_UP:
        return (v + half) >> shift

    if round_mode == ROUND_HALF_EVEN:
        q = v >> shift
        frac = v & ((1 << shift) - 1)
        if frac > half:
            return q + 1
        if frac == half:
            return q + (q & 1)
        return q

    raise ValueError(f"Unknown round_mode: {round_mode}")


def fxp_scale(
    val: int,
    shift: int,
    out_w: int,
    round_mode: int = ROUND_HALF_EVEN,
    sat_en: bool = True,
) -> tuple[int, bool]:
    """Round-shift and saturate, mirroring rtl/fxp_scale.v."""
    rounded = fxp_round_shift(val, shift, round_mode=round_mode)
    return fxp_saturate(rounded, out_w, sat_en=sat_en)


def fxp_complex_mult(
    ar: int,
    ai: int,
    wr: int,
    wi: int,
    data_w: int = 16,
    tw_w: int = 16,
    round_mode: int = ROUND_HALF_EVEN,
    sat_en: bool = True,
    use_gauss: bool = False,
) -> tuple[int, int, bool]:
    """
    Bit-exact complex multiply mirroring rtl/complex_multiplier.v.
    Output is rounded/shifted by (tw_w - 1) bits and saturated to data_w bits.
    """
    ar, ai, wr, wi = int(ar), int(ai), int(wr), int(wi)
    if use_gauss:
        k1 = wr * (ar + ai)
        k2 = ar * (wi - wr)
        k3 = ai * (wr + wi)
        sum_re = k1 - k3
        sum_im = k1 + k2
    else:
        p1 = ar * wr
        p2 = ai * wi
        p3 = ar * wi
        p4 = ai * wr
        sum_re = p1 - p2
        sum_im = p3 + p4

    yr, ovr = fxp_scale(sum_re, tw_w - 1, data_w, round_mode=round_mode, sat_en=sat_en)
    yi, ovi = fxp_scale(sum_im, tw_w - 1, data_w, round_mode=round_mode, sat_en=sat_en)
    return yr, yi, (ovr or ovi)


def fxp_butterfly(
    ar: int,
    ai: int,
    br: int,
    bi: int,
    data_w: int = 16,
    scale_shift: int = 1,
    round_mode: int = ROUND_HALF_EVEN,
    sat_en: bool = True,
) -> tuple[int, int, int, int, bool]:
    """
    Bit-exact Radix-2 butterfly mirroring rtl/butterfly.v.
    Computes (a + b) and (a - b) at (data_w + 1) bits, then scales by scale_shift.
    """
    sr_raw = int(ar) + int(br)
    si_raw = int(ai) + int(bi)
    dr_raw = int(ar) - int(br)
    di_raw = int(ai) - int(bi)

    sr, o1 = fxp_scale(sr_raw, scale_shift, data_w, round_mode=round_mode, sat_en=sat_en)
    si, o2 = fxp_scale(si_raw, scale_shift, data_w, round_mode=round_mode, sat_en=sat_en)
    dr, o3 = fxp_scale(dr_raw, scale_shift, data_w, round_mode=round_mode, sat_en=sat_en)
    di, o4 = fxp_scale(di_raw, scale_shift, data_w, round_mode=round_mode, sat_en=sat_en)
    return sr, si, dr, di, (o1 or o2 or o3 or o4)


def float_to_q(arr: np.ndarray, width: int = 16) -> tuple[np.ndarray, np.ndarray]:
    """Convert complex numpy array to signed Q1.(width-1) integer (re, im) arrays."""
    frac = width - 1
    scale = float(1 << frac)
    q_min = -(1 << (width - 1))
    q_max = (1 << (width - 1)) - 1
    re_i = np.clip(np.rint(np.real(arr) * scale).astype(np.int64), q_min, q_max)
    im_i = np.clip(np.rint(np.imag(arr) * scale).astype(np.int64), q_min, q_max)
    return re_i, im_i


def q_to_float(re_arr: np.ndarray, im_arr: np.ndarray, width: int = 16) -> np.ndarray:
    """Convert signed Q1.(width-1) integer (re, im) arrays to complex128 float array."""
    scale = float(1 << (width - 1))
    return (np.asarray(re_arr, dtype=np.float64) + 1j * np.asarray(im_arr, dtype=np.float64)) / scale


def get_twiddle_rom(tw_w: int = 16, coeff_dir: Path = COEFF_DIR) -> tuple[np.ndarray, np.ndarray]:
    """Load twiddle ROM integers from generated .mem file (generating if absent)."""
    mem_path = coeff_dir / ("twiddle_factors.mem" if tw_w == 16 else "twiddle_factors_24.mem")
    if not mem_path.exists():
        generate_twiddles(coeff_dir=coeff_dir)
    return load_twiddles_from_mem(mem_path, tw_w)


def fxp_fft_64(
    in_re: np.ndarray,
    in_im: np.ndarray,
    data_w: int = 16,
    tw_w: int = 16,
    scale_sched: int = 0b111111,
    round_mode: int = ROUND_HALF_EVEN,
    sat_en: bool = True,
    bit_rev_out: bool = False,
    use_gauss: bool = False,
    return_stats: bool = False,
):
    """
    Bit-exact 64-point Radix-2 DIF SDF FFT matching rtl/fft_64.v.

    Stage schedule:
      Stage 0 (L=32): twiddle addr = k << 0  (complex_multiplier + twiddle_rom)
      Stage 1 (L=16): twiddle addr = k << 1  (complex_multiplier + twiddle_rom)
      Stage 2 (L=8):  twiddle addr = k << 2  (complex_multiplier + twiddle_rom)
      Stage 3 (L=4):  twiddle addr = k << 3  (complex_multiplier + twiddle_rom)
      Stage 4 (L=2):  exact trivial rotation (k=0 -> +1, k=1 -> -j: (r+ji)(-j) = i - jr)
      Stage 5 (L=1):  exact unity passthrough (k=0 -> +1)
    """
    n = 64
    re = [signed_wrap(int(v), data_w) for v in in_re]
    im = [signed_wrap(int(v), data_w) for v in in_im]
    assert len(re) == n and len(im) == n

    tw_re, tw_im = get_twiddle_rom(tw_w)
    ovf_count = 0
    stage_ovf = [0] * 6

    for s in range(6):
        block_size = n >> s
        half = block_size >> 1
        shift = (scale_sched >> s) & 1
        next_re = [0] * n
        next_im = [0] * n

        for base in range(0, n, block_size):
            for k in range(half):
                idx_a = base + k
                idx_b = base + half + k
                sr, si, dr, di, bf_ovf = fxp_butterfly(
                    re[idx_a], im[idx_a],
                    re[idx_b], im[idx_b],
                    data_w=data_w,
                    scale_shift=shift,
                    round_mode=round_mode,
                    sat_en=sat_en,
                )
                if bf_ovf:
                    ovf_count += 1
                    stage_ovf[s] += 1

                # Sum output (unmultiplied — bypasses multiplier in RTL)
                next_re[idx_a] = sr
                next_im[idx_a] = si

                # Diff output (twiddle multiply)
                if s <= 3:
                    addr = k << s
                    mr, mi, m_ovf = fxp_complex_mult(
                        dr, di,
                        int(tw_re[addr]), int(tw_im[addr]),
                        data_w=data_w,
                        tw_w=tw_w,
                        round_mode=round_mode,
                        sat_en=sat_en,
                        use_gauss=use_gauss,
                    )
                    if m_ovf:
                        ovf_count += 1
                        stage_ovf[s] += 1
                    next_re[idx_b] = mr
                    next_im[idx_b] = mi
                elif s == 4:
                    # Exact trivial rotator: k=0 -> 1, k=1 -> -j => (dr + j*di)*(-j) = di - j*dr
                    if k == 0:
                        next_re[idx_b] = dr
                        next_im[idx_b] = di
                    else:
                        neg_dr, rot_ovf = fxp_saturate(-dr, data_w, sat_en=sat_en)
                        if rot_ovf:
                            ovf_count += 1
                            stage_ovf[s] += 1
                        next_re[idx_b] = di
                        next_im[idx_b] = neg_dr
                else:
                    # Stage 5: W_2^0 = 1 (passthrough)
                    next_re[idx_b] = dr
                    next_im[idx_b] = di

        re, im = next_re, next_im

    re_arr = np.array(re, dtype=np.int64)
    im_arr = np.array(im, dtype=np.int64)
    if not bit_rev_out:
        re_arr = reorder_bit_reversed(re_arr)
        im_arr = reorder_bit_reversed(im_arr)

    if return_stats:
        return re_arr, im_arr, {"overflow_count": ovf_count, "stage_overflows": stage_ovf}
    return re_arr, im_arr


def fxp_ifft_64(
    in_re: np.ndarray,
    in_im: np.ndarray,
    data_w: int = 16,
    tw_w: int = 16,
    scale_sched: int = 0b111111,
    round_mode: int = ROUND_HALF_EVEN,
    sat_en: bool = True,
    bit_rev_out: bool = False,
    use_gauss: bool = False,
    return_stats: bool = False,
):
    """
    Bit-exact 64-point IFFT using conjugation property matching rtl/ifft_64.v:
        IFFT(X) = (1/64) * conj(FFT(conj(X)))
    With scale_sched=0b111111, the 1/64 normalization is performed across the 6 stages.
    """
    conj_in_im = []
    in_ovf = 0
    for v in in_im:
        nv, ov = fxp_saturate(-signed_wrap(int(v), data_w), data_w, sat_en=sat_en)
        conj_in_im.append(nv)
        if ov:
            in_ovf += 1

    out_re, out_im_c, stats = fxp_fft_64(
        in_re,
        np.array(conj_in_im, dtype=np.int64),
        data_w=data_w,
        tw_w=tw_w,
        scale_sched=scale_sched,
        round_mode=round_mode,
        sat_en=sat_en,
        bit_rev_out=bit_rev_out,
        use_gauss=use_gauss,
        return_stats=True,
    )

    out_im = []
    out_ovf = 0
    for v in out_im_c:
        nv, ov = fxp_saturate(-int(v), data_w, sat_en=sat_en)
        out_im.append(nv)
        if ov:
            out_ovf += 1
    out_im_arr = np.array(out_im, dtype=np.int64)
    stats["overflow_count"] += in_ovf + out_ovf

    if return_stats:
        return out_re, out_im_arr, stats
    return out_re, out_im_arr


def write_hex_vectors(path: Path, re_arr: np.ndarray, im_arr: np.ndarray, width: int = 16) -> None:
    """Write complex integer samples as packed {re, im} hex lines for Verilog $readmemh."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [to_twos_hex(int(r), width) + to_twos_hex(int(i), width) for r, i in zip(re_arr, im_arr)]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def read_hex_vectors(path: Path, width: int = 16) -> tuple[np.ndarray, np.ndarray]:
    """Read packed {re, im} hex lines produced by Verilog $fwrite."""
    return load_twiddles_from_mem(path, width)


def _demo() -> None:
    rng = np.random.default_rng(12345)
    n = 64
    x = (rng.uniform(-0.5, 0.5, n) + 1j * rng.uniform(-0.5, 0.5, n))

    # Quantize input at 16-bit and 24-bit
    xr16, xi16 = float_to_q(x, 16)
    xr24, xi24 = float_to_q(x, 24)
    X_ref_scaled = fft_radix2_dif(x) / 64.0

    Yr16, Yi16, st16 = fxp_fft_64(xr16, xi16, data_w=16, tw_w=16, scale_sched=0b111111, return_stats=True)
    Yr24, Yi24, st24 = fxp_fft_64(xr24, xi24, data_w=24, tw_w=24, scale_sched=0b111111, return_stats=True)

    m16 = compute_metrics(X_ref_scaled, q_to_float(Yr16, Yi16, 16))
    m24 = compute_metrics(X_ref_scaled, q_to_float(Yr24, Yi24, 24))

    # Verify Gauss 3-mult gives bit-identical output to 4-mult
    Yr16_g, Yi16_g = fxp_fft_64(xr16, xi16, data_w=16, tw_w=16, use_gauss=True)
    assert np.array_equal(Yr16, Yr16_g) and np.array_equal(Yi16, Yi16_g)

    # Verify IFFT(FFT_float) reconstruction in Q1.15 vs Q1.23
    X_unit = (rng.choice([-0.5, 0.5], n) + 1j * rng.choice([-0.5, 0.5], n))
    Xr16, Xi16 = float_to_q(X_unit, 16)
    xr_rec16, xi_rec16 = fxp_ifft_64(Xr16, Xi16, data_w=16, tw_w=16)
    m_ifft16 = compute_metrics(ifft_via_conjugation(X_unit), q_to_float(xr_rec16, xi_rec16, 16))

    print("Fixed-point SDF FFT/IFFT emulator self-test PASSED:")
    print(f"  16-bit Q1.15 FFT (1/64): RMSE={m16['rmse']:.3e}, SQNR={m16['sqnr_db']:.2f} dB, "
          f"EVM={m16['evm_rms_pct']:.4f}%, ovf={st16['overflow_count']}")
    print(f"  24-bit Q1.23 FFT (1/64): RMSE={m24['rmse']:.3e}, SQNR={m24['sqnr_db']:.2f} dB, "
          f"EVM={m24['evm_rms_pct']:.6f}%, ovf={st24['overflow_count']}")
    print(f"  16-bit Q1.15 IFFT(QPSK): RMSE={m_ifft16['rmse']:.3e}, SQNR={m_ifft16['sqnr_db']:.2f} dB, "
          f"EVM={m_ifft16['evm_rms_pct']:.4f}%")
    print("  3-mult Gauss vs 4-mult : BIT-EXACT MATCH")


if __name__ == "__main__":
    _demo()
