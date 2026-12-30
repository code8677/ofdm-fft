"""
AWGN and optional multipath fading channel models for the 64-subcarrier OFDM link.
"""

from __future__ import annotations

import numpy as np


def add_awgn(
    signal: np.ndarray,
    snr_db: float,
    rng: np.random.Generator | None = None,
    sig_power: float | None = None,
) -> np.ndarray:
    """
    Add circularly symmetric complex Additive White Gaussian Noise (AWGN).

    Parameters:
        signal    : Complex time-domain waveform.
        snr_db    : Desired SNR (Es/N0 over time-domain samples) in dB.
        rng       : Optional NumPy Generator for reproducible noise.
        sig_power : Optional fixed average signal power; if None, measured from `signal`.
    """
    if rng is None:
        rng = np.random.default_rng()
    x = np.asarray(signal, dtype=np.complex128)
    p_sig = float(np.mean(np.abs(x) ** 2)) if sig_power is None else float(sig_power)
    p_noise = p_sig / (10.0 ** (snr_db / 10.0))
    sigma = np.sqrt(p_noise / 2.0)  # Equal variance on I and Q
    noise = sigma * (rng.standard_normal(x.shape) + 1j * rng.standard_normal(x.shape))
    return x + noise


def apply_multipath_channel(
    signal: np.ndarray,
    taps: np.ndarray,
    snr_db: float | None = None,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """
    Convolve OFDM signal with a discrete-time multipath FIR channel and optional AWGN.
    Output length matches input length (causal truncation matching symbol framing).
    """
    x = np.asarray(signal, dtype=np.complex128)
    h = np.asarray(taps, dtype=np.complex128)
    y = np.convolve(x, h, mode="full")[: len(x)]
    if snr_db is not None:
        y = add_awgn(y, snr_db=snr_db, rng=rng)
    return y


def channel_freq_response(taps: np.ndarray, n_fft: int = 64) -> np.ndarray:
    """Compute N-point frequency response H[k] for one-tap equalization."""
    return np.fft.fft(np.asarray(taps, dtype=np.complex128), n=n_fft)
