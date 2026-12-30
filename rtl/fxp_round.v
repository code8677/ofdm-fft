// =============================================================================
// Module: fxp_round
// Description:
//   Signed fixed-point right-shift with configurable rounding mode.
//   Outputs (IN_W - SHIFT + 1) signed bits so rounding carry never wraps.
//
// Parameters:
//   IN_W       : Input signed bit width.
//   SHIFT      : Number of LSBs to shift right (0 allowed).
//   ROUND_MODE : 0 = Truncation (floor, Verilog >>>)
//                1 = Round-half-up (toward +infinity)
//                2 = Round-half-to-even (convergent / banker's, unbiased)
//
// Bit-exact match with python/fixed_point_model.py::fxp_round_shift().
// =============================================================================
`timescale 1ns/1ps

module fxp_round #(
    parameter integer IN_W       = 33,
    parameter integer SHIFT      = 15,
    parameter integer ROUND_MODE = 2,
    parameter integer OUT_W      = (SHIFT > 0) ? (IN_W - SHIFT + 1) : IN_W
) (
    input  wire signed [IN_W-1:0]  in_data,
    output wire signed [OUT_W-1:0] out_data
);
    generate
        if (SHIFT <= 0) begin : gen_no_shift
            assign out_data = in_data;
        end else if (ROUND_MODE == 0) begin : gen_trunc
            // Floor arithmetic shift sign-extended by 1 guard bit to match OUT_W.
            wire signed [IN_W-SHIFT-1:0] q_trunc;
            assign q_trunc  = in_data >>> SHIFT;
            assign out_data = {q_trunc[IN_W-SHIFT-1], q_trunc};
        end else if (ROUND_MODE == 1) begin : gen_half_up
            // (in_data + 2^(SHIFT-1)) >>> SHIFT with 1 extra bit against overflow.
            wire signed [IN_W:0] in_ext;
            wire signed [IN_W:0] round_bias;
            wire signed [IN_W:0] sum_val;
            assign in_ext     = {in_data[IN_W-1], in_data};
            assign round_bias = $signed({{(IN_W - SHIFT + 1){1'b0}}, 1'b1, {(SHIFT - 1){1'b0}}});
            assign sum_val    = in_ext + round_bias;
            assign out_data   = sum_val[IN_W:SHIFT];
        end else begin : gen_half_even
            // Two's-complement convergent rounding:
            //   q    = in_data >>> SHIFT (floor quotient)
            //   frac = in_data[SHIFT-1:0] (non-negative remainder)
            //   inc  = 1 iff (frac > 2^(SHIFT-1)) || (frac == 2^(SHIFT-1) && q[0] == 1)
            wire signed [IN_W-SHIFT-1:0] q;
            wire [SHIFT-1:0]             frac;
            wire                         sticky;
            wire                         inc;
            wire signed [OUT_W-1:0]      q_ext;
            wire signed [OUT_W-1:0]      inc_ext;

            assign q    = in_data >>> SHIFT;
            assign frac = in_data[SHIFT-1:0];

            if (SHIFT == 1) begin : gen_s1
                assign sticky = 1'b0;
            end else begin : gen_sn
                assign sticky = |frac[SHIFT-2:0];
            end

            assign inc     = frac[SHIFT-1] & (sticky | q[0]);
            assign q_ext   = {q[IN_W-SHIFT-1], q};
            assign inc_ext = {{(OUT_W-1){1'b0}}, inc};
            assign out_data = q_ext + inc_ext;
        end
    endgenerate
endmodule
