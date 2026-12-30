// =============================================================================
// Module: fxp_saturate
// Description:
//   Signed two's-complement saturation (or wraparound) from IN_W to OUT_W bits,
//   with explicit overflow detection flag.
//
// Parameters:
//   IN_W   : Input signed bit width (must satisfy IN_W >= OUT_W).
//   OUT_W  : Output signed bit width.
//   SAT_EN : 1 = Clamp to [-2^(OUT_W-1), +2^(OUT_W-1)-1] (default)
//            0 = Wraparound (discard upper bits, still asserts overflow)
// =============================================================================
`timescale 1ns/1ps

module fxp_saturate #(
    parameter integer IN_W   = 18,
    parameter integer OUT_W  = 16,
    parameter integer SAT_EN = 1
) (
    input  wire signed [IN_W-1:0]  in_data,
    output wire signed [OUT_W-1:0] out_data,
    output wire                    overflow
);
    generate
        if (IN_W <= OUT_W) begin : gen_passthrough
            assign out_data = $signed(in_data);
            assign overflow = 1'b0;
        end else begin : gen_sat
            localparam signed [OUT_W-1:0] MAX_VAL = {1'b0, {(OUT_W-1){1'b1}}};
            localparam signed [OUT_W-1:0] MIN_VAL = {1'b1, {(OUT_W-1){1'b0}}};

            // Value fits in signed OUT_W iff all bits [IN_W-1 : OUT_W-1] are identical.
            wire sign_all_zero = ~(|in_data[IN_W-1:OUT_W-1]);
            wire sign_all_one  = &in_data[IN_W-1:OUT_W-1];
            wire in_range      = sign_all_zero | sign_all_one;
            wire pos_ovf       = (~in_range) & (~in_data[IN_W-1]);
            wire neg_ovf       = (~in_range) &   in_data[IN_W-1];

            assign overflow = ~in_range;

            if (SAT_EN != 0) begin : gen_clamp
                assign out_data = pos_ovf ? MAX_VAL :
                                  neg_ovf ? MIN_VAL :
                                            $signed(in_data[OUT_W-1:0]);
            end else begin : gen_wrap
                assign out_data = $signed(in_data[OUT_W-1:0]);
            end
        end
    endgenerate
endmodule
