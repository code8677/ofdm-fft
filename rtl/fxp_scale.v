// =============================================================================
// Module: fxp_scale
// Description:
//   Combines signed rounding (fxp_round) and saturation/overflow detection
//   (fxp_saturate) into a single reusable fixed-point scaling block.
// =============================================================================
`timescale 1ns/1ps

module fxp_scale #(
    parameter integer IN_W       = 17,
    parameter integer SHIFT      = 1,
    parameter integer OUT_W      = 16,
    parameter integer ROUND_MODE = 2,
    parameter integer SAT_EN     = 1
) (
    input  wire signed [IN_W-1:0]  in_data,
    output wire signed [OUT_W-1:0] out_data,
    output wire                    overflow
);
    localparam integer RND_W = (SHIFT > 0) ? (IN_W - SHIFT + 1) : IN_W;

    wire signed [RND_W-1:0] rounded;

    fxp_round #(
        .IN_W       (IN_W),
        .SHIFT      (SHIFT),
        .ROUND_MODE (ROUND_MODE),
        .OUT_W      (RND_W)
    ) u_round (
        .in_data  (in_data),
        .out_data (rounded)
    );

    fxp_saturate #(
        .IN_W   (RND_W),
        .OUT_W  (OUT_W),
        .SAT_EN (SAT_EN)
    ) u_sat (
        .in_data  (rounded),
        .out_data (out_data),
        .overflow (overflow)
    );
endmodule
