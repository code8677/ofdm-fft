"""
Floating-point 64-point Radix-2 DIF FFT/IFFT reference model and accuracy metrics.

NumPy's np.fft.fft / np.fft.ifft are used strictly as an independent mathematical
cross-check. The functions fft_radix2_dif() and ifft_via_conjugation() follow the
exact decomposition implemented in RTL.
"""

from __future__ import annotations

import math
import numpy as np


def bit_reverse(idx: int, num_bits: int = 6) -> int:
    """Reverse the lowest `num_bits` bits of non-negative integer `idx`."""
    out = 0
    for _ in range(num_bits):
        out = (out << 1) | (idx & 1)
        idx >>= 1
    return out


def reorder_bit_reversed(arr: np.ndarray) -> np.ndarray:
    """Convert bit-reversed output array Y[m] = X[bitrev(m)] back to natural order."""
    n = len(arr)
    bits = int(round(math.log2(n)))
    assert (1 << bits) == n, "Array length must be a power of 2"
    out = np.empty_like(arr)
    for m in range(n):
        out[bit_reverse(m, bits)] = arr[m]
    return out


def fft_radix2_dif(x: np.ndarray, bit_rev_out: bool = False) -> np.ndarray:
    """
    64-point (or any power-of-2) floating-point Radix-2 DIF FFT.

    Matches the SDF stage structure:
      stage s = 0 .. log2(N)-1:
        delay L = N / 2^(s+1)
        for each block of 2L samples:
          sum  = a + b
          diff = (a - b) * W_{2L}^k   (k = 0 .. L-1)
    """
    data = np.array(x, dtype=np.complex128).copy()
    n = len(data)
    num_stages = int(round(math.log2(n)))
    assert (1 << num_stages) == n, "FFT length must be a power of 2"

    for s in range(num_stages):
        block_size = n >> s
        half = block_size >> 1
        tw = np.exp(-1j * 2.0 * np.pi * np.arange(half) / block_size)
        for base in range(0, n, block_size):
            a = data[base: base + half].copy()
            b = data[base + half: base + block_size].copy()
            data[base: base + half] = a + b
            data[base + half: base + block_size] = (a - b) * tw

    return data if bit_rev_out else reorder_bit_reversed(data)


def ifft_via_conjugation(X: np.ndarray, bit_rev_out: bool = False) -> np.ndarray:
    """
    Compute IFFT(X) = (1/N) * conj(FFT(conj(X))), matching the RTL IFFT architecture.
    """
    n = len(X)
    y = fft_radix2_dif(np.conj(np.asarray(X, dtype=np.complex128)), bit_rev_out=bit_rev_out)
    return np.conj(y) / n


def compute_metrics(ref: np.ndarray, test: np.ndarray) -> dict[str, float]:
    """
    Compute error and signal-quality metrics comparing `test` against `ref`.

    Returns:
        mse          : Mean squared error E[|test - ref|^2]
        rmse         : Root mean squared error sqrt(mse)
        max_abs_err  : Maximum magnitude error max(|test - ref|)
        sqnr_db      : 10 * log10(E[|ref|^2] / E[|test - ref|^2])
        evm_rms_pct  : 100 * sqrt(E[|err|^2] / E[|ref|^2])
        evm_peak_pct : 100 * max(|err|) / max(|ref|)
    """
    ref_c = np.asarray(ref, dtype=np.complex128)
    test_c = np.asarray(test, dtype=np.complex128)
    err = test_c - ref_c
    mse = float(np.mean(np.abs(err) ** 2))
    rmse = float(np.sqrt(mse))
    max_abs_err = float(np.max(np.abs(err)))
    sig_pow = float(np.mean(np.abs(ref_c) ** 2))
    sig_peak = float(np.max(np.abs(ref_c)))

    if mse == 0.0:
        sqnr_db = float("inf")
        evm_rms_pct = 0.0
    elif sig_pow == 0.0:
        sqnr_db = float("-inf")
        evm_rms_pct = float("inf")
    else:
        sqnr_db = float(10.0 * np.log10(sig_pow / mse))
        evm_rms_pct = float(100.0 * np.sqrt(mse / sig_pow))

    evm_peak_pct = 0.0 if max_abs_err == 0.0 else float(100.0 * max_abs_err / max(sig_peak, 1e-15))
    return {
        "mse": mse,
        "rmse": rmse,
        "max_abs_err": max_abs_err,
        "sqnr_db": sqnr_db,
        "evm_rms_pct": evm_rms_pct,
        "evm_peak_pct": evm_peak_pct,
    }


def _self_test() -> None:
    n = 64
    rng = np.random.default_rng(42)

    # 1. Impulse
    x_imp = np.zeros(n, dtype=np.complex128)
    x_imp[0] = 1.0
    X_imp = fft_radix2_dif(x_imp)
    assert np.max(np.abs(X_imp - np.ones(n))) < 1e-12
    assert np.max(np.abs(X_imp - np.fft.fft(x_imp))) < 1e-12

    # 2. Constant
    x_const = np.full(n, 0.5 + 0.0j)
    X_const = fft_radix2_dif(x_const)
    assert abs(X_const[0] - 32.0) < 1e-12
    assert np.max(np.abs(X_const[1:])) < 1e-12

    # 3. Single-bin complex sinusoid (bin k0 = 7)
    k0 = 7
    nn = np.arange(n)
    x_tone = 0.5 * np.exp(1j * 2.0 * np.pi * k0 * nn / n)
    X_tone = fft_radix2_dif(x_tone)
    assert np.argmax(np.abs(X_tone)) == k0
    assert abs(X_tone[k0] - 32.0) < 1e-11
    assert np.max(np.abs(np.delete(X_tone, k0))) < 1e-11

    # 4. Random complex + NumPy cross-check + FFT/IFFT reconstruction
    x_rand = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) * 0.25
    X_dif = fft_radix2_dif(x_rand)
    X_np = np.fft.fft(x_rand)
    x_rec = ifft_via_conjugation(X_dif)
    m_fft = compute_metrics(X_np, X_dif)
    m_rec = compute_metrics(x_rand, x_rec)
    assert m_fft["max_abs_err"] < 1e-12
    assert m_rec["max_abs_err"] < 1e-12

    print("Floating-point reference model self-test PASSED:")
    print(f"  Impulse   |X[0]| = {abs(X_imp[0]):.6f}, max|X - 1| = {np.max(np.abs(X_imp - 1)):.3e}")
    print(f"  Constant  X[0]   = {X_const[0]:.6f}, max|X[1:]| = {np.max(np.abs(X_const[1:])):.3e}")
    print(f"  Tone k=7  |X[7]| = {abs(X_tone[7]):.6f}, max spur   = {np.max(np.abs(np.delete(X_tone, 7))):.3e}")
    print(f"  vs NumPy  max_err= {m_fft['max_abs_err']:.3e}, SQNR = {m_fft['sqnr_db']:.2f} dB")
    print(f"  IFFT(FFT) max_err= {m_rec['max_abs_err']:.3e}, SQNR = {m_rec['sqnr_db']:.2f} dB")


if __name__ == "__main__":
    _self_test()
