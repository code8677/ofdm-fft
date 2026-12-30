"""
64-Subcarrier QPSK OFDM Transmitter reference model.

Supports two subcarrier mapping modes:
  - "full"   : All 64 subcarriers carry QPSK data (128 bits/symbol).
  - "80211a" : IEEE 802.11a-style allocation (48 data, 4 pilots, 12 null).
               Logical indices mapped via fft_bin = logical_idx % 64:
                 Data  (48): [-26..-22, -20..-8, -6..-1, 1..6, 8..20, 22..26]
                 Pilot  (4): [-21, -7, +7, +21] -> FFT bins [43, 57, 7, 21]
                 Null  (12): [0] (DC) + [-32..-27] + [27..31] (guards)

Cyclic Prefix: default 16 samples (N/4), producing 80 time-domain samples per symbol.
"""

from __future__ import annotations

import numpy as np

from fft_reference import ifft_via_conjugation
from fixed_point_model import float_to_q, fxp_ifft_64, q_to_float

N_FFT = 64
DEFAULT_CP_LEN = 16

PILOT_LOGICAL_INDICES = [-21, -7, 7, 21]
PILOT_VALUES = np.array([1.0, 1.0, 1.0, -1.0], dtype=np.complex128)
DATA_LOGICAL_INDICES = (
    list(range(-26, -21))
    + list(range(-20, -7))
    + list(range(-6, 0))
    + list(range(1, 7))
    + list(range(8, 21))
    + list(range(22, 27))
)
NULL_LOGICAL_INDICES = [0] + list(range(-32, -26)) + list(range(27, 32))


def get_subcarrier_map(mode: str = "80211a") -> dict[str, list[int]]:
    """Return FFT bin indices (0..63) for data, pilot, and null subcarriers."""
    if mode == "full":
        return {"data": list(range(N_FFT)), "pilot": [], "null": []}
    if mode == "80211a":
        data_bins = [idx % N_FFT for idx in DATA_LOGICAL_INDICES]
        pilot_bins = [idx % N_FFT for idx in PILOT_LOGICAL_INDICES]
        null_bins = [idx % N_FFT for idx in NULL_LOGICAL_INDICES]
        assert len(data_bins) == 48 and len(pilot_bins) == 4 and len(null_bins) == 12
        assert len(set(data_bins + pilot_bins + null_bins)) == N_FFT
        return {"data": data_bins, "pilot": pilot_bins, "null": null_bins}
    raise ValueError(f"Unsupported subcarrier mode: {mode}")


def qpsk_modulate(bits: np.ndarray, amplitude: float = 0.7071067811865475) -> np.ndarray:
    """
    Gray-coded QPSK mapping (2 bits per complex symbol):
      00 -> (+1 + j) * amplitude   (when amplitude=1/sqrt(2), E[|s|^2] = 1.0)
      01 -> (+1 - j) * amplitude
      10 -> (-1 + j) * amplitude
      11 -> (-1 - j) * amplitude
    """
    b = np.asarray(bits, dtype=np.int64)
    assert len(b) % 2 == 0, "Bit stream length must be even for QPSK"
    b0 = b[0::2]
    b1 = b[1::2]
    re = np.where(b0 == 0, 1.0, -1.0)
    im = np.where(b1 == 0, 1.0, -1.0)
    return amplitude * (re + 1j * im)


def allocate_subcarriers(
    data_syms: np.ndarray,
    mode: str = "80211a",
    pilot_amp: float = 0.7071067811865475,
) -> np.ndarray:
    """Pack data, pilot, and null subcarriers into a 64-element frequency-domain frame."""
    sc_map = get_subcarrier_map(mode)
    assert len(data_syms) == len(sc_map["data"]), "Symbol count must match data subcarriers"
    frame = np.zeros(N_FFT, dtype=np.complex128)
    frame[sc_map["data"]] = data_syms
    if sc_map["pilot"]:
        frame[sc_map["pilot"]] = PILOT_VALUES * pilot_amp
    return frame


def add_cyclic_prefix(time_sym: np.ndarray, cp_len: int = DEFAULT_CP_LEN) -> np.ndarray:
    """Prepend the last `cp_len` samples of the 64-sample symbol."""
    if cp_len <= 0:
        return np.asarray(time_sym).copy()
    return np.concatenate([time_sym[-cp_len:], time_sym])


def ofdm_transmit(
    num_symbols: int,
    mode: str = "80211a",
    cp_len: int = DEFAULT_CP_LEN,
    use_fixed_point: bool = False,
    data_w: int = 16,
    tw_w: int = 16,
    sym_amp: float = 0.5,
    rng: np.random.Generator | None = None,
) -> dict:
    """
    Generate random bits, QPSK modulate, map subcarriers, run 64-pt IFFT, insert CP.
    Returns dictionary containing tx waveform, bits, frequency-domain frames, and metadata.
    """
    if rng is None:
        rng = np.random.default_rng(0)
    sc_map = get_subcarrier_map(mode)
    bits_per_sym = 2 * len(sc_map["data"])
    all_bits = rng.integers(0, 2, size=(num_symbols, bits_per_sym), dtype=np.int64)
    freq_frames = np.zeros((num_symbols, N_FFT), dtype=np.complex128)
    time_frames = np.zeros((num_symbols, N_FFT), dtype=np.complex128)
    tx_symbols = np.zeros((num_symbols, N_FFT + cp_len), dtype=np.complex128)

    for i in range(num_symbols):
        syms = qpsk_modulate(all_bits[i], amplitude=sym_amp)
        X = allocate_subcarriers(syms, mode=mode, pilot_amp=sym_amp)
        freq_frames[i] = X
        if use_fixed_point:
            Xr, Xi = float_to_q(X, data_w)
            tr, ti = fxp_ifft_64(Xr, Xi, data_w=data_w, tw_w=tw_w, scale_sched=0b111111)
            t = q_to_float(tr, ti, data_w)
        else:
            t = ifft_via_conjugation(X)
        time_frames[i] = t
        tx_symbols[i] = add_cyclic_prefix(t, cp_len=cp_len)

    return {
        "tx_waveform": tx_symbols.reshape(-1),
        "tx_symbols": tx_symbols,
        "time_frames": time_frames,
        "freq_frames": freq_frames,
        "bits": all_bits.reshape(-1),
        "bits_per_sym": bits_per_sym,
        "mode": mode,
        "cp_len": cp_len,
        "sym_amp": sym_amp,
        "subcarrier_map": sc_map,
    }
