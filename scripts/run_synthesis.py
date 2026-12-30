"""
Real open-source FPGA synthesis & timing benchmark script using Yosys and nextpnr-ecp5.

Clearly distinguishes:
  - Xilinx Artix-7 (xc7) resource estimates from Yosys `synth_xilinx -family xc7`
    (post-synthesis mapping, NOT Vivado post-implementation).
  - Lattice ECP5-85F post-P&R Fmax and critical path delay from `synth_ecp5` + `nextpnr-ecp5`.

All outputs are saved as raw logs and parsed JSON under results/synthesis/.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYN_DIR = ROOT / "results" / "synthesis"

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


def get_env() -> dict:
    env = os.environ.copy()
    oss_bin = Path(r"C:\oss-cad-suite\bin")
    oss_lib = Path(r"C:\oss-cad-suite\lib")
    if oss_bin.exists():
        env["PATH"] = f"{oss_bin};{oss_lib};{env.get('PATH', '')}"
    return env


def run_yosys(script: str, log_path: Path, env: dict) -> str:
    yosys = r"C:\oss-cad-suite\bin\yosys.exe"
    if not Path(yosys).exists():
        yosys = "yosys"
    proc = subprocess.run([yosys, "-Q", "-p", script], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    log_path.write_text(combined, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"Yosys failed for {log_path.name}; check log.\n{combined[-1200:]}")
    return combined


def parse_yosys_xilinx_stat(log_text: str) -> dict:
    """Parse cell counts from the final Yosys stat block (JSON or text fallback)."""
    # Look for final === design hierarchy === or Printing statistics.
    stats_blocks = log_text.split("Printing statistics.")
    tail = stats_blocks[-1] if len(stats_blocks) > 1 else log_text

    def sum_matches(pattern: str) -> int:
        return sum(int(m) for m in re.findall(pattern, tail))

    cells = {}
    for line in tail.splitlines():
        m = re.match(r"^\s*(\d+)\s+([A-Z0-9_]+)\s*$", line)
        if m:
            cells[m.group(2)] = int(m.group(1))

    # Sum Xilinx primitive categories (count INV as LUT1 equivalent too)
    luts = sum(v for k, v in cells.items() if re.match(r"^LUT[1-6]$", k)) + cells.get("INV", 0)
    ffs = sum(v for k, v in cells.items() if re.match(r"^FD[A-Z]*$", k))
    dsps = sum(v for k, v in cells.items() if k.startswith("DSP48"))
    brams = sum(v for k, v in cells.items() if k.startswith("RAMB"))
    lutrams = sum(v for k, v in cells.items() if re.match(r"^RAM(32|64|128|256)[A-Z0-9]*$", k))
    carry4 = cells.get("CARRY4", 0)
    muxf = sum(v for k, v in cells.items() if k.startswith("MUXF"))
    return {
        "luts": luts,
        "ffs": ffs,
        "dsp48e1": dsps,
        "bram": brams,
        "lutram": lutrams,
        "carry4": carry4,
        "muxf": muxf,
        "raw_cells": cells,
    }


def parse_nextpnr_timing(log_text: str) -> dict:
    """Extract achieved Fmax (MHz) and critical path delay (ns) from nextpnr-ecp5 log."""
    # Match "Max frequency for clock '...': 67.89 MHz (PASS at ...)"
    fmax_matches = re.findall(
        r"Max frequency for clock\s+'([^']+)':\s+([0-9.]+)\s+MHz", log_text
    )
    fmax_mhz = float(fmax_matches[-1][1]) if fmax_matches else None
    crit_ns = (1000.0 / fmax_mhz) if (fmax_mhz and fmax_mhz > 0) else None
    luts_m = re.findall(r"TRELLIS_COMB:\s+(\d+)/\s*(\d+)", log_text)
    ffs_m = re.findall(r"TRELLIS_FF:\s+(\d+)/\s*(\d+)", log_text)
    mults_m = re.findall(r"MULT18X18D:\s+(\d+)/\s*(\d+)", log_text)
    ebr_m = re.findall(r"DP16KD:\s+(\d+)/\s*(\d+)", log_text)
    return {
        "fmax_mhz": fmax_mhz,
        "critical_path_ns": round(crit_ns, 3) if crit_ns else None,
        "trellis_comb": int(luts_m[-1][0]) if luts_m else None,
        "trellis_ff": int(ffs_m[-1][0]) if ffs_m else None,
        "mult18x18d": int(mults_m[-1][0]) if mults_m else None,
        "dp16kd": int(ebr_m[-1][0]) if ebr_m else None,
    }


def main() -> None:
    SYN_DIR.mkdir(parents=True, exist_ok=True)
    env = get_env()
    reads = f"read_verilog {' '.join(RTL_SRCS)}"

    configs = [
        {
            "name": "fft64_16b_4mult_nat",
            "label": "16-bit Q1.15, 4-mult, natural order",
            "top": "fft_64",
            "params": [("DATA_W", "16"), ("TW_W", "16"), ("USE_GAUSS_MULT", "0"), ("BIT_REV_OUT", "0"), ("SCALE_SCHED", "6'b111111")],
            "tw_file": "coefficients/twiddle_factors.mem",
            "run_ecp5": True,
        },
        {
            "name": "fft64_16b_gauss_nat",
            "label": "16-bit Q1.15, 3-mult Gauss, natural order",
            "top": "fft_64",
            "params": [("DATA_W", "16"), ("TW_W", "16"), ("USE_GAUSS_MULT", "1"), ("BIT_REV_OUT", "0"), ("SCALE_SCHED", "6'b111111")],
            "tw_file": "coefficients/twiddle_factors.mem",
            "run_ecp5": True,
        },
        {
            "name": "fft64_16b_4mult_bitrev",
            "label": "16-bit Q1.15, 4-mult, bit-reversed out",
            "top": "fft_64",
            "params": [("DATA_W", "16"), ("TW_W", "16"), ("USE_GAUSS_MULT", "0"), ("BIT_REV_OUT", "1"), ("SCALE_SCHED", "6'b111111")],
            "tw_file": "coefficients/twiddle_factors.mem",
            "run_ecp5": True,
        },
        {
            "name": "fft64_16b_4mult_unscaled",
            "label": "16-bit Q1.15, 4-mult, unscaled (000000)",
            "top": "fft_64",
            "params": [("DATA_W", "16"), ("TW_W", "16"), ("USE_GAUSS_MULT", "0"), ("BIT_REV_OUT", "0"), ("SCALE_SCHED", "6'b000000")],
            "tw_file": "coefficients/twiddle_factors.mem",
            "run_ecp5": False,
        },
        {
            "name": "fft64_24b_4mult_nat",
            "label": "24-bit Q1.23, 4-mult, natural order",
            "top": "fft_64",
            "params": [("DATA_W", "24"), ("TW_W", "24"), ("USE_GAUSS_MULT", "0"), ("BIT_REV_OUT", "0"), ("SCALE_SCHED", "6'b111111")],
            "tw_file": "coefficients/twiddle_factors_24.mem",
            "run_ecp5": True,
        },
        {
            "name": "fft_ifft_top_16b_4mult_nat",
            "label": "Top FFT/IFFT 16-bit Q1.15, 4-mult, natural",
            "top": "fft_ifft_top",
            "params": [("DATA_W", "16"), ("TW_W", "16"), ("USE_GAUSS_MULT", "0"), ("BIT_REV_OUT", "0"), ("SCALE_SCHED", "6'b111111")],
            "tw_file": "coefficients/twiddle_factors.mem",
            "run_ecp5": False,
        },
    ]

    results = {
        "tool_notes": {
            "xilinx": "Yosys 0.72 synth_xilinx -family xc7 post-synthesis mapping (Vivado not installed).",
            "ecp5": "Yosys 0.72 synth_ecp5 + nextpnr-ecp5 (LFE5U-85F, CABGA381, --out-of-context) post-P&R timing.",
        },
        "xilinx_xc7_yosys": {},
        "ecp5_nextpnr": {},
    }

    for cfg in configs:
        name = cfg["name"]
        top = cfg["top"]
        chparam_cmds = "; ".join(f"chparam -set {k} {v} {top}" for k, v in cfg["params"])
        chparam_cmds += f'; chparam -set TW_FILE "{cfg["tw_file"]}" {top}'

        print(f"\n=== Yosys synth_xilinx [{name}] ===")
        ys_xil = f"{reads}; {chparam_cmds}; synth_xilinx -family xc7 -top {top}; stat"
        log_xil = SYN_DIR / f"{name}_xilinx.log"
        txt = run_yosys(ys_xil, log_xil, env)
        parsed = parse_yosys_xilinx_stat(txt)
        results["xilinx_xc7_yosys"][name] = {
            "label": cfg["label"],
            **parsed,
        }
        print(f"  LUTs={parsed['luts']}, FFs={parsed['ffs']}, DSP48E1={parsed['dsp48e1']}, "
              f"BRAM={parsed['bram']}, LUTRAM={parsed['lutram']}, CARRY4={parsed['carry4']}")

        if cfg["run_ecp5"]:
            print(f"=== Yosys synth_ecp5 + nextpnr-ecp5 [{name}] ===")
            rel_json = f"results/synthesis/{name}_ecp5.json"
            json_path = ROOT / rel_json
            ys_ecp = f"{reads}; {chparam_cmds}; synth_ecp5 -top {top} -json {rel_json}; stat"
            run_yosys(ys_ecp, SYN_DIR / f"{name}_ecp5_yosys.log", env)

            nextpnr = r"C:\oss-cad-suite\bin\nextpnr-ecp5.exe"
            if not Path(nextpnr).exists():
                nextpnr = "nextpnr-ecp5"
            proc = subprocess.run(
                [nextpnr, "--85k", "--package", "CABGA381", "--out-of-context",
                 "--json", str(json_path), "--seed", "1", "--freq", "50"],
                cwd=ROOT, env=env, capture_output=True, text=True,
            )
            pnr_txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
            (SYN_DIR / f"{name}_ecp5_pnr.log").write_text(pnr_txt, encoding="utf-8")
            if proc.returncode != 0:
                print(f"  WARNING: nextpnr-ecp5 exited {proc.returncode}; see log.")
            tp = parse_nextpnr_timing(pnr_txt)
            # Compute streaming throughput (1 sample/clk, 1 frame per 64 clk)
            if tp["fmax_mhz"]:
                tp["throughput_msps"] = round(tp["fmax_mhz"], 2)
                tp["throughput_mframes_s"] = round(tp["fmax_mhz"] / 64.0, 4)
            results["ecp5_nextpnr"][name] = {"label": cfg["label"], **tp}
            print(f"  Fmax={tp['fmax_mhz']} MHz, Tcrit={tp['critical_path_ns']} ns, "
                  f"COMB={tp['trellis_comb']}, FF={tp['trellis_ff']}, MULT18={tp['mult18x18d']}, EBR={tp['dp16kd']}")

    out_json = SYN_DIR / "synthesis_summary.json"
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved synthesis & timing summary to {out_json}")


if __name__ == "__main__":
    main()
