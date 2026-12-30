"""
Twiddle factor generator for the 64-point Radix-2 DIF SDF FFT/IFFT accelerator.

For N = 64:
    W_64^k = exp(-j * 2 * pi * k / 64) = cos(2*pi*k/64) - j*sin(2*pi*k/64)

All 6 stages of the 64-point Radix-2 DIF SDF architecture only require indices
k in [0, 31]:
    Stage 0 (L=32): W_64^k       -> ROM addr = k      (k = 0..31)
    Stage 1 (L=16): W_32^k = W_64^(2k) -> ROM addr = 2k (k = 0..15)
    Stage 2 (L=8):  W_16^k = W_64^(4k) -> ROM addr = 4k (k = 0..7)
    Stage 3 (L=4):  W_8^k  = W_64^(8k) -> ROM addr = 8k (k = 0..3)
    Stage 4 (L=2):  W_4^0 = 1, W_4^1 = -j (exact trivial rotator in RTL)
    Stage 5 (L=1):  W_2^0 = 1 (passthrough in RTL)

Outputs:
    coefficients/twiddle_factors.mem       (16-bit Q1.15, packed {re, im} hex)
    coefficients/twiddle_factors_24.mem    (24-bit Q1.23, packed {re, im} hex)
    coefficients/twiddle_factors_table.csv (full audit table & quantization error)
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
COEFF_DIR = PROJECT_ROOT / "coefficients"


def float_to_q_scalar(val: float, width: int) -> int:
    """Quantize a float to signed Q1.(width-1) using round-half-to-even + saturation."""
    frac_bits = width - 1
    scale = 1 << frac_bits
    q_min = -(1 << (width - 1))
    q_max = (1 << (width - 1)) - 1
    # Python round() implements convergent round-half-to-even.
    scaled = int(round(val * scale))
    if scaled > q_max:
        return q_max
    if scaled < q_min:
        return q_min
    return scaled


def to_twos_hex(val: int, width: int) -> str:
    """Format signed integer as zero-padded two's-complement hexadecimal string."""
    mask = (1 << width) - 1
    hex_digits = (width + 3) // 4
    return f"{val & mask:0{hex_digits}X}"


def stage_usage_str(k: int) -> str:
    stages = []
    if k < 32:
        stages.append("S0")
    if k % 2 == 0 and k < 32:
        stages.append("S1")
    if k % 4 == 0 and k < 32:
        stages.append("S2")
    if k % 8 == 0 and k < 32:
        stages.append("S3")
    if k in (0, 16):
        stages.append("S4(trivial)")
    if k == 0:
        stages.append("S5(unity)")
    return ",".join(stages)


def generate_twiddles(n_fft: int = 64, coeff_dir: Path = COEFF_DIR) -> dict:
    coeff_dir.mkdir(parents=True, exist_ok=True)
    half_n = n_fft // 2

    mem16_path = coeff_dir / "twiddle_factors.mem"
    mem24_path = coeff_dir / "twiddle_factors_24.mem"
    csv_path = coeff_dir / "twiddle_factors_table.csv"

    mem16_lines = []
    mem24_lines = []
    rows = []

    max_err_16 = 0.0
    max_err_24 = 0.0
    sq_err_16 = 0.0
    sq_err_24 = 0.0

    for k in range(half_n):
        angle = -2.0 * math.pi * k / n_fft
        w_re = math.cos(angle)
        w_im = math.sin(angle)

        # 16-bit Q1.15
        re_16 = float_to_q_scalar(w_re, 16)
        im_16 = float_to_q_scalar(w_im, 16)
        w16_re_f = re_16 / (1 << 15)
        w16_im_f = im_16 / (1 << 15)
        err_16 = abs((w_re + 1j * w_im) - (w16_re_f + 1j * w16_im_f))
        max_err_16 = max(max_err_16, err_16)
        sq_err_16 += err_16 ** 2
        hex16 = to_twos_hex(re_16, 16) + to_twos_hex(im_16, 16)
        mem16_lines.append(hex16)

        # 24-bit Q1.23
        re_24 = float_to_q_scalar(w_re, 24)
        im_24 = float_to_q_scalar(w_im, 24)
        w24_re_f = re_24 / (1 << 23)
        w24_im_f = im_24 / (1 << 23)
        err_24 = abs((w_re + 1j * w_im) - (w24_re_f + 1j * w24_im_f))
        max_err_24 = max(max_err_24, err_24)
        sq_err_24 += err_24 ** 2
        hex24 = to_twos_hex(re_24, 24) + to_twos_hex(im_24, 24)
        mem24_lines.append(hex24)

        rows.append({
            "k": k,
            "stages": stage_usage_str(k),
            "w_re_float": f"{w_re:.10f}",
            "w_im_float": f"{w_im:.10f}",
            "re_q15": re_16,
            "im_q15": im_16,
            "hex_q15": hex16,
            "re_q15_float": f"{w16_re_f:.10f}",
            "im_q15_float": f"{w16_im_f:.10f}",
            "abs_err_q15": f"{err_16:.3e}",
            "re_q23": re_24,
            "im_q23": im_24,
            "hex_q23": hex24,
            "abs_err_q23": f"{err_24:.3e}",
        })

    # Write clean hex files (no comments so every Verilog simulator parses identically).
    mem16_path.write_text("\n".join(mem16_lines) + "\n", encoding="ascii")
    mem24_path.write_text("\n".join(mem24_lines) + "\n", encoding="ascii")

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    rmse_16 = math.sqrt(sq_err_16 / half_n)
    rmse_24 = math.sqrt(sq_err_24 / half_n)

    # Self-verification against mathematical formula
    w_exact = np.exp(-1j * 2.0 * np.pi * np.arange(half_n) / n_fft)
    w_q15 = np.array([
        (int(r["re_q15"]) + 1j * int(r["im_q15"])) / (1 << 15) for r in rows
    ])
    w_q23 = np.array([
        (int(r["re_q23"]) + 1j * int(r["im_q23"])) / (1 << 23) for r in rows
    ])
    assert np.max(np.abs(w_exact - w_q15)) < 4.0e-5, "Q1.15 error unexpectedly large!"
    assert np.max(np.abs(w_exact - w_q23)) < 2.0e-7, "Q1.23 error unexpectedly large!"

    return {
        "n_fft": n_fft,
        "entries": half_n,
        "mem16": str(mem16_path),
        "mem24": str(mem24_path),
        "csv": str(csv_path),
        "max_err_q15": max_err_16,
        "rmse_q15": rmse_16,
        "max_err_q23": max_err_24,
        "rmse_q23": rmse_24,
    }


def load_twiddles_from_mem(mem_path: Path, width: int) -> tuple[np.ndarray, np.ndarray]:
    """Read packed {re, im} hex ROM file back into signed integer arrays."""
    hex_digits = (width + 3) // 4
    mask = (1 << width) - 1
    sign_bit = 1 << (width - 1)
    re_list = []
    im_list = []
    for raw in mem_path.read_text(encoding="ascii").splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        # Zero-pad left in case a simulator emitted %0h without leading zeros.
        line = line.zfill(2 * hex_digits)
        assert len(line) == 2 * hex_digits, f"Unexpected hex line length: {line}"
        re_u = int(line[:hex_digits], 16) & mask
        im_u = int(line[hex_digits:], 16) & mask
        re_s = re_u - (1 << width) if (re_u & sign_bit) else re_u
        im_s = im_u - (1 << width) if (im_u & sign_bit) else im_u
        re_list.append(re_s)
        im_list.append(im_s)
    return np.array(re_list, dtype=np.int64), np.array(im_list, dtype=np.int64)


if __name__ == "__main__":
    summary = generate_twiddles()
    print("Generated 64-point FFT twiddle factor tables:")
    print(f"  Entries : {summary['entries']} (W_64^0 .. W_64^31)")
    print(f"  Q1.15   : {summary['mem16']}")
    print(f"            Max |err| = {summary['max_err_q15']:.3e}, RMSE = {summary['rmse_q15']:.3e}")
    print(f"  Q1.23   : {summary['mem24']}")
    print(f"            Max |err| = {summary['max_err_q23']:.3e}, RMSE = {summary['rmse_q23']:.3e}")
    print(f"  Audit   : {summary['csv']}")
    # Quick round-trip check
    re16, im16 = load_twiddles_from_mem(Path(summary["mem16"]), 16)
    print(f"  Verify  : W_64^0  = ({re16[0]}, {im16[0]})  -> {re16[0]/32768:.6f} + j{im16[0]/32768:.6f}")
    print(f"            W_64^8  = ({re16[8]}, {im16[8]}) -> {re16[8]/32768:.6f} + j{im16[8]/32768:.6f}")
    print(f"            W_64^16 = ({re16[16]}, {im16[16]}) -> {re16[16]/32768:.6f} + j{im16[16]/32768:.6f}")
