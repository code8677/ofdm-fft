"""
Cross-platform (Windows / Linux / macOS) simulation & verification runner.
Automatically locates Icarus Verilog (either on PATH or under C:\\oss-cad-suite\\bin).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "simulation" / "build"

RTL_SRCS = [
    "rtl/fxp_round.v",
    "rtl/fxp_saturate.v",
    "rtl/fxp_scale.v",
    "rtl/complex_add_sub.v",
    "rtl/complex_multiplier.v",
    "rtl/butterfly.v",
    "rtl/twiddle_rom.v",
    "rtl/delay_line.v",
    "rtl/bit_reverse_reorder.v",
    "rtl/fft_sdf_stage.v",
    "rtl/fft_64.v",
    "rtl/ifft_64.v",
    "rtl/fft_ifft_top.v",
]


def find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    win_candidate = Path(r"C:\oss-cad-suite\bin") / f"{name}.exe"
    if win_candidate.exists():
        return str(win_candidate)
    raise FileNotFoundError(f"Could not find '{name}'. Install Icarus Verilog or OSS CAD Suite.")


def run_cmd(cmd: list[str], env: dict | None = None) -> None:
    print(f"> {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.stderr:
        print(proc.stderr.rstrip(), file=sys.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed (exit {proc.returncode}): {' '.join(cmd)}")
    if "FAIL" in proc.stdout:
        raise RuntimeError(f"Testbench reported FAILURE in output of {' '.join(cmd)}")


def main() -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    (ROOT / "simulation" / "output_vectors").mkdir(parents=True, exist_ok=True)
    (ROOT / "simulation" / "waveforms").mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    oss_bin = Path(r"C:\oss-cad-suite\bin")
    oss_lib = Path(r"C:\oss-cad-suite\lib")
    if oss_bin.exists():
        env["PATH"] = f"{oss_bin};{oss_lib};{env.get('PATH', '')}"

    iverilog = find_tool("iverilog")
    vvp = find_tool("vvp")

    sims = [
        ("tb_complex_multiplier", "testbench/tb_complex_multiplier.v", []),
        ("tb_butterfly", "testbench/tb_butterfly.v", []),
        ("tb_fft_64_q15", "testbench/tb_fft_64.v", []),
        ("tb_ifft_64_q15", "testbench/tb_ifft_64.v", []),
        ("tb_fft_ifft_top_q15", "testbench/tb_fft_ifft_top.v", []),
        ("tb_fft_64_q15_gauss", "testbench/tb_fft_64.v", [
            "-Ptb_fft_64.USE_GAUSS_MULT=1",
            '-Ptb_fft_64.TAG="q15"',
        ]),
        ("tb_fft_64_q23", "testbench/tb_fft_64.v", [
            "-Ptb_fft_64.DATA_W=24",
            "-Ptb_fft_64.TW_W=24",
            '-Ptb_fft_64.TW_FILE="coefficients/twiddle_factors_24.mem"',
            '-Ptb_fft_64.TAG="q23"',
        ]),
        ("tb_ifft_64_q23", "testbench/tb_ifft_64.v", [
            "-Ptb_ifft_64.DATA_W=24",
            "-Ptb_ifft_64.TW_W=24",
            '-Ptb_ifft_64.TW_FILE="coefficients/twiddle_factors_24.mem"',
            '-Ptb_ifft_64.TAG="q23"',
        ]),
        ("tb_fft_ifft_top_q23", "testbench/tb_fft_ifft_top.v", [
            "-Ptb_fft_ifft_top.DATA_W=24",
            "-Ptb_fft_ifft_top.TW_W=24",
            '-Ptb_fft_ifft_top.TW_FILE="coefficients/twiddle_factors_24.mem"',
            '-Ptb_fft_ifft_top.TAG="q23"',
        ]),
    ]

    for name, tb, params in sims:
        out_vvp = str(BUILD_DIR / f"{name}.vvp")
        print(f"\n=== [{name}] ===")
        run_cmd([iverilog, "-g2005", *params, "-o", out_vvp, *RTL_SRCS, tb], env=env)
        run_cmd([vvp, out_vvp], env=env)

    print("\nALL RTL SIMULATIONS PASSED!")


if __name__ == "__main__":
    main()
