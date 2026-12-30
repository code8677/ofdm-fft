#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p simulation/build simulation/output_vectors simulation/waveforms

python3 python/twiddle_generator.py
python3 python/verification.py generate

RTL_SRCS=(
  rtl/fxp_round.v
  rtl/fxp_saturate.v
  rtl/fxp_scale.v
  rtl/complex_add_sub.v
  rtl/complex_multiplier.v
  rtl/butterfly.v
  rtl/twiddle_rom.v
  rtl/delay_line.v
  rtl/bit_reverse_reorder.v
  rtl/fft_sdf_stage.v
  rtl/fft_64.v
  rtl/ifft_64.v
  rtl/fft_ifft_top.v
)

echo "=== Compiling & running unit testbenches ==="
iverilog -g2005 -o simulation/build/tb_complex_multiplier.vvp "${RTL_SRCS[@]}" testbench/tb_complex_multiplier.v
vvp simulation/build/tb_complex_multiplier.vvp

iverilog -g2005 -o simulation/build/tb_butterfly.vvp "${RTL_SRCS[@]}" testbench/tb_butterfly.v
vvp simulation/build/tb_butterfly.vvp

echo "=== Compiling & running 16-bit Q1.15 FFT / IFFT / Top ==="
iverilog -g2005 -o simulation/build/tb_fft_64_q15.vvp "${RTL_SRCS[@]}" testbench/tb_fft_64.v
vvp simulation/build/tb_fft_64_q15.vvp

iverilog -g2005 -o simulation/build/tb_ifft_64_q15.vvp "${RTL_SRCS[@]}" testbench/tb_ifft_64.v
vvp simulation/build/tb_ifft_64_q15.vvp

iverilog -g2005 -o simulation/build/tb_fft_ifft_top_q15.vvp "${RTL_SRCS[@]}" testbench/tb_fft_ifft_top.v
vvp simulation/build/tb_fft_ifft_top_q15.vvp

echo "=== Compiling & running 24-bit Q1.23 FFT / IFFT / Top ==="
iverilog -g2005 \
  -Ptb_fft_64.DATA_W=24 -Ptb_fft_64.TW_W=24 \
  -Ptb_fft_64.TW_FILE='"coefficients/twiddle_factors_24.mem"' -Ptb_fft_64.TAG='"q23"' \
  -o simulation/build/tb_fft_64_q23.vvp "${RTL_SRCS[@]}" testbench/tb_fft_64.v
vvp simulation/build/tb_fft_64_q23.vvp

iverilog -g2005 \
  -Ptb_ifft_64.DATA_W=24 -Ptb_ifft_64.TW_W=24 \
  -Ptb_ifft_64.TW_FILE='"coefficients/twiddle_factors_24.mem"' -Ptb_ifft_64.TAG='"q23"' \
  -o simulation/build/tb_ifft_64_q23.vvp "${RTL_SRCS[@]}" testbench/tb_ifft_64.v
vvp simulation/build/tb_ifft_64_q23.vvp

iverilog -g2005 \
  -Ptb_fft_ifft_top.DATA_W=24 -Ptb_fft_ifft_top.TW_W=24 \
  -Ptb_fft_ifft_top.TW_FILE='"coefficients/twiddle_factors_24.mem"' -Ptb_fft_ifft_top.TAG='"q23"' \
  -o simulation/build/tb_fft_ifft_top_q23.vvp "${RTL_SRCS[@]}" testbench/tb_fft_ifft_top.v
vvp simulation/build/tb_fft_ifft_top_q23.vvp

python3 python/verification.py analyze
python3 python/performance_plots.py
