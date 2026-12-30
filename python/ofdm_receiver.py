"""
64-Subcarrier QPSK OFDM Receiver reference model.

Performs:
  1. Cyclic prefix removal (80 -> 64 samples/symbol)
  2. 64-point FFT (floating-point or bit-exact fixed-point model)
  3. Optional one-tap frequency-domain equalization (known channel H[k])
  4. Data subcarrier extraction
  5. Gray-coded QPSK demodulation & BER/EVM calculation
"""

from __future__ import annotations

import numpy as np

from fft_reference import fft_radix2_dif
from fixed_point_model import float_to_q, fxp_fft_64, q_to_float
from ofdm_transmitter import DEFAULT_CP_LEN, N_FFT, get_subcarrier_map


def remove_cyclic_prefix(rx_sym: np.ndarray, cp_len: int = DEFAULT_CP_LEN) -> np.ndarray:
    """Discard the leading `cp_len` samples from an (N + cp_len)-sample OFDM symbol."""
    return np.asarray(rx_sym)[cp_len: cp_len + N_FFT]


def qpsk_demodulate(symbols: np.ndarray) -> np.ndarray:
    """Hard-decision Gray-coded QPSK demapper matching ofdm_transmitter.qpsk_modulate."""
    s = np.asarray(symbols)
    bits = np.empty(2 * len(s), dtype=np.int64)
    bits[0::2] = np.where(np.real(s) >= 0.0, 0, 1)
    bits[1::2] = np.where(np.imag(s) >= 0.0, 0, 1)
    return bits


def ofdm_receive(
    rx_waveform: np.ndarray,
    num_symbols: int,
    mode: str = "80211a",
    cp_len: int = DEFAULT_CP_LEN,
    channel_H: np.ndarray | None = None,
    use_fixed_point: bool = False,
    data_w: int = 16,
    tw_w: int = 16,
    rx_fft_scale_comp: float = 1.0,
) -> dict:
    """
    Demodulate a stream of `num_symbols` OFDM symbols.

    Note on fixed-point FFT scaling:
      With SCALE_SCHED=0b111111, fxp_fft_64 outputs FFT(x) / 64.
      Pass rx_fft_scale_comp=64.0 when use_fixed_point=True so equalized symbols
      return to the transmitter constellation scale (for EVM comparison).
    """
    sc_map = get_subcarrier_map(mode)
    sym_len = N_FFT + cp_len
    rx_mat = np.asarray(rx_waveform, dtype=np.complex128).reshape(num_symbols, sym_len)

    eq_frames = np.zeros((num_symbols, N_FFT), dtype=np.complex128)
    data_syms = np.zeros((num_symbols, len(sc_map["data"])), dtype=np.complex128)
    bits_out = []

    for i in range(num_symbols):
        payload = remove_cyclic_prefix(rx_mat[i], cp_len=cp_len)
        if use_fixed_point:
            pr, pi = float_to_q(payload, data_w)
            Yr, Yi = fxp_fft_64(pr, pi, data_w=data_w, tw_w=tw_w, scale_sched=0b111111)
            Y = q_to_float(Yr, Yi, data_w) * rx_fft_scale_comp
        else:
            Y = fft_radix2_dif(payload)

        if channel_H is not None:
            # One-tap zero-forcing equalizer with epsilon guard for deep nulls
            H = np.asarray(channel_H, dtype=np.complex128)
            Y_eq = np.where(np.abs(H) > 1e-9, Y / H, 0.0 + 0.0j)
        else:
            Y_eq = Y

        eq_frames[i] = Y_eq
        d = Y_eq[sc_map["data"]]
        data_syms[i] = d
        bits_out.append(qpsk_demodulate(d))

    return {
        "bits": np.concatenate(bits_out),
        "eq_frames": eq_frames,
        "data_syms": data_syms,
    }


def compute_ber(tx_bits: np.ndarray, rx_bits: np.ndarray) -> tuple[int, int, float]:
    """Return (bit_errors, total_bits, ber)."""
    a = np.asarray(tx_bits, dtype=np.int64)
    b = np.asarray(rx_bits, dtype=np.int64)
    assert len(a) == len(b)
    errs = int(np.sum(a != b))
    return errs, len(a), errs / len(a)
